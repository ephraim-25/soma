"""Background mission scheduler (lot 04 — point 5).

An asyncio loop (started from the FastAPI lifespan) polls `schedules` every
`POLL_SECONDS`, claims due rows and runs each mission through the normal
orchestrator — scripted scenario or LLM-planned free mission. HITL pauses
persist like any other run, so a scheduled mission awaiting approval shows
up in the "À valider" inbox (the in-app notification).
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from . import db
from .orchestrator import advance
from .planner import PlanOutcome, PlanRejected, plan_request
from .scenarios import SCENARIOS, resolve_scenario_id
from .session import RunSession, SessionStatus, StepRuntime, store

log = logging.getLogger("soma.scheduler")

POLL_SECONDS = 30

_task: asyncio.Task | None = None


def next_run_at(frequency: str, weekday: int | None, after: datetime) -> datetime:
    """First occurrence strictly after `after` (UTC)."""
    base = after if after.tzinfo else after.replace(tzinfo=timezone.utc)
    if frequency == "hourly":
        return base + timedelta(hours=1)
    if frequency == "weekly":
        if weekday is not None:
            days = (weekday - base.weekday()) % 7 or 7
            return base + timedelta(days=days)
        return base + timedelta(days=7)
    return base + timedelta(days=1)  # daily


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _build_session(schedule: Any) -> RunSession | None:
    """Reproduce the /run setup for a scheduled mission (no documents)."""
    step_defs = None
    clarification = None
    scenario_id = schedule.scenario_id or ""
    llm_model = ""
    llm_in = llm_out = 0

    if scenario_id:
        try:
            scenario_id = resolve_scenario_id(scenario_id, None)
        except KeyError:
            log.warning("schedule %s: unknown scenario %s", schedule.id, scenario_id)
            return None
        scenario = SCENARIOS.get(scenario_id)
        step_defs = list(scenario.steps) if scenario else []
    else:
        try:
            outcome: PlanOutcome = await plan_request(
                prompt=schedule.prompt,
                language=schedule.language or "fr",
                memory=await asyncio.to_thread(db.memory_context, schedule.org_id),
            )
        except (PlanRejected, Exception) as exc:  # noqa: BLE001
            log.warning("schedule %s: planner failed: %s", schedule.id, exc)
            return None
        if outcome.kind == "plan":
            from .main import _dynamic_scenario  # lazy: avoid circular import

            dynamic = _dynamic_scenario(outcome, schedule.prompt)
            SCENARIOS[dynamic.id] = dynamic
            scenario_id = dynamic.id
            step_defs = list(dynamic.steps)
        else:
            scenario_id = "planner"
            step_defs = []
            clarification = {
                "question": outcome.question,
                "reason": outcome.reason,
                "missing": outcome.missing,
            }
        llm_model = getattr(outcome, "model", "") or ""

    session = RunSession(
        run_id=uuid.uuid4().hex,
        org_id=schedule.org_id,
        prompt=schedule.prompt,
        scenario_id=scenario_id,
        language=schedule.language or "fr",
        steps=[StepRuntime(d) for d in (step_defs or [])],
        clarification=clarification,
        llm_model=llm_model,
    )
    return session


async def run_scheduled_mission(schedule: Any) -> str | None:
    """Execute one claimed schedule occurrence. Returns the run_id."""
    session = await _build_session(schedule)
    if session is None:
        return None
    store.create(session)
    # Lazy imports: main.py owns the shared persist/deliverable helpers and
    # imports this module for the lifespan hook — avoid a circular import.
    from .main import _ensure_approval_row, _persist  # noqa: F401

    async for event in advance(session):
        if event.type == "hitl_required":
            await asyncio.to_thread(_ensure_approval_row, session)
        if event.type == "final_answer" and session.org_id:
            # Persist the report deliverable (same as interactive runs).
            row = await asyncio.to_thread(
                _persist_deliverable_for, session, event
            )
            if row is not None:
                log.info(
                    "schedule %s -> deliverable %s v%s",
                    schedule.id, row.id, row.version,
                )
        await asyncio.to_thread(_persist, session)
    await asyncio.to_thread(_persist, session)
    db.mark_schedule_run(schedule.id, session.run_id, datetime.now(timezone.utc))
    return session.run_id


def _persist_deliverable_for(session: RunSession, event) -> Any:
    from .main import _create_run_deliverable

    return _create_run_deliverable(
        session,
        event.payload.answer,
        event.payload.sources,
        created_by="scheduler",
    )


async def run_due_schedules(now: datetime | None = None) -> int:
    """Claim and dispatch every due schedule. Returns the count fired."""
    now = now or datetime.now(timezone.utc)
    due = await asyncio.to_thread(db.claim_due_schedules, now)
    for s in due:
        asyncio.create_task(run_scheduled_mission(s))
    return len(due)


async def _loop() -> None:
    while True:
        try:
            await run_due_schedules()
        except Exception:  # noqa: BLE001 — the loop must never die
            log.exception("scheduler poll failed")
        await asyncio.sleep(POLL_SECONDS)


def start() -> asyncio.Task:
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(_loop())
    return _task


def stop() -> None:
    global _task
    if _task is not None and not _task.done():
        _task.cancel()
    _task = None
