"""SOMA backend — FastAPI entrypoint.

Endpoints:
  GET  /health     -> lightweight wake-up / keep-alive probe
  GET  /scenarios  -> list of scripted business scenarios (F06)
  POST /run        -> SSE stream of the 5 contract event types
  POST /approve    -> resume a HITL-paused run, streamed as SSE
"""

import uuid
from collections.abc import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .config import get_settings
from .orchestrator import advance
from .scenarios import (
    apply_overrides,
    resolve_scenario_id,
    scenario_public,
    validate_overrides,
    SCENARIOS,
)
from .schemas import ApproveRequest, RunRequest, SomaEvent
from .session import RunSession, SessionStatus, StepRuntime, store

app = FastAPI(
    title="SOMA Backend",
    version="0.2.0",
    description="Create AI Agents Championship — supervised multi-agent orchestrator with HITL governance.",
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_allow_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _sse_frame(event: SomaEvent) -> str:
    return f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"


async def _event_stream(session: RunSession) -> AsyncIterator[str]:
    """Stream one batch of events produced by the orchestrator.

    `advance()` returns every event up to the next HITL pause or the final
    answer, so a single call is enough per HTTP response.
    """
    events = await advance(session)
    for event in events:
        yield _sse_frame(event)


@app.get("/health")
def health() -> dict[str, str]:
    """Lightweight probe for frontend wake-up / keep-alive."""
    return {"status": "ok"}


@app.get("/scenarios")
def scenarios() -> dict:
    """List scripted business scenarios available for POST /run (F06)."""
    return {
        "scenarios": [scenario_public(s) for s in SCENARIOS.values()],
        "legacy_map": {"nominal": "nominal_check", "risky": "payment_portal_incident"},
    }


@app.post("/run")
async def run(body: RunRequest) -> StreamingResponse:
    """Start a supervised run and stream plan/tool/hitl/final events over SSE."""
    try:
        scenario_id = resolve_scenario_id(body.scenario_id, body.scenario)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    scenario = SCENARIOS[scenario_id]
    override_errors = validate_overrides(scenario.steps, body.plan_overrides)
    if override_errors:
        raise HTTPException(status_code=400, detail="; ".join(override_errors))
    step_defs = apply_overrides(scenario.steps, body.plan_overrides)

    session = store.create(
        RunSession(
            run_id=uuid.uuid4().hex,
            prompt=body.prompt,
            scenario_id=scenario_id,
            language=body.language,
            steps=[StepRuntime(d) for d in step_defs],
        )
    )
    return StreamingResponse(
        _event_stream(session),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@app.post("/approve")
async def approve(body: ApproveRequest) -> StreamingResponse:
    """Resume (or cancel) a run paused by `hitl_required`, streamed as SSE."""
    session = store.get(body.approval_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Unknown approval_id")
    if session.status != SessionStatus.AWAITING_APPROVAL or session.pending is None:
        raise HTTPException(
            status_code=409,
            detail=f"Run is not awaiting approval (status={session.status.value})",
        )
    if body.modified_plan is not None:
        remaining = [s.defn for s in session.steps[session.cursor + 1 :]]
        override_errors = validate_overrides(remaining, body.modified_plan)
        if override_errors:
            raise HTTPException(status_code=400, detail="; ".join(override_errors))
    store.resolve(
        body.approval_id,
        body.approved,
        body.comment,
        body.modified_plan,
        body.action_params,
    )
    return StreamingResponse(
        _event_stream(session),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
