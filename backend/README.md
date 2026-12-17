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
| `GET`   | `/health`    | Sonde légère wake-up / keep-alive                                            |
| `GET`   | `/scenarios` | Scénarios métier rejouables (F06) + mapping legacy `nominal`/`risky`         |
| `POST`  | `/run`       | Démarre un run, stream SSE (`plan`, `tool_call`, `tool_result`, `hitl_required`, `final_answer`) |
| `POST`  | `/approve`   | Reprend/annule un run en pause HITL, stream SSE de la suite (`modified_plan` possible) |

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
curl -N -X POST http://localhost:8000/run \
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
