"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

export type Lang = "fr" | "en" | "ar";
export type Theme = "light" | "dark";

const DICT = {
  fr: {
    subtitle: "Système d'orchestration multi-agents — console supervisée",
    backendReady: "Prêt",
    backendWaking: "Réveil serveur...",
    backendDown: "Backend injoignable",
    agentsTitle: "Équipe d'agents",
    agentOps: "Opérations techniques",
    agentService: "Continuité de service",
    agentGuard: "Sécurité & conformité",
    scenario: "Scénario",
    promptPlaceholder: "Décrivez la tâche à exécuter…",
    run: "Lancer",
    running: "En cours",
    empty: "Aucun run. Choisissez un scénario métier et lancez une exécution.",
    plan: "Plan",
    planB: "Plan B",
    version: "v",
    stepsDone: "traitées",
    pendingStatus: "en attente",
    runningStatus: "en cours",
    awaitingStatus: "attente validation",
    doneStatus: "terminé",
    blockedStatus: "bloqué",
    rejectedStatus: "rejeté",
    failedStatus: "échoué",
    hitlApproval: "Approbation requise",
    hitlBlocked: "Étape bloquée",
    hitlLowConf: "Confiance faible",
    reversible: "réversible",
    notReversible: "non réversible",
    rollback: "rollback",
    guardPrefix: "SOMA-GUARD",
    whyScore: "Pourquoi ce score ?",
    commentPlaceholder: "Commentaire / modification (optionnel)…",
    approve: "Approuver",
    modify: "Modifier",
    reject: "Rejeter",
    keysHint: "A approuver · M modifier · R rejeter",
    approved: "Approuvé",
    rejected: "Rejeté",
    finalAnswer: "Décision finale",
    sources: "Sources",
    auditTrail: "Audit trail chaîné",
    entries: "entrées",
    exportJson: "Export JSON",
    exportPdf: "Export PDF",
    roiTasks: "tâches",
    roiHours: "économisées",
    roiAed: "AED économisés",
    roiMttr: "MTTR",
    roiAiCost: "coût IA",
    roiBaseline: "sans SOMA vs avec SOMA",
    humanGate: "décision humaine",
    riskRead: "lecture",
    riskReversible: "réversible",
    riskIrreversible: "irréversible",
    confidenceBlocked: "bloqué",
    confidenceRejected: "rejeté",
    runningEllipsis: "…",
    errorPrefix: "Erreur",
    navMissions: "Missions",
    navValidations: "Validations",
    navAudit: "Audit",
    pendingCount: "en attente",
    modifyPlan: "Modifier le plan",
    planEditableHint: "Cochez pour inclure, réordonnez avec les flèches. Envoyé au lancement.",
    excludeStep: "Exclure cette étape",
    moveUp: "Monter",
    moveDown: "Descendre",
    replay: "Rejouer",
    replaySame: "Rejouer le même scénario",
    roiEstimate: "estimation",
    irreversibleLock: "Action irréversible",
    autoReversible: "Exécuté automatiquement · action réversible",
    planSteps: "étapes",
    toolFailed: "Échec",
    guardLocked: "SOMA-GUARD — étape de contrôle non modifiable",
    actionParams: "Paramètres de l'action (JSON optionnel)",
    paramsInvalidJson: "JSON invalide — objet attendu, ex. {\"target\": \"v2.14.1\"}",
    clarifyTitle: "SOMA a besoin d'une précision",
    cannotDoTitle: "Demande hors périmètre",
    missingLabel: "Manquant",
    freeMission: "Mission libre (agent IA)",
    noMissions: "Aucune mission pour le moment.",
    documents: "Documents",
    uploadDoc: "Déposer",
    attachDoc: "Joindre",
    noDocuments: "Aucun document déposé.",
    deleteDoc: "Supprimer",
    tabLogin: "Connexion",
    tabRegister: "Créer un compte",
    orgName: "Organisation",
    fullName: "Nom complet",
    email: "E-mail",
    password: "Mot de passe",
    signIn: "Se connecter",
    createAccount: "Créer le compte",
    signOut: "Déconnexion",
    authInvalid: "E-mail ou mot de passe incorrect",
    authRequired: "Connectez-vous pour accéder à la console",
    loggedInAs: "Connecté en tant que",
  },
  en: {
    subtitle: "Multi-agent orchestration system — supervised console",
    backendReady: "Ready",
    backendWaking: "Waking server...",
    backendDown: "Backend unreachable",
    agentsTitle: "Agent team",
    agentOps: "Technical operations",
    agentService: "Service continuity",
    agentGuard: "Security & compliance",
    scenario: "Scenario",
    promptPlaceholder: "Describe the task to run…",
    run: "Run",
    running: "Running",
    empty: "No run yet. Pick a business scenario and launch one.",
    plan: "Plan",
    planB: "Plan B",
    version: "v",
    stepsDone: "done",
    pendingStatus: "pending",
    runningStatus: "running",
    awaitingStatus: "awaiting approval",
    doneStatus: "done",
    blockedStatus: "blocked",
    rejectedStatus: "rejected",
    failedStatus: "failed",
    hitlApproval: "Approval required",
    hitlBlocked: "Step blocked",
    hitlLowConf: "Low confidence",
    reversible: "reversible",
    notReversible: "not reversible",
    rollback: "rollback",
    guardPrefix: "SOMA-GUARD",
    whyScore: "Why this score?",
    commentPlaceholder: "Comment / modification (optional)…",
    approve: "Approve",
    modify: "Modify",
    reject: "Reject",
    keysHint: "A approve · M modify · R reject",
    approved: "Approved",
    rejected: "Rejected",
    finalAnswer: "Final answer",
    sources: "Sources",
    auditTrail: "Chained audit trail",
    entries: "entries",
    exportJson: "Export JSON",
    exportPdf: "Export PDF",
    roiTasks: "tasks",
    roiHours: "hours saved",
    roiAed: "AED saved",
    roiMttr: "MTTR",
    roiAiCost: "AI cost",
    roiBaseline: "without SOMA vs with SOMA",
    humanGate: "human decision",
    riskRead: "read",
    riskReversible: "reversible",
    riskIrreversible: "irreversible",
    confidenceBlocked: "blocked",
    confidenceRejected: "rejected",
    runningEllipsis: "…",
    errorPrefix: "Error",
    navMissions: "Missions",
    navValidations: "Approvals",
    navAudit: "Audit",
    pendingCount: "pending",
    modifyPlan: "Edit plan",
    planEditableHint: "Check to include, reorder with arrows. Sent at launch.",
    excludeStep: "Exclude this step",
    moveUp: "Move up",
    moveDown: "Move down",
    replay: "Replay",
    replaySame: "Replay the same scenario",
    roiEstimate: "estimate",
    irreversibleLock: "Irreversible action",
    autoReversible: "Executed automatically · reversible action",
    planSteps: "steps",
    toolFailed: "Failed",
    guardLocked: "SOMA-GUARD — non-editable control step",
    actionParams: "Action parameters (optional JSON)",
    paramsInvalidJson: "Invalid JSON — expected an object, e.g. {\"target\": \"v2.14.1\"}",
    clarifyTitle: "SOMA needs a clarification",
    cannotDoTitle: "Request out of scope",
    missingLabel: "Missing",
    freeMission: "Free mission (AI agent)",
    noMissions: "No missions yet.",
    documents: "Documents",
    uploadDoc: "Upload",
    attachDoc: "Attach",
    noDocuments: "No documents uploaded.",
    deleteDoc: "Delete",
    tabLogin: "Sign in",
    tabRegister: "Create account",
    orgName: "Organization",
    fullName: "Full name",
    email: "Email",
    password: "Password",
    signIn: "Sign in",
    createAccount: "Create account",
    signOut: "Sign out",
    authInvalid: "Incorrect email or password",
    authRequired: "Sign in to access the console",
    loggedInAs: "Signed in as",
  },
  ar: {
    subtitle: "نظام تنسيق متعددة الوكلاء — وحدة تحكم مُشرفة",
    backendReady: "جاهز",
    backendWaking: "جارٍ إيقاظ الخادم...",
    backendDown: "الخادم غير متاح",
    agentsTitle: "فريق الوكلاء",
    agentOps: "العمليات التقنية",
    agentService: "استمرارية الخدمة",
    agentGuard: "الأمان والامتثال",
    scenario: "السيناريو",
    promptPlaceholder: "صف المهمة المطلوب تنفيذها…",
    run: "تشغيل",
    running: "قيد التنفيذ",
    empty: "لا يوجد تشغيل بعد. اختر سيناريو تجاريًا وابدأ التنفيذ.",
    plan: "الخطة",
    planB: "الخطة البديلة",
    version: "إصدار",
    stepsDone: "مكتملة",
    pendingStatus: "قيد الانتظار",
    runningStatus: "قيد التنفيذ",
    awaitingStatus: "بانتظار الموافقة",
    doneStatus: "مكتمل",
    blockedStatus: "محظور",
    rejectedStatus: "مرفوض",
    failedStatus: "فشل",
    hitlApproval: "مطلوب موافقة",
    hitlBlocked: "خطوة محظورة",
    hitlLowConf: "ثقة منخفضة",
    reversible: "قابل للتراجع",
    notReversible: "غير قابل للتراجع",
    rollback: "تراجع",
    guardPrefix: "SOMA-GUARD",
    whyScore: "لماذا هذه النتيجة؟",
    commentPlaceholder: "تعليق / تعديل (اختياري)…",
    approve: "موافقة",
    modify: "تعديل",
    reject: "رفض",
    keysHint: "A موافقة · M تعديل · R رفض",
    approved: "تمت الموافقة",
    rejected: "مرفوض",
    finalAnswer: "القرار النهائي",
    sources: "المصادر",
    auditTrail: "سجل التدقيق المتسلسل",
    entries: "إدخالات",
    exportJson: "تصدير JSON",
    exportPdf: "تصدير PDF",
    roiTasks: "مهام",
    roiHours: "ساعات موفّرة",
    roiAed: "درهم موفّر",
    roiMttr: "متوسط الاستجابة",
    roiAiCost: "تكلفة الذكاء الاصطناعي",
    roiBaseline: "بدون SOMA مقابل مع SOMA",
    humanGate: "قرار بشري",
    riskRead: "قراءة",
    riskReversible: "قابل للتراجع",
    riskIrreversible: "غير قابل للتراجع",
    confidenceBlocked: "محظور",
    confidenceRejected: "مرفوض",
    runningEllipsis: "…",
    errorPrefix: "خطأ",
    navMissions: "المهام",
    navValidations: "الموافقات",
    navAudit: "التدقيق",
    pendingCount: "قيد الانتظار",
    modifyPlan: "تعديل الخطة",
    planEditableHint: "حدد للتضمين، وأعد الترتيب بالأسهم. يُرسل عند الإطلاق.",
    excludeStep: "استبعاد هذه الخطوة",
    moveUp: "تحريك لأعلى",
    moveDown: "تحريك لأسفل",
    replay: "إعادة التشغيل",
    replaySame: "إعادة نفس السيناريو",
    roiEstimate: "تقدير",
    irreversibleLock: "إجراء غير قابل للتراجع",
    autoReversible: "نُفِّذ تلقائيًا · إجراء قابل للتراجع",
    planSteps: "خطوات",
    toolFailed: "فشل",
    guardLocked: "SOMA-GUARD — خطوة مراقبة غير قابلة للتعديل",
    actionParams: "معاملات الإجراء (JSON اختياري)",
    paramsInvalidJson: "JSON غير صالح — يُتوقع كائن، مثال {\"target\": \"v2.14.1\"}",
    clarifyTitle: "يحتاج SOMA إلى توضيح",
    cannotDoTitle: "طلب خارج النطاق",
    missingLabel: "ناقص",
    freeMission: "مهمة حرة (وكيل الذكاء الاصطناعي)",
    noMissions: "لا توجد مهام بعد.",
    documents: "المستندات",
    uploadDoc: "رفع",
    attachDoc: "إرفاق",
    noDocuments: "لا توجد مستندات مرفوعة.",
    deleteDoc: "حذف",
    tabLogin: "تسجيل الدخول",
    tabRegister: "إنشاء حساب",
    orgName: "المؤسسة",
    fullName: "الاسم الكامل",
    email: "البريد الإلكتروني",
    password: "كلمة المرور",
    signIn: "دخول",
    createAccount: "إنشاء الحساب",
    signOut: "تسجيل الخروج",
    authInvalid: "البريد الإلكتروني أو كلمة المرور غير صحيحة",
    authRequired: "سجّل الدخول للوصول إلى وحدة التحكم",
    loggedInAs: "مسجّل الدخول باسم",
  },
} as const;

export type DictKey = keyof (typeof DICT)["fr"];

/** UI-side translations for known scenario ids (fallback = backend strings). */
export const SCENARIO_I18N: Record<
  string,
  Record<Lang, { title: string; description: string }>
> = {
  nominal_check: {
    fr: { title: "Contrôle nominal de santé", description: "Run nominal : inventaire, santé des services, proposition de rollout." },
    en: { title: "Nominal health check", description: "Nominal run: inventory, service health, rollout proposal." },
    ar: { title: "فحص صحي اسمي", description: "تشغيل اسمي: جرد، صحة الخدمات، اقتراح النشر." },
  },
  payment_portal_incident: {
    fr: { title: "Incident portail de paiement — lundi 9 h", description: "Le portail ralentit (8 s au lieu de 0,5 s). Diagnostic puis rollback avec validation humaine." },
    en: { title: "Payment portal incident — Monday 9am", description: "Portal slowdown (8s vs 0.5s). Diagnosis then rollback with human approval." },
    ar: { title: "حادث بوابة الدفع — الاثنين 9 صباحًا", description: "بطء البوابة (8 ثوانٍ بدل 0.5). تشخيص ثم تراجع مع موافقة بشرية." },
  },
  risky_deploy_pii_guard: {
    fr: { title: "Déploiement risqué bloqué par SOMA-GUARD", description: "PII non masquées détectées : blocage automatique puis Plan B validé par un humain." },
    en: { title: "Risky deploy blocked by SOMA-GUARD", description: "Unmasked PII detected: automatic block, then human-approved Plan B." },
    ar: { title: "نشر محفوف بالمخاطر يحظره SOMA-GUARD", description: "تم اكتشاف بيانات شخصية غير مقنّعة: حظر تلقائي ثم خطة بديلة بموافقة بشرية." },
  },
  exec_health_digest_ar: {
    fr: { title: "Rapport hebdomadaire de santé — direction (arabe)", description: "Synthèse exécutive de la disponibilité des services pour la direction, en arabe." },
    en: { title: "Weekly health digest — exec (Arabic)", description: "Executive availability summary for leadership, in Arabic." },
    ar: { title: "التقرير الأسبوعي لصحة الخدمات — للإدارة (عربي)", description: "ملخص تنفيذي لتوافر الخدمات للإدارة باللغة العربية." },
  },
};

type I18nContextValue = {
  lang: Lang;
  setLang: (l: Lang) => void;
  theme: Theme;
  setTheme: (t: Theme) => void;
  t: (key: DictKey) => string;
  dir: "ltr" | "rtl";
};

const I18nContext = createContext<I18nContextValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>("fr");
  const [theme, setThemeState] = useState<Theme>("light");

  useEffect(() => {
    const savedLang = (localStorage.getItem("soma-lang") as Lang) || "fr";
    const savedTheme = (localStorage.getItem("soma-theme") as Theme) || "light";
    setLangState(savedLang);
    setThemeState(savedTheme);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = theme;
    root.lang = lang;
    root.dir = lang === "ar" ? "rtl" : "ltr";
    localStorage.setItem("soma-theme", theme);
  }, [theme, lang]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    localStorage.setItem("soma-lang", l);
  }, []);
  const setTheme = useCallback((t: Theme) => {
    setThemeState(t);
    localStorage.setItem("soma-theme", t);
  }, []);

  const t = useCallback((key: DictKey) => DICT[lang][key] ?? DICT.fr[key], [lang]);

  return (
    <I18nContext.Provider
      value={{ lang, setLang, theme, setTheme, t, dir: lang === "ar" ? "rtl" : "ltr" }}
    >
      {children}
    </I18nContext.Provider>
  );
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n must be used inside <I18nProvider>");
  return ctx;
}
