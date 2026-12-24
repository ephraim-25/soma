"""Company memory read tool (lot 04 — point 6, demo polish).

Read-only access to the organisation's memory entries (procedures,
contacts, preferences) so scripted scenarios and the planner can cite
them. Works in both mock and live TOOL_MODE — it only touches our DB.
"""

import asyncio
from typing import Any

from .. import db
from .base import Tool, ToolResult


class MemoryReadTool(Tool):
    name = "memory_read"
    description = (
        "Read the organisation's company memory: procedures, contacts and "
        "preferences. Params: category (optional), query (optional)."
    )
    agent = "SOMA-OPS"
    risk_level = "read"

    async def run(
        self,
        org_id: str = "",
        category: str | None = None,
        query: str = "",
        **_: Any,
    ) -> ToolResult:
        await asyncio.sleep(0.02)
        if not org_id:
            return ToolResult(
                summary="Aucune organisation associée — lecture impossible.",
                confidence_score=0.0,
                confidence_rationale="Contexte d'organisation manquant.",
                evidence=["error:no_org"],
                failed=True,
            )
        rows = db.list_memory(org_id, category=category or None)
        if query:
            q = query.lower()
            rows = [
                r for r in rows
                if q in (r.title + " " + r.content).lower()
            ]
        if not rows:
            return ToolResult(
                summary=(
                    "Mémoire d'entreprise vide pour cette organisation. "
                    "Ajoutez des procédures, contacts ou préférences."
                ),
                confidence_score=0.85,
                confidence_rationale="Lecture réussie — aucune entrée enregistrée.",
                evidence=["memory:none"],
            )
        parts = [
            f"[{r.category}] {r.title} : {r.content[:200] or '(sans détail)'}"
            for r in rows[:10]
        ]
        return ToolResult(
            summary="Mémoire entreprise : " + " | ".join(parts),
            confidence_score=0.9,
            confidence_rationale="Entrées lues directement depuis la mémoire de l'organisation.",
            rationale="Consultation de la mémoire d'entreprise.",
            evidence=[f"memory:{r.id}" for r in rows[:10]],
            data={"entries": len(rows)},
        )
