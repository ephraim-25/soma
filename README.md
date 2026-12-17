# SOMA — Create AI Agents Championship

Monorepo pour la plateforme SOMA : un backend FastAPI autonome et un frontend
Next.js isolés au runtime, reliés par un contrat SSE partagé.

## Structure

```
soma-platform/
├── contracts/events.schema.json   # Contrat SSE partagé (JSON Schema)
├── backend/                       # FastAPI — Python uniquement
└── frontend/                      # Next.js App Router + TypeScript
```

## Démarrage local

### Backend (requis)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate              # Windows (source .venv/bin/activate sinon)
pip install -r requirements.txt
copy .env.example .env              # optionnel
uvicorn app.main:app --reload --port 8000
```

Endpoints : `GET /health`, `GET /scenarios`, `POST /run` (SSE), `POST /approve` (SSE).
Quatre scénarios métier : `nominal_check`, `payment_portal_incident` (HITL
action/irréversible), `risky_deploy_pii_guard` (blocage SOMA-GUARD + Plan B),
`exec_health_digest_ar` (synthèse arabe). Les anciens `scenario: "nominal"|
"risky"` restent supportés via un mapping de compatibilité.

### Frontend

```bash
cd frontend
npm install
copy .env.example .env.local        # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev                         # http://localhost:3000
```

La console ping `GET /health` au montage pour réveiller un backend free-tier,
affiche le flux `plan → tool_call/tool_result → hitl_required → final_answer`,
et soumet les décisions HITL via `POST /approve`.
