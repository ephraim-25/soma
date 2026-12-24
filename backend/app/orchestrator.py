"""Supervisor orchestration — SOMA orchestrator + SOMA-OPS / SOMA-SERVICE / SOMA-GUARD.

`advance()` is deliberately resumable: it mutates the RunSession (cursor, step
statuses, pending approval, chained audit trail) and returns only the *new*
events since the last call. `POST /run` calls it once; `POST /approve` calls it
again after a HITL pause, so the SSE stream continues exactly where it stopped.

Confidence governance (F04):
  < 0.60                        -> step blocked, HITL "confirm" for Plan B
  0.60-0.80                     -> HITL "confirm"
  requires_approval/irreversible-> HITL "action"
  >= 0.80                       -> automatic
"""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from typing import Literal, cast

from .audit import append_audit
from .config import get_settings
from .llm.base import cost_usd
from .roi import current_roi
from .scenarios import ScenarioDef, StepDef, apply_overrides, get_scenario
from .schemas import (
    AgentName,
    ClarificationEvent,
    ClarificationPayload,
    FinalAnswerEvent,
    FinalAnswerPayload,
    HitlKind,
    HitlRequiredEvent,
    HitlRequiredPayload,
    HumanDecision,
    PlanEvent,
    PlanPayload,
    PlanStepOut,
    RoiMetrics,
    SomaEvent,
    StepStatus,
    ToolCallEvent,
    ToolCallPayload,
    ToolResultEvent,
    ToolResultPayload,
)
from .session import PendingApproval, RunSession, SessionStatus, StepRuntime
from .tools.base import ToolResult
from .tools.registry import get_tool


def _agent(defn: StepDef) -> AgentName:
    return cast(AgentName, defn.agent)


# propose_* tools are preparations; the real action runs only after HITL
# approval through their execute_* counterpart (lot 01).
EXECUTE_TOOL_FOR = {
    "propose_rollback": "execute_rollback",
    "propose_rollout": "execute_rollout",
    # Connector writes are proposals; the real send runs post-approval (lot 04).
    "connector_write": "connector_write_exec",
}


def _execute_tool_name(tool_name: str) -> str | None:
    return EXECUTE_TOOL_FOR.get(tool_name)


def _failed_result(tool_name: str, exc: Exception) -> ToolResult:
    """ToolResult encoding an unexpected tool failure (never raises)."""
    return ToolResult(
        summary=f"Échec de l'outil '{tool_name}' : {exc}",
        confidence_score=0.0,
        confidence_rationale="Erreur interne de l'outil — aucune donnée exploitable.",
        rationale=f"{type(exc).__name__}: {exc}",
        evidence=[f"tool:{tool_name}", f"error:{type(exc).__name__}"],
        failed=True,
    )


def _scenario(session: RunSession) -> ScenarioDef:
    try:
        return get_scenario(session.scenario_id)
    except KeyError:
        # Dynamic planner scenarios (lot 02) live only in memory — rebuild a
        # minimal definition from the persisted steps so a resumed run (lot 03)
        # still works after a restart.
        return ScenarioDef(
            id=session.scenario_id,
            title=session.prompt[:60],
            description="Plan généré par le planificateur.",
            steps=[s.defn for s in session.steps],
            sources=[s.defn.tool for s in session.steps],
        )


def _llm_cost(session: RunSession) -> float:
    """Real planner cost from measured token usage (lot 02)."""
    if not session.llm_model:
        return 0.0
    return cost_usd(session.llm_model, session.llm_input_tokens, session.llm_output_tokens)


def _roi(session: RunSession) -> RoiMetrics:
    return current_roi(session.done_count(), _scenario(session), _llm_cost(session))


def _plan_event(session: RunSession, replan: bool = False) -> PlanEvent:
    return PlanEvent(
        run_id=session.run_id,
        payload=PlanPayload(
            version=session.plan_version,
            replan=replan,
            steps=[
                PlanStepOut(
                    step_id=s.step_id,
                    agent=_agent(s.defn),
                    tool=s.defn.tool,
                    title=s.defn.title,
                    risk_level=s.defn.risk_level,
                    depends_on=list(s.defn.depends_on),
                    status=cast(StepStatus, s.status),
                )
                for s in session.steps
            ],
        ),
    )


def _tool_call_event(
    session: RunSession,
    rt: StepRuntime,
    tool_desc: str,
    params_summary: dict[str, str],
    *,
    tool_name: str | None = None,
) -> ToolCallEvent:
    return ToolCallEvent(
        run_id=session.run_id,
        payload=ToolCallPayload(
            step_id=rt.step_id,
            agent=_agent(rt.defn),
            tool=tool_name or rt.defn.tool,
            params_summary=params_summary,
            description=tool_desc,
        ),
    )


def _tool_result_event(
    session: RunSession,
    rt: StepRuntime,
    result: ToolResult,
    *,
    override_summary: str | None = None,
    force_confidence: float | None = None,
    rejected: bool = False,
    tool_name: str | None = None,
) -> ToolResultEvent:
    return ToolResultEvent(
        run_id=session.run_id,
        payload=ToolResultPayload(
            step_id=rt.step_id,
            agent=_agent(rt.defn),
            tool=tool_name or rt.defn.tool,
            summary=override_summary if override_summary is not None else result.summary,
            confidence_score=(
                force_confidence if force_confidence is not None else result.confidence_score
            ),
            confidence_rationale=result.confidence_rationale,
            rationale=result.rationale,
            evidence=list(result.evidence),
            risk_level=result.risk_level,
            reversible=result.reversible,
            rollback_tool=result.rollback_tool,
            requires_approval=result.requires_approval,
            rejected=rejected,
            blocked=result.blocked,
            failed=result.failed,
            block_reason=result.block_reason,
            guard_check=result.guard,
            roi_metrics=_roi(session),
        ),
    )


def _hitl_event(
    session: RunSession,
    rt: StepRuntime,
    result: ToolResult,
    *,
    kind: HitlKind,
    reason: str,
) -> HitlRequiredEvent:
    return HitlRequiredEvent(
        run_id=session.run_id,
        payload=HitlRequiredPayload(
            # Lot 03: single-use, expiring approval token — distinct from run_id.
            approval_id=session.approval_id or session.run_id,
            kind=kind,
            reason=reason,
            action_summary=result.summary,
            impact_summary=result.summary,
            risk_level=result.risk_level,
            reversible=result.reversible,
            rollback_tool=result.rollback_tool,
            confidence_score=result.confidence_score,
            confidence_rationale=result.confidence_rationale,
            guard_check=result.guard,
            roi_metrics=_roi(session),
            saved_state=session.snapshot(),
        ),
    )


def _audit_result(
    session: RunSession,
    rt: StepRuntime,
    result: ToolResult,
    *,
    tool_name: str | None = None,
) -> None:
    name = tool_name or rt.defn.tool
    try:
        tool = get_tool(name)
        params_summary = tool.params_summary(
            {**rt.defn.params, "scenario_id": session.scenario_id, "prompt": session.prompt}
        )
    except Exception:  # noqa: BLE001 — audit must never break the stream
        params_summary = {}
    append_audit(
        session,
        agent=_agent(rt.defn),
        tool=name,
        params_summary=params_summary,
        rationale=result.rationale or result.summary,
        evidence=list(result.evidence),
        confidence_score=result.confidence_score,
        confidence_rationale=result.confidence_rationale,
    )


def _audit_human(session: RunSession, pending: PendingApproval, decision: str, comment: str | None) -> None:
    append_audit(
        session,
        agent="SOMA",
        tool="human_gate",
        rationale=f"Décision humaine sur '{pending.action_summary[:80]}'",
        confidence_score=pending.confidence_score,
        confidence_rationale="Validation humaine — sort du score automatisé.",
        human_decision=HumanDecision(
            validator=session.validator or "human",
            decision=cast(Literal["approved", "rejected"], decision),
            comment=comment,
        ),
    )


def _insert_fallback(session: RunSession) -> PlanEvent | None:
    """Insert the scenario's Plan B steps at the cursor.

    Returns the replan `plan` event to emit, or None when no Plan B exists.
    """
    scenario = _scenario(session)
    existing = {s.step_id for s in session.steps}
    new_defs = [d for d in scenario.fallback_steps if d.step_id not in existing]
    if not new_defs:
        return None
    session.steps[session.cursor : session.cursor] = [StepRuntime(d) for d in new_defs]
    session.plan_version += 1
    return _plan_event(session, replan=True)


def _apply_modified_plan(session: RunSession) -> None:
    """Apply PlanOverrides carried by /approve to the remaining steps."""
    if session.modified_plan is None or session.cursor >= len(session.steps):
        return
    tail_defs = [s.defn for s in session.steps[session.cursor :]]
    new_tail = apply_overrides(tail_defs, session.modified_plan)
    # Preserve runtime status of kept steps where possible.
    status_by_id = {s.step_id: s.status for s in session.steps[session.cursor :]}
    session.steps = session.steps[: session.cursor] + [
        StepRuntime(d, status=status_by_id.get(d.step_id, "pending")) for d in new_tail
    ]
    session.modified_plan = None


async def _resolve_pending(session: RunSession) -> AsyncIterator[SomaEvent]:
    """Apply the human decision stored by /approve.

    Async generator: yields events as they are produced so the SSE stream
    stays progressive. Sets `session.abort_run` when the run must stop.
    """
    pending = session.pending
    assert pending is not None
    approved = session.decision == "approved"
    comment = session.decision_comment
    rt = session.steps[pending.step_index]

    if pending.kind == "blocked":
        # Human acknowledged the automatic block -> run Plan B.
        if not approved:
            _audit_human(session, pending, "rejected", comment)
            rt.status = "rejected"
            session.rejected = True
            session.cursor += 1
            session.pending = None
            session.decision = None
            session.decision_comment = None
            session.abort_run = True
            return
        _audit_human(session, pending, "approved", comment)
        rt.status = "blocked"  # stays blocked in the plan history
        session.cursor += 1
        replan = _insert_fallback(session)
        if replan is not None:
            yield replan
        session.pending = None
        session.decision = None
        session.decision_comment = None
        _apply_modified_plan(session)
        return

    if pending.kind == "action":
        if approved:
            _audit_human(session, pending, "approved", comment)
            exec_name = _execute_tool_name(pending.tool)
            exec_tool = None
            if exec_name:
                try:
                    exec_tool = get_tool(exec_name)
                except KeyError:
                    exec_tool = None
            if exec_tool is not None:
                # The proposal was only a preparation — run the real action now.
                params = {
                    **rt.defn.params,
                    **(session.action_params or {}),
                    "scenario_id": session.scenario_id,
                    "prompt": session.prompt,
                    "org_id": session.org_id,
                }
                yield _tool_call_event(
                    session, rt, exec_tool.description,
                    exec_tool.params_summary(params), tool_name=exec_name,
                )
                try:
                    exec_result = await exec_tool.run(**params)
                except Exception as exc:  # noqa: BLE001 — never break the stream
                    exec_result = _failed_result(exec_name, exc)
                _audit_result(session, rt, exec_result, tool_name=exec_name)
                yield _tool_result_event(session, rt, exec_result, tool_name=exec_name)
                rt.status = (
                    "failed" if exec_result.failed
                    else "blocked" if exec_result.blocked
                    else "done"
                )
            else:
                # Honest fallback: approved, but no executor is configured —
                # nothing was executed, and we say so.
                yield _tool_result_event(
                    session,
                    rt,
                    _pending_as_result(pending),
                    override_summary=(
                        f"Action approuvée par un humain ({comment or 'sans commentaire'}). "
                        f"Aucun outil d'exécution configuré pour « {pending.tool} » — "
                        "proposition conservée, rien n'a été exécuté."
                    ),
                    force_confidence=1.0,
                )
                rt.status = "done"
            session.action_params = None
        else:
            _audit_human(session, pending, "rejected", comment)
            yield _tool_result_event(
                session,
                rt,
                _pending_as_result(pending),
                override_summary="Action rejetée par un opérateur humain. Exécution annulée.",
                force_confidence=1.0,
                rejected=True,
            )
            rt.status = "rejected"
        session.cursor += 1
        if not approved:
            # Rejected action -> propose Plan B when the scenario provides one.
            replan = _insert_fallback(session)
            if replan is not None:
                yield replan
            elif session.cursor >= len(session.steps):
                session.rejected = True
                session.abort_run = True
        session.pending = None
        session.decision = None
        session.decision_comment = None
        _apply_modified_plan(session)
        return

    # pending.kind == "confirm": mid-confidence result needs validation.
    if approved:
        _audit_human(session, pending, "approved", comment)
        rt.status = "done"
        session.cursor += 1
    else:
        _audit_human(session, pending, "rejected", comment)
        rt.status = "rejected"
        session.cursor += 1
        replan = _insert_fallback(session)
        if replan is not None:
            yield replan
        else:
            session.rejected = True
            session.abort_run = True
    session.pending = None
    session.decision = None
    session.decision_comment = None
    _apply_modified_plan(session)


def _pending_as_result(pending: PendingApproval) -> ToolResult:
    """Rebuild a ToolResult-shaped object from the paused pending state."""
    return ToolResult(
        summary=pending.action_summary,
        confidence_score=pending.confidence_score,
        confidence_rationale=pending.confidence_rationale,
        risk_level=cast(Literal["read", "reversible", "irreversible"], pending.risk_level),
        reversible=pending.reversible,
        rollback_tool=pending.rollback_tool,
        requires_approval=pending.kind == "action",
    )


def _classify(result: ToolResult) -> tuple[str, HitlKind | None, str | None]:
    """Return (internal_kind, payload_kind, reason) — None payload_kind = auto."""
    settings = get_settings()
    if result.blocked or result.confidence_score < settings.confidence_block_threshold:
        return (
            "blocked",
            "confirm",
            (
                result.block_reason
                or f"Confiance {result.confidence_score:.2f} < "
                f"{settings.confidence_block_threshold:.2f} : étape bloquée automatiquement."
            ),
        )
    if result.requires_approval or result.risk_level == "irreversible":
        return (
            "action",
            "action",
            "Action sensible : approbation humaine requise "
            f"(risk_level={result.risk_level}, requires_approval={result.requires_approval}).",
        )
    if result.confidence_score < settings.hitl_confidence_threshold:
        return (
            "confirm",
            "confirm",
            f"Confiance insuffisante ({result.confidence_score:.2f} < "
            f"{settings.hitl_confidence_threshold:.2f}) : validation humaine recommandée.",
        )
    return ("auto", None, None)


async def advance(session: RunSession) -> AsyncIterator[SomaEvent]:
    """Yield the next SSE events for `session`, one at a time.

    Async generator so `POST /run` / `POST /approve` can stream each event as
    soon as it is produced instead of buffering a whole batch (lot 02).
    """
    if session.status == SessionStatus.DONE:
        return

    # Planner clarification / cannot_do: emit the question and stop (lot 02).
    if session.clarification is not None:
        if not session.plan_sent:
            append_audit(
                session,
                agent="SOMA",
                tool="planner",
                rationale=session.clarification.get("question", "")[:200],
                confidence_score=1.0,
                confidence_rationale="Planificateur LLM — demande de précision.",
            )
            yield ClarificationEvent(
                run_id=session.run_id,
                payload=ClarificationPayload(
                    question=session.clarification["question"],
                    reason=session.clarification.get("reason", "incomplete"),
                    missing=list(session.clarification.get("missing", [])),
                ),
            )
            session.plan_sent = True
        session.status = SessionStatus.DONE
        return

    if not session.plan_sent:
        # Audit entry 0 (prev_hash=GENESIS): the plan itself, authored by SOMA.
        append_audit(
            session,
            agent="SOMA",
            tool="plan",
            rationale=(
                f"Plan v{session.plan_version} pour '{session.prompt[:80]}' "
                f"({len(session.steps)} étapes, scénario {session.scenario_id})."
            ),
            confidence_score=1.0,
            confidence_rationale="Plan déterministe issu du scénario sélectionné.",
        )
        yield _plan_event(session)
        session.plan_sent = True

    # Resume path: a previous call paused on HITL and /approve stored a decision.
    if session.pending is not None and session.decision is not None:
        async for event in _resolve_pending(session):
            yield event
        if session.abort_run:
            session.abort_run = False
            session.status = SessionStatus.DONE
            yield _final_event(session)
            return

    while session.cursor < len(session.steps):
        rt = session.steps[session.cursor]
        if rt.status in ("done", "rejected", "blocked"):
            session.cursor += 1
            continue

        params = {
            **rt.defn.params,
            "scenario_id": session.scenario_id,
            "prompt": session.prompt,
            "org_id": session.org_id,
        }
        rt.status = "running"
        agent = _agent(rt.defn)

        try:
            tool = get_tool(rt.defn.tool)
        except KeyError as exc:
            # Unknown tool: emit a readable failure, audit it, keep streaming.
            yield _tool_call_event(session, rt, "Outil inconnu du registre.", {})
            result = _failed_result(rt.defn.tool, exc)
            _audit_result(session, rt, result)
            yield _tool_result_event(session, rt, result)
            rt.status = "failed"
            session.cursor += 1
            continue

        yield _tool_call_event(
            session, rt, tool.description, tool.params_summary(params)
        )

        try:
            result = await tool.run(**params)
        except Exception as exc:  # noqa: BLE001 — a tool must never break the stream
            result = _failed_result(rt.defn.tool, exc)

        _audit_result(session, rt, result)
        yield _tool_result_event(session, rt, result)

        if result.failed:
            rt.status = "failed"
            session.cursor += 1
            continue

        internal_kind, payload_kind, reason = _classify(result)

        if payload_kind is not None:
            rt.status = "blocked" if internal_kind == "blocked" else "awaiting_approval"
            session.pending = PendingApproval(
                kind=internal_kind,
                step_index=session.cursor,
                step_id=rt.step_id,
                tool=rt.defn.tool,
                action_summary=result.summary,
                impact_summary=result.summary,
                risk_level=result.risk_level,
                reversible=result.reversible,
                rollback_tool=result.rollback_tool,
                confidence_score=result.confidence_score,
                confidence_rationale=result.confidence_rationale,
                guard=result.guard.model_dump() if result.guard else None,
            )
            # Lot 03: issue a fresh single-use, expiring approval token.
            session.approval_id = uuid.uuid4().hex
            session.approval_expires_at = (
                datetime.now(timezone.utc)
                + timedelta(minutes=get_settings().approval_ttl_minutes)
            ).isoformat()
            session.status = SessionStatus.AWAITING_APPROVAL
            yield _hitl_event(session, rt, result, kind=payload_kind, reason=reason or "")
            return

        rt.status = "done"
        session.cursor += 1

    session.status = SessionStatus.DONE
    yield _final_event(session)


# Final-answer strings derived from the REAL step statuses (lot 01) — the
# scenario's fixed text is only used when every step actually succeeded.
_ABORT_ANSWER = {
    "fr": (
        "Exécution interrompue : un opérateur humain a rejeté une étape "
        "nécessitant une validation, et aucun Plan B n'était disponible. "
        "Aucune action à risque n'a été exécutée."
    ),
    "en": (
        "Execution interrupted: a human operator rejected a step requiring "
        "validation, and no Plan B was available. No risky action was executed."
    ),
    "ar": (
        "تم إيقاف التنفيذ: رفض مشغّل بشري خطوة تتطلب تحققًا، ولم تتوفر خطة "
        "بديلة. لم يُنفَّذ أي إجراء محفوف بالمخاطر."
    ),
}

_GENERIC_DONE = {
    "fr": "Run terminé. Toutes les étapes se sont exécutées sans anomalie.",
    "en": "Run complete. All steps executed without anomaly.",
    "ar": "اكتمل التشغيل. نُفِّذت جميع الخطوات دون خلل.",
}

_RESERVE = {
    "fr": "Mission terminée avec des réserves : {done}/{total} étapes exécutées.",
    "en": "Mission completed with reservations: {done}/{total} steps executed.",
    "ar": "اكتملت المهمة مع تحفظات: نُفِّذت {done} من {total} خطوات.",
}
_BLOCKED = {
    "fr": "Étapes bloquées (contrôle ou confiance insuffisante) : {items}.",
    "en": "Blocked steps (policy check or low confidence): {items}.",
    "ar": "خطوات محظورة (فحص السياسة أو ثقة غير كافية): {items}.",
}
_PLANB_DONE = {
    "fr": "Le Plan B a été exécuté.",
    "en": "Plan B was executed.",
    "ar": "نُفِّذت الخطة البديلة.",
}
_REJECTED = {
    "fr": "Refusées par l'opérateur, non exécutées : {items}.",
    "en": "Rejected by the operator, not executed: {items}.",
    "ar": "رفضها المشغّل ولم تُنفَّذ: {items}.",
}
_FAILED = {
    "fr": "Échec technique sur : {items}.",
    "en": "Technical failure on: {items}.",
    "ar": "فشل تقني في: {items}.",
}
_SENSITIVE_DONE = {
    "fr": "Action sensible approuvée et exécutée : {items}.",
    "en": "Sensitive action approved and executed: {items}.",
    "ar": "إجراء حساس تمت الموافقة عليه ونُفِّذ: {items}.",
}


def _lang(session: RunSession) -> str:
    return session.language if session.language in ("fr", "en", "ar") else "fr"


def _tool_names(steps: list) -> str:
    return ", ".join(sorted({s.defn.tool for s in steps}))


def _compose_answer(session: RunSession, scenario: ScenarioDef) -> tuple[str, list[str]]:
    """Build the final answer from actual step statuses — never claim an
    action ran when it was rejected, blocked or never executed."""
    lang = _lang(session)
    if session.rejected:
        return _ABORT_ANSWER[lang], ["audit:human_rejection"]

    steps = session.steps
    done = [s for s in steps if s.status == "done"]
    blocked = [s for s in steps if s.status == "blocked"]
    rejected = [s for s in steps if s.status == "rejected"]
    failed = [s for s in steps if s.status == "failed"]
    sensitive_done = [
        s for s in done
        if s.defn.tool.startswith("execute_") or s.defn.tool.endswith("_exec")
    ]
    plan_b_done = [s for s in done if s.step_id.startswith("b")]

    clean = (
        not blocked
        and not rejected
        and not failed
        and len(done) == len(steps)
        and len(steps) > 0
    )
    if clean:
        answer = (
            scenario.final_answers.get(lang)
            or scenario.final_answer
            or _GENERIC_DONE[lang]
        )
        return answer, list(scenario.sources)

    parts = [_RESERVE[lang].format(done=len(done), total=len(steps))]
    sources = list(scenario.sources)
    if blocked:
        parts.append(_BLOCKED[lang].format(items=_tool_names(blocked)))
    if plan_b_done:
        parts.append(_PLANB_DONE[lang])
        sources.append("plan_b:activated")
    if rejected:
        parts.append(_REJECTED[lang].format(items=_tool_names(rejected)))
        sources.append("audit:human_rejection")
    if failed:
        parts.append(_FAILED[lang].format(items=_tool_names(failed)))
        sources.append("audit:tool_failures")
    if sensitive_done:
        parts.append(_SENSITIVE_DONE[lang].format(items=_tool_names(sensitive_done)))
    return " ".join(parts), sources


def _final_event(session: RunSession) -> FinalAnswerEvent:
    scenario = _scenario(session)
    roi = _roi(session)
    answer, sources = _compose_answer(session, scenario)

    return FinalAnswerEvent(
        run_id=session.run_id,
        payload=FinalAnswerPayload(
            answer=answer,
            sources=sources,
            audit_trail=list(session.audit),
            roi_metrics=roi,
        ),
    )
