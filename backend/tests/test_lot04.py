"""Lot 04 — point 1: workspace mission list + resume after page reload.

Run from backend/:  python -m pytest tests/test_lot04.py -v
"""

import json
import uuid
from typing import Any

from fastapi.testclient import TestClient

from app.main import app


def register_client() -> tuple[TestClient, str]:
    """Register a fresh org admin; return (client, email)."""
    client = TestClient(app)
    email = f"ws-{uuid.uuid4().hex[:10]}@test.dev"
    r = client.post(
        "/auth/register",
        json={
            "org_name": f"WS-{uuid.uuid4().hex[:6]}",
            "name": "WS User",
            "email": email,
            "password": "workspace-pass-1",
        },
    )
    assert r.status_code == 201, r.text
    return client, email


def login_client(email: str) -> TestClient:
    client = TestClient(app)
    r = client.post("/auth/login", json={"email": email, "password": "workspace-pass-1"})
    assert r.status_code == 200, r.text
    return client


def post_sse(client: TestClient, path: str, body: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    with client.stream("POST", path, json=body) as res:
        status = res.status_code
        text = "".join(res.iter_text())
    events = []
    for frame in text.strip().split("\n\n"):
        dl = [ln[5:].strip() for ln in frame.splitlines() if ln.startswith("data:")]
        if dl:
            events.append(json.loads("\n".join(dl)))
    return status, events


def test_missions_listed_with_status():
    client, _ = register_client()
    _, events = post_sse(
        client, "/run",
        {"prompt": "santé", "scenario_id": "nominal_check", "language": "fr"},
    )
    run_id = events[0]["run_id"]

    missions = client.get("/missions").json()["missions"]
    mine = next(m for m in missions if m["run_id"] == run_id)
    assert mine["status"] == "done"
    assert mine["steps_done"] == mine["steps_total"] == 3
    assert mine["approval"] is None


def test_resume_after_page_close_via_new_session():
    client, email = register_client()
    _, events = post_sse(
        client, "/run",
        {"prompt": "incident", "scenario_id": "payment_portal_incident", "language": "fr"},
    )
    run_id = events[0]["run_id"]
    hitl = next(e for e in events if e["type"] == "hitl_required")
    approval_id = hitl["payload"]["approval_id"]

    # Simulate closing the page: brand-new client, fresh login.
    client2 = login_client(email)
    missions = client2.get("/missions").json()["missions"]
    paused = next(m for m in missions if m["run_id"] == run_id)
    assert paused["status"] == "awaiting_approval"
    assert paused["approval"]["approval_id"] == approval_id
    assert paused["approval"]["action_summary"]

    # Resume works from the new session.
    status, ev2 = post_sse(
        client2, "/approve", {"approval_id": approval_id, "approved": True}
    )
    assert status == 200
    assert any(e["type"] == "final_answer" for e in ev2)

    # Detail endpoint exposes persisted steps.
    detail = client2.get(f"/missions/{run_id}").json()
    assert detail["status"] == "done"
    assert len(detail["steps"]) == 5


def test_missions_isolated_per_org():
    a, _ = register_client()
    b, _ = register_client()
    _, events = post_sse(
        a, "/run",
        {"prompt": "santé", "scenario_id": "nominal_check", "language": "fr"},
    )
    run_id = events[0]["run_id"]

    b_ids = {m["run_id"] for m in b.get("/missions").json()["missions"]}
    assert run_id not in b_ids
    assert b.get(f"/missions/{run_id}").status_code == 404


def test_mission_detail_requires_auth():
    anon = TestClient(app)
    assert anon.get("/missions").status_code == 401
    assert anon.get("/missions/abc").status_code == 401


# ---------------------------------------------------------------------------
# Point 2 — uploaded documents read & cited by the agent
# ---------------------------------------------------------------------------


def _upload_csv(client: TestClient, content: str = "name,role\nAda,CTO\n") -> dict:
    r = client.post(
        "/documents",
        files={"file": ("equipe.csv", content.encode("utf-8"), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_upload_and_run_reads_document_with_citation():
    client, _ = register_client()
    doc = _upload_csv(client)
    assert doc["extracted_chars"] > 0

    status, events = post_sse(
        client, "/run",
        {
            "prompt": "analyse l'équipe",
            "scenario_id": "nominal_check",
            "language": "fr",
            "document_ids": [doc["id"]],
        },
    )
    assert status == 200
    plan = next(e for e in events if e["type"] == "plan")
    tools = [s["tool"] for s in plan["payload"]["steps"]]
    assert tools[0] == "document_read"

    result = next(
        e for e in events
        if e["type"] == "tool_result" and e["payload"]["tool"] == "document_read"
    )
    assert "equipe.csv" in result["payload"]["summary"]
    assert any("equipe.csv" in ev for ev in result["payload"]["evidence"])


def test_document_rejected_wrong_extension_and_foreign_doc():
    client, _ = register_client()
    other, _ = register_client()
    foreign = _upload_csv(other)

    bad = client.post(
        "/documents",
        files={"file": ("virus.exe", b"MZ", "application/octet-stream")},
    )
    assert bad.status_code == 400

    status, _ = post_sse(
        client, "/run",
        {
            "prompt": "test",
            "scenario_id": "nominal_check",
            "document_ids": [foreign["id"]],
        },
    )
    assert status == 400

    # Own document can be deleted.
    doc = _upload_csv(client)
    assert client.delete(f"/documents/{doc['id']}").status_code == 204
    assert client.get("/documents").json()["documents"] == []


# ---------------------------------------------------------------------------
# Point 3 — versioned downloadable deliverables
# ---------------------------------------------------------------------------


def test_completed_run_produces_downloadable_deliverable():
    client, user = register_client()
    status_code, events = post_sse(
        client,
        "/run",
        {"prompt": "check", "scenario_id": "nominal_check", "language": "fr"},
    )
    assert status_code == 200
    run_id = events[0]["run_id"]

    types = [e["type"] for e in events]
    assert "deliverable" in types
    # Emitted just before the final answer.
    assert types.index("deliverable") == types.index("final_answer") - 1

    deliv = next(e for e in events if e["type"] == "deliverable")["payload"]
    assert deliv["version"] == 1
    assert deliv["filename"].endswith(".md")

    listed = client.get(f"/missions/{run_id}/deliverables").json()["deliverables"]
    assert [d["id"] for d in listed] == [deliv["id"]]

    r = client.get(f"/deliverables/{deliv['id']}")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    assert "v1" in r.headers["content-disposition"]
    assert "SOMA" in r.text and run_id[:8] in r.text


def test_deliverable_is_org_scoped():
    client, _ = register_client()
    other, _ = register_client()
    _, events = post_sse(
        client, "/run",
        {"prompt": "check", "scenario_id": "nominal_check"},
    )
    deliv_id = next(e for e in events if e["type"] == "deliverable")["payload"]["id"]
    run_id = events[0]["run_id"]

    assert other.get(f"/deliverables/{deliv_id}").status_code == 404
    assert other.get(f"/missions/{run_id}/deliverables").status_code == 404


# ---------------------------------------------------------------------------
# Point 4 — OAuth connectors (mock grants), read tools, HITL-gated writes
# ---------------------------------------------------------------------------


def test_connector_catalog_connect_and_disconnect():
    client, _ = register_client()
    r = client.get("/connectors")
    assert r.status_code == 200
    body = r.json()
    assert len(body["catalog"]) >= 8
    assert body["connected"] == []
    assert body["mode"] == "mock"

    r = client.post("/connectors/gmail/connect")
    assert r.status_code == 201, r.text
    conn = r.json()
    assert conn["provider"] == "gmail" and conn["mode"] == "mock"

    # Reconnect refreshes the same grant instead of duplicating.
    again = client.post("/connectors/gmail/connect").json()
    assert again["id"] == conn["id"]

    assert client.get("/connectors").json()["connected"][0]["id"] == conn["id"]

    other, _ = register_client()
    assert other.delete(f"/connectors/{conn['id']}").status_code == 404
    assert client.delete(f"/connectors/{conn['id']}").status_code == 204
    assert client.get("/connectors").json()["connected"] == []

    assert client.post("/connectors/inconnu/connect").status_code == 404


def test_connector_read_and_write_flow():
    client, _ = register_client()
    client.post("/connectors/gmail/connect")
    client.post("/connectors/slack/connect")

    # Read: free-form mission -> planner picks connector_read.
    status_code, events = post_sse(
        client, "/run",
        {"prompt": "lis mes emails et messages slack", "language": "fr"},
    )
    assert status_code == 200
    tools = [
        e["payload"]["tool"]
        for e in events
        if e["type"] == "tool_result"
    ]
    assert "connector_read" in tools
    read = next(
        e for e in events
        if e["type"] == "tool_result" and e["payload"]["tool"] == "connector_read"
    )
    assert "Gmail" in read["payload"]["summary"]

    # Write: irreversible -> HITL pause, then real execution after approval.
    status_code, events = post_sse(
        client, "/run",
        {"prompt": "envoie un message sur slack", "language": "fr"},
    )
    assert status_code == 200
    hitl = next(e for e in events if e["type"] == "hitl_required")
    assert hitl["payload"]["kind"] == "action"
    assert hitl["payload"]["risk_level"] == "irreversible"
    approval_id = hitl["payload"]["approval_id"]

    status_code, events2 = post_sse(
        client, "/approve",
        {"approval_id": approval_id, "approved": True, "comment": "ok"},
    )
    assert status_code == 200
    write = next(
        e for e in events2
        if e["type"] == "tool_result" and e["payload"]["tool"] == "connector_write_exec"
    )
    assert "EXÉCUTÉ" in write["payload"]["summary"]
    assert "simulation" in write["payload"]["summary"].lower()
