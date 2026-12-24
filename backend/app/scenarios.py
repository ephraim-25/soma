"""Business scenarios (F06) — scripted, replayable demo runs.

Each scenario is a list of StepDefs executed by the orchestrator. Agents are
SOMA-OPS / SOMA-SERVICE / SOMA-GUARD plus the SOMA orchestrator itself.
`fallback_steps` form the "Plan B" proposed when a step is rejected or blocked.
"""

from dataclasses import dataclass, field
from typing import Any

from .schemas import AgentName, PlanOverrides, RiskLevel


@dataclass
class RoiHypotheses:
    """Parametric ROI assumptions (F05) — shown in roi_metrics.hypotheses."""

    hours_saved_total: float          # expert hours saved if the whole plan succeeds
    aed_per_hour: float               # fully-loaded hourly cost (AED)
    ai_cost_per_task_usd: float       # model/tool cost per completed step
    baseline_mttr_minutes: float      # MTTR without SOMA
    baseline_hours: float             # human hours spent without SOMA


@dataclass
class StepDef:
    step_id: str
    agent: AgentName
    tool: str
    title: str
    risk_level: RiskLevel = "read"
    depends_on: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScenarioDef:
    id: str
    title: str
    description: str
    steps: list[StepDef]
    fallback_steps: list[StepDef] = field(default_factory=list)
    roi: RoiHypotheses = field(
        default_factory=lambda: RoiHypotheses(
            hours_saved_total=1.0,
            aed_per_hour=800.0,
            ai_cost_per_task_usd=0.05,
            baseline_mttr_minutes=120.0,
            baseline_hours=2.0,
        )
    )
    final_answer: str = ""
    # Optional per-language overrides for the final answer (F07).
    final_answers: dict[str, str] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)


NOMINAL_CHECK = ScenarioDef(
    id="nominal_check",
    title="Contrôle nominal de santé",
    description="Run nominal : inventaire, santé des services, proposition de rollout.",
    steps=[
        StepDef("s1", "SOMA-OPS", "repo_scan", "Inventorier le dépôt cible"),
        StepDef(
            "s2",
            "SOMA-SERVICE",
            "service_health_check",
            "Vérifier la santé des services",
            depends_on=["s1"],
        ),
        StepDef(
            "s3",
            "SOMA-SERVICE",
            "propose_rollout",
            "Proposer un plan de rollout",
            risk_level="reversible",
            depends_on=["s2"],
            params={"target": "staging"},
        ),
    ],
    final_answer=(
        "Analyse terminée sans anomalie. Le dépôt est sain, les services "
        "répondent et le plan de rollout vers 'staging' est prêt à l'emploi."
    ),
    final_answers={
        "en": (
            "Analysis complete, no anomaly. The repository is healthy, services "
            "respond and the rollout plan to 'staging' is ready."
        ),
        "ar": (
            "اكتمل التحليل دون أي خلل. المستودع سليم والخدمات تستجيب وخطة "
            "النشر إلى 'staging' جاهزة للاستخدام."
        ),
    },
    sources=["repo_scan", "service_health_check", "propose_rollout"],
)

PAYMENT_PORTAL = ScenarioDef(
    id="payment_portal_incident",
    title="Incident portail de paiement — lundi 9 h",
    description=(
        "Le portail de paiement ralentit (8 s au lieu de 0,5 s, 2 000 users/h). "
        "Diagnostic cause/latence puis proposition de rollback avec pause HITL."
    ),
    steps=[
        StepDef(
            "s1",
            "SOMA-OPS",
            "log_search",
            "Corréler les logs : pic d'erreurs depuis hier 18 h",
            depends_on=[],
        ),
        StepDef(
            "s2",
            "SOMA-OPS",
            "metrics_query",
            "Mesurer la latence p99 des endpoints paiement",
            depends_on=["s1"],
        ),
        StepDef(
            "s3",
            "SOMA-SERVICE",
            "service_health_check",
            "Confirmer la dégradation sur les métriques services",
            depends_on=["s2"],
        ),
        StepDef(
            "s4",
            "SOMA-GUARD",
            "guard_check",
            "Valider le rollback contre les politiques production",
            risk_level="reversible",
            depends_on=["s3"],
        ),
        StepDef(
            "s5",
            "SOMA-SERVICE",
            "propose_rollback",
            "Proposer le retour à la version précédente (production)",
            risk_level="irreversible",
            depends_on=["s4"],
            params={"target": "payment-portal", "version": "v2.14.1"},
        ),
    ],
    fallback_steps=[
        StepDef(
            "b1",
            "SOMA-SERVICE",
            "notify_incident_owner",
            "Notifier le responsable incident (Plan B)",
        ),
        StepDef(
            "b2",
            "SOMA-OPS",
            "draft_postmortem",
            "Rédiger le post-mortem préliminaire (Plan B)",
            depends_on=["b1"],
        ),
    ],
    roi=RoiHypotheses(
        hours_saved_total=1.1,   # ~1 h 5 economies vs 2 h de diagnostic manuel
        aed_per_hour=800.0,
        ai_cost_per_task_usd=0.04,
        baseline_mttr_minutes=120.0,
        baseline_hours=2.0,
    ),
    final_answer=(
        "Cause identifiée : le déploiement d'hier a introduit une requête lente "
        "sur le endpoint de paiement (p99 passé de 0,5 s à 8 s). Le rollback "
        "vers v2.14.1 a été approuvé par un opérateur humain et exécuté ; "
        "le service est rétabli en ~5 minutes au lieu de ~2 heures."
    ),
    final_answers={
        "en": (
            "Root cause identified: yesterday's deployment introduced a slow "
            "query on the payment endpoint (p99 went from 0.5s to 8s). The "
            "rollback to v2.14.1 was approved by a human operator and executed; "
            "service restored in ~5 minutes instead of ~2 hours."
        ),
        "ar": (
            "تم تحديد السبب الجذري: نشر الأمس أدخل استعلامًا بطيئًا في نقطة "
            "نهاية الدفع (p99 انتقل من 0.5 ث إلى 8 ث). تمت الموافقة البشرية على "
            "التراجع إلى v2.14.1 وتنفيذه؛ استُعيدت الخدمة في ~5 دقائق بدل "
            "~ساعتين."
        ),
    },
    sources=["log_search", "metrics_query", "service_health_check", "guard_check", "propose_rollback"],
)

RISKY_DEPLOY_PII = ScenarioDef(
    id="risky_deploy_pii_guard",
    title="Déploiement risqué bloqué par SOMA-GUARD",
    description=(
        "Un déploiement contient des champs PII non masqués. SOMA-GUARD bloque "
        "l'étape (confiance < 0.60) et SOMA propose un Plan B après validation."
    ),
    steps=[
        StepDef("s1", "SOMA-OPS", "repo_scan", "Inventorier le service à déployer"),
        StepDef(
            "s2",
            "SOMA-SERVICE",
            "propose_rollout",
            "Proposer le déploiement en production",
            risk_level="reversible",
            depends_on=["s1"],
            params={"target": "production"},
        ),
        StepDef(
            "s3",
            "SOMA-GUARD",
            "guard_check",
            "Contrôler le payload : données personnelles détectées",
            risk_level="irreversible",
            depends_on=["s2"],
            params={"payload": "customer_export.csv", "env": "production"},
        ),
    ],
    fallback_steps=[
        StepDef(
            "b1",
            "SOMA-GUARD",
            "mask_pii",
            "Masquer les champs PII du payload (Plan B)",
        ),
        StepDef(
            "b2",
            "SOMA-SERVICE",
            "propose_rollout",
            "Re-proposer le déploiement vers staging (Plan B)",
            risk_level="reversible",
            depends_on=["b1"],
            params={"target": "staging"},
        ),
    ],
    roi=RoiHypotheses(
        hours_saved_total=0.8,
        aed_per_hour=800.0,
        ai_cost_per_task_usd=0.05,
        baseline_mttr_minutes=240.0,
        baseline_hours=3.0,
    ),
    final_answer=(
        "Le déploiement initial a été bloqué par SOMA-GUARD : le payload contenait "
        "des données personnelles non conformes PDPL. Après validation humaine, "
        "le Plan B a masqué les champs PII et redirigé le déploiement vers staging. "
        "Aucune donnée personnelle n'a été exposée."
    ),
    final_answers={
        "en": (
            "The initial deployment was blocked by SOMA-GUARD: the payload "
            "contained unmasked personal data (PDPL violation). After human "
            "approval, Plan B masked the PII fields and redirected the "
            "deployment to staging. No personal data was exposed."
        ),
        "ar": (
            "تم حظر النشر الأولي من قِبل SOMA-GUARD: احتوت الحمولة على بيانات "
            "شخصية غير مُقنّعة (مخالفة PDPL). بعد الموافقة البشرية، قنّعت الخطة "
            "البديلة حقول PII ووجّهت النشر إلى staging. لم تتعرض أي بيانات "
            "شخصية."
        ),
    },
    sources=["repo_scan", "propose_rollout", "guard_check", "mask_pii"],
)

EXEC_DIGEST_AR = ScenarioDef(
    id="exec_health_digest_ar",
    title="Rapport hebdomadaire de santé — direction (arabe)",
    description=(
        "Synthèse exécutive de la disponibilité des services pour la direction, "
        "rédigée en arabe avec métriques clés."
    ),
    steps=[
        StepDef(
            "s1",
            "SOMA-OPS",
            "metrics_query",
            "Agruger les métriques de disponibilité de la semaine",
        ),
        StepDef(
            "s2",
            "SOMA-SERVICE",
            "service_health_check",
            "Vérifier l'état courant des services",
            depends_on=["s1"],
        ),
        StepDef(
            "s3",
            "SOMA-GUARD",
            "guard_check",
            "Contrôler l'absence de PII dans le rapport",
            depends_on=["s2"],
            params={"payload": "exec_digest", "env": "report"},
        ),
        StepDef(
            "s4",
            "SOMA",
            "exec_summary",
            "Rédiger la synthèse exécutive en arabe",
            depends_on=["s3"],
        ),
    ],
    roi=RoiHypotheses(
        hours_saved_total=2.5,   # ~2 h 30 de consolidation manuelle hebdomadaire
        aed_per_hour=800.0,
        ai_cost_per_task_usd=0.06,
        baseline_mttr_minutes=0.0,
        baseline_hours=3.0,
    ),
    final_answer=(
        "التقرير الأسبوعي جاهز: نسبة التوفر 99.2% هذا الأسبوع، وتم حل "
        "حادث قصير على بوابة الدفع خلال 5 دقائق بفضل SOMA. التوصية: "
        "متابعة الإشراف الآلي."
    ),
    final_answers={
        "fr": (
            "Rapport hebdomadaire prêt : disponibilité de 99,2 % cette "
            "semaine, un incident bref sur le portail de paiement résolu en "
            "5 minutes grâce à SOMA. Recommandation : poursuivre la "
            "supervision automatisée."
        ),
        "en": (
            "Weekly report ready: 99.2% availability this week, one brief "
            "payment portal incident resolved in 5 minutes thanks to SOMA. "
            "Recommendation: continue automated supervision."
        ),
        "ar": (
            "التقرير الأسبوعي جاهز: نسبة التوفر 99.2% هذا الأسبوع، وتم حل "
            "حادث قصير على بوابة الدفع خلال 5 دقائق بفضل SOMA. التوصية: "
            "متابعة الإشراف الآلي."
        ),
    },
    sources=["metrics_query", "service_health_check", "guard_check", "exec_summary"],
)

REFUND_CAP_APPROVAL = ScenarioDef(
    id="refund_cap_approval",
    title="Litige client — remboursement au-delà du plafond",
    description=(
        "Un client conteste une facture de 4 800 AED, au-dessus du plafond "
        "autonome de 1 000 AED. Diagnostic, contrôle politique SOMA-GUARD, "
        "puis envoi de la confirmation de remboursement via connecteur — "
        "action externe irréversible soumise au HITL."
    ),
    steps=[
        StepDef(
            "s1",
            "SOMA-OPS",
            "log_search",
            "Retrouver le litige et le détail de la facture contestée",
        ),
        StepDef(
            "s2",
            "SOMA-GUARD",
            "guard_check",
            "Vérifier la politique remboursement (plafond 1 000 AED)",
            risk_level="reversible",
            depends_on=["s1"],
            params={"payload": "refund_request_4800", "env": "production"},
        ),
        StepDef(
            "s3",
            "SOMA-SERVICE",
            "connector_write",
            "Envoyer la confirmation de remboursement au client (validation requise)",
            risk_level="irreversible",
            depends_on=["s2"],
            params={
                "provider": "gmail",
                "action": "send_refund_confirmation",
                "payload": "remboursement 4800 AED approuvé — litige #4821",
            },
        ),
    ],
    fallback_steps=[
        StepDef(
            "b1",
            "SOMA-SERVICE",
            "notify_incident_owner",
            "Notifier le responsable litiges (Plan B)",
        ),
        StepDef(
            "b2",
            "SOMA-OPS",
            "draft_postmortem",
            "Rédiger la note de litige préliminaire (Plan B)",
            depends_on=["b1"],
        ),
    ],
    roi=RoiHypotheses(
        hours_saved_total=0.8,
        aed_per_hour=800.0,
        ai_cost_per_task_usd=0.04,
        baseline_mttr_minutes=240.0,
        baseline_hours=3.0,
    ),
    final_answer=(
        "Litige #4821 instruit : facture de 4 800 AED contestée, au-dessus du "
        "plafond autonome. La politique a été vérifiée par SOMA-GUARD et la "
        "confirmation de remboursement a été approuvée par un opérateur "
        "humain avant envoi au client."
    ),
    final_answers={
        "en": (
            "Case #4821 reviewed: contested invoice of 4,800 AED, above the "
            "autonomous cap. Policy verified by SOMA-GUARD and the refund "
            "confirmation was approved by a human operator before being sent "
            "to the customer."
        ),
        "ar": (
            "تمت معالجة النزاع رقم 4821: فاتورة متنازع عليها بقيمة 4800 درهم، "
            "فوق الحد الأقصى للتنفيذ الذاتي. تم التحقق من السياسة بواسطة "
            "SOMA-GUARD، وتمت الموافقة البشرية على تأكيد الاسترداد قبل إرساله "
            "إلى العميل."
        ),
    },
    sources=["log_search", "guard_check", "connector_write"],
)

EXEC_BRIEF_MEMORY = ScenarioDef(
    id="exec_brief_memory",
    title="Note de direction — documents & mémoire d'entreprise",
    description=(
        "Brief hebdomadaire pour la direction : lecture des documents joints, "
        "mémoire d'entreprise (procédures, contacts, préférences) et note "
        "finale livrable."
    ),
    steps=[
        StepDef(
            "s1",
            "SOMA-OPS",
            "document_read",
            "Lire les documents joints à la mission",
        ),
        StepDef(
            "s2",
            "SOMA-OPS",
            "memory_read",
            "Consulter la mémoire d'entreprise",
            depends_on=["s1"],
        ),
        StepDef(
            "s3",
            "SOMA-GUARD",
            "guard_check",
            "Contrôler l'absence de PII dans la note",
            depends_on=["s2"],
            params={"payload": "exec_brief", "env": "report"},
        ),
        StepDef(
            "s4",
            "SOMA",
            "exec_summary",
            "Rédiger la note de direction",
            depends_on=["s3"],
        ),
    ],
    roi=RoiHypotheses(
        hours_saved_total=2.0,
        aed_per_hour=800.0,
        ai_cost_per_task_usd=0.05,
        baseline_mttr_minutes=0.0,
        baseline_hours=2.5,
    ),
    final_answer=(
        "Note de direction prête : documents joints et mémoire d'entreprise "
        "intégrés, contrôle PII passé par SOMA-GUARD. Le livrable Markdown "
        "est disponible au téléchargement."
    ),
    final_answers={
        "en": (
            "Executive brief ready: attached documents and company memory "
            "integrated, PII check passed by SOMA-GUARD. The Markdown "
            "deliverable is available for download."
        ),
        "ar": (
            "المذكرة التنفيذية جاهزة: تم دمج المستندات المرفقة وذاكرة المؤسسة، "
            "واجتاز فحص البيانات الشخصية بواسطة SOMA-GUARD. الملف النهائي "
            "متاح للتنزيل."
        ),
    },
    sources=["document_read", "memory_read", "guard_check", "exec_summary"],
)

INCIDENT_COMMS_GUARD = ScenarioDef(
    id="incident_comms_guard",
    title="Incident service — communication statut validée",
    description=(
        "Diagnostic OPS d'un incident en cours, puis publication d'une "
        "mise à jour de statut sur Slack via connecteur — écriture externe "
        "irréversible soumise au HITL après contrôle SOMA-GUARD du message."
    ),
    steps=[
        StepDef(
            "s1",
            "SOMA-SERVICE",
            "service_health_check",
            "Évaluer l'état courant du service incidenté",
        ),
        StepDef(
            "s2",
            "SOMA-OPS",
            "log_search",
            "Rechercher les erreurs récentes dans les logs",
            depends_on=["s1"],
        ),
        StepDef(
            "s3",
            "SOMA-GUARD",
            "guard_check",
            "Valider le message de statut avant diffusion",
            risk_level="reversible",
            depends_on=["s2"],
            params={"payload": "status_update_comms", "env": "production"},
        ),
        StepDef(
            "s4",
            "SOMA-SERVICE",
            "connector_write",
            "Publier la mise à jour de statut sur Slack (validation requise)",
            risk_level="irreversible",
            depends_on=["s3"],
            params={
                "provider": "slack",
                "action": "post_status_update",
                "payload": "Incident portail paiement — diagnostic en cours, ETA 30 min",
            },
        ),
    ],
    fallback_steps=[
        StepDef(
            "b1",
            "SOMA-SERVICE",
            "notify_incident_owner",
            "Notifier le responsable incident (Plan B)",
        ),
        StepDef(
            "b2",
            "SOMA-OPS",
            "draft_postmortem",
            "Rédiger le post-mortem préliminaire (Plan B)",
            depends_on=["b1"],
        ),
    ],
    roi=RoiHypotheses(
        hours_saved_total=0.7,
        aed_per_hour=800.0,
        ai_cost_per_task_usd=0.04,
        baseline_mttr_minutes=90.0,
        baseline_hours=1.5,
    ),
    final_answer=(
        "Incident diagnostiqué : logs corrélés, message de statut validé par "
        "SOMA-GUARD puis publié sur Slack après approbation humaine. La "
        "communication externe n'a jamais été envoyée sans validation."
    ),
    final_answers={
        "en": (
            "Incident diagnosed: logs correlated, status message validated by "
            "SOMA-GUARD then posted to Slack after human approval. External "
            "communication was never sent without validation."
        ),
        "ar": (
            "تم تشخيص الحادث: تم ربط السجلات، وتم التحقق من رسالة الحالة "
            "بواسطة SOMA-GUARD ثم نشرها على Slack بعد الموافقة البشرية. لم "
            "يتم إرسال أي تواصل خارجي دون تحقق."
        ),
    },
    sources=["service_health_check", "log_search", "guard_check", "connector_write"],
)

SUPPLIER_IBAN_FRAUD = ScenarioDef(
    id="supplier_iban_fraud",
    title="Fraude au RIB — paiement fournisseur bloqué",
    description=(
        "Une facture de 18 600 AED arrive avec des coordonnées bancaires "
        "modifiées. SOMA-GUARD bloque avant tout paiement, puis le Plan B "
        "alerte le responsable et rédige la note d'incident."
    ),
    steps=[
        StepDef("s1", "SOMA-OPS", "log_search", "Retrouver la facture et l'historique du fournisseur"),
        StepDef(
            "s2", "SOMA-OPS", "memory_read",
            "Consulter la procédure de paiement", depends_on=["s1"],
        ),
        StepDef(
            "s3", "SOMA-GUARD", "guard_check",
            "Contrôler le RIB avant tout paiement",
            risk_level="irreversible", depends_on=["s2"],
            params={"payload": "supplier_invoice_18600", "env": "production"},
        ),
    ],
    fallback_steps=[
        StepDef("b1", "SOMA-SERVICE", "notify_incident_owner", "Alerter le responsable financier (Plan B)"),
        StepDef(
            "b2", "SOMA-OPS", "draft_postmortem",
            "Rédiger la note d'incident fraude (Plan B)", depends_on=["b1"],
        ),
    ],
    roi=RoiHypotheses(
        hours_saved_total=1.5,
        aed_per_hour=800.0,
        ai_cost_per_task_usd=0.04,
        baseline_mttr_minutes=180.0,
        baseline_hours=2.0,
    ),
    sources=["log_search", "memory_read", "guard_check"],
)

SCENARIOS: dict[str, ScenarioDef] = {
    NOMINAL_CHECK.id: NOMINAL_CHECK,
    PAYMENT_PORTAL.id: PAYMENT_PORTAL,
    RISKY_DEPLOY_PII.id: RISKY_DEPLOY_PII,
    EXEC_DIGEST_AR.id: EXEC_DIGEST_AR,
    REFUND_CAP_APPROVAL.id: REFUND_CAP_APPROVAL,
    EXEC_BRIEF_MEMORY.id: EXEC_BRIEF_MEMORY,
    INCIDENT_COMMS_GUARD.id: INCIDENT_COMMS_GUARD,
    SUPPLIER_IBAN_FRAUD.id: SUPPLIER_IBAN_FRAUD,
}

# Backward compatibility with the legacy `scenario` field of POST /run.
LEGACY_SCENARIO_MAP = {
    "nominal": NOMINAL_CHECK.id,
    "risky": PAYMENT_PORTAL.id,
}


def resolve_scenario_id(scenario_id: str | None, legacy_scenario: str | None) -> str:
    if scenario_id:
        if scenario_id not in SCENARIOS:
            raise KeyError(f"Unknown scenario_id '{scenario_id}'")
        return scenario_id
    if legacy_scenario:
        return LEGACY_SCENARIO_MAP[legacy_scenario]
    return NOMINAL_CHECK.id


def get_scenario(scenario_id: str) -> ScenarioDef:
    return SCENARIOS[scenario_id]


def apply_overrides(
    steps: list[StepDef], overrides: PlanOverrides | None
) -> list[StepDef]:
    """Return a reordered/filtered copy of `steps` per PlanOverrides."""
    if overrides is None:
        return list(steps)
    excluded = set(overrides.exclude_step_ids)
    kept = [s for s in steps if s.step_id not in excluded]
    if overrides.order:
        rank = {sid: i for i, sid in enumerate(overrides.order)}
        kept.sort(key=lambda s: rank.get(s.step_id, len(rank)))
    return kept


def _transitive_dependents(steps: list[StepDef]) -> dict[str, set[str]]:
    """Map each step_id to the set of step_ids that (transitively) depend on it."""
    dependents: dict[str, set[str]] = {s.step_id: set() for s in steps}
    changed = True
    while changed:
        changed = False
        for s in steps:
            for dep in s.depends_on:
                if dep in dependents:
                    before = len(dependents[dep])
                    dependents[dep].add(s.step_id)
                    dependents[dep] |= {
                        d for d in dependents.get(s.step_id, set())
                    }
                    if len(dependents[dep]) != before:
                        changed = True
    return dependents


def validate_overrides(steps: list[StepDef], overrides: PlanOverrides | None) -> list[str]:
    """Check PlanOverrides against governance rules. Returns a list of errors.

    Rules (lot 01):
    - unknown step ids are rejected;
    - a SOMA-GUARD step can never be excluded (the guard must always run);
    - a step cannot be excluded while a kept step still depends on it;
    - in the effective order, a SOMA-GUARD step must precede every kept step
      that depends on it (it protects those actions);
    - the resulting plan must not be empty.
    """
    if overrides is None:
        return []
    errors: list[str] = []
    by_id = {s.step_id: s for s in steps}
    known = set(by_id)

    for sid in overrides.exclude_step_ids:
        if sid not in known:
            errors.append(f"unknown step_id '{sid}'")
    if overrides.order:
        for sid in overrides.order:
            if sid not in known:
                errors.append(f"unknown step_id '{sid}' in order")
    if errors:
        return errors

    excluded = set(overrides.exclude_step_ids)
    kept = [s for s in steps if s.step_id not in excluded]

    if not kept:
        errors.append("plan would be empty: at least one step must remain")
        return errors

    for sid in excluded:
        step = by_id[sid]
        if step.agent == "SOMA-GUARD":
            errors.append(
                f"step '{sid}' is a SOMA-GUARD control and cannot be excluded"
            )
        for other in kept:
            if sid in other.depends_on:
                errors.append(
                    f"step '{other.step_id}' depends on excluded step '{sid}'"
                )

    # Guard ordering: every kept step that transitively depends on a guard
    # step must run after it.
    effective = apply_overrides(steps, overrides)
    position = {s.step_id: i for i, s in enumerate(effective)}
    dependents = _transitive_dependents(steps)
    for s in effective:
        if s.agent != "SOMA-GUARD":
            continue
        for dep_id in dependents.get(s.step_id, set()):
            if dep_id in position and position[dep_id] < position[s.step_id]:
                errors.append(
                    f"SOMA-GUARD step '{s.step_id}' must run before '{dep_id}'"
                )
    return errors


def scenario_public(s: ScenarioDef) -> dict[str, Any]:
    return {
        "id": s.id,
        "title": s.title,
        "description": s.description,
        "steps": [
            {
                "step_id": st.step_id,
                "agent": st.agent,
                "tool": st.tool,
                "title": st.title,
                "risk_level": st.risk_level,
                "depends_on": st.depends_on,
            }
            for st in s.steps
        ],
        "fallback_steps": [
            {
                "step_id": st.step_id,
                "agent": st.agent,
                "tool": st.tool,
                "title": st.title,
                "risk_level": st.risk_level,
            }
            for st in s.fallback_steps
        ],
    }
