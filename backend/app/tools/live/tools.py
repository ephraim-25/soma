"""Live tool stubs — replace `run` bodies with real service calls.

Selected when TOOL_MODE=live. Names mirror the mocks so the orchestrator and
scenarios are mode-agnostic. Until implemented they raise NotImplementedError.
"""

from typing import Any

from ..base import Tool, ToolResult


class _LiveStub(Tool):
    async def run(self, **params: Any) -> ToolResult:
        raise NotImplementedError(f"live tool '{self.name}' is not implemented yet")


class LiveRepoScanTool(_LiveStub):
    name = "repo_scan"
    description = "Inventory the target repository via the SCM API."


class LiveLogSearchTool(_LiveStub):
    name = "log_search"
    description = "Search service logs via the logging platform API."


class LiveMetricsQueryTool(_LiveStub):
    name = "metrics_query"
    description = "Query Prometheus/Grafana metrics."


class LiveServiceHealthTool(_LiveStub):
    name = "service_health_check"
    description = "Probe live service health endpoints."


class LiveGuardCheckTool(_LiveStub):
    name = "guard_check"
    description = "Run SOMA-GUARD policy checks (PDPL, prod change policy)."


class LiveProposeRolloutTool(_LiveStub):
    name = "propose_rollout"
    description = "Draft a rollout plan via the deployment pipeline API."


class LiveProposeRollbackTool(_LiveStub):
    name = "propose_rollback"
    description = "Trigger a rollback to the previous stable version."


class LiveExecuteRollbackTool(_LiveStub):
    name = "execute_rollback"
    description = "Execute the approved rollback via the deployment pipeline."


class LiveExecuteRolloutTool(_LiveStub):
    name = "execute_rollout"
    description = "Execute the approved rollout via the deployment pipeline."


class LiveMaskPiiTool(_LiveStub):
    name = "mask_pii"
    description = "Mask PII fields before any payload leaves the platform."


class LiveNotifyIncidentOwnerTool(_LiveStub):
    name = "notify_incident_owner"
    description = "Notify the incident owner via Teams/Slack."


class LiveDraftPostmortemTool(_LiveStub):
    name = "draft_postmortem"
    description = "Draft an incident post-mortem from the audit trail."


class LiveExecSummaryTool(_LiveStub):
    name = "exec_summary"
    description = "Generate an executive health summary (Arabic)."


_LIVE_META = {
    "repo_scan": ("SOMA-OPS", "read"),
    "log_search": ("SOMA-OPS", "read"),
    "metrics_query": ("SOMA-OPS", "read"),
    "service_health_check": ("SOMA-SERVICE", "read"),
    "guard_check": ("SOMA-GUARD", "read"),
    "propose_rollout": ("SOMA-SERVICE", "reversible"),
    "propose_rollback": ("SOMA-SERVICE", "irreversible"),
    "execute_rollback": ("SOMA-SERVICE", "irreversible"),
    "execute_rollout": ("SOMA-SERVICE", "reversible"),
    "mask_pii": ("SOMA-GUARD", "reversible"),
    "notify_incident_owner": ("SOMA-SERVICE", "reversible"),
    "draft_postmortem": ("SOMA", "read"),
    "exec_summary": ("SOMA", "read"),
}


def build_live_tools() -> dict[str, Tool]:
    tools = [
        LiveRepoScanTool(),
        LiveLogSearchTool(),
        LiveMetricsQueryTool(),
        LiveServiceHealthTool(),
        LiveGuardCheckTool(),
        LiveProposeRolloutTool(),
        LiveProposeRollbackTool(),
        LiveExecuteRollbackTool(),
        LiveExecuteRolloutTool(),
        LiveMaskPiiTool(),
        LiveNotifyIncidentOwnerTool(),
        LiveDraftPostmortemTool(),
        LiveExecSummaryTool(),
    ]
    for t in tools:
        if t.name in _LIVE_META:
            t.agent, t.risk_level = _LIVE_META[t.name]
    return {t.name: t for t in tools}
