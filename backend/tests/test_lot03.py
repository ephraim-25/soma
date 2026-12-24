"""Lot 03 — comptes, organisations, auth, isolation, approvals, audit, quotas.

Run from backend/:  python -m pytest tests/test_lot03.py -v
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from conftest import make_client

from app import db
from app.config import get_settings
from app.db import Approval, AuditRow
from app.main import app  # noqa: F401  (ensures app import order)
from fastapi.testclient import TestClient


def post_sse(client: TestClient, path: str, body: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    with client.stream("POST", path, json=body) as res:
        status = res.status_code
        text = "".join(res.iter_text())
    events: list[dict[str, Any]] = []
    for frame in text.strip().split("\n\n"):
        data_lines = [ln[5:].strip() for ln in frame.splitlines() if ln.startswith("data:")]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return status, events


def run_hitl(client: TestClient, scenario_id: str = "payment_portal_incident"):
    """Start a run, return (run_id, approval_id, events)."""
    _, events = post_sse(
        client, "/run", {"prompt": "test", "scenario_id": scenario_id, "language": "fr"}
    )
    hitl = next((e for e in events if e["type"] == "hitl_required"), None)
    assert hitl is not None, "expected HITL pause"
    return events[0]["run_id"], hitl["payload"]["approval_id"], events


def login_member(admin: TestClient, role: str) -> TestClient:
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.dev"
    r = admin.post(
        "/auth/members",
        json={
            "name": f"Member {role.title()}",
            "email": email,
            "password": "member-password-1",
            "role": role,
        },
    )
    assert r.status_code == 201, r.text
    c = TestClient(app)
    r = c.post("/auth/login", json={"email": email, "password": "member-password-1"})
    assert r.status_code == 200, r.text
    return c


# ---------------------------------------------------------------------------
# Auth coverage
# ---------------------------------------------------------------------------


def test_health_is_public_but_everything_else_requires_auth():
    anon = TestClient(app)
    assert anon.get("/health").status_code == 200
    assert anon.get("/scenarios").status_code == 401
    assert anon.post("/run", json={"prompt": "x"}).status_code == 401
    assert anon.post("/approve", json={"approval_id": "x", "approved": True}).status_code == 401
    assert anon.get("/audit/abc").status_code == 401


def test_register_login_me_logout_flow():
    anon = TestClient(app)
    email = f"flow-{uuid.uuid4().hex[:8]}@test.dev"
    r = anon.post(
        "/auth/register",
        json={"org_name": "Flux Org", "name": "Flux User", "email": email,
              "password": "password-123"},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "admin" and body["org_name"] == "Flux Org"
    # Session cookie is set -> /auth/me works
    assert anon.get("/auth/me").json()["email"] == email
    # Wrong password rejected
    bad = TestClient(app)
    assert bad.post("/auth/login", json={"email": email,
                                         "password": "wrong-password"}).status_code == 401
    # Logout invalidates the session
    assert anon.post("/auth/logout").status_code == 200
    assert anon.get("/auth/me").status_code == 401


# ---------------------------------------------------------------------------
# Roles: only admin/manager approve; validator name recorded in audit
# ---------------------------------------------------------------------------


def test_employee_cannot_approve_manager_can_and_validator_is_recorded():
    admin = make_client()
    run_id, approval_id, _ = run_hitl(admin)
    assert approval_id != run_id  # distinct token, not the run id

    employee = login_member(admin, "employee")
    status, _ = post_sse(employee, "/approve",
                         {"approval_id": approval_id, "approved": True})
    assert status == 403

    manager = login_member(admin, "manager")
    status, events = post_sse(manager, "/approve",
                              {"approval_id": approval_id, "approved": True,
                               "comment": "ok go"})
    assert status == 200
    assert any(e["type"] == "final_answer" for e in events)

    # Audit trail records the named validator.
    trail = admin.get(f"/audit/{run_id}").json()["entries"]
    decisions = [e for e in trail if e["human_decision"]]
    assert decisions, "expected a human_decision audit entry"
    validator = decisions[-1]["human_decision"]["validator"]
    assert "Member Manager" in validator and "manager" in validator

    # Approval token is single-use.
    status, _ = post_sse(manager, "/approve",
                         {"approval_id": approval_id, "approved": True})
    assert status == 409


# ---------------------------------------------------------------------------
# Tenant isolation between organisations
# ---------------------------------------------------------------------------


def test_tenant_isolation_blocks_cross_org_access():
    org_a = make_client()
    org_b = make_client()
    run_id, approval_id, _ = run_hitl(org_a)

    # Org B cannot read org A's audit trail nor approve its actions.
    assert org_b.get(f"/audit/{run_id}").status_code == 404
    assert org_b.get(f"/audit/{run_id}/verify").status_code == 404
    status, _ = post_sse(org_b, "/approve",
                         {"approval_id": approval_id, "approved": True})
    assert status == 404

    # Org A still owns its run: audit verify works.
    v = org_a.get(f"/audit/{run_id}/verify").json()
    assert v["valid"] is True and v["entries"] > 0

    # Sanity: org B's own run works independently.
    _, ev_b = post_sse(org_b, "/run",
                       {"prompt": "test", "scenario_id": "nominal_check",
                        "language": "fr"})
    assert any(e["type"] == "final_answer" for e in ev_b)


# ---------------------------------------------------------------------------
# Approval expiry (single-use + TTL)
# ---------------------------------------------------------------------------


def test_expired_approval_is_rejected():
    admin = make_client()
    _, approval_id, _ = run_hitl(admin)

    # Force-expire the token directly in the DB.
    with db.db_session() as s:
        row = s.query(Approval).filter(Approval.approval_id == approval_id).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        s.commit()

    status, _ = post_sse(admin, "/approve",
                         {"approval_id": approval_id, "approved": True})
    assert status == 410


# ---------------------------------------------------------------------------
# Append-only audit + chain verification route
# ---------------------------------------------------------------------------


def test_audit_chain_verification_detects_tampering():
    admin = make_client()
    _, events = post_sse(admin, "/run",
                         {"prompt": "test", "scenario_id": "nominal_check",
                          "language": "fr"})
    run2 = events[0]["run_id"]

    ok = admin.get(f"/audit/{run2}/verify").json()
    assert ok["valid"] is True

    # Tamper with one stored hash -> verification must fail.
    with db.db_session() as s:
        row = (
            s.query(AuditRow)
            .filter(AuditRow.run_id == run2)
            .order_by(AuditRow.idx)
            .first()
        )
        row.hash = "0" * 64
        s.commit()
    bad = admin.get(f"/audit/{run2}/verify").json()
    assert bad["valid"] is False
    assert bad["first_invalid_index"] == 0


# ---------------------------------------------------------------------------
# Quotas: per-org rate limit + monthly AI cost cap
# ---------------------------------------------------------------------------


def test_rate_limit_per_org():
    client = make_client()
    settings = get_settings()
    old = settings.rate_limit_per_minute
    settings.rate_limit_per_minute = 2
    try:
        codes = []
        for _ in range(3):
            with client.stream("POST", "/run",
                               json={"prompt": "t", "scenario_id": "nominal_check"}) as res:
                codes.append(res.status_code)
                res.read()
        assert codes[:2] == [200, 200]
        assert codes[2] == 429
    finally:
        settings.rate_limit_per_minute = old


def test_monthly_ai_cost_cap_blocks_free_missions():
    client = make_client()
    me = client.get("/auth/me").json()
    org_id = me["org_id"]
    db.add_org_cost(org_id, 100.0)

    settings = get_settings()
    old = settings.llm_monthly_cost_cap_usd
    settings.llm_monthly_cost_cap_usd = 50.0
    try:
        status, _ = post_sse(client, "/run", {"prompt": "analyse le dépôt"})
        assert status == 429
        # Scripted scenarios don't spend LLM tokens -> still allowed.
        status2, ev = post_sse(client, "/run",
                               {"prompt": "t", "scenario_id": "nominal_check"})
        assert status2 == 200
        assert any(e["type"] == "final_answer" for e in ev)
    finally:
        settings.llm_monthly_cost_cap_usd = old
