"""Seed démo idempotent + audit des 3 nouveaux scénarios (demo polish)."""

import uuid

from fastapi.testclient import TestClient

from app.main import app
from scripts import seed_demo
from tests.test_lot04 import post_sse, register_client


def _env(tag: str) -> dict:
    return {
        "DEMO_ORG_NAME": f"Seed Org {tag}",
        "DEMO_ORG_SLUG": f"seed-{tag}-{uuid.uuid4().hex[:6]}",
        "DEMO_USER_EMAIL": f"admin-{tag}-{uuid.uuid4().hex[:6]}@demo.dev",
        "DEMO_USER_PASSWORD": "jury-pass-12345",
        "DEMO_EMPLOYEE_EMAIL": f"emp-{tag}-{uuid.uuid4().hex[:6]}@demo.dev",
        "DEMO_EMPLOYEE_PASSWORD": "emp-pass-12345",
    }


def _login(email: str, password: str) -> TestClient:
    client = TestClient(app)
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return client


def test_seed_idempotent_upsert():
    env = _env("a")
    r1 = seed_demo.seed(env)
    r2 = seed_demo.seed(env)  # second run: no duplicates
    assert r1["org_id"] == r2["org_id"] == env["DEMO_ORG_SLUG"]
    assert r2["org_created"] is False
    assert r2["admin_status"] == "updated"

    # Credentials work; employee role is employee (cannot approve).
    admin = _login(env["DEMO_USER_EMAIL"], env["DEMO_USER_PASSWORD"])
    me = admin.get("/auth/me").json()
    assert me["role"] == "admin" and me["org_id"] == env["DEMO_ORG_SLUG"]

    emp = _login(env["DEMO_EMPLOYEE_EMAIL"], env["DEMO_EMPLOYEE_PASSWORD"])
    emp_me = emp.get("/auth/me").json()
    assert emp_me["role"] == "employee"

    # Employee -> 403 on /approve even with a real pending approval.
    _, events = post_sse(
        admin, "/run",
        {"prompt": "incident", "scenario_id": "payment_portal_incident"},
    )
    approval_id = next(
        e for e in events if e["type"] == "hitl_required"
    )["payload"]["approval_id"]
    r = emp.post(
        "/approve", json={"approval_id": approval_id, "approved": True}
    )
    assert r.status_code == 403


def test_seed_requires_password():
    import pytest

    env = _env("b")
    env["DEMO_USER_PASSWORD"] = ""
    with pytest.raises(SystemExit):
        seed_demo.seed(env)


def _verify(client: TestClient, run_id: str) -> dict:
    r = client.get(f"/audit/{run_id}/verify")
    assert r.status_code == 200, r.text
    return r.json()


def test_refund_cap_approval_hitl_deliverable_audit():
    client, _ = register_client()
    # connect a mail connector so connector_write can be proposed
    client.post("/connectors/gmail/connect")
    _, events = post_sse(
        client, "/run",
        {"prompt": "litige remboursement", "scenario_id": "refund_cap_approval"},
    )
    hitl = next(e for e in events if e["type"] == "hitl_required")
    assert hitl["payload"]["risk_level"] == "irreversible"
    run_id = events[0]["run_id"]

    _, ev2 = post_sse(
        client, "/approve",
        {"approval_id": hitl["payload"]["approval_id"], "approved": True},
    )
    assert any(e["type"] == "final_answer" for e in ev2)
    dels = client.get(f"/missions/{run_id}/deliverables").json()["deliverables"]
    assert dels and dels[0]["version"] == 1
    audit = _verify(client, run_id)
    assert audit["valid"] is True


def test_exec_brief_memory_scenario():
    client, _ = register_client()
    client.post(
        "/memory",
        json={
            "category": "procedure",
            "title": "Validation notes direction",
            "content": "Relire par la direction avant diffusion.",
        },
    )
    doc = client.post(
        "/documents",
        files={"file": ("notes.csv", b"indicateur,valeur\nuptime,99.2\n", "text/csv")},
    )
    assert doc.status_code == 201
    _, events = post_sse(
        client, "/run",
        {"prompt": "brief direction", "scenario_id": "exec_brief_memory"},
    )
    tools = [
        e["payload"]["tool"] for e in events if e["type"] == "tool_result"
    ]
    assert "document_read" in tools and "memory_read" in tools
    mem = next(
        e for e in events
        if e["type"] == "tool_result" and e["payload"]["tool"] == "memory_read"
    )
    assert "Validation notes direction" in mem["payload"]["summary"]
    run_id = events[0]["run_id"]
    dels = client.get(f"/missions/{run_id}/deliverables").json()["deliverables"]
    assert dels and dels[0]["version"] == 1
    assert _verify(client, run_id)["valid"] is True


def test_incident_comms_guard_hitl():
    client, _ = register_client()
    client.post("/connectors/slack/connect")
    _, events = post_sse(
        client, "/run",
        {"prompt": "incident coms", "scenario_id": "incident_comms_guard"},
    )
    blocked = [
        e for e in events
        if e["type"] == "tool_result" and e["payload"].get("blocked")
    ]
    assert not blocked, "aucune étape ne doit être bloquée"
    hitl = next(e for e in events if e["type"] == "hitl_required")
    assert hitl["payload"]["kind"] == "action"
    run_id = events[0]["run_id"]
    _, ev2 = post_sse(
        client, "/approve",
        {"approval_id": hitl["payload"]["approval_id"], "approved": True},
    )
    assert any(e["type"] == "final_answer" for e in ev2)
    dels = client.get(f"/missions/{run_id}/deliverables").json()["deliverables"]
    assert dels
    assert _verify(client, run_id)["valid"] is True
