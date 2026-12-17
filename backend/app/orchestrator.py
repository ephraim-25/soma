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

from typing import Literal, cast

from .audit import append_audit
from .config import get_settings
from .roi import current_roi
from .scenarios import ScenarioDef, StepDef, apply_overrides, get_scenario
from .schemas import (
    AgentName,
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


def _scenario(session: RunSession) -> ScenarioDef:
    return get_scenario(session.scenario_id)


def _roi(session: RunSession) -> RoiMetrics:
    return current_roi(session.done_count(), _scenario(session))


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


def _tool_call_event(session: RunSession, rt: StepRuntime, tool_desc: str, params_summary: dict[str, str]) -> ToolCallEvent:
    return ToolCallEvent(
        run_id=session.run_id,
        payload=ToolCallPayload(
            step_id=rt.step_id,
            agent=_agent(rt.defn),
            tool=rt.defn.tool,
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
) -> ToolResultEvent:
    return ToolResultEvent(
        run_id=session.run_id,
        payload=ToolResultPayload(
            step_id=rt.step_id,
            agent=_agent(rt.defn),
            tool=rt.defn.tool,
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
            approval_id=session.run_id,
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


def _audit_result(session: RunSession, rt: StepRuntime, result: ToolResult) -> None:
    tool = get_tool(rt.defn.tool)
    params = {**rt.defn.params, "scenario_id": session.scenario_id, "prompt": session.prompt}
    append_audit(
        session,
        agent=_agent(rt.defn),
        tool=rt.defn.tool,
        params_summary=tool.params_summary(params),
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
            decision=cast(Literal["approved", "rejected"], decision),
            comment=comment,
        ),
    )


def _insert_fallback(session: RunSession, events: list[SomaEvent]) -> bool:
    """Insert the scenario's Plan B steps at the cursor and emit a replan plan."""
    scenario = _scenario(session)
    existing = {s.step_id for s in session.steps}
    new_defs = [d for d in scenario.fallback_steps if d.step_id not in existing]
    if not new_defs:
        return False
    session.steps[session.cursor : session.cursor] = [StepRuntime(d) for d in new_defs]
    session.plan_version += 1
    events.append(_plan_event(session, replan=True))
    return True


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


async def _resolve_pending(session: RunSession, events: list[SomaEvent]) -> bool:
    """Apply the human decision stored by /approve.

    Returns True when the run must abort (rejected with no Plan B available).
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
            return True
        _audit_human(session, pending, "approved", comment)
        rt.status = "blocked"  # stays blocked in the plan history
        session.cursor += 1
        replanned = _insert_fallback(session, events)
        if not replanned:
            # No Plan B: continue with whatever remains.
            pass
        session.pending = None
        session.decision = None
        session.decision_comment = None
        _apply_modified_plan(session)
        return False

    if pending.kind == "action":
        if approved:
            _audit_human(session, pending, "approved", comment)
            events.append(
                _tool_result_event(
                    session,
                    rt,
                    _pending_as_result(pending),
                    override_summary=(
                        f"Action approuvée par un humain ({comment or 'sans commentaire'}). "
                        "Exécution confirmée."
                    ),
                    force_confidence=1.0,
                )
            )
            rt.status = "done"
        else:
            _audit_human(session, pending, "rejected", comment)
            events.append(
                _tool_result_event(
                    session,
                    rt,
                    _pending_as_result(pending),
                    override_summary="Action rejetée par un opérateur humain. Exécution annulée.",
                    force_confidence=1.0,
                    rejected=True,
                )
            )
            rt.status = "rejected"
        session.cursor += 1
        if not approved:
            # Rejected action -> propose Plan B when the scenario provides one.
            if not _insert_fallback(session, events) and session.cursor >= len(session.steps):
                session.rejected = True
                session.pending = None
                session.decision = None
                session.decision_comment = None
                _apply_modified_plan(session)
                return True
        session.pending = None
        session.decision = None
        session.decision_comment = None
        _apply_modified_plan(session)
        return False

    # pending.kind == "confirm": mid-confidence result needs validation.
    if approved:
        _audit_human(session, pending, "approved", comment)
        rt.status = "done"
        session.cursor += 1
    else:
        _audit_human(session, pending, "rejected", comment)
        rt.status = "rejected"
        session.cursor += 1
        if not _insert_fallback(session, events):
            session.rejected = True
    session.pending = None
    session.decision = None
    session.decision_comment = None
    _apply_modified_plan(session)
    return session.rejected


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


async def advance(session: RunSession) -> list[SomaEvent]:
    """Produce the next batch of SSE events for `session`."""
    events: list[SomaEvent] = []
    scenario = _scenario(session)

    if session.status == SessionStatus.DONE:
        return events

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
        events.append(_plan_event(session))
        session.plan_sent = True

    # Resume path: a previous call paused on HITL and /approve stored a decision.
    if session.pending is not None and session.decision is not None:
        abort = await _resolve_pending(session, events)
        if abort:
            session.status = SessionStatus.DONE
            events.append(_final_event(session))
            return events

    while session.cursor < len(session.steps):
        rt = session.steps[session.cursor]
        if rt.status in ("done", "rejected", "blocked"):
            session.cursor += 1
            continue

        tool = get_tool(rt.defn.tool)
        params = {
            **rt.defn.params,
            "scenario_id": session.scenario_id,
            "prompt": session.prompt,
        }
        rt.status = "running"
        agent = _agent(rt.defn)

        events.append(
            _tool_call_event(session, rt, tool.description, tool.params_summary(params))
        )

        result = await tool.run(**params)
        _audit_result(session, rt, result)
        events.append(_tool_result_event(session, rt, result))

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
            session.status = SessionStatus.AWAITING_APPROVAL
            events.append(_hitl_event(session, rt, result, kind=payload_kind, reason=reason or ""))
            return events

        rt.status = "done"
        session.cursor += 1

    session.status = SessionStatus.DONE
    events.append(_final_event(session))
    return events


def _final_event(session: RunSession) -> FinalAnswerEvent:
    scenario = _scenario(session)
    roi = _roi(session)

    base_answer = scenario.final_answers.get(session.language) or scenario.final_answer
    if session.rejected:
        answer = (
            "Exécution interrompue : un opérateur humain a rejeté une étape "
            "nécessitant une validation, et aucun Plan B n'était disponible. "
            "Aucune action à risque n'a été exécutée."
        )
        sources = ["audit:human_rejection"]
    elif any(s.status == "blocked" for s in session.steps) and session.done_count() < len(
        session.steps
    ):
        answer = base_answer
        sources = list(scenario.sources) + ["plan_b:activated"]
    else:
        answer = base_answer or (
            "Run terminé. Toutes les étapes se sont exécutées sans anomalie."
        )
        sources = list(scenario.sources)

    return FinalAnswerEvent(
        run_id=session.run_id,
        payload=FinalAnswerPayload(
            answer=answer,
            sources=sources,
            audit_trail=list(session.audit),
            roi_metrics=roi,
        ),
    )
