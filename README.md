# ResolveIQ — Intelligent IT Ticket Analysis and Resolution Assistant

Built by **Brainy Bunch** for the **HCLTech Future Ready AI Engineer Hackathon**.

ResolveIQ is an AI-powered enterprise IT support assistant combining:
- **Frontend (`frontend/`):** React, Vite, and Tailwind CSS workspace for employees and support analysts (Port `5173`).
- **Application Backend (`backend/`):** Node.js, Express, and SQLite managing tickets, auth, feedback (`FR-06`), filtering (`FR-07`), audit trails (`FR-08`), and MTTR analytics (`FR-09`) (Port `5000`).
- **Python AI Microservice (`app/`, `data/`, `evaluation/`):** FastAPI, LangChain, Groq LLM, Hugging Face `sentence-transformers/all-MiniLM-L6-v2`, and ChromaDB implementing `FR-01`–`FR-05` (Port `8000`).

See [PROJECT_SPEC.md](PROJECT_SPEC.md), [ARCHITECTURE.md](ARCHITECTURE.md), [AI_SERVICE_SPEC.md](AI_SERVICE_SPEC.md), and [docs/API_CONTRACT.md](docs/API_CONTRACT.md) for full specifications.

---

## Part 1 — Web Application Setup (`frontend/` & `backend/`)

Use Node.js 22.13+ (or Node.js 24) and npm. Run in two PowerShell terminals from the repository root (`npm.cmd` on Windows, `npm` on macOS/Linux):

**Backend terminal (`http://127.0.0.1:5000`):**
```powershell
cd backend
Copy-Item .env.example .env
npm.cmd ci
npm.cmd run dev
```

**Frontend terminal (`http://127.0.0.1:5173`):**
```powershell
cd frontend
Copy-Item .env.example .env
npm.cmd ci
npm.cmd run dev
```

Open `http://127.0.0.1:5173` in your browser.
- From `frontend/`, `npm run build` builds `dist/`.
- From `backend/`, `npm.cmd run db:init`, `npm.cmd run db:seed`, and `npm.cmd test` initialize/seed SQLite and run backend tests.

### Web Application Configuration & Health Checks

| Location | Variable | Default |
| --- | --- | --- |
| `frontend/.env` | `API_PROXY_TARGET` | `http://127.0.0.1:5000` |
| `backend/.env` | `HOST` | `127.0.0.1` |
| `backend/.env` | `PORT` | `5000` |
| `backend/.env` | `SQLITE_PATH` | `./data/resolveiq.sqlite` |
| `backend/.env` | `AI_SERVICE_URL` | `http://127.0.0.1:8000` |
| `backend/.env` | `AI_MODE` | `real` |
| `backend/.env` | `AI_TIMEOUT_MS` | `30000` |

- `GET http://127.0.0.1:5000/api/health` — Express liveness
- `GET http://127.0.0.1:5000/api/health/ready` — Express + SQLite readiness

### Provision Demo Accounts (`backend/`)
```powershell
$env:ACCOUNT_EMAIL = 'analyst@example.invalid'
$env:ACCOUNT_DISPLAY_NAME = 'Demo Analyst'
$env:ACCOUNT_ROLE = 'analyst'
$env:ACCOUNT_ASSIGNMENT_GROUP = 'Service desk'
$demoPassword = Read-Host 'Password for demo account' -AsSecureString
$env:ACCOUNT_PASSWORD = [System.Net.NetworkCredential]::new('', $demoPassword).Password
try { npm.cmd run auth:create-user } finally { Remove-Item Env:ACCOUNT_PASSWORD }
```

---

## Part 2 — Python AI Microservice Setup (`app/`, `data/`, `evaluation/`)

### Module Layout
- `app/main.py` — FastAPI app, lifespan warmup, `X-API-Key` auth, `/health`, `/ready`, `/analyze`, `/api/v1/analyze`, `/api/v1/search`, `/api/v1/ingest`
- `app/config.py` — Pydantic Settings (`GROQ_API_KEY`, `GROQ_MODEL`, thresholds, `AI_SERVICE_API_KEY`)
- `app/schemas.py` — Shared Express ↔ FastAPI Pydantic v2 contracts
- `app/taxonomy.py` — 7 categories (`Network`, `Hardware`, `Software`, `Access Management`, `Email`, `Database`, `Security`, plus `Other` fallback) and Business Impact × Urgency priority rules
- `app/dataset_prep.py` — Cleaning, PII/secret redaction, deduplication, and synthetic dataset generation (`data/historical_tickets.json`, `data/evaluation_dataset.json`)
- `app/ingest.py` — Offline LangChain + `sentence-transformers/all-MiniLM-L6-v2` + persistent ChromaDB ingestion CLI
- `app/classifier.py` — `FR-01` LangChain + Groq classifier & calibrated confidence heuristic
- `app/retriever.py` — `FR-02` semantic search, cosine distance conversion, error-code & duplicate ranking
- `app/rag_pipeline.py` — `FR-03` 3-stage RAG workflow (`Retrieval -> Augmentation -> Generation`)
- `app/evidence_validator.py` — `FR-04` citation ID, excerpt accuracy, authorization, relevance & contradiction checks
- `app/confidence.py` — `FR-05` separate confidence heuristics, recommendation suppression & human escalation
- `app/security.py` — Untrusted-content delimiters, sanitization, ChromaDB ACL filters
- `app/pipeline.py` — End-to-end 10-step orchestration

### 1. Create Python 3.11 Virtual Environment & Install Dependencies
From the repository root:
```powershell
uv venv --python 3.11 .venv
.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
```

### 2. Configure AI Service Environment Variables
```powershell
Copy-Item .env.example .env
```
Set your `GROQ_API_KEY` inside `.env` (never commit `.env`). Optional settings:
- `GROQ_MODEL` (default `llama-3.3-70b-versatile`)
- `EMBEDDING_MODEL` (default `sentence-transformers/all-MiniLM-L6-v2`)
- `CHROMA_PERSIST_DIR` (default `./chroma_db`)
- `AI_SERVICE_API_KEY` (optional shared backend auth key via `X-API-Key` or `Authorization: Bearer`)

### 3. Ingest Historical Tickets into ChromaDB (Before Starting FastAPI)
```powershell
.venv\Scripts\python.exe -m app.ingest --input data/historical_tickets.json --persist-dir ./chroma_db --batch-size 32
```

### 4. Start the FastAPI Microservice on Port 8000
```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **Health & Readiness:** `GET http://127.0.0.1:8000/health`, `GET http://127.0.0.1:8000/ready`
- **Analyze Ticket:** `POST http://127.0.0.1:8000/analyze` (alias `POST /api/v1/analyze`)

### 5. Sample `POST /analyze` Request
```json
{
  "ticket_id": "TKT-001",
  "title": "VPN not connecting",
  "description": "VPN stopped working after Windows update",
  "symptoms": ["Error 809"],
  "application": "Company VPN",
  "affected_service": "Network",
  "environment": "Windows 11",
  "business_impact": "Unable to access internal services",
  "access_scope": ["internal-it"]
}
```

### 6. AI Tests & 5-Dimension Evaluation Harness
```powershell
.venv\Scripts\python.exe -m pytest -v
.venv\Scripts\python.exe -m evaluation.evaluate
# With live Groq enabled in .env:
.venv\Scripts\python.exe -m evaluation.evaluate --live-groq
```
See [evaluation/evaluation_report.md](evaluation/evaluation_report.md) and [evaluation/results.json](evaluation/results.json) for observed metrics, and [data/DATASET_NOTES.md](data/DATASET_NOTES.md) for dataset assumptions and limitations.
