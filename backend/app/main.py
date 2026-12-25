"""SOMA backend — FastAPI entrypoint.

Endpoints:
  GET  /health     -> lightweight wake-up / keep-alive probe (public)
  POST /auth/*     -> register / login / logout / me / members (lot 03)
  GET  /scenarios  -> list of scripted business scenarios (F06, auth)
  POST /run        -> SSE stream of the 5 contract event types (auth + rate limit)
  POST /approve    -> resume a HITL-paused run (admin/manager only, single-use)
  GET  /audit/{run_id}          -> chained audit trail (org-scoped)
  GET  /audit/{run_id}/verify   -> SHA-256 chain verification (org-scoped)
"""

import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from . import db, documents, demo
from .audit import verify_chain
from .auth import (
    clear_session_cookie,
    current_user,
    rate_limit,
    require_approver,
    set_session_cookie,
    user_out,
)
from .config import get_settings
from .llm.base import Usage, cost_usd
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
from .schemas import (
    ApproveRequest,
    AuditVerifyOut,
    DeliverableEvent,
    DeliverablePayload,
    LoginRequest,
    MemberCreateRequest,
    MemoryCreate,
    MemoryPatch,
    RegisterRequest,
    RunRequest,
    ScheduleCreate,
    SchedulePatch,
    SomaEvent,
    UserOut,
)
from .security import hash_password, verify_password
from .session import RunSession, SessionStatus, StepRuntime, store

@asynccontextmanager
async def lifespan(_: FastAPI):
    """Start the background mission scheduler (lot 04 — point 5)."""
    from . import scheduler

    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(
    title="SOMA Backend",
    version="0.2.0",
    description="Create AI Agents Championship — supervised multi-agent orchestrator with HITL governance.",
    lifespan=lifespan,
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


def _persist(session: RunSession) -> None:
    """Sync DB write — durable mission state + audit rows (lot 03)."""
    db.save_mission(
        session.run_id,
        session.org_id,
        session.prompt,
        session.scenario_id,
        session.status.value,
        session.to_dict(),
    )


def _ensure_approval_row(session: RunSession) -> None:
    """Persist the single-use approval token when a HITL pause occurs."""
    if session.approval_id and session.org_id:
        expires = session.approval_expires_at
        if expires:
            db.create_approval(
                session.approval_id,
                session.run_id,
                session.org_id,
                datetime.fromisoformat(expires),
            )


def _deliverable_markdown(
    session: RunSession, answer: str, sources: list[str]
) -> str:
    """Markdown body of the auto-generated mission report (lot 04 — point 3)."""
    lines = [
        f"# SOMA — rapport de mission `{session.run_id}`",
        "",
        f"- Mission : {session.prompt}",
        f"- Statut : {session.status.value}",
        f"- Terminé le : {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
        "## Réponse",
        "",
        answer,
        "",
    ]
    if sources:
        lines += ["## Sources", ""] + [f"- `{s}`" for s in sources] + [""]
    lines += [
        "## Étapes",
        "",
    ] + [
        f"- `{s.step_id}` {s.defn.title} — {s.status}"
        for s in session.steps
    ]
    return "\n".join(lines) + "\n"


def _create_run_deliverable(
    session: RunSession, answer: str, sources: list[str], created_by: str
):
    """Persist the final answer as a versioned downloadable deliverable."""
    if not session.org_id or session.status != SessionStatus.DONE:
        return None
    content = _deliverable_markdown(session, answer, sources)
    return db.create_deliverable(
        org_id=session.org_id,
        run_id=session.run_id,
        kind="report",
        filename=f"soma-rapport-{session.run_id[:8]}.md",
        content_type="text/markdown",
        content=content,
        created_by=created_by,
    )


async def _event_stream(
    session: RunSession, created_by: str = ""
) -> AsyncIterator[str]:
    """Stream events one at a time as the orchestrator produces them.

    `advance()` is an async generator: each SSE frame is flushed as soon as
    the corresponding event exists (progressive streaming, lot 02). Every
    event also persists the session so a HITL pause survives restarts (lot 03).
    A `deliverable` event is emitted just before `final_answer` when the run
    completes — the report is already downloadable at that point (lot 04).
    """
    async for event in advance(session):
        if event.type == "hitl_required":
            await asyncio.to_thread(_ensure_approval_row, session)
        if event.type == "final_answer":
            row = await asyncio.to_thread(
                _create_run_deliverable,
                session,
                event.payload.answer,
                event.payload.sources,
                created_by,
            )
            if row is not None:
                yield _sse_frame(
                    DeliverableEvent(
                        run_id=session.run_id,
                        payload=DeliverablePayload(
                            id=row.id,
                            run_id=row.run_id,
                            kind=row.kind,
                            filename=row.filename,
                            content_type=row.content_type,
                            version=row.version,
                            size=len(row.content.encode("utf-8")),
                        ),
                    )
                )
        yield _sse_frame(event)
        await asyncio.to_thread(_persist, session)
    await asyncio.to_thread(_persist, session)
    # Real LLM spend accrues to the organisation's monthly counter (cost cap).
    if session.org_id and session.llm_model:
        cost = cost_usd(
            session.llm_model, session.llm_input_tokens, session.llm_output_tokens
        )
        if cost > 0:
            await asyncio.to_thread(db.add_org_cost, session.org_id, cost)


def _deliverable_out(d) -> dict:
    return {
        "id": d.id,
        "run_id": d.run_id,
        "kind": d.kind,
        "filename": d.filename,
        "content_type": d.content_type,
        "version": d.version,
        "size": d.size,
        "created_by": d.created_by,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


@app.get("/health")
def health() -> dict[str, str]:
    """Lightweight probe for frontend wake-up / keep-alive."""
    return {"status": "ok"}


@app.post("/demo/prepare")
def prepare_demo(user=Depends(current_user)) -> dict:
    """Admin + mode mock : connecteurs simulés, mémoire et document de démo."""
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Réservé à l'administrateur")
    if get_settings().connector_mode != "mock":
        raise HTTPException(status.HTTP_409_CONFLICT, "Disponible en mode démo uniquement")
    return demo.prepare(user.org_id, f"{user.name} <{user.email}>")


@app.get("/scenarios")
def scenarios(_: object = Depends(current_user)) -> dict:
    """List scripted business scenarios available for POST /run (F06)."""
    return {
        "scenarios": [scenario_public(s) for s in SCENARIOS.values()],
        "legacy_map": {"nominal": "nominal_check", "risky": "payment_portal_incident"},
    }


def _validate_document_ids(org_id: str, ids: list[str]) -> list[str]:
    """Ensure every attached document belongs to the caller's org."""
    unique = list(dict.fromkeys(ids))
    found = {d.id for d in db.list_documents(org_id, ids=unique)}
    missing = [i for i in unique if i not in found]
    if missing:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Document(s) inconnu(s) ou d'une autre organisation : {missing}",
        )
    return unique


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
async def run(
    body: RunRequest,
    user=Depends(rate_limit),
) -> StreamingResponse:
    """Start a supervised run and stream plan/tool/hitl/final events over SSE.

    With `scenario_id` (or legacy `scenario`) a scripted scenario runs.
    Without it, the LLM planner builds a custom plan from the free prompt —
    or answers with a `clarification` event when it cannot proceed (lot 02).
    Requires authentication; throttled per organisation (lot 03).
    """
    history = [m.model_dump() for m in body.history]
    parent_prompt: str | None = None
    if body.parent_run_id:
        parent = store.get(body.parent_run_id)
        if parent is not None and parent.org_id == user.org_id:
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
        # AI cost cap per organisation — checked before spending tokens.
        cap = get_settings().llm_monthly_cost_cap_usd
        if cap > 0:
            spent = await asyncio.to_thread(db.get_org_cost, user.org_id)
            if spent >= cap:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    f"Plafond de coût IA mensuel atteint pour votre "
                    f"organisation (${cap:.2f}) — contactez un administrateur",
                )
        # Free-form request -> LLM planner (mock in demo, Claude if configured).
        # Company memory (lot 04 — point 6) is injected as trusted context.
        memory_ctx = await asyncio.to_thread(db.memory_context, user.org_id)
        try:
            outcome = await plan_request(
                prompt=body.prompt,
                language=body.language,
                history=body.history,
                parent_prompt=parent_prompt,
                memory=memory_ctx,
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

    # Lot 04 — point 2: attached documents are read first, cited as sources.
    if body.document_ids and step_defs:
        ids = await asyncio.to_thread(
            _validate_document_ids, user.org_id, body.document_ids
        )
        step_defs = [
            StepDef(
                step_id="doc_read",
                agent="SOMA-OPS",
                tool="document_read",
                title="Lire les documents joints",
                risk_level="read",
                params={"document_ids": ids},
            )
        ] + step_defs

    session = store.create(
        RunSession(
            run_id=uuid.uuid4().hex,
            org_id=user.org_id,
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
    await asyncio.to_thread(_persist, session)
    return StreamingResponse(
        _event_stream(session, created_by=f"{user.name} <{user.email}>"),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@app.post("/approve")
async def approve(
    body: ApproveRequest,
    user=Depends(require_approver),
) -> StreamingResponse:
    """Resume (or cancel) a run paused by `hitl_required`, streamed as SSE.

    Lot 03 governance:
    - `approval_id` is a single-use, expiring token distinct from `run_id`;
    - only admin/manager roles may approve (employee -> 403);
    - the approval must belong to the caller's organisation;
    - the validator's name is recorded in the chained audit trail.
    """
    rate_limit(user)

    # 1) Resolve the approval token (org-scoped, expiry + single-use checked).
    approval = await asyncio.to_thread(db.get_approval, body.approval_id)
    if approval is None or approval.org_id != user.org_id:
        raise HTTPException(status_code=404, detail="Unknown approval_id")
    now = datetime.now(timezone.utc)
    expires = approval.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= now:
        raise HTTPException(status_code=410, detail="Approval expired")
    if approval.consumed_at is not None:
        raise HTTPException(status_code=409, detail="Approval already used")

    # 2) Locate the paused session — memory first, durable store as fallback.
    run_id = approval.run_id
    session = store.get(run_id)
    if session is None:
        mission = await asyncio.to_thread(db.load_mission, run_id)
        if mission is None or mission.org_id != user.org_id:
            raise HTTPException(status_code=404, detail="Unknown run")
        session = RunSession.from_dict(mission.payload)
        store.create(session)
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

    # 3) Consume the token — single use, checked again atomically.
    consumed = await asyncio.to_thread(
        db.consume_approval, body.approval_id, user.org_id
    )
    if consumed is None:
        raise HTTPException(status_code=409, detail="Approval already used")

    validator = f"{user.name} <{user.email}> ({user.role})"
    store.resolve(
        run_id,
        body.approved,
        body.comment,
        body.modified_plan,
        body.action_params,
        validator=validator,
    )
    return StreamingResponse(
        _event_stream(session, created_by=f"{user.name} <{user.email}>"),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


# ---------------------------------------------------------------------------
# Auth endpoints (lot 03) — /health stays public, everything else requires
# the soma_session cookie.
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _check_email(email: str) -> str:
    email = email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Adresse e-mail invalide")
    return email


@app.post("/auth/register", status_code=status.HTTP_201_CREATED)
def auth_register(body: RegisterRequest, request: Request, response: Response) -> UserOut:
    """Create an organisation and its first admin account, then log in."""
    email = _check_email(body.email)
    if db.get_user_by_email(email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cet e-mail est déjà utilisé")
    _, user = db.create_organization_with_admin(
        body.org_name.strip(), body.name.strip(), email, hash_password(body.password)
    )
    token = db.create_auth_session(user, get_settings().session_ttl_hours)
    set_session_cookie(response, token, request)
    return user_out(user)


@app.post("/auth/login")
def auth_login(body: LoginRequest, request: Request, response: Response) -> UserOut:
    email = _check_email(body.email)
    user = db.get_user_by_email(email)
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identifiants invalides")
    token = db.create_auth_session(user, get_settings().session_ttl_hours)
    set_session_cookie(response, token, request)
    return user_out(user)


@app.post("/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, str]:
    token = request.cookies.get("soma_session")
    if token:
        db.delete_auth_session(token)
    clear_session_cookie(response, request)
    return {"status": "logged_out"}


@app.get("/auth/me")
def auth_me(user=Depends(current_user)) -> UserOut:
    return user_out(user)


@app.post("/auth/members", status_code=status.HTTP_201_CREATED)
def auth_add_member(
    body: MemberCreateRequest, admin=Depends(current_user)
) -> UserOut:
    """Admin-only: invite a member into the caller's organisation."""
    if admin.role != "admin":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Seul un administrateur peut ajouter un membre"
        )
    email = _check_email(body.email)
    if db.get_user_by_email(email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cet e-mail est déjà utilisé")
    user = db.create_member(
        admin.org_id, body.name.strip(), email,
        hash_password(body.password), body.role,
    )
    return user_out(user)


# ---------------------------------------------------------------------------
# Audit endpoints (lot 03) — org-scoped, append-only reads.
# ---------------------------------------------------------------------------


@app.get("/audit/{run_id}")
def audit_trail(run_id: str, user=Depends(current_user)) -> dict:
    """Return the chained audit trail for a run owned by the caller's org."""
    if not db.run_belongs_to_org(run_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown run")
    entries = db.get_audit_entries(run_id, user.org_id)
    return {"run_id": run_id, "entries": [e.model_dump() for e in entries]}


@app.get("/audit/{run_id}/verify")
def audit_verify(run_id: str, user=Depends(current_user)) -> AuditVerifyOut:
    """Recompute the SHA-256 chain over the stored audit trail."""
    if not db.run_belongs_to_org(run_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown run")
    entries = db.get_audit_entries(run_id, user.org_id)
    result = verify_chain(entries)
    return AuditVerifyOut(run_id=run_id, **result)


# ---------------------------------------------------------------------------
# Documents (lot 04 — point 2): upload / list / delete, org-scoped.
# ---------------------------------------------------------------------------

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB


def _doc_out(d: "db.Document", with_text: bool = False) -> dict:
    out = {
        "id": d.id,
        "filename": d.filename,
        "content_type": d.content_type,
        "size": d.size,
        "uploaded_by": d.uploaded_by,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "extracted_chars": len(d.extracted_text or ""),
    }
    if with_text:
        out["extracted_text"] = d.extracted_text
    return out


@app.post("/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...), user=Depends(current_user)
) -> dict:
    """Deposit a PDF/Word/Excel/CSV file; text is extracted for the agent."""
    filename = file.filename or "document"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in documents.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Type non supporté '{ext or filename}'. "
            f"Acceptés : {sorted(documents.ALLOWED_EXTENSIONS)}",
        )
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Fichier > 10 Mo")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Fichier vide")
    text = await asyncio.to_thread(documents.extract_text, filename, data)
    doc = await asyncio.to_thread(
        db.create_document,
        user.org_id,
        filename,
        file.content_type or "application/octet-stream",
        len(data),
        text,
        f"{user.name} <{user.email}>",
    )
    return _doc_out(doc)


@app.get("/documents")
def list_documents(user=Depends(current_user)) -> dict:
    rows = db.list_documents(user.org_id)
    return {"documents": [_doc_out(d) for d in rows]}


@app.get("/documents/{doc_id}")
def document_detail(doc_id: str, user=Depends(current_user)) -> dict:
    doc = db.get_document(doc_id, user.org_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Unknown document")
    return _doc_out(doc, with_text=True)


@app.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(doc_id: str, user=Depends(current_user)) -> Response:
    if not db.delete_document(doc_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown document")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Workspace missions (lot 04 — point 1): durable mission list + resume.
# ---------------------------------------------------------------------------


def _mission_summary(m: "db.Mission") -> dict:
    payload = m.payload or {}
    steps = payload.get("steps", [])
    done = sum(1 for s in steps if s.get("status") == "done")
    pending = payload.get("pending") or {}
    approval = None
    if m.status == "awaiting_approval" and payload.get("approval_id"):
        approval = {
            "approval_id": payload["approval_id"],
            "kind": pending.get("kind"),
            "step_id": pending.get("step_id"),
            "action_summary": pending.get("action_summary", ""),
            "risk_level": pending.get("risk_level"),
            "expires_at": payload.get("approval_expires_at"),
        }
    return {
        "run_id": m.run_id,
        "prompt": m.prompt,
        "scenario_id": m.scenario_id,
        "status": m.status,
        "steps_done": done,
        "steps_total": len(steps),
        "approval": approval,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


@app.get("/missions")
def list_missions(
    limit: int = 50, user=Depends(current_user)
) -> dict:
    """List the caller's organisation missions, newest first (lot 04)."""
    rows = db.list_missions(user.org_id, limit=max(1, min(limit, 200)))
    return {"missions": [_mission_summary(m) for m in rows]}


@app.get("/missions/{run_id}")
def mission_detail(run_id: str, user=Depends(current_user)) -> dict:
    """Full persisted state of one mission (org-scoped)."""
    if not db.run_belongs_to_org(run_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown run")
    mission = db.load_mission(run_id)
    if mission is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    p = mission.payload or {}
    return {
        "run_id": mission.run_id,
        "prompt": mission.prompt,
        "scenario_id": mission.scenario_id,
        "language": p.get("language", "fr"),
        "status": mission.status,
        "created_at": mission.created_at.isoformat() if mission.created_at else None,
        "steps": p.get("steps", []),
        "pending": p.get("pending"),
        "approval_id": p.get("approval_id"),
        "approval_expires_at": p.get("approval_expires_at"),
        "decision": p.get("decision"),
        "decision_comment": p.get("decision_comment"),
        "rejected": p.get("rejected", False),
        "plan_version": p.get("plan_version", 1),
    }


@app.get("/missions/{run_id}/deliverables")
def mission_deliverables(run_id: str, user=Depends(current_user)) -> dict:
    """List versioned deliverables produced by a mission (lot 04 — point 3)."""
    if not db.run_belongs_to_org(run_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown run")
    rows = db.list_deliverables(user.org_id, run_id=run_id)
    return {"deliverables": [_deliverable_out(d) for d in rows]}


@app.get("/deliverables/{deliverable_id}")
def download_deliverable(deliverable_id: str, user=Depends(current_user)) -> Response:
    """Download a deliverable — org-scoped, attachment disposition."""
    d = db.get_deliverable(deliverable_id, user.org_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Unknown deliverable")
    stem, _, ext = d.filename.rpartition(".")
    download_name = f"{stem}-v{d.version}.{ext}" if stem else d.filename
    return Response(
        content=d.content.encode("utf-8"),
        media_type=d.content_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{download_name}"
            )
        },
    )


# ---------------------------------------------------------------------------
# Connectors (lot 04 — point 4): OAuth grants, read tools, HITL-gated writes
# ---------------------------------------------------------------------------


def _connector_out(c) -> dict:
    return {
        "id": c.id,
        "provider": c.provider,
        "label": c.label,
        "scopes": c.scopes,
        "status": c.status,
        "mode": c.mode,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@app.get("/connectors")
def list_connectors(user=Depends(current_user)) -> dict:
    """Provider catalog + the caller's organisation connected grants."""
    from . import connectors as conn_mod

    return {
        "catalog": conn_mod.catalog(),
        "connected": conn_mod.list_connected(user.org_id),
        "mode": get_settings().connector_mode,
    }


@app.post("/connectors/{provider}/connect", status_code=status.HTTP_201_CREATED)
def connect_provider(provider: str, user=Depends(current_user)) -> dict:
    """Grant a connector (mock OAuth consent, or 501 in oauth mode)."""
    from . import connectors as conn_mod

    try:
        return conn_mod.connect(
            org_id=user.org_id,
            provider=provider,
            created_by=f"{user.name} <{user.email}>",
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown provider: {provider}") from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.delete("/connectors/{connector_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_provider(connector_id: str, user=Depends(current_user)) -> Response:
    """Revoke a connector grant (org-scoped)."""
    if not db.delete_connector(connector_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown connector")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Schedules (lot 04 — point 5): recurring missions + HITL inbox notification
# ---------------------------------------------------------------------------


def _schedule_out(s) -> dict:
    return {
        "id": s.id,
        "prompt": s.prompt,
        "scenario_id": s.scenario_id,
        "language": s.language,
        "frequency": s.frequency,
        "weekday": s.weekday,
        "enabled": bool(s.enabled),
        "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "last_run_id": s.last_run_id,
        "created_by": s.created_by,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


@app.get("/schedules")
def list_schedules(user=Depends(current_user)) -> dict:
    rows = db.list_schedules(user.org_id)
    return {"schedules": [_schedule_out(s) for s in rows]}


@app.post("/schedules", status_code=status.HTTP_201_CREATED)
def create_schedule(body: ScheduleCreate, user=Depends(current_user)) -> dict:
    from . import scheduler

    if body.scenario_id:
        try:
            resolve_scenario_id(body.scenario_id, None)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    nxt = scheduler.next_run_at(
        body.frequency, body.weekday, datetime.now(timezone.utc)
    )
    row = db.create_schedule(
        org_id=user.org_id,
        prompt=body.prompt,
        scenario_id=body.scenario_id,
        language=body.language,
        frequency=body.frequency,
        weekday=body.weekday if body.frequency == "weekly" else None,
        next_run_at=nxt,
        created_by=f"{user.name} <{user.email}>",
    )
    return _schedule_out(row)


@app.patch("/schedules/{schedule_id}")
def patch_schedule(
    schedule_id: str, body: SchedulePatch, user=Depends(current_user)
) -> dict:
    fields = body.model_dump(exclude_unset=True)
    if "weekday" in fields and fields.get("frequency") != "weekly":
        fields["weekday"] = None
    row = db.update_schedule(schedule_id, user.org_id, **fields)
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown schedule")
    return _schedule_out(row)


@app.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(schedule_id: str, user=Depends(current_user)) -> Response:
    if not db.delete_schedule(schedule_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown schedule")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/schedules/{schedule_id}/run-now")
async def run_schedule_now(schedule_id: str, user=Depends(current_user)) -> dict:
    """Trigger one occurrence immediately (still governed by HITL)."""
    from . import scheduler

    row = db.get_schedule(schedule_id, user.org_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown schedule")
    run_id = await scheduler.run_scheduled_mission(row)
    if run_id is None:
        raise HTTPException(status_code=502, detail="Mission planifiée impossible")
    return {"run_id": run_id}


# ---------------------------------------------------------------------------
# Company memory (lot 04 — point 6): procedures, contacts, preferences
# ---------------------------------------------------------------------------


def _memory_out(m) -> dict:
    return {
        "id": m.id,
        "category": m.category,
        "title": m.title,
        "content": m.content,
        "created_by": m.created_by,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


def _check_memory_category(cat: str) -> str:
    if cat not in db.MEMORY_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"Catégorie invalide — attendu : {', '.join(db.MEMORY_CATEGORIES)}",
        )
    return cat


@app.get("/memory")
def list_memory(category: str | None = None, user=Depends(current_user)) -> dict:
    if category:
        category = _check_memory_category(category)
    rows = db.list_memory(user.org_id, category=category)
    return {"memory": [_memory_out(m) for m in rows]}


@app.post("/memory", status_code=status.HTTP_201_CREATED)
def create_memory(body: MemoryCreate, user=Depends(current_user)) -> dict:
    cat = _check_memory_category(body.category)
    row = db.create_memory(
        org_id=user.org_id, category=cat, title=body.title.strip(),
        content=body.content, created_by=f"{user.name} <{user.email}>",
    )
    return _memory_out(row)


@app.patch("/memory/{memory_id}")
def patch_memory(memory_id: str, body: MemoryPatch, user=Depends(current_user)) -> dict:
    fields = body.model_dump(exclude_unset=True)
    if "category" in fields and fields["category"] is not None:
        fields["category"] = _check_memory_category(fields["category"])
    row = db.update_memory(memory_id, user.org_id, **fields)
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown memory entry")
    return _memory_out(row)


@app.delete("/memory/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(memory_id: str, user=Depends(current_user)) -> Response:
    if not db.delete_memory(memory_id, user.org_id):
        raise HTTPException(status_code=404, detail="Unknown memory entry")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/approvals/pending")
def pending_approvals(user=Depends(current_user)) -> dict:
    """« À valider » inbox (lot 04 — point 7): every unconsumed, unexpired
    HITL approval of the org, enriched with the mission context."""
    now = datetime.now(timezone.utc)
    rows = db.list_pending_approvals(user.org_id, now)
    items = []
    for a in rows:
        expires = a.expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires is not None and expires <= now:
            continue  # expired between claim and read
        mission = db.load_mission(a.run_id)
        payload = (mission.payload if mission else {}) or {}
        pending = payload.get("pending") or {}
        items.append(
            {
                "approval_id": a.approval_id,
                "run_id": a.run_id,
                "prompt": mission.prompt if mission else "",
                "scenario_id": mission.scenario_id if mission else "",
                "kind": pending.get("kind"),
                "step_id": pending.get("step_id"),
                "action_summary": pending.get("action_summary", ""),
                "risk_level": pending.get("risk_level"),
                "reversible": pending.get("reversible"),
                "confidence_score": pending.get("confidence_score"),
                "expires_at": expires.isoformat() if expires else None,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
        )
    return {"approvals": items}
