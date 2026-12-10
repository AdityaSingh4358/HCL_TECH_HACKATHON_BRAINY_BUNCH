# HCL_TECH_HACKATHON_BRAINY_BUNCH — ResolveIQ AI Microservice

**HCLTech | Future Ready AI Engineer Hackathon**  
*Intelligent IT Ticket Analysis and Resolution Assistant*

This repository implements the **Python AI Microservice** for **ResolveIQ** (`FR-01`–`FR-05` plus structured audit, search, feedback, and timing support for `FR-06`–`FR-09`). The React + Tailwind frontend and Node.js/Express + SQLite application backend are developed separately and communicate with this service via REST/JSON.

See [AI_SERVICE_SPEC.md](AI_SERVICE_SPEC.md) for the shared API contract, [AGENTS.md](AGENTS.md) for engineering and security rules, and [data/DATASET_NOTES.md](data/DATASET_NOTES.md) for dataset assumptions and preprocessing details.

---

## 1. Repository & Module Structure

```text
.
├── app/
│   ├── main.py                # FastAPI app, lifespan warmup, X-API-Key auth, /health, /ready, /analyze
│   ├── config.py              # Pydantic Settings (GROQ_API_KEY, GROQ_MODEL, thresholds, auth)
│   ├── schemas.py             # Shared Express <-> FastAPI request/response Pydantic v2 contracts
│   ├── taxonomy.py            # 7 IT categories, subcategories, and Impact x Urgency priority rules
│   ├── dataset_prep.py        # Cleaning, PII/secret redaction, deduplication, synthetic dataset generator
│   ├── ingest.py              # Offline LangChain + HuggingFace + ChromaDB batch ingestion CLI
│   ├── classifier.py          # FR-01 LangChain + Groq classifier & calibrated confidence heuristic
│   ├── retriever.py           # FR-02 semantic search, cosine conversion, error-code & duplicate ranking
│   ├── rag_pipeline.py        # FR-03 3-stage RAG workflow (Retrieval -> Augmentation -> Generation)
│   ├── evidence_validator.py  # FR-04 citation ID, excerpt, authorization, relevance & conflict checks
│   ├── confidence.py          # FR-05 separate confidence heuristics, suppression & human escalation
│   ├── security.py            # Untrusted-content delimiters, sanitization, ChromaDB ACL filters
│   ├── pipeline.py            # End-to-end 10-step pipeline orchestration & VectorStoreUnavailableError
│   ├── embeddings.py          # SentenceTransformer wrapper & text builders
│   ├── vector_store.py        # Low-level ChromaDB wrapper & FR-07 metadata filtering
│   ├── duplicate_detector.py  # Similarity ranking helper
│   ├── rag_recommender.py     # Standalone LangChain RAG recommender helper
│   └── validator.py           # Facade delegating to evidence_validator.py and confidence.py
├── data/
│   ├── historical_tickets.json    # 200 cleaned synthetic historical resolved tickets (retrieval index)
│   ├── historical_tickets.csv     # CSV export of historical tickets
│   ├── evaluation_tickets.json    # 40 separate labelled incoming evaluation tickets
│   ├── evaluation_dataset.json    # Evaluation dataset export for shared evaluation
│   ├── taxonomy.json              # Taxonomy and priority matrix JSON export
│   ├── sample_tickets.json        # Compact sample fixture dataset
│   └── DATASET_NOTES.md           # Synthetic data provenance, preprocessing & limitations
├── evaluation/
│   ├── evaluate.py                # Reproducible 5-dimension AI evaluation harness
│   ├── results.json               # Latest measured evaluation output (JSON)
│   └── evaluation_report.md       # Latest measured evaluation summary (Markdown)
├── tests/                         # Pytest suite covering every module & FastAPI integration
├── .env.example                   # Environment variable template (never commit .env)
├── pyproject.toml                 # Project metadata & pytest configuration
└── requirements.txt               # Python dependencies
```

---

## 2. Architecture & 10-Step `POST /analyze` Flow

1. **Authenticate Backend & Validate Request:** Optional `X-API-Key` / `Authorization: Bearer` verification (`AI_SERVICE_API_KEY`) and Pydantic v2 validation of ticket fields and non-empty `access_scope` (`app/main.py`, `app/schemas.py`).
2. **Untrusted Input Isolation:** Sanitize and delimit incoming ticket text (`<untrusted_ticket_data>`) and flag prompt-injection patterns (`app/security.py`).
3. **Ticket Classification (`FR-01`):** `GroqTicketClassifier` (`app/classifier.py`) classifies `category`, `subcategory`, `priority` (reconciled via Business Impact × Urgency), `confidence` (heuristic score combining signal richness, taxonomy adherence, and bounded LLM self-score), and internal `rationale`.
4. **Query Embedding:** Generate normalized `sentence-transformers/all-MiniLM-L6-v2` query embedding from `title`, `description`, `symptoms`, and `affected_service` (`app/retriever.py`, reusing cached model from `app/ingest.py`).
5. **ACL-Enforced Retrieval (`FR-02`, `FR-07`):** Query persistent ChromaDB (`hnsw:space: cosine`) enforcing `access_scope` / `AccessContext` and metadata filters (`application`, `affected_service`, `environment`, `assignment_group`, `status`, `date_from`, `date_to`), without hard-filtering on predicted classification category.
6. **Duplicate & Error-Code Ranking (`FR-02`):** Convert cosine distance to `[0.0, 1.0]` similarity, adjust for metadata consistency and matching/divergent error codes, and flag `is_duplicate_candidate` against `DUPLICATE_SIMILARITY_THRESHOLD`.
7. **Evidence Sufficiency Check:** Short-circuit before calling Groq if no authorized historical records meet `RETRIEVAL_SIMILARITY_THRESHOLD`.
8. **Grounded RAG Generation (`FR-03`):** `RagPipeline` (`app/rag_pipeline.py`) constructs a prompt-injection-isolated LangChain prompt (`<retrieved_evidence>`) and generates structured resolution steps via configurable `ChatGroq`.
9. **Evidence & Confidence Validation (`FR-04`, `FR-05`):** `evidence_validator.py` verifies every `source_ticket_id`, excerpt accuracy, authorization, relevance, and contradictions; `confidence.py` computes separate heuristic confidence measures and suppresses unsupported or contradictory recommendations.
10. **Return Shared JSON Response (`FR-06`–`FR-09` Support):** Emit `ticket_id`, `classification`, `similar_tickets`, `recommendations`, `recommendation_confidence`, `requires_human_review`, `escalation_reason`, `processing_time_ms`, `model_version`, `pipeline_version`, and `analyst_oversight_required: true`.

---

## 3. Classification Taxonomy & Priority Matrix

Defined in [app/taxonomy.py](app/taxonomy.py) and exported in [data/taxonomy.json](data/taxonomy.json):
- **Categories:** `Network`, `Hardware`, `Software`, `Access Management`, `Email`, `Database`, `Security` (plus `Other` for classification fallback).
- **Priority Rules (Business Impact × Urgency):**

| Business Impact | High Urgency | Medium Urgency | Low Urgency |
| :--- | :--- | :--- | :--- |
| **Enterprise** | `Critical` | `Critical` | `High` |
| **Department** | `Critical` | `High` | `Medium` |
| **Individual** | `High` | `Medium` | `Low` |

---

## 4. Setup & Run Instructions

### 1. Create Python 3.11 Virtual Environment & Install Dependencies
```powershell
uv venv --python 3.11 .venv
.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and fill in values locally (never commit `.env`):
```powershell
Copy-Item .env.example .env
```
Key variables:
- `GROQ_API_KEY`: Your Groq API key (required for live LLM classification & RAG generation).
- `GROQ_MODEL`: Configurable Groq model (default: `llama-3.3-70b-versatile`).
- `EMBEDDING_MODEL`: Default `sentence-transformers/all-MiniLM-L6-v2`.
- `CHROMA_PERSIST_DIR`: Local ChromaDB directory (default: `./chroma_db`).
- `AI_SERVICE_API_KEY`: Optional shared secret checked via `X-API-Key` or `Authorization: Bearer` when set.

### 3. Generate & Ingest Historical Tickets (Before Starting FastAPI)
Optional dataset regeneration (already exported in `data/`):
```powershell
.venv\Scripts\python.exe -m app.dataset_prep
```
Run incremental, batch-embedded ingestion into persistent ChromaDB (unchanged records are skipped via SHA-256 `content_hash`):
```powershell
.venv\Scripts\python.exe -m app.ingest --input data/historical_tickets.json --persist-dir ./chroma_db --batch-size 32
```

### 4. Start the FastAPI Microservice on Port 8000
```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
- **Swagger UI:** `http://localhost:8000/docs`
- **Endpoints:**
  - `GET /health` — Liveness & active configuration
  - `GET /ready` — Readiness probe verifying loaded embeddings and ChromaDB (`200` ready / `503` not ready)
  - `POST /analyze` (alias `POST /api/v1/analyze`) — Full 10-step ticket analysis pipeline
  - `POST /api/v1/search` — Semantic search & FR-07 metadata filtering
  - `POST /api/v1/ingest` — Programmatic ticket ingestion

---

## 5. Shared API Contract & Sample Requests (Swagger / Postman)

### Request (`POST http://localhost:8000/analyze`)
Headers:
- `Content-Type: application/json`
- `X-API-Key: <AI_SERVICE_API_KEY>` *(only required if `AI_SERVICE_API_KEY` is configured in `.env`)*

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

### Expected Response Structure (when `GROQ_API_KEY` is configured)
```json
{
  "ticket_id": "TKT-001",
  "classification": {
    "category": "Network",
    "subcategory": "VPN",
    "priority": "Medium",
    "confidence": 0.92
  },
  "similar_tickets": [
    {
      "ticket_id": "HIST-0002",
      "title": "VPN Error 809 blocking remote connection on patched Windows 11 laptop",
      "similarity": 0.9147,
      "is_duplicate_candidate": true
    }
  ],
  "recommendations": [
    {
      "recommendation_id": "REC-001",
      "steps": [
        "Restore NAT-T registry key to value 2, restart IKEEXT service, and verify Company VPN connection."
      ],
      "evidence": [
        {
          "source_ticket_id": "HIST-0002",
          "excerpt": "Restore NAT-T registry key to value 2, restart IKEEXT service, and verify Company VPN connection.",
          "reason": "Matching Error 809 symptom and Windows 11 environment."
        }
      ],
      "requires_analyst_oversight": true
    }
  ],
  "recommendation_confidence": 0.89,
  "requires_human_review": false,
  "analyst_oversight_required": true,
  "escalation_reason": null,
  "processing_time_ms": 1200,
  "model_version": "llama-3.3-70b-versatile",
  "pipeline_version": "1.0"
}
```

---

## 6. Testing & Evaluation

### Run Unit & Integration Tests (`pytest`)
Unit and module tests mock Groq network calls so they run deterministically offline:
```powershell
.venv\Scripts\python.exe -m pytest -v
```
Optional live Groq tests (requires `GROQ_API_KEY` in `.env` or environment):
```powershell
$env:RUN_LIVE_GROQ_TESTS="1"; .venv\Scripts\python.exe -m pytest tests/test_classifier.py tests/test_rag_pipeline.py -v
```

**Observed Test Results (Latest Run):**
- `pytest --ignore=tests/test_api.py -v`: **52 passed, 2 skipped** (2 optional live Groq tests skipped because `RUN_LIVE_GROQ_TESTS=1` and `GROQ_API_KEY` are unset).
- `pytest tests/test_api.py -v`: **3 passed** (verifying duplicate match, strong non-duplicate match, ambiguous ticket, insufficient-evidence escalation, `X-API-Key` auth, Groq `RateLimitError` fallback, and ChromaDB `503` handling).

### Run 5-Dimension Evaluation Harness
Evaluates [data/evaluation_dataset.json](data/evaluation_dataset.json) (40 separate tickets) against the 200-ticket ChromaDB index and writes [evaluation/results.json](evaluation/results.json) and [evaluation/evaluation_report.md](evaluation/evaluation_report.md):
```powershell
.venv\Scripts\python.exe -m evaluation.evaluate
# With live Groq classification & RAG enabled:
.venv\Scripts\python.exe -m evaluation.evaluate --live-groq
```

**Observed Retrieval & Latency Metrics (from [evaluation/evaluation_report.md](evaluation/evaluation_report.md), `live_groq=False`):**
- **Precision@1 / @3 / @5:** `0.6562` / `0.3125` / `0.1875` (`n=32`)
- **Recall@1 / @3 / @5:** `0.6562` / `0.9375` / `0.9375`
- **Mean Reciprocal Rank (MRR):** `0.7969`
- **Duplicate Candidate Precision / Recall:** `0.1887` / `1.0` (`TP=20, FP=86, FN=0`)
- **Unauthorized Access Leaks:** `0`
- **AI Retrieval Mean / P95 Latency:** `21.58 ms` / `25.69 ms` *(compute latency only; backend MTTR is calculated by Express using ticket creation/resolution timestamps)*

---

## 7. Key Assumptions, Trade-offs & Known Limitations
- **Live Groq Key Required for End-to-End LLM Execution:** Without `GROQ_API_KEY` set in `.env`, the service never fabricates LLM responses—classification and RAG stages safely trigger human escalation (`recommendations: []`, `requires_human_review: true`) while ChromaDB retrieval and duplicate detection still execute normally.
- **Synthetic Data & Heuristic Confidence:** Historical and evaluation datasets are synthetic (`is_synthetic: true`, `synthetic_ground_truth`). Classification and recommendation confidence values are deterministic heuristics (`is_calibrated_probability: false`), not empirically calibrated probabilities.
- **Human-in-the-Loop Scope:** `analyst_oversight_required` and `requires_analyst_oversight` remain `true` on all recommendations; automatic ticket closure, shell command execution, and production ITSM mutations are strictly excluded.
- **Defense-in-Depth Security:** Untrusted ticket and retrieved document fields are sanitized and wrapped in explicit delimiters, ChromaDB queries enforce `access_scope` / `AccessContext` ACL filters, and `evidence_validator.py` strips any unverified, unauthorized, or inaccurate citations.
