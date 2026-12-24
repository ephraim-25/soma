"""Chained SHA-256 audit trail (F03).

Each entry embeds index, timestamp, actor, tool params, rationale, evidence,
confidence (+ its rationale), optional human decision, `prev_hash` and a
`hash` computed deterministically over the canonical entry + `prev_hash`.
The first entry uses prev_hash = "GENESIS".
"""

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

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

    # Lot 03: mirror the entry into the append-only audit_entries table.
    # A DB failure must not break the SSE stream — the in-memory chain
    # remains authoritative for this run and the error is surfaced loudly.
    if session.org_id:
        try:
            from . import db  # local import: db must not import audit

            db.record_audit_entry(session.org_id, session.run_id, entry)
        except Exception as exc:  # noqa: BLE001
            print(f"[audit] DB persist failed for run {session.run_id}: {exc}")
    return entry


def verify_chain(entries: list[AuditEntryOut]) -> dict[str, Any]:
    """Recompute the SHA-256 chain over stored entries (lot 03).

    Returns {"valid": bool, "entries": n, "first_invalid_index": int|None}.
    """
    prev = GENESIS
    for i, entry in enumerate(entries):
        if entry.index != i or entry.prev_hash != prev:
            return {"valid": False, "entries": len(entries),
                    "first_invalid_index": i}
        body = {
            "index": entry.index,
            "timestamp": entry.timestamp,
            "agent": str(entry.agent),
            "tool": entry.tool,
            "params_summary": dict(entry.params_summary),
            "rationale": entry.rationale,
            "evidence": list(entry.evidence),
            "confidence_score": entry.confidence_score,
            "confidence_rationale": entry.confidence_rationale,
            "human_decision": (
                entry.human_decision.model_dump() if entry.human_decision else None
            ),
            "prev_hash": entry.prev_hash,
        }
        digest = hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()
        if digest != entry.hash:
            return {"valid": False, "entries": len(entries),
                    "first_invalid_index": i}
        prev = entry.hash
    return {"valid": True, "entries": len(entries), "first_invalid_index": None}
