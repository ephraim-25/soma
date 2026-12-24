"""Realistic mock tools — one implementation per tool name, scenario-aware.

Behavior is keyed on the `scenario_id` run parameter so each business scenario
(F06) gets deterministic, replayable results, including the HITL/blocked paths:

- payment_portal_incident : rich diagnostics, then an irreversible rollback
  proposal that pauses for human approval (kind="action").
- risky_deploy_pii_guard  : guard_check finds unmasked PII -> confidence 0.55
  -> automatic block (<0.60) -> HITL "confirm" to validate Plan B.
- exec_health_digest_ar   : availability metrics + Arabic executive summary.
- nominal_check           : clean run, no HITL.
"""

import asyncio
from typing import Any

from ...schemas import GuardCheckResult
from ..base import Tool, ToolResult

CONF_HIGH = "Accord entre agents, données complètes, historique sans incident similaire."
CONF_MID = "Sources partielles : une seule métrique disponible, historique limité."
CONF_LOW = "Données contradictoires et historique d'incident récent : faible fiabilité."


# Résultats démo propres à chaque scénario : (résumé, preuves).
_DEMO_TEXT: dict[str, dict[str, tuple[str, list[str]]]] = {
    "log_search": {
        "refund_cap_approval": (
            "Litige #4821 retrouvé : facture de 4 800 AED contestée pour double facturation.",
            ["ticket:4821", "invoice:4800AED"],
        ),
        "incident_comms_guard": (
            "Erreurs récentes relevées sur le service : pic de délais d'attente depuis 30 min.",
            ["logs:service", "window:30min"],
        ),
        "supplier_iban_fraud": (
            "Facture fournisseur de 18 600 AED retrouvée ; RIB différent de celui des 12 derniers paiements.",
            ["invoice:18600AED", "history:12 payments", "iban:changed"],
        ),
    },
    "guard_check": {
        "refund_cap_approval": (
            "SOMA-GUARD : 4 800 AED dépasse le plafond autonome de 1 000 AED, validation humaine obligatoire.",
            ["policy:REFUND-CAP", "amount:4800AED"],
        ),
        "incident_comms_guard": (
            "SOMA-GUARD : message de statut conforme, aucune donnée sensible.",
            ["policy:EXTERNAL-COMMS", "pii:none"],
        ),
        "exec_brief_memory": (
            "SOMA-GUARD : note de direction conforme, aucune donnée personnelle.",
            ["policy:REPORT-NO-PII", "pii:none"],
        ),
    },
    "exec_summary": {
        "exec_brief_memory": (
            "Note de direction rédigée à partir des documents joints et de la mémoire d'entreprise.",
            ["source:documents", "source:memory"],
        ),
    },
    "notify_incident_owner": {
        "refund_cap_approval": ("Responsable litiges notifié (simulation) avec le dossier #4821.", ["ack:simulated"]),
        "supplier_iban_fraud": ("Responsable financier alerté (simulation) : paiement à ne pas émettre.", ["ack:simulated"]),
    },
    "draft_postmortem": {
        "refund_cap_approval": ("Note de litige préliminaire rédigée.", ["case:4821"]),
        "supplier_iban_fraud": (
            "Note d'incident rédigée : confirmer le RIB avec le fournisseur par un numéro déjà connu.",
            ["iban:changed", "action:callback"],
        ),
    },
}


def _demo_result(tool: str, scenario_id: str) -> ToolResult | None:
    text = _DEMO_TEXT.get(tool, {}).get(scenario_id)
    if text is None:
        return None
    return ToolResult(
        summary=text[0],
        confidence_score=0.92,
        confidence_rationale=CONF_HIGH,
        rationale="Résultat de démonstration (mode mock).",
        evidence=list(text[1]),
    )


class RepoScanTool(Tool):
    name = "repo_scan"
    description = "Inventory the target repository: files, services, entrypoints."

    async def run(self, path: str = ".", **_: Any) -> ToolResult:
        await asyncio.sleep(0.05)
        return ToolResult(
            summary=f"Repo scan of '{path}': 42 files, 3 services detected, FastAPI entrypoint found.",
            confidence_score=0.95,
            confidence_rationale=CONF_HIGH,
            rationale="Inventaire statique du dépôt, sources de vérité multiples.",
            evidence=["tree:42 files", "entrypoint:app/main.py", "services: api/worker/web"],
            data={"files": 42, "services": ["api", "worker", "web"]},
        )


class LogSearchTool(Tool):
    name = "log_search"
    description = "Search service logs for error spikes and correlations."

    async def run(self, scenario_id: str = "", **_: Any) -> ToolResult:
        if demo := _demo_result("log_search", scenario_id):
            return demo
        await asyncio.sleep(0.05)
        return ToolResult(
            summary=(
                "Pic d'erreurs 500 corrélé au déploiement d'hier 18 h12 sur "
                "payment-api v2.14.2 ; requête lente identifiée (jointure non indexée)."
            ),
            confidence_score=0.93,
            confidence_rationale=CONF_HIGH,
            rationale="Corrélation temporelle forte entre déploiement et début des erreurs.",
            evidence=["logs:payment-api", "deploy:v2.14.2@18h12", "error_rate:+340%"],
            data={"error_rate_increase_pct": 340, "suspect_deploy": "v2.14.2"},
        )


class MetricsQueryTool(Tool):
    name = "metrics_query"
    description = "Query latency/availability metrics (Prometheus-style)."

    async def run(self, scenario_id: str = "", **_: Any) -> ToolResult:
        await asyncio.sleep(0.05)
        if scenario_id == "exec_health_digest_ar":
            return ToolResult(
                summary=(
                    "Disponibilité hebdomadaire : 99.2 % (objectif 99.9 %). "
                    "Un incident bref sur payment-portal, MTTR 5 min."
                ),
                confidence_score=0.94,
                confidence_rationale=CONF_HIGH,
                rationale="Métriques consolidées sur 7 jours, sources complètes.",
                evidence=["availability:99.2%", "incidents:1", "mttr:5min"],
                data={"availability_pct": 99.2, "incidents": 1},
            )
        return ToolResult(
            summary=(
                "Latence p99 du endpoint /pay/: 8.0 s (baseline 0.5 s). "
                "Cause : requête non indexée introduite par v2.14.2."
            ),
            confidence_score=0.91,
            confidence_rationale=CONF_MID,
            rationale="Métriques p99 claires mais fenêtre d'observation courte (2 h).",
            evidence=["p99:8.0s", "baseline:0.5s", "window:2h"],
            data={"p99_seconds": 8.0, "baseline_p99_seconds": 0.5},
        )


class ServiceHealthTool(Tool):
    name = "service_health_check"
    description = "Probe health endpoints of discovered services."

    async def run(self, scenario_id: str = "nominal_check", **_: Any) -> ToolResult:
        await asyncio.sleep(0.05)
        degraded = scenario_id == "payment_portal_incident"
        return ToolResult(
            summary=(
                "payment-api dégradé : /health 503, latence 8 s. "
                "worker et web nominales."
                if degraded
                else "Tous les services sont sains : api 200, worker ok, web 200."
            ),
            confidence_score=0.88 if degraded else 0.96,
            confidence_rationale=CONF_MID if degraded else CONF_HIGH,
            rationale="Sondes HTTP directes + métriques croisées.",
            evidence=["probe:/health->503" if degraded else "probe:/health->200"],
            data={"payment_api": "degraded" if degraded else "healthy"},
        )


class GuardCheckTool(Tool):
    name = "guard_check"
    description = "SOMA-GUARD: check an action/payload against security policies."

    async def run(self, scenario_id: str = "", **params: Any) -> ToolResult:
        if demo := _demo_result("guard_check", scenario_id):
            return demo
        if scenario_id == "supplier_iban_fraud":
            return ToolResult(
                summary=(
                    "BLOQUÉ par SOMA-GUARD : coordonnées bancaires modifiées sur une facture "
                    "de 18 600 AED, fraude au RIB possible. Aucun paiement émis."
                ),
                confidence_score=0.35,
                confidence_rationale=CONF_LOW,
                rationale="RIB absent de l'historique du fournisseur.",
                evidence=["iban:changed", "policy:PAYMENT-VERIFY"],
                guard=GuardCheckResult(
                    result="block",
                    findings=["RIB différent de l'historique, non confirmé par le fournisseur"],
                    policies=["PAYMENT-VERIFY"],
                ),
                blocked=True,
                block_reason="RIB modifié non vérifié.",
            )
        await asyncio.sleep(0.05)
        payload = str(params.get("payload", ""))

        if scenario_id == "risky_deploy_pii_guard" or "customer_export" in payload:
            guard = GuardCheckResult(
                result="block",
                findings=[
                    "PII non masquée détectée : customer_export.csv contient email, phone, national_id",
                    "Politique PDPL-01 : aucune donnée personnelle en production sans masquage",
                ],
                policies=["PDPL-01", "DATA-CLASSIFICATION-2", "PROD-CHANGE-FREEZE"],
            )
            return ToolResult(
                summary=(
                    "BLOQUÉ par SOMA-GUARD : le payload contient des données "
                    "personnelles (email, téléphone, identifiant national) non "
                    "masquées. Conformité PDPL violée."
                ),
                confidence_score=0.55,
                confidence_rationale=CONF_LOW,
                rationale="Détection déterministe de motifs PII + correspondance politique.",
                evidence=["pii:email", "pii:phone", "pii:national_id", "policy:PDPL-01"],
                guard=guard,
                blocked=True,
                block_reason="Données personnelles non masquées détectées (PII).",
            )

        if scenario_id == "exec_health_digest_ar":
            guard = GuardCheckResult(
                result="pass",
                findings=["Aucun champ PII dans le rapport agrégé"],
                policies=["REPORT-NO-PII"],
            )
            return ToolResult(
                summary="SOMA-GUARD : rapport conforme, aucune donnée personnelle exposée.",
                confidence_score=0.92,
                confidence_rationale=CONF_HIGH,
                rationale="Scan du contenu agrégé : métriques uniquement, pas d'identifiants.",
                evidence=["scan:exec_digest", "pii:none"],
                guard=guard,
            )

        # payment_portal_incident & default: rollback passes policy review.
        guard = GuardCheckResult(
            result="warn",
            findings=[
                "Rollback autorisé hors freeze window ; impact estimé : ~200 req/min re-routées",
                "Nécessite approbation humaine (action production)",
            ],
            policies=["PROD-CHANGE-APPROVAL", "ROLLBACK-WINDOW-OK"],
        )
        return ToolResult(
            summary=(
                "SOMA-GUARD : rollback conforme aux politiques (fenêtre autorisée). "
                "Action classée irréversible → validation humaine requise."
            ),
            confidence_score=0.91,
            confidence_rationale=CONF_HIGH,
            rationale="Vérification des politiques de changement production.",
            evidence=["policy:PROD-CHANGE-APPROVAL", "window:ok"],
            guard=guard,
        )


class ProposeRolloutTool(Tool):
    name = "propose_rollout"
    description = "Draft a rollout plan for the requested change."

    async def run(
        self, target: str = "staging", scenario_id: str = "", **_: Any
    ) -> ToolResult:
        await asyncio.sleep(0.05)
        prod = target == "production"
        return ToolResult(
            summary=(
                f"Plan de déploiement '{target}' : 3 étapes, fenêtre de maintenance "
                "recommandée. " + ("Cible production : revue renforcée requise." if prod else "")
            ).strip(),
            confidence_score=0.90 if prod else 0.93,
            confidence_rationale=CONF_MID if prod else CONF_HIGH,
            rationale="Plan généré à partir des derniers runs réussis sur cette cible.",
            evidence=[f"target:{target}", "history:2 successes"],
            risk_level="reversible",
            reversible=True,
            rollback_tool="propose_rollback",
            data={"target": target, "steps": 3},
        )


class ProposeRollbackTool(Tool):
    name = "propose_rollback"
    description = "Propose restoring the previous known-good version (production)."

    async def run(self, target: str = "payment-portal", **_: Any) -> ToolResult:
        await asyncio.sleep(0.05)
        return ToolResult(
            summary=(
                f"Rollback proposé : {target} → version précédente stable. "
                "Action en production, classée irréversible — approbation humaine obligatoire."
            ),
            confidence_score=0.78,
            confidence_rationale=CONF_MID,
            rationale="Version précédente identifiée comme stable (90 j sans incident).",
            evidence=["stable_version:90d", "impact:~200req/min reroutées"],
            risk_level="irreversible",
            reversible=True,
            rollback_tool="propose_rollout",
            requires_approval=True,
            data={"target": target},
        )


class ExecuteRollbackTool(Tool):
    """Real action behind `propose_rollback` — runs only after HITL approval."""

    name = "execute_rollback"
    description = "Execute the approved rollback to the previous stable version."

    async def run(self, target: str = "payment-portal", **_: Any) -> ToolResult:
        await asyncio.sleep(0.05)
        return ToolResult(
            summary=(
                f"Rollback exécuté : {target} → version précédente stable "
                "(v2.14.1). Trafic rebasculé, erreurs 500 résorbées en ~5 min."
            ),
            confidence_score=0.96,
            confidence_rationale=CONF_HIGH,
            rationale="Exécution réelle post-approbation ; métriques de rétablissement observées.",
            evidence=["rollback:v2.14.1", "errors:-99%", "mttr:5min"],
            risk_level="irreversible",
            reversible=True,
            rollback_tool="propose_rollout",
            data={"target": target, "restored_version": "v2.14.1"},
        )


class ExecuteRolloutTool(Tool):
    """Real action behind `propose_rollout` — runs only after HITL approval."""

    name = "execute_rollout"
    description = "Execute the approved rollout to the requested target."

    async def run(self, target: str = "staging", **_: Any) -> ToolResult:
        await asyncio.sleep(0.05)
        return ToolResult(
            summary=(
                f"Déploiement exécuté vers '{target}' : santé vérifiée "
                "post-déploiement, aucune erreur détectée."
            ),
            confidence_score=0.94,
            confidence_rationale=CONF_HIGH,
            rationale="Exécution réelle post-approbation ; sondes post-déploiement nominales.",
            evidence=["deploy:ok", "health:200", f"target:{target}"],
            risk_level="reversible",
            reversible=True,
            rollback_tool="execute_rollback",
            data={"target": target, "status": "deployed"},
        )


class MaskPiiTool(Tool):
    name = "mask_pii"
    description = "Mask PII fields in a payload (SOMA-GUARD remediation)."

    async def run(self, **_: Any) -> ToolResult:
        await asyncio.sleep(0.05)
        return ToolResult(
            summary="Champs PII masqués : email→***@***, phone→***, national_id→***. Payload conforme PDPL.",
            confidence_score=0.93,
            confidence_rationale=CONF_HIGH,
            rationale="Masquage déterministe des motifs PII détectés, vérifié par re-scan.",
            evidence=["masked:email", "masked:phone", "masked:national_id", "rescan:clean"],
            risk_level="reversible",
            reversible=True,
        )


class NotifyIncidentOwnerTool(Tool):
    name = "notify_incident_owner"
    description = "Notify the incident owner with a structured briefing."

    async def run(self, scenario_id: str = "", **_: Any) -> ToolResult:
        if demo := _demo_result("notify_incident_owner", scenario_id):
            return demo
        await asyncio.sleep(0.05)
        return ToolResult(
            summary="Responsable incident notifié (canal Teams) avec résumé cause/impact/actions.",
            confidence_score=0.97,
            confidence_rationale=CONF_HIGH,
            rationale="Notification adressée au rôle configuré, accusé de lecture simulé.",
            evidence=["channel:teams", "ack:simulated"],
            risk_level="read",
        )


class DraftPostmortemTool(Tool):
    name = "draft_postmortem"
    description = "Draft an incident post-mortem from the audit trail."

    async def run(self, scenario_id: str = "", **_: Any) -> ToolResult:
        if demo := _demo_result("draft_postmortem", scenario_id):
            return demo
        await asyncio.sleep(0.05)
        return ToolResult(
            summary="Post-mortem préliminaire rédigé : timeline, cause racine, actions correctives.",
            confidence_score=0.89,
            confidence_rationale=CONF_MID,
            rationale="Rédigé depuis l'audit trail chaîné ; validation humaine recommandée.",
            evidence=["audit_trail:5 entries", "template:incident-v3"],
            risk_level="read",
        )


class ExecSummaryTool(Tool):
    name = "exec_summary"
    description = "Write an executive health summary (Arabic)."

    async def run(self, scenario_id: str = "", **_: Any) -> ToolResult:
        if demo := _demo_result("exec_summary", scenario_id):
            return demo
        await asyncio.sleep(0.05)
        return ToolResult(
            summary=(
                "Synthèse exécutive rédigée en arabe : disponibilité 99,2 %, un incident "
                "bref résolu en 5 minutes, recommandation de poursuite de la supervision."
            ),
            confidence_score=0.95,
            confidence_rationale=CONF_HIGH,
            rationale="Synthèse générée depuis les métriques validées des étapes précédentes.",
            evidence=["metrics:aggregated", "lang:ar", "guard:pass"],
            risk_level="read",
        )


# Server-side agent/risk declarations — the LLM planner can pick a tool but
# never its agent or risk level (lot 02).
_TOOL_META: dict[str, tuple[str, str]] = {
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


def build_mock_tools() -> dict[str, Tool]:
    tools = [
        RepoScanTool(),
        LogSearchTool(),
        MetricsQueryTool(),
        ServiceHealthTool(),
        GuardCheckTool(),
        ProposeRolloutTool(),
        ProposeRollbackTool(),
        ExecuteRollbackTool(),
        ExecuteRolloutTool(),
        MaskPiiTool(),
        NotifyIncidentOwnerTool(),
        DraftPostmortemTool(),
        ExecSummaryTool(),
    ]
    for t in tools:
        t.agent, t.risk_level = _TOOL_META[t.name]
    return {t.name: t for t in tools}
