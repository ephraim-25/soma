"""Lot 01 — urgent corrections. Each test fails before the fix, passes after.

Run from backend/:  python -m pytest tests/ -v
"""

import asyncio
import json
import os
from typing import Any

from fastapi.testclient import TestClient

from app.main import app
from app.orchestrator import advance
from app.scenarios import StepDef
from app.session import RunSession, StepRuntime, store
from app.tools.base import Tool

client = TestClient(app)


def post_sse(path: str, body: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    """POST an SSE endpoint and return (status, parsed events)."""
    with client.stream("POST", path, json=body) as res:
        status = res.status_code
        text = "".join(res.iter_text())
    events: list[dict[str, Any]] = []
    for frame in text.strip().split("\n\n"):
        data_lines = [ln[5:].strip() for ln in frame.splitlines() if ln.startswith("data:")]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return status, events


def run_until_hitl(scenario_id: str) -> tuple[str, list[dict[str, Any]]]:
    """Start a run, return (approval_id, events-so-far)."""
    _, events = post_sse(
        "/run", {"prompt": "test", "scenario_id": scenario_id, "language": "fr"}
    )
    hitl = next((e for e in events if e["type"] == "hitl_required"), None)
    assert hitl is not None, f"expected HITL pause in {scenario_id}"
    return hitl["payload"]["approval_id"], events


# ---------------------------------------------------------------------------
# 1. Final answer reflects REAL step statuses (no false "executed" claims)
# ---------------------------------------------------------------------------


def test_final_answer_after_rejection_is_honest():
    approval_id, _ = run_until_hitl("payment_portal_incident")
    _, events = post_sse(
        "/approve", {"approval_id": approval_id, "approved": False, "comment": "non"}
    )
    final = next(e for e in events if e["type"] == "final_answer")
    answer = final["payload"]["answer"]
    # The rollback was rejected -> Plan B ran. The answer must NOT claim the
    # rollback was approved and executed.
    assert "propose_rollback" in answer
    assert "non exécutées" in answer
    assert "a été approuvé par un opérateur humain et exécuté" not in answer
    assert "plan_b:activated" in final["payload"]["sources"]


def test_final_answer_clean_run_keeps_scenario_text():
    _, events = post_sse(
        "/run", {"prompt": "test", "scenario_id": "nominal_check", "language": "fr"}
    )
    final = next(e for e in events if e["type"] == "final_answer")
    assert "sans anomalie" in final["payload"]["answer"]


# ---------------------------------------------------------------------------
# 2. SOMA-GUARD cannot be removed or reordered after the action it protects
# ---------------------------------------------------------------------------


def test_guard_step_cannot_be_excluded():
    status, _ = post_sse(
        "/run",
        {
            "prompt": "test",
            "scenario_id": "risky_deploy_pii_guard",
            "plan_overrides": {"exclude_step_ids": ["s3"]},
        },
    )
    assert status == 400


def test_depends_on_violation_rejected():
    # s2 depends on s1 -> excluding s1 must be refused.
    status, _ = post_sse(
        "/run",
        {
            "prompt": "test",
            "scenario_id": "payment_portal_incident",
            "plan_overrides": {"exclude_step_ids": ["s1"]},
        },
    )
    assert status == 400


def test_guard_must_precede_protected_action():
    # s5 depends on guard step s4 -> putting s4 last must be refused.
    status, _ = post_sse(
        "/run",
        {
            "prompt": "test",
            "scenario_id": "payment_portal_incident",
            "plan_overrides": {"order": ["s1", "s2", "s3", "s5", "s4"]},
        },
    )
    assert status == 400


def test_empty_plan_rejected():
    status, _ = post_sse(
        "/run",
        {
            "prompt": "test",
            "scenario_id": "nominal_check",
            "plan_overrides": {"exclude_step_ids": ["s1", "s2", "s3"]},
        },
    )
    assert status == 400


def test_modified_plan_guard_rule_on_approve():
    approval_id, _ = run_until_hitl("payment_portal_incident")
    # s4 (SOMA-GUARD) is already done; remaining steps = [s5]. Excluding the
    # pending action leaves an empty tail -> 400.
    status, _ = post_sse(
        "/approve",
        {
            "approval_id": approval_id,
            "approved": True,
            "modified_plan": {"exclude_step_ids": ["s5"]},
        },
    )
    assert status == 400


# ---------------------------------------------------------------------------
# 3. Approval triggers REAL execution (propose_* -> execute_*), audited
# ---------------------------------------------------------------------------


def test_approval_executes_real_tool_and_audits_it():
    approval_id, _ = run_until_hitl("payment_portal_incident")
    _, events = post_sse(
        "/approve",
        {"approval_id": approval_id, "approved": True, "comment": "go"},
    )
    calls = [e["payload"]["tool"] for e in events if e["type"] == "tool_call"]
    results = [e["payload"] for e in events if e["type"] == "tool_result"]
    assert "execute_rollback" in calls
    exec_result = next(r for r in results if r["tool"] == "execute_rollback")
    assert "Rollback exécuté" in exec_result["summary"]
    assert exec_result["failed"] is False

    final = next(e for e in events if e["type"] == "final_answer")
    audit_tools = [a["tool"] for a in final["payload"]["audit_trail"]]
    assert "execute_rollback" in audit_tools
    # And the final answer may legitimately report the executed action.
    assert "propose_rollback" in final["payload"]["answer"] or "execute_rollback" in audit_tools


# ---------------------------------------------------------------------------
# 4. Tool exceptions -> failed step, readable event, audit, stream continues
# ---------------------------------------------------------------------------


class _RaisingTool(Tool):
    name = "metrics_query"
    description = "always fails"

    async def run(self, **_: Any):  # noqa: ANN202
        raise RuntimeError("backend exploded")


def test_tool_exception_marks_step_failed_and_continues(monkeypatch):
    import app.orchestrator as orch
    from app.tools import registry

    real_get = registry.get_tool

    def fake_get(name: str):
        if name == "metrics_query":
            return _RaisingTool()
        return real_get(name)

    monkeypatch.setattr(orch, "get_tool", fake_get)

    session = RunSession(
        run_id="t-fail",
        prompt="test",
        scenario_id="exec_health_digest_ar",
        steps=[
            StepRuntime(StepDef("s1", "SOMA-OPS", "metrics_query", "metrics")),
            StepRuntime(StepDef("s2", "SOMA", "exec_summary", "summary")),
        ],
    )
    store.create(session)

    async def collect():
        return [e async for e in advance(session)]

    events = asyncio.run(collect())
    types = [e.type for e in events]
    assert "final_answer" in types  # stream not cut
    result = next(e for e in events if e.type == "tool_result")
    assert result.payload.failed is True
    assert result.payload.confidence_score == 0.0
    assert session.steps[0].status == "failed"
    # audit trail recorded the failure
    assert any(a.tool == "metrics_query" for a in session.audit)
    # final answer mentions the failure honestly
    final = events[-1]
    assert "Échec" in final.payload.answer


def test_tool_exception_via_http_live_mode():
    """TOOL_MODE=live tools raise NotImplementedError -> failed steps, 200 SSE."""
    from app.config import get_settings
    from app.tools import registry

    get_settings.cache_clear()
    registry.get_registry.cache_clear()
    try:
        # Force live mode for this test only.
        os.environ["TOOL_MODE"] = "live"
        get_settings.cache_clear()
        registry.get_registry.cache_clear()
        status, events = post_sse(
            "/run", {"prompt": "t", "scenario_id": "nominal_check"}
        )
        assert status == 200
        results = [e["payload"] for e in events if e["type"] == "tool_result"]
        assert results and all(r["failed"] for r in results)
        assert any(e["type"] == "final_answer" for e in events)
    finally:
        os.environ.pop("TOOL_MODE", None)
        get_settings.cache_clear()
        registry.get_registry.cache_clear()
