# SOMA Backend

Backend Python autonome (FastAPI) pour SOMA — Create AI Agents Championship.
Aucune dépendance Node/frontend au runtime.

## Lancement local

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
copy .env.example .env          # optionnel, les défauts suffisent
uvicorn app.main:app --reload --port 8000
```

## Endpoints

| Méthode | Route        | Description                                                                 |
| ------- | ------------ | --------------------------------------------------------------------------- |
| `GET`   | `/health`    | Sonde légère wake-up / keep-alive (**publique**)                            |
| `POST`  | `/auth/register` | Crée une organisation + compte admin, pose le cookie de session         |
| `POST`  | `/auth/login`    | Connecte un utilisateur (cookie `soma_session`)                          |
| `POST`  | `/auth/logout`   | Invalide la session                                                     |
| `GET`   | `/auth/me`       | Utilisateur courant                                                     |
| `POST`  | `/auth/members`  | Ajoute un membre (admin uniquement)                                     |
| `GET`   | `/scenarios` | Scénarios métier rejouables (F06) + mapping legacy `nominal`/`risky` (auth) |
| `POST`  | `/run`       | Démarre un run, stream SSE — auth + rate limit par organisation           |
| `POST`  | `/approve`   | Reprend/annule un run HITL — **admin/manager uniquement**, jeton à usage unique |
| `GET`   | `/audit/{run_id}`        | Journal d'audit chaîné (isolé par organisation)                      |
| `GET`   | `/audit/{run_id}/verify` | Vérification de la chaîne SHA-256                                     |

Toutes les routes sauf `/health` et `/auth/*` exigent le cookie de session.

### Comptes & données (lot 03)

- **PostgreSQL** via `DATABASE_URL` (`postgresql+psycopg://…`, Neon/Supabase/
  auto-hébergé) ; `sqlite:///./soma.db` par défaut pour la démo locale.
- Tables : `organizations`, `users` (rôles `admin`/`manager`/`employee`),
  `auth_sessions`, `missions` (état durable des runs), `approvals`
  (jetons HITL **distincts du run_id, à usage unique, expirables**),
  `audit_entries` (**ajout seul**), `org_usage` (coût IA mensuel).
- **Rôles** : seuls `admin` et `manager` peuvent approuver ; `employee`
  reçoit 403. Le validateur est enregistré dans l'audit
  (`human_decision.validator` = nom + e-mail + rôle).
- **Isolation** : chaque ligne porte `org_id` ; les routes `/audit/*` et
  `/approve` vérifient l'appartenance (404 inter-organisation).
- **Quotas** : `RATE_LIMIT_PER_MINUTE` par organisation sur `/run`+`/approve`,
  `LLM_MONTHLY_COST_CAP_USD` plafond de coût IA réel par entreprise.

### Scénarios (F06)

- `nominal_check` — contrôle nominal, aucun HITL (alias legacy `scenario:"nominal"`)
- `payment_portal_incident` — portail de paiement lent : diagnostic → rollback
  production avec pause HITL `kind:"action"` / `risk_level:"irreversible"`
  (alias legacy `scenario:"risky"`)
- `risky_deploy_pii_guard` — SOMA-GUARD bloque un déploiement PII
  (confiance < 0.60) puis Plan B après validation humaine
- `exec_health_digest_ar` — rapport hebdomadaire de santé en arabe

### Gouvernance (F01/F04)

- Confiance `< 0.60` → étape bloquée + HITL `confirm` (Plan B)
- `0.60 ≤ confiance < 0.80` → HITL `confirm`
- `requires_approval` ou `risk_level="irreversible"` → HITL `action`
- `≥ 0.80` → exécution automatique

### Plan & audit (F02/F03)

- `plan` : étapes structurées (`step_id`, `agent`, `tool`, `title`,
  `risk_level`, `depends_on`, `status`), éditable via `plan_overrides`
  (`exclude_step_ids`, `order`) et re-planifiable (`replan: true`, Plan B).
- `audit_trail` : entrées chaînées SHA-256 (`prev_hash`, `hash`, `GENESIS`
  pour l'index 0) avec décision humaine, rationale, evidence, confiance.
- `roi_metrics` : heures/AED économisés, MTTR, coût IA, comparaison baseline —
  présent dans `tool_result`, `hitl_required` et `final_answer`.

### Exemple

```bash
curl -c cookies.txt -X POST http://localhost:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"org_name":"Demo","name":"Admin","email":"a@b.co","password":"password123"}'

curl -b cookies.txt -N -X POST http://localhost:8000/run \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Portail de paiement lent", "scenario_id": "payment_portal_incident"}'
```

```bash
curl -N -X POST http://localhost:8000/approve \
  -H "Content-Type: application/json" \
  -d '{"approval_id": "<id>", "approved": true, "comment": "ok"}'
```

## Configuration

Voir `.env.example`. `TOOL_MODE=mock` (défaut) utilise des mocks déterministes ;
`TOOL_MODE=live` charge les stubs dans `app/tools/live/`.

Le contrat SSE partagé avec le frontend est dans `../contracts/events.schema.json`.
