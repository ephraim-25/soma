"""Document read tool (lot 04 — point 2).

Reads the organisation's uploaded documents (PDF/Word/Excel/CSV) and returns
a cited summary. This is a REAL read tool — it works in both mock and live
TOOL_MODE because it only touches our own database.
"""

import asyncio
from typing import Any

from .. import db
from .base import Tool, ToolResult

_EXCERPT_CHARS = 600


class DocumentReadTool(Tool):
    name = "document_read"
    description = (
        "Read uploaded documents (PDF, Word, Excel, CSV) and cite them as sources."
    )
    agent = "SOMA-OPS"
    risk_level = "read"

    async def run(
        self,
        org_id: str = "",
        document_ids: list[str] | None = None,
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
        docs = db.list_documents(org_id, ids=document_ids, with_text=True)
        if not docs:
            return ToolResult(
                summary=(
                    "Aucun document joint à cette mission. "
                    "Déposez des fichiers PDF/Word/Excel/CSV dans l'espace de travail."
                ),
                confidence_score=0.5,
                confidence_rationale="Aucune source documentaire disponible.",
                evidence=["docs:none"],
            )

        parts: list[str] = []
        evidence: list[str] = []
        for d in docs:
            excerpt = (d.extracted_text or "").strip()
            head = excerpt[:_EXCERPT_CHARS]
            parts.append(
                f"« {d.filename} » ({d.size} o) : {head or '(texte non extractible)'}"
            )
            evidence.append(f"doc:{d.id}:{d.filename}")
        summary = "Documents lus : " + " | ".join(parts)
        return ToolResult(
            summary=summary[:4000],
            confidence_score=0.9 if all(d.extracted_text for d in docs) else 0.7,
            confidence_rationale=(
                "Texte extrait directement des fichiers déposés par l'organisation."
            ),
            rationale="Lecture des documents joints à la mission.",
            evidence=evidence,
            data={"documents": len(docs)},
        )
