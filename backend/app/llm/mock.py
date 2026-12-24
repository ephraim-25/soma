"""Deterministic offline LLM — dev, demo and tests run without any API key.

`complete()` inspects the user prompt and returns a canned planner JSON.
Two different requests produce two different plans (lot 02 acceptance).
"""

import json
import re
from typing import Any

from .base import LLMClient, LLMMessage, LLMResponse


class MockLLM(LLMClient):
    name = "mock"
    model = "mock-planner"

    def __init__(self) -> None:
        # Inspection hooks for tests.
        self.last_system: str = ""
        self.last_messages: list[LLMMessage] = []

    async def complete(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        max_tokens: int = 1024,
    ) -> LLMResponse:
        self.last_system = system
        self.last_messages = list(messages)
        prompt = messages[-1].content if messages else ""
        plan = self._plan_for(prompt)
        text = json.dumps(plan, ensure_ascii=False)
        # Simulated-but-nonzero usage so ROI shows a measurable AI cost.
        return LLMResponse(
            text=text,
            input_tokens=900,
            output_tokens=180,
            model=self.model,
        )

    # -- canned planner behaviour -----------------------------------------

    @staticmethod
    def _plan_for(prompt: str) -> dict[str, Any]:
        p = prompt.lower()

        # Explicit opt-out keywords -> "cannot do".
        if re.search(r"chante|blague|raconte|traduire|écris un poème|write a poem|sing", p):
            return {
                "cannot_do": (
                    "Cette demande sort du périmètre des outils disponibles "
                    "(gestion des services, dépôt, incident, déploiement)."
                )
            }

        # Vague request -> ask a clarification question.
        if re.search(r"aide[- ]?moi|aide moi|help me|fais quelque chose|do something", p):
            return {
                "clarify": (
                    "Pouvez-vous préciser l'objectif : diagnostiquer un incident, "
                    "vérifier la santé des services, analyser le dépôt ou "
                    "préparer un déploiement ?"
                ),
                "missing": ["objectif"],
            }

        steps: list[dict[str, Any]] = []
        if re.search(r"santé|health|disponibilité|availability|service", p):
            steps += [
                {"tool": "metrics_query", "title": "Mesurer la disponibilité et les latences"},
                {"tool": "service_health_check", "title": "Vérifier l'état courant des services"},
            ]
        if re.search(r"incident|panne|erreur|error|lent|lent|down|503", p):
            steps += [
                {"tool": "log_search", "title": "Rechercher les erreurs récentes dans les logs"},
                {"tool": "metrics_query", "title": "Mesurer la latence des endpoints"},
                {"tool": "service_health_check", "title": "Confirmer la dégradation"},
            ]
        if re.search(r"dépôt|repo|code|github|gitlab", p):
            steps += [
                {"tool": "repo_scan", "title": "Inventorier le dépôt cible"},
                {"tool": "guard_check", "title": "Contrôler le contenu avant diffusion", "params": {"payload": "repo_summary", "env": "staging"}},
            ]
        if re.search(r"déploi|deploy|rollout|release|production", p):
            steps += [
                {"tool": "service_health_check", "title": "Vérifier la santé avant déploiement"},
                {"tool": "guard_check", "title": "Valider le déploiement contre les politiques", "params": {"payload": "deploy_request", "env": "production"}},
                {"tool": "propose_rollout", "title": "Proposer le plan de déploiement", "params": {"target": "staging"}},
            ]
        if re.search(r"rollback|retour arrière|version précédente", p):
            steps += [
                {"tool": "service_health_check", "title": "Évaluer l'état du service"},
                {"tool": "guard_check", "title": "Valider le rollback contre les politiques", "params": {"payload": "rollback_request", "env": "production"}},
                {"tool": "propose_rollback", "title": "Proposer le retour à la version stable", "params": {"target": "payment-portal", "version": "v2.14.1"}},
            ]
        if re.search(r"rapport|report|synthèse|digest|résumé|summary", p):
            steps += [
                {"tool": "metrics_query", "title": "Agréger les métriques de la période"},
                {"tool": "guard_check", "title": "Contrôler l'absence de PII dans le rapport", "params": {"payload": "report", "env": "report"}},
                {"tool": "exec_summary", "title": "Rédiger la synthèse demandée"},
            ]
        # Connectors (lot 04 — point 4): reads are free, writes force HITL.
        if re.search(
            r"e-?mail|mail|courriel|agenda|calendar|slack|teams|drive|onedrive|"
            r"connecteur|connector|outlook",
            p,
        ):
            steps.append(
                {"tool": "connector_read", "title": "Lire les connecteurs métier"}
            )
        if re.search(r"envoie|envoi|send|publie|post|réponds|reply|planifie", p):
            provider = "slack" if "slack" in p else (
                "google_calendar" if "agenda" in p or "calendar" in p else (
                    "google_drive" if "drive" in p else "gmail"
                )
            )
            steps.append(
                {
                    "tool": "connector_write",
                    "title": "Écrire via le connecteur (validation requise)",
                    "params": {
                        "provider": provider,
                        "action": "send",
                        "payload": "demande de la mission",
                    },
                }
            )

        # Arabic business requests (demo RTL): customer support, mail,
        # calendar, chat — mapped onto the connector tools (lot 04 polish).
        if re.search(
            r"دعم|عميل|زبون|شكوى|مشتكي|بريد|إيميل|ميل|أجندة|تقويم|"
            r"سلاك|تيمز|درايف|ملفات|رسالة",
            p,
        ):
            steps.append(
                {"tool": "connector_read", "title": "Lire les connecteurs métier"}
            )
            steps.append(
                {"tool": "exec_summary", "title": "Rédiger la réponse client"}
            )
        if re.search(r"أرسل|ارسل|إرسال|رد على|انشر|جاوب", p):
            provider = (
                "slack" if "سلاك" in p else (
                    "microsoft_teams" if "تيمز" in p else (
                        "google_calendar" if "أجندة" in p or "تقويم" in p else (
                            "google_drive" if "درايف" in p else "gmail"
                        )
                    )
                )
            )
            steps.append(
                {
                    "tool": "connector_write",
                    "title": "Écrire via le connecteur (validation requise)",
                    "params": {
                        "provider": provider,
                        "action": "send",
                        "payload": "réponse au client",
                    },
                }
            )

        if not steps:
            return {
                "clarify": (
                    "Je ne suis pas certain de l'action attendue. Pouvez-vous "
                    "préciser l'outil ou l'objectif (santé, incident, dépôt, "
                    "déploiement, rapport) ?"
                ),
                "missing": ["objectif"],
            }

        # De-duplicate while preserving order, cap the plan.
        seen: set[str] = set()
        deduped = []
        for s in steps:
            if s["tool"] not in seen:
                seen.add(s["tool"])
                deduped.append(s)
        return {"steps": deduped[:6]}
