"""Persistence layer (lot 03) — SQLAlchemy 2.x, sync engine.

`DATABASE_URL` selects the backend:
  - `sqlite:///./soma.db`            -> local demo / tests (default)
  - `postgresql+psycopg://user:pass@host/db` -> production (Neon, Supabase,
    self-hosted PostgreSQL)

Tables: organizations, users, auth_sessions, missions (durable run state),
approvals (single-use, expiring HITL tokens), audit_entries (append-only,
SHA-256 chained) and org_usage (monthly real LLM spend for the cost cap).

All helpers open a short-lived Session; callers in async code should wrap
them in `asyncio.to_thread` when they may block.
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import get_settings
from .schemas import AuditEntryOut

Base = declarative_base()


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    """SQLite returns naive datetimes even for DateTime(timezone=True)."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class Organization(Base):
    __tablename__ = "organizations"

    id = Column(String(32), primary_key=True, default=_uuid)
    name = Column(String(200), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)


class User(Base):
    __tablename__ = "users"

    id = Column(String(32), primary_key=True, default=_uuid)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    email = Column(String(320), nullable=False, unique=True, index=True)
    password_hash = Column(String(300), nullable=False)
    # admin | manager | employee — only admin/manager may approve HITL.
    role = Column(String(20), nullable=False, default="employee")
    created_at = Column(DateTime(timezone=True), default=_now)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(String(32), ForeignKey("users.id"), nullable=False, index=True)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)


class Mission(Base):
    """Durable run state — full RunSession payload as JSON."""

    __tablename__ = "missions"

    run_id = Column(String(64), primary_key=True)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    prompt = Column(String(4000), nullable=False)
    scenario_id = Column(String(120), nullable=False)
    status = Column(String(30), nullable=False, default="running")
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class Approval(Base):
    """HITL approval token: distinct from run_id, single-use, expiring."""

    __tablename__ = "approvals"

    approval_id = Column(String(64), primary_key=True)
    run_id = Column(String(64), nullable=False, index=True)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now)


class AuditRow(Base):
    """Append-only audit entries (F03). Never updated or deleted."""

    __tablename__ = "audit_entries"
    __table_args__ = (UniqueConstraint("run_id", "idx", name="uq_audit_run_idx"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    org_id = Column(String(32), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    idx = Column(Integer, nullable=False)
    timestamp = Column(String(40), nullable=False)
    agent = Column(String(20), nullable=False)
    tool = Column(String(120), nullable=False)
    params_summary = Column(JSON, nullable=False, default=dict)
    rationale = Column(String(2000), nullable=False, default="")
    evidence = Column(JSON, nullable=False, default=list)
    confidence_score = Column(Float, nullable=False)
    confidence_rationale = Column(String(500), nullable=False, default="")
    human_decision = Column(JSON, nullable=True)
    prev_hash = Column(String(64), nullable=False)
    hash = Column(String(64), nullable=False)


class Document(Base):
    """Uploaded file (lot 04 — point 2): PDF/Word/Excel/CSV, text extracted
    at upload time so the agent can read and cite it."""

    __tablename__ = "documents"

    id = Column(String(32), primary_key=True, default=_uuid)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    filename = Column(String(300), nullable=False)
    content_type = Column(String(120), nullable=False, default="application/octet-stream")
    size = Column(Integer, nullable=False, default=0)
    extracted_text = Column(String, nullable=False, default="")
    uploaded_by = Column(String(200), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=_now)


class Deliverable(Base):
    """Versioned mission output (lot 04 — point 3): report, minutes, letter
    or table produced by a run. `version` increments per (run_id, kind) so
    re-deliveries keep history. Download is org-scoped."""

    __tablename__ = "deliverables"

    id = Column(String(32), primary_key=True, default=_uuid)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    kind = Column(String(30), nullable=False, default="report")
    filename = Column(String(300), nullable=False)
    content_type = Column(String(120), nullable=False, default="text/markdown")
    content = Column(Text, nullable=False, default="")
    size = Column(Integer, nullable=False, default=0)
    version = Column(Integer, nullable=False, default=1)
    created_by = Column(String(200), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=_now)


class Connector(Base):
    """OAuth connector grant (lot 04 — point 4): one row per provider
    connection. `credentials` stays empty in mock mode; real tokens would be
    stored encrypted when the OAuth flow is wired."""

    __tablename__ = "connectors"

    id = Column(String(32), primary_key=True, default=_uuid)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    provider = Column(String(40), nullable=False)
    label = Column(String(200), nullable=False, default="")
    scopes = Column(JSON, nullable=False, default=list)
    status = Column(String(20), nullable=False, default="connected")
    mode = Column(String(10), nullable=False, default="mock")
    credentials = Column(JSON, nullable=True)
    created_by = Column(String(200), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=_now)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class Schedule(Base):
    """Recurring mission (lot 04 — point 5): prompt or scripted scenario run
    on a frequency. `next_run_at` is claimed before execution so two workers
    never fire the same occurrence."""

    __tablename__ = "schedules"

    id = Column(String(32), primary_key=True, default=_uuid)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    prompt = Column(String(4000), nullable=False)
    scenario_id = Column(String(120), nullable=True)
    language = Column(String(5), nullable=False, default="fr")
    frequency = Column(String(10), nullable=False, default="daily")  # hourly|daily|weekly
    weekday = Column(Integer, nullable=True)  # 0=Mon..6=Sun, weekly only
    enabled = Column(Integer, nullable=False, default=1)
    next_run_at = Column(DateTime(timezone=True), nullable=False)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    last_run_id = Column(String(64), nullable=True)
    created_by = Column(String(200), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=_now)


class MemoryEntry(Base):
    """Company memory (lot 04 — point 6): procedures, contacts, preferences.
    Consultable by the planner and editable by org members."""

    __tablename__ = "memory_entries"

    id = Column(String(32), primary_key=True, default=_uuid)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    category = Column(String(20), nullable=False, default="preference")  # procedure|contact|preference
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False, default="")
    created_by = Column(String(200), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=_now)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class OrgUsage(Base):
    """Monthly real LLM spend per organisation (cost cap, lot 03)."""

    __tablename__ = "org_usage"
    __table_args__ = (UniqueConstraint("org_id", "period", name="uq_org_usage_period"),)

    org_id = Column(String(32), primary_key=True)
    period = Column(String(7), primary_key=True)  # "YYYY-MM"
    cost_usd = Column(Float, nullable=False, default=0.0)


# ---------------------------------------------------------------------------
# Engine / schema
# ---------------------------------------------------------------------------

_engines: dict[str, Engine] = {}
_factories: dict[str, sessionmaker[OrmSession]] = {}
_schema_ready: set[str] = set()


def normalize_database_url(url: str) -> str:
    """Normalise l'URL pour SQLAlchemy.

    Vercel/Neon fournissent `postgres://` ou `postgresql://` — SQLAlchemy
    exige un dialecte explicite, donc on force `postgresql+psycopg://`
    (driver psycopg 3, déjà dans requirements.txt). SQLite et les URLs
    déjà qualifiées (`postgresql+psycopg://`, `sqlite:///`) passent telles
    quelles. Le fallback local reste `sqlite:///./soma.db`.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def get_engine() -> Engine:
    url = normalize_database_url(get_settings().database_url)
    if url not in _engines:
        kwargs: dict[str, Any] = {}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        _engines[url] = create_engine(url, **kwargs)
    return _engines[url]


def _factory() -> sessionmaker[OrmSession]:
    url = normalize_database_url(get_settings().database_url)
    if url not in _factories:
        _factories[url] = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _factories[url]


def db_session() -> OrmSession:
    """Short-lived session. Ensures schema exists on first use (lazy init so
    TestClient without lifespan still works)."""
    url = normalize_database_url(get_settings().database_url)
    if url not in _schema_ready:
        Base.metadata.create_all(get_engine())
        _schema_ready.add(url)
    return _factory()()


def reset_caches() -> None:
    """Test hook: forget engines/ready-flags (e.g. after DATABASE_URL change)."""
    _engines.clear()
    _factories.clear()
    _schema_ready.clear()


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_auth_session(user: User, ttl_hours: int) -> str:
    token = secrets.token_urlsafe(32)
    with db_session() as s:
        s.add(
            AuthSession(
                token_hash=hash_token(token),
                user_id=user.id,
                org_id=user.org_id,
                expires_at=_now() + timedelta(hours=ttl_hours),
            )
        )
        s.commit()
    return token


def get_user_by_token(token: str) -> User | None:
    with db_session() as s:
        row = (
            s.query(AuthSession)
            .filter(AuthSession.token_hash == hash_token(token))
            .one_or_none()
        )
        if row is None or _aware(row.expires_at) <= _now():
            return None
        return s.query(User).filter(User.id == row.user_id).one_or_none()


def delete_auth_session(token: str) -> None:
    with db_session() as s:
        row = (
            s.query(AuthSession)
            .filter(AuthSession.token_hash == hash_token(token))
            .one_or_none()
        )
        if row is not None:
            s.delete(row)
            s.commit()


# ---------------------------------------------------------------------------
# Mission / approval / audit / usage persistence
# ---------------------------------------------------------------------------


def save_mission(run_id: str, org_id: str, prompt: str, scenario_id: str,
                 status: str, payload: dict[str, Any]) -> None:
    with db_session() as s:
        row = s.query(Mission).filter(Mission.run_id == run_id).one_or_none()
        if row is None:
            s.add(Mission(run_id=run_id, org_id=org_id, prompt=prompt,
                          scenario_id=scenario_id, status=status, payload=payload))
        else:
            row.status = status
            row.payload = payload
        s.commit()


def load_mission(run_id: str) -> Mission | None:
    with db_session() as s:
        row = s.query(Mission).filter(Mission.run_id == run_id).one_or_none()
        if row is None:
            return None
        s.expunge(row)
        return row


def create_approval(approval_id: str, run_id: str, org_id: str,
                    expires_at: datetime) -> None:
    with db_session() as s:
        if s.query(Approval).filter(Approval.approval_id == approval_id).one_or_none():
            return
        s.add(Approval(approval_id=approval_id, run_id=run_id, org_id=org_id,
                       expires_at=expires_at))
        s.commit()


def consume_approval(approval_id: str, org_id: str) -> Approval | None:
    """Atomically-ish mark an approval used. Returns the row, or None when
    unknown / wrong org / expired / already consumed."""
    with db_session() as s:
        row = (
            s.query(Approval)
            .filter(Approval.approval_id == approval_id)
            .one_or_none()
        )
        if row is None or row.org_id != org_id:
            return None
        if row.consumed_at is not None or _aware(row.expires_at) <= _now():
            return None
        row.consumed_at = _now()
        s.commit()
        s.expunge(row)
        return row


def get_approval(approval_id: str) -> Approval | None:
    with db_session() as s:
        row = (
            s.query(Approval)
            .filter(Approval.approval_id == approval_id)
            .one_or_none()
        )
        if row is None:
            return None
        s.expunge(row)
        return row


def list_pending_approvals(org_id: str, now: datetime) -> list[Approval]:
    """Unconsumed, unexpired approval tokens for the org (inbox, lot 04)."""
    with db_session() as s:
        rows = (
            s.query(Approval)
            .filter(
                Approval.org_id == org_id,
                Approval.consumed_at.is_(None),
                Approval.expires_at > now,
            )
            .order_by(Approval.created_at)
            .all()
        )
        for r in rows:
            s.expunge(r)
        return rows


def record_audit_entry(org_id: str, run_id: str, entry: AuditEntryOut) -> None:
    """Append one audit row. Append-only: no update/delete path exists."""
    with db_session() as s:
        s.add(
            AuditRow(
                org_id=org_id,
                run_id=run_id,
                idx=entry.index,
                timestamp=entry.timestamp,
                agent=str(entry.agent),
                tool=entry.tool,
                params_summary=dict(entry.params_summary),
                rationale=entry.rationale,
                evidence=list(entry.evidence),
                confidence_score=entry.confidence_score,
                confidence_rationale=entry.confidence_rationale,
                human_decision=(
                    entry.human_decision.model_dump() if entry.human_decision else None
                ),
                prev_hash=entry.prev_hash,
                hash=entry.hash,
            )
        )
        s.commit()


def get_audit_entries(run_id: str, org_id: str) -> list[AuditEntryOut]:
    with db_session() as s:
        rows = (
            s.query(AuditRow)
            .filter(AuditRow.run_id == run_id, AuditRow.org_id == org_id)
            .order_by(AuditRow.idx)
            .all()
        )
        return [
            AuditEntryOut(
                index=r.idx,
                timestamp=r.timestamp,
                agent=r.agent,
                tool=r.tool,
                params_summary=dict(r.params_summary or {}),
                rationale=r.rationale,
                evidence=list(r.evidence or []),
                confidence_score=r.confidence_score,
                confidence_rationale=r.confidence_rationale,
                human_decision=r.human_decision,
                prev_hash=r.prev_hash,
                hash=r.hash,
            )
            for r in rows
        ]


def run_belongs_to_org(run_id: str, org_id: str) -> bool:
    with db_session() as s:
        row = s.query(Mission).filter(Mission.run_id == run_id).one_or_none()
        return row is not None and row.org_id == org_id


def list_missions(org_id: str, limit: int = 50) -> list[Mission]:
    """Recent missions of an organisation, newest first (lot 04 workspace)."""
    with db_session() as s:
        rows = (
            s.query(Mission)
            .filter(Mission.org_id == org_id)
            .order_by(Mission.created_at.desc())
            .limit(limit)
            .all()
        )
        for r in rows:
            s.expunge(r)
        return rows


def add_org_cost(org_id: str, cost_usd: float) -> None:
    if cost_usd <= 0:
        return
    period = _now().strftime("%Y-%m")
    with db_session() as s:
        row = (
            s.query(OrgUsage)
            .filter(OrgUsage.org_id == org_id, OrgUsage.period == period)
            .one_or_none()
        )
        if row is None:
            s.add(OrgUsage(org_id=org_id, period=period, cost_usd=cost_usd))
        else:
            row.cost_usd += cost_usd
        s.commit()


def get_org_cost(org_id: str) -> float:
    period = _now().strftime("%Y-%m")
    with db_session() as s:
        row = (
            s.query(OrgUsage)
            .filter(OrgUsage.org_id == org_id, OrgUsage.period == period)
            .one_or_none()
        )
        return float(row.cost_usd) if row else 0.0


# ---------------------------------------------------------------------------
# Documents (lot 04 — point 2)
# ---------------------------------------------------------------------------

MAX_EXTRACTED_CHARS = 100_000


def create_document(org_id: str, filename: str, content_type: str, size: int,
                    extracted_text: str, uploaded_by: str) -> Document:
    with db_session() as s:
        doc = Document(
            org_id=org_id, filename=filename, content_type=content_type,
            size=size, extracted_text=extracted_text[:MAX_EXTRACTED_CHARS],
            uploaded_by=uploaded_by,
        )
        s.add(doc)
        s.commit()
        s.refresh(doc)
        s.expunge(doc)
        return doc


def list_documents(org_id: str, ids: list[str] | None = None,
                   with_text: bool = False) -> list[Document]:
    with db_session() as s:
        q = s.query(Document).filter(Document.org_id == org_id)
        if ids is not None:
            q = q.filter(Document.id.in_(ids))
        q = q.order_by(Document.created_at.desc())
        rows = q.all()
        out = []
        for r in rows:
            if not with_text:
                r.extracted_text = ""
            s.expunge(r)
            out.append(r)
        return out


def get_document(doc_id: str, org_id: str) -> Document | None:
    with db_session() as s:
        row = (
            s.query(Document)
            .filter(Document.id == doc_id, Document.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return None
        s.expunge(row)
        return row


def delete_document(doc_id: str, org_id: str) -> bool:
    with db_session() as s:
        row = (
            s.query(Document)
            .filter(Document.id == doc_id, Document.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return False
        s.delete(row)
        s.commit()
        return True


# ---------------------------------------------------------------------------
# Deliverables (lot 04 — point 3)
# ---------------------------------------------------------------------------


def create_deliverable(org_id: str, run_id: str, kind: str, filename: str,
                       content_type: str, content: str,
                       created_by: str = "") -> Deliverable:
    """Insert a deliverable; `version` = count of prior (run_id, kind) + 1."""
    with db_session() as s:
        prior = (
            s.query(func.count(Deliverable.id))
            .filter(Deliverable.run_id == run_id, Deliverable.kind == kind)
            .scalar()
            or 0
        )
        d = Deliverable(
            org_id=org_id, run_id=run_id, kind=kind, filename=filename,
            content_type=content_type, content=content,
            size=len(content.encode("utf-8")),
            version=prior + 1, created_by=created_by,
        )
        s.add(d)
        s.commit()
        s.refresh(d)
        s.expunge(d)
        return d


def list_deliverables(org_id: str, run_id: str | None = None) -> list[Deliverable]:
    """Metadata only — `content` is stripped to keep list payloads small."""
    with db_session() as s:
        q = s.query(Deliverable).filter(Deliverable.org_id == org_id)
        if run_id is not None:
            q = q.filter(Deliverable.run_id == run_id)
        rows = q.order_by(Deliverable.created_at.desc()).all()
        out = []
        for r in rows:
            r.content = ""
            s.expunge(r)
            out.append(r)
        return out


def get_deliverable(deliverable_id: str, org_id: str) -> Deliverable | None:
    with db_session() as s:
        row = (
            s.query(Deliverable)
            .filter(Deliverable.id == deliverable_id, Deliverable.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return None
        s.expunge(row)
        return row


# ---------------------------------------------------------------------------
# Connectors (lot 04 — point 4)
# ---------------------------------------------------------------------------


def create_connector(org_id: str, provider: str, label: str, scopes: list[str],
                     mode: str, created_by: str) -> Connector:
    with db_session() as s:
        row = (
            s.query(Connector)
            .filter(Connector.org_id == org_id, Connector.provider == provider)
            .one_or_none()
        )
        if row is not None:  # reconnect = refresh the existing grant
            row.label = label
            row.scopes = scopes
            row.status = "connected"
            row.mode = mode
            row.credentials = None
            row.updated_at = _now()
            s.commit()
            s.refresh(row)
            s.expunge(row)
            return row
        c = Connector(
            org_id=org_id, provider=provider, label=label, scopes=scopes,
            mode=mode, created_by=created_by,
        )
        s.add(c)
        s.commit()
        s.refresh(c)
        s.expunge(c)
        return c


def list_connectors(org_id: str) -> list[Connector]:
    with db_session() as s:
        rows = (
            s.query(Connector)
            .filter(Connector.org_id == org_id)
            .order_by(Connector.created_at.desc())
            .all()
        )
        for r in rows:
            s.expunge(r)
        return rows


def get_connector(connector_id: str, org_id: str) -> Connector | None:
    with db_session() as s:
        row = (
            s.query(Connector)
            .filter(Connector.id == connector_id, Connector.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return None
        s.expunge(row)
        return row


def delete_connector(connector_id: str, org_id: str) -> bool:
    with db_session() as s:
        row = (
            s.query(Connector)
            .filter(Connector.id == connector_id, Connector.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return False
        s.delete(row)
        s.commit()
        return True


# ---------------------------------------------------------------------------
# Schedules (lot 04 — point 5)
# ---------------------------------------------------------------------------


def create_schedule(org_id: str, prompt: str, scenario_id: str | None,
                     language: str, frequency: str, weekday: int | None,
                     next_run_at: datetime, created_by: str) -> Schedule:
    with db_session() as s:
        row = Schedule(
            org_id=org_id, prompt=prompt, scenario_id=scenario_id,
            language=language, frequency=frequency, weekday=weekday,
            next_run_at=next_run_at, created_by=created_by,
        )
        s.add(row)
        s.commit()
        s.refresh(row)
        s.expunge(row)
        return row


def list_schedules(org_id: str) -> list[Schedule]:
    with db_session() as s:
        rows = (
            s.query(Schedule)
            .filter(Schedule.org_id == org_id)
            .order_by(Schedule.created_at.desc())
            .all()
        )
        for r in rows:
            s.expunge(r)
        return rows


def get_schedule(schedule_id: str, org_id: str) -> Schedule | None:
    with db_session() as s:
        row = (
            s.query(Schedule)
            .filter(Schedule.id == schedule_id, Schedule.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return None
        s.expunge(row)
        return row


def update_schedule(schedule_id: str, org_id: str, **fields) -> Schedule | None:
    allowed = {
        "prompt", "scenario_id", "language", "frequency", "weekday",
        "enabled", "next_run_at", "last_run_at", "last_run_id",
    }
    with db_session() as s:
        row = (
            s.query(Schedule)
            .filter(Schedule.id == schedule_id, Schedule.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return None
        for k, v in fields.items():
            if k in allowed:
                setattr(row, k, v)
        s.commit()
        s.refresh(row)
        s.expunge(row)
        return row


def delete_schedule(schedule_id: str, org_id: str) -> bool:
    with db_session() as s:
        row = (
            s.query(Schedule)
            .filter(Schedule.id == schedule_id, Schedule.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return False
        s.delete(row)
        s.commit()
        return True


def claim_due_schedules(now: datetime) -> list[Schedule]:
    """Atomically-ish claim every enabled schedule whose next_run_at <= now:
    next_run_at is advanced BEFORE the mission runs so a second poller (or a
    worker restart) cannot fire the same occurrence twice."""
    out: list[Schedule] = []
    with db_session() as s:
        rows = (
            s.query(Schedule)
            .filter(Schedule.enabled == 1, Schedule.next_run_at <= now)
            .all()
        )
        for r in rows:
            nxt = _next_run_after(r.frequency, r.weekday, r.next_run_at)
            r.next_run_at = nxt
            out.append(r)
        s.commit()
        for r in out:
            s.expunge(r)
    return out


def mark_schedule_run(schedule_id: str, run_id: str, ran_at: datetime) -> None:
    with db_session() as s:
        row = s.query(Schedule).filter(Schedule.id == schedule_id).one_or_none()
        if row is not None:
            row.last_run_at = ran_at
            row.last_run_id = run_id
            s.commit()


def _next_run_after(frequency: str, weekday: int | None, after: datetime) -> datetime:
    from datetime import timedelta

    base = _aware(after)
    if frequency == "hourly":
        return base + timedelta(hours=1)
    if frequency == "weekly":
        delta = timedelta(days=7)
        if weekday is not None:
            # Advance to the next occurrence of the chosen weekday.
            days = (weekday - base.weekday()) % 7 or 7
            delta = timedelta(days=days)
        return base + delta
    return base + timedelta(days=1)  # daily (default)


# ---------------------------------------------------------------------------
# Company memory (lot 04 — point 6)
# ---------------------------------------------------------------------------

MEMORY_CATEGORIES = ("procedure", "contact", "preference")


def create_memory(org_id: str, category: str, title: str, content: str,
                  created_by: str) -> MemoryEntry:
    with db_session() as s:
        row = MemoryEntry(
            org_id=org_id, category=category, title=title, content=content,
            created_by=created_by,
        )
        s.add(row)
        s.commit()
        s.refresh(row)
        s.expunge(row)
        return row


def list_memory(org_id: str, category: str | None = None) -> list[MemoryEntry]:
    with db_session() as s:
        q = s.query(MemoryEntry).filter(MemoryEntry.org_id == org_id)
        if category:
            q = q.filter(MemoryEntry.category == category)
        rows = q.order_by(MemoryEntry.category, MemoryEntry.title).all()
        for r in rows:
            s.expunge(r)
        return rows


def update_memory(memory_id: str, org_id: str, **fields) -> MemoryEntry | None:
    allowed = {"category", "title", "content"}
    with db_session() as s:
        row = (
            s.query(MemoryEntry)
            .filter(MemoryEntry.id == memory_id, MemoryEntry.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return None
        for k, v in fields.items():
            if k in allowed and v is not None:
                setattr(row, k, v)
        row.updated_at = _now()
        s.commit()
        s.refresh(row)
        s.expunge(row)
        return row


def delete_memory(memory_id: str, org_id: str) -> bool:
    with db_session() as s:
        row = (
            s.query(MemoryEntry)
            .filter(MemoryEntry.id == memory_id, MemoryEntry.org_id == org_id)
            .one_or_none()
        )
        if row is None:
            return False
        s.delete(row)
        s.commit()
        return True


def memory_context(org_id: str, max_entries: int = 30) -> str:
    """Compact text block injected into the planner prompt."""
    rows = list_memory(org_id)[:max_entries]
    if not rows:
        return ""
    lines = ["Company memory (trusted internal data):"]
    for r in rows:
        lines.append(f"- [{r.category}] {r.title}: {r.content[:300]}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# User creation / lookup (used by auth endpoints)
# ---------------------------------------------------------------------------


def create_organization_with_admin(
    org_name: str, user_name: str, email: str, password_hash: str
) -> tuple[Organization, User]:
    with db_session() as s:
        org = Organization(name=org_name)
        s.add(org)
        s.flush()
        user = User(org_id=org.id, name=user_name, email=email.lower(),
                    password_hash=password_hash, role="admin")
        s.add(user)
        s.commit()
        s.refresh(org)
        s.refresh(user)
        s.expunge_all()
        return org, user


def create_member(org_id: str, name: str, email: str, password_hash: str,
                  role: str) -> User:
    with db_session() as s:
        user = User(org_id=org_id, name=name, email=email.lower(),
                    password_hash=password_hash, role=role)
        s.add(user)
        try:
            s.commit()
        except Exception:
            s.rollback()
            raise
        s.refresh(user)
        s.expunge(user)
        return user


def get_user_by_email(email: str) -> User | None:
    with db_session() as s:
        user = s.query(User).filter(User.email == email.lower()).one_or_none()
        if user is None:
            return None
        s.expunge(user)
        return user


def get_organization(org_id: str) -> Organization | None:
    with db_session() as s:
        org = s.query(Organization).filter(Organization.id == org_id).one_or_none()
        if org is None:
            return None
        s.expunge(org)
        return org
