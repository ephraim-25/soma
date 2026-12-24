import uuid

from tests.test_lot04 import post_sse, register_client


def _play(client, scenario_id):
    _, events = post_sse(client, "/run", {"prompt": "demo", "scenario_id": scenario_id})
    seen = list(events)
    while events[-1]["type"] == "hitl_required":
        _, events = post_sse(client, "/approve", {
            "approval_id": events[-1]["payload"]["approval_id"], "approved": True,
        })
        seen += events
    return seen


def test_all_demos_complete_after_prepare():
    client = register_client()[0]
    assert client.post("/demo/prepare").status_code == 200
    assert client.post("/demo/prepare").status_code == 200  # idempotent
    ids = [s["id"] for s in client.get("/scenarios").json()["scenarios"]]
    assert len(ids) == 8
    for sid in ids:
        events = _play(client, sid)
        assert events[-1]["type"] == "final_answer", sid
        blocked = {e["payload"]["tool"] for e in events
                   if e["type"] == "tool_result" and e["payload"].get("blocked")}
        expected = {"guard_check"} if sid in ("risky_deploy_pii_guard", "supplier_iban_fraud") else set()
        assert blocked == expected, sid


def test_free_missions_stay_private():
    a, b = register_client()[0], register_client()[0]
    secret = f"SECRET-{uuid.uuid4().hex[:8]}"
    _, events = post_sse(a, "/run", {"prompt": f"rapport de santé des services {secret}"})
    assert events[0]["type"] == "plan"
    assert secret not in b.get("/scenarios").text


def test_parent_run_of_other_org_is_ignored(monkeypatch):
    import app.main as main

    a, b = register_client()[0], register_client()[0]
    _, events = post_sse(a, "/run", {"prompt": "rapport de santé des services"})
    seen = {}
    original = main.plan_request

    async def spy(**kwargs):
        seen.update(kwargs)
        return await original(**kwargs)

    monkeypatch.setattr(main, "plan_request", spy)
    post_sse(b, "/run", {"prompt": "suite", "parent_run_id": events[0]["run_id"]})
    assert seen["parent_prompt"] is None
