"""Live tool implementations (stubs).

Selected when TOOL_MODE=live. Each tool mirrors a mock counterpart and is a
drop-in place to wire real integrations (GitHub API, k8s, monitoring, ...).
Until implemented they raise NotImplementedError so misconfiguration is loud.
"""
