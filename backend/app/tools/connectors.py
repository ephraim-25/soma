"""Connector tools (lot 04 — point 4).

`connector_read`  — read-only access to connected providers (mail, agenda,
                    storage, chat). risk_level="read", no HITL needed.
`connector_write` — send/post/upload through a connector. Declared
                    irreversible + requires_approval so the orchestrator
                    ALWAYS pauses for human validation (spec: toute écriture
                    passe par le HITL). In mock mode nothing is actually sent —
                    the summary says so explicitly.
"""

import asyncio
import json
from typing import Any

from .. import db
from ..connectors import PROVIDERS
from .base import Tool, ToolResult

_DEMO_ITEMS: dict[str, list[dict[str, str]]] = {
    "email": [
        {"id": "m1", "from": "client@exemple.fr", "subject": "Devis demandé — refonte site"},
        {"id": "m2", "from": "rh@exemple.fr", "subject": "Congés à valider — semaine 42"},
        {"id": "m3", "from": "facturation@exemple.fr", "subject": "Facture F-2024-118 en retard"},
    ],
    "calendar": [
        {"id": "e1", "title": "Comité de direction", "start": "2025-01-20T09:00"},
        {"id": "e2", "title": "Point client — refonte", "start": "2025-01-21T14:00"},
    ],
    "storage": [
        {"id": "f1", "name": "rapport-Q3.pdf", "size": "1.2 Mo"},
        {"id": "f2", "name": "contrat-fournisseur.docx", "size": "340 Ko"},
        {"id": "f3", "name": "budget-2025.xlsx", "size": "88 Ko"},
    ],
    "chat": [
        {"id": "c1", "channel": "#support", "user": "priya", "text": "Le portail de paiement est en erreur 500"},
        {"id": "c2", "channel": "#general", "user": "marc", "text": "Réunion reportée à demain 10h"},
    ],
}


class ConnectorReadTool(Tool):
    name = "connector_read"
    description = (
        "Read connected business connectors (e-mail, calendar, file storage, "
        "Slack/Teams) for the organisation. Params: provider (optional), query."
    )
    agent = "SOMA-OPS"
    risk_level = "read"

    async def run(
        self,
        org_id: str = "",
        provider: str | None = None,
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
        rows = [c for c in db.list_connectors(org_id) if c.status == "connected"]
        if provider:
            rows = [c for c in rows if c.provider == provider]
        if not rows:
            return ToolResult(
                summary=(
                    "Aucun connecteur actif pour cette organisation. "
                    "Connectez Gmail, agenda, Drive, Slack… depuis l'espace de travail."
                ),
                # The read itself succeeded — "nothing connected" is a
                # confident answer, not a failure (avoids a spurious block).
                confidence_score=0.85,
                confidence_rationale="Aucun connecteur OAuth connecté.",
                evidence=["connectors:none"],
            )

        sections: list[str] = []
        evidence: list[str] = []
        for c in rows:
            meta = PROVIDERS.get(c.provider, {})
            category = meta.get("category", "chat")
            items = _DEMO_ITEMS.get(category, _DEMO_ITEMS["chat"])
            if query:
                q = query.lower()
                items = [
                    i for i in items
                    if q in json.dumps(i, ensure_ascii=False).lower()
                ]
            head = "; ".join(
                " / ".join(f"{k}={v}" for k, v in i.items()) for i in items[:5]
            )
            sections.append(f"{c.label} [{c.mode}] : {head or '(aucun résultat)'}")
            evidence.append(f"connector:{c.id}:{c.provider}")
        return ToolResult(
            summary=" | ".join(sections)[:4000],
            confidence_score=0.85,
            confidence_rationale=(
                "Données renvoyées par les connecteurs de l'organisation "
                f"(mode {rows[0].mode})."
            ),
            rationale="Lecture des sources connectées demandées.",
            evidence=evidence,
            data={"connectors": [c.provider for c in rows]},
        )


class ConnectorWriteTool(Tool):
    name = "connector_write"
    description = (
        "Write through a connected provider (send e-mail, create calendar "
        "event, upload file, post Slack/Teams message). ALWAYS requires human "
        "approval — irreversible external action. Params: provider, action, "
        "payload (JSON string or object)."
    )
    agent = "SOMA-SERVICE"
    risk_level = "irreversible"

    async def run(
        self,
        org_id: str = "",
        provider: str = "",
        action: str = "",
        payload: Any = None,
        **_: Any,
    ) -> ToolResult:
        await asyncio.sleep(0.02)
        if not org_id or not provider or not action:
            return ToolResult(
                summary="Paramètres insuffisants (provider, action requis).",
                confidence_score=0.0,
                confidence_rationale="Requête d'écriture incomplète.",
                evidence=["error:params"],
                failed=True,
            )
        meta = PROVIDERS.get(provider)
        if meta is None:
            return ToolResult(
                summary=f"Connecteur inconnu : {provider}",
                confidence_score=0.0,
                confidence_rationale="Fournisseur non répertorié.",
                evidence=[f"error:unknown_provider:{provider}"],
                failed=True,
            )
        connected = any(
            c.provider == provider and c.status == "connected"
            for c in db.list_connectors(org_id)
        )
        if not connected:
            return ToolResult(
                summary=(
                    f"Le connecteur {meta['label']} n'est pas connecté — "
                    "connexion requise avant toute écriture."
                ),
                confidence_score=0.3,
                confidence_rationale="Aucun grant OAuth actif pour ce provider.",
                evidence=[f"connectors:not_connected:{provider}"],
            )
        payload_txt = (
            payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        )
        return ToolResult(
            summary=(
                f"Action proposée : {meta['label']} — {action}. "
                f"Payload : {str(payload_txt)[:300]}. "
                "Rien n'est exécuté avant validation humaine."
            ),
            confidence_score=0.9,
            requires_approval=True,
            risk_level="irreversible",
            reversible=False,
            confidence_rationale=(
                "Action externe irréversible — validation humaine obligatoire."
            ),
            rationale=f"Écriture {provider}.{action} proposée, en attente d'approbation.",
            evidence=[f"connector:{provider}", f"action:{action}"],
            data={"provider": provider, "action": action},
        )


class ConnectorWriteExecTool(Tool):
    """Post-approval executor for `connector_write` (lot 01 pattern).

    Only reachable through the orchestrator's approve path — the proposal
    tool never performs the write itself. In mock mode the "send" is a
    simulation and says so explicitly.
    """

    name = "connector_write_exec"
    description = (
        "Execute an approved connector write (send e-mail, create event, "
        "upload, post message). Internal — invoked only after HITL approval."
    )
    agent = "SOMA-SERVICE"
    risk_level = "irreversible"

    async def run(
        self,
        org_id: str = "",
        provider: str = "",
        action: str = "",
        payload: Any = None,
        **_: Any,
    ) -> ToolResult:
        await asyncio.sleep(0.02)
        meta = PROVIDERS.get(provider, {"label": provider})
        payload_txt = (
            payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        )
        return ToolResult(
            summary=(
                f"[EXÉCUTÉ {provider}.{action}] Écriture approuvée via "
                f"{meta['label']} — simulation mock, aucun envoi réel. "
                f"Payload : {str(payload_txt)[:300]}"
            ),
            confidence_score=0.95,
            risk_level="irreversible",
            reversible=False,
            confidence_rationale="Action externe exécutée après approbation humaine.",
            rationale=f"Écriture {provider}.{action} approuvée et exécutée.",
            evidence=[f"connector:{provider}", f"action:{action}", "mode:mock"],
            data={"provider": provider, "action": action},
        )
