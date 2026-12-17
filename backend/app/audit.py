"""Chained SHA-256 audit trail (F03).

Each entry embeds index, timestamp, actor, tool params, rationale, evidence,
confidence (+ its rationale), optional human decision, `prev_hash` and a
`hash` computed deterministically over the canonical entry + `prev_hash`.
The first entry uses prev_hash = "GENESIS".
"""

import hashlib
import json
from datetime import datetime, timezone

from .schemas import AgentName, AuditEntryOut, HumanDecision
from .session import RunSession

GENESIS = "GENESIS"


def _canonical(entry: dict) -> str:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def append_audit(
    session: RunSession,
    *,
    agent: AgentName,
    tool: str,
    params_summary: dict[str, str] | None = None,
    rationale: str = "",
    evidence: list[str] | None = None,
    confidence_score: float = 1.0,
    confidence_rationale: str = "",
    human_decision: HumanDecision | None = None,
) -> AuditEntryOut:
    prev_hash = session.audit[-1].hash if session.audit else GENESIS
    index = len(session.audit)

    body = {
        "index": index,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "agent": agent,
        "tool": tool,
        "params_summary": params_summary or {},
        "rationale": rationale,
        "evidence": evidence or [],
        "confidence_score": confidence_score,
        "confidence_rationale": confidence_rationale,
        "human_decision": human_decision.model_dump() if human_decision else None,
        "prev_hash": prev_hash,
    }
    digest = hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()

    entry = AuditEntryOut(**body, hash=digest)
    session.audit.append(entry)
    return entry
