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
from .llm.base import Usage
from .orchestrator import advance
from .planner import PlanOutcome, PlanRejected, plan_request
from .scenarios import (
    SCENARIOS,
    ScenarioDef,
    StepDef,
    apply_overrides,
    resolve_scenario_id,
    scenario_public,
    validate_overrides,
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
    allow_origins=[
        o.strip().rstrip("/")
        for o in settings.cors_allow_origins.split(",")
        if o.strip()
    ],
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
    """Stream events one at a time as the orchestrator produces them.

    `advance()` is an async generator: each SSE frame is flushed as soon as
    the corresponding event exists (progressive streaming, lot 02).
    """
    async for event in advance(session):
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


def _dynamic_scenario(outcome: PlanOutcome, prompt: str) -> ScenarioDef:
    """Wrap an LLM-built plan into a ScenarioDef so the orchestrator is
    scenario-agnostic (lot 02). Agent/risk come from tool metadata only."""
    steps = [
        StepDef(
            step_id=f"s{i + 1}",
            agent=p.agent,
            tool=p.tool,
            title=p.title,
            risk_level=p.risk_level,
            params=dict(p.params),
        )
        for i, p in enumerate(outcome.steps)
    ]
    return ScenarioDef(
        id=f"free_{uuid.uuid4().hex[:10]}",
        title=f"Mission libre : {prompt[:70]}",
        description="Plan généré par le planificateur LLM à partir de la demande.",
        steps=steps,
        sources=[s.tool for s in steps],
    )


@app.post("/run")
async def run(body: RunRequest) -> StreamingResponse:
    """Start a supervised run and stream plan/tool/hitl/final events over SSE.

    With `scenario_id` (or legacy `scenario`) a scripted scenario runs.
    Without it, the LLM planner builds a custom plan from the free prompt —
    or answers with a `clarification` event when it cannot proceed (lot 02).
    """
    history = [m.model_dump() for m in body.history]
    parent_prompt: str | None = None
    if body.parent_run_id:
        parent = store.get(body.parent_run_id)
        if parent is not None:
            parent_prompt = parent.prompt

    scenario_id: str
    step_defs: list[StepDef] | None = None
    clarification: dict | None = None
    llm_usage = Usage()

    if body.scenario_id or body.scenario:
        try:
            scenario_id = resolve_scenario_id(body.scenario_id, body.scenario)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        scenario = SCENARIOS[scenario_id]
        override_errors = validate_overrides(scenario.steps, body.plan_overrides)
        if override_errors:
            raise HTTPException(status_code=400, detail="; ".join(override_errors))
        step_defs = apply_overrides(scenario.steps, body.plan_overrides)
    else:
        # Free-form request -> LLM planner (mock in demo, Claude if configured).
        try:
            outcome = await plan_request(
                prompt=body.prompt,
                language=body.language,
                history=body.history,
                parent_prompt=parent_prompt,
                usage=llm_usage,
            )
        except PlanRejected as exc:
            raise HTTPException(status_code=400, detail=f"Plan rejeté : {exc}") from exc
        except Exception as exc:  # noqa: BLE001 — LLM provider failure
            raise HTTPException(
                status_code=502, detail=f"Planificateur indisponible : {exc}"
            ) from exc

        if outcome.kind == "plan":
            dynamic = _dynamic_scenario(outcome, body.prompt)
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

    session = store.create(
        RunSession(
            run_id=uuid.uuid4().hex,
            prompt=body.prompt,
            scenario_id=scenario_id,
            language=body.language,
            history=history,
            parent_run_id=body.parent_run_id,
            llm_model=llm_usage.model,
            llm_input_tokens=llm_usage.input_tokens,
            llm_output_tokens=llm_usage.output_tokens,
            steps=[StepRuntime(d) for d in (step_defs or [])],
            clarification=clarification,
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
