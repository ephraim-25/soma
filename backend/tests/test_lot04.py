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


# ---------------------------------------------------------------------------
# Point 5 — scheduled / background missions
# ---------------------------------------------------------------------------


def test_schedule_crud_patch_and_run_now():
    client, _ = register_client()
    r = client.post(
        "/schedules",
        json={
            "prompt": "rapport hebdo",
            "scenario_id": "nominal_check",
            "frequency": "daily",
            "language": "fr",
        },
    )
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["enabled"] is True and s["next_run_at"]

    p = client.patch(f"/schedules/{s['id']}", json={"enabled": False})
    assert p.status_code == 200 and p.json()["enabled"] is False
    client.patch(f"/schedules/{s['id']}", json={"enabled": True})

    # run-now executes a real governed mission immediately.
    rr = client.post(f"/schedules/{s['id']}/run-now")
    assert rr.status_code == 200, rr.text
    run_id = rr.json()["run_id"]
    missions = client.get("/missions").json()["missions"]
    assert any(m["run_id"] == run_id and m["status"] == "done" for m in missions)
    sched = next(x for x in client.get("/schedules").json()["schedules"] if x["id"] == s["id"])
    assert sched["last_run_id"] == run_id and sched["last_run_at"]

    other, _ = register_client()
    assert other.delete(f"/schedules/{s['id']}").status_code == 404
    assert other.post(f"/schedules/{s['id']}/run-now").status_code == 404
    assert client.delete(f"/schedules/{s['id']}").status_code == 204


def test_due_schedule_fires_and_hitl_pause_is_visible():
    """Scheduler claims a due row, runs the mission; a HITL pause becomes a
    visible pending approval (the 'À valider' notification, point 7)."""
    import asyncio
    from datetime import datetime, timedelta, timezone

    from app import db, scheduler

    client, _ = register_client()
    org_id = client.get("/auth/me").json()["org_id"]
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    row = db.create_schedule(
        org_id=org_id,
        prompt="incident paiement",
        scenario_id="payment_portal_incident",
        language="fr",
        frequency="daily",
        weekday=None,
        next_run_at=past,
        created_by="test",
    )

    async def go() -> int:
        n = await scheduler.run_due_schedules()
        await asyncio.sleep(1.0)  # let the fired mission task(s) finish
        return n

    assert asyncio.run(go()) >= 1  # shared test DB may hold older due rows

    sched = db.get_schedule(row.id, org_id)
    assert sched is not None
    nxt = sched.next_run_at
    if nxt.tzinfo is None:  # SQLite returns naive datetimes
        nxt = nxt.replace(tzinfo=timezone.utc)
    assert nxt > past  # claimed forward — no double fire
    assert sched.last_run_id

    missions = client.get("/missions").json()["missions"]
    mine = next(m for m in missions if m["run_id"] == sched.last_run_id)
    assert mine["status"] == "awaiting_approval"
    assert mine["approval"] and mine["approval"]["approval_id"]  # À valider inbox


# ---------------------------------------------------------------------------
# Point 6 — company memory (procedures, contacts, preferences)
# ---------------------------------------------------------------------------


def test_memory_crud_and_org_isolation():
    client, _ = register_client()
    r = client.post(
        "/memory",
        json={
            "category": "procedure",
            "title": "Validation des congés",
            "content": "Toujours faire relire par le RH avant validation.",
        },
    )
    assert r.status_code == 201, r.text
    entry = r.json()
    assert entry["category"] == "procedure"

    assert client.post(
        "/memory", json={"category": "bidon", "title": "x"}
    ).status_code == 400

    items = client.get("/memory").json()["memory"]
    assert any(m["id"] == entry["id"] for m in items)
    assert any(
        m["id"] == entry["id"]
        for m in client.get("/memory?category=procedure").json()["memory"]
    )

    p = client.patch(
        f"/memory/{entry['id']}", json={"content": "Relire par RH + Direction."}
    )
    assert p.status_code == 200 and "Direction" in p.json()["content"]

    other, _ = register_client()
    assert other.patch(f"/memory/{entry['id']}", json={"title": "hack"}).status_code == 404
    assert other.delete(f"/memory/{entry['id']}").status_code == 404

    assert client.delete(f"/memory/{entry['id']}").status_code == 204
    assert client.get("/memory").json()["memory"] == []


def test_memory_injected_into_planner_context():
    client, _ = register_client()
    client.post(
        "/memory",
        json={
            "category": "contact",
            "title": "Contact achat",
            "content": "Marie Dupont — achats@exemple.fr",
        },
    )
    status_code, _ = post_sse(
        client, "/run", {"prompt": "lis mes emails", "language": "fr"}
    )
    assert status_code == 200
    from app.llm.factory import get_llm

    llm = get_llm()
    last_user = llm.last_messages[-1].content if llm.last_messages else ""
    assert "Contact achat" in last_user
    assert "achats@exemple.fr" in last_user


# ---------------------------------------------------------------------------
# Point 7 — « À valider » centralized approval inbox
# ---------------------------------------------------------------------------


def test_pending_approvals_inbox():
    client, _ = register_client()
    other, _ = register_client()

    # No pending approvals initially.
    assert client.get("/approvals/pending").json()["approvals"] == []

    # Trigger a HITL pause.
    _, events = post_sse(
        client, "/run",
        {"prompt": "incident", "scenario_id": "payment_portal_incident"},
    )
    hitl = next(e for e in events if e["type"] == "hitl_required")
    approval_id = hitl["payload"]["approval_id"]

    inbox = client.get("/approvals/pending").json()["approvals"]
    assert len(inbox) == 1
    item = inbox[0]
    assert item["approval_id"] == approval_id
    assert item["action_summary"]
    assert item["expires_at"]

    # Org isolation: the other org sees nothing.
    assert other.get("/approvals/pending").json()["approvals"] == []

    # After approval the inbox is empty again.
    post_sse(client, "/approve", {"approval_id": approval_id, "approved": True})
    assert client.get("/approvals/pending").json()["approvals"] == []


# ---------------------------------------------------------------------------
# Polish demo — Arabic RTL mission + pure-Arabic scenario answer
# ---------------------------------------------------------------------------


def test_arabic_free_mission_produces_plan():
    """A free-form Arabic business request must not fall back to clarification."""
    client, _ = register_client()
    status_code, events = post_sse(
        client,
        "/run",
        {"prompt": "أريد دعم عميل VIP غاضب من مشكلة في الفاتورة", "language": "ar"},
    )
    assert status_code == 200
    assert any(e["type"] == "plan" for e in events)
    assert not any(e["type"] == "clarification" for e in events)
    tools = [
        s["tool"]
        for e in events if e["type"] == "plan"
        for s in e["payload"]["steps"]
    ]
    assert "connector_read" in tools


def test_exec_digest_ar_answer_is_fully_arabic():
    client, _ = register_client()
    _, events = post_sse(
        client,
        "/run",
        {"prompt": "rapport", "scenario_id": "exec_health_digest_ar", "language": "ar"},
    )
    fin = next(e for e in events if e["type"] == "final_answer")
    answer = fin["payload"]["answer"]
    assert "التقرير" in answer
    # No leftover French sentence fragments in the Arabic answer.
    assert "cette semaine" not in answer
    assert "poursuite" not in answer
