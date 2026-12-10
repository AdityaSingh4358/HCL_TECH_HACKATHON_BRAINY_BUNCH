# AGENTS.md — Engineering Guidelines for ResolveIQ

This repository contains both the **React + Express + SQLite application** (`frontend/`, `backend/`) and the **Python FastAPI AI Microservice** (`app/`, `data/`, `evaluation/`, `tests/`) for **ResolveIQ** (**HCLTech Future Ready AI Engineer Hackathon**).

---

## Part A — Application Frontend & Backend Guidelines (`frontend/`, `backend/`)

- Use [PROJECT_SPEC.md](PROJECT_SPEC.md) for the hackathon requirements and [ARCHITECTURE.md](ARCHITECTURE.md) for the application boundaries. Keep the brief's `FR-01` through `FR-09` requirements traceable as features are implemented.
- Put the React, Vite, and Tailwind UI in `frontend/`. Put the Express application and SQLite access in `backend/`. Use JavaScript and ES modules in both packages.
- Treat FastAPI as an external REST service (`AI_SERVICE_URL`). Keep its base URL and any future credentials in Express configuration. Coordinate changes to shared API fields and preserve evidence references, confidence, and fallback states across the boundary.
- Enforce authorization in Express when implementing ticket, feedback, analytics, evidence, and audit features. Keep real ticket data and credentials out of fixtures and source control. Use `.env.example` for configuration keys and safe defaults.
- Keep the default frontend and backend ports at `5173` and `5000`. Update [README.md](README.md) when setup changes. Commit each package's lockfile when dependencies change.
- Verify frontend changes with `npm run build` from `frontend/`. For backend changes, start `backend/` and verify the liveness and readiness endpoints. Exercise changed features through their normal application entry points.

---

## Part B — Python AI Microservice Guidelines (`app/`, `data/`, `evaluation/`, `tests/`)

### 1. Source of Truth & Scope Boundaries
- **Primary Source of Truth:** [AI_SERVICE_SPEC.md](AI_SERVICE_SPEC.md) and the official *Intelligent IT Ticket Analysis and Resolution Assistant* problem statement.
- **Strictly Within Python AI Scope:**
  - FastAPI REST microservice (`FR-01` through `FR-05` + structured support for `FR-06` through `FR-09`).
  - Ticket classification, embeddings, ChromaDB vector retrieval, duplicate ranking, LangChain RAG prompting, Groq LLM inference, Pydantic validation, confidence/fallback handling, synthetic data ingestion, Pytest suites, and evaluation scripts.
- **Strictly Out of Scope for AI Changes:**
  - Do not modify `frontend/` (React.js, Tailwind CSS) or `backend/` (Node.js, Express.js, SQLite) when working on the Python AI microservice.
  - Never implement automatic ticket closure, privileged remediation execution, or production ITSM mutations.

### 2. Technology Stack Rules
- **Language:** Python 3.11+ with full type annotations (`typing` / PEP 585).
- **Web Framework:** FastAPI.
- **Validation:** Pydantic v2 (`BaseModel`, `Field`, `pydantic-settings`).
- **LLM Orchestration:** LangChain (`langchain-groq`, `langchain-huggingface`, `langchain-chroma`).
- **LLM Provider:** Groq API — **the model name must remain configurable** via environment variable / settings (`GROQ_MODEL`).
- **Embeddings:** Hugging Face `sentence-transformers/all-MiniLM-L6-v2`.
- **Vector Store:** ChromaDB.
- **Testing & Evaluation:** `pytest` and custom Python evaluation scripts (`evaluation/evaluate.py`).

### 3. Development Workflow Rules
1. **Inspect Before Modifying:** Always read existing code, schemas, and tests before editing or adding new modules.
2. **One Module at a Time:** Build, review, and verify one module completely before starting the next.
3. **Tests Required for Every Module:** Every module added or modified must include corresponding `pytest` unit/integration tests. Run `pytest` after every change and report only observed results.
4. **Protect the Shared API Contract:** Do not alter endpoint paths, request/response JSON schemas, field names, or status codes defined in [AI_SERVICE_SPEC.md](AI_SERVICE_SPEC.md) without explicit teammate coordination.
5. **No Speculative Metrics or Citations:** Never invent or hardcode evaluation scores, benchmark results, or historical ticket citations.

### 4. Security, Privacy & Grounding Conventions
1. **No Hardcoded Secrets:** Never commit or hardcode `GROQ_API_KEY` or any credentials. Keep `.env` out of Git and maintain `.env.example` with placeholders only.
2. **Treat Inputs & Retrieved Documents as Untrusted:** Isolate incoming ticket text and retrieved ChromaDB documents inside explicit delimiters and enforce system-level instructions to ignore embedded commands.
3. **Enforce Access Restrictions:** Apply `access_scope` / `access_context` metadata filters in ChromaDB queries and verify access in Python before returning candidates or passing context to the LLM.
4. **Programmatic Grounding & Citation Validation:** Verify every `source_ticket_id` and quoted excerpt programmatically against authorized retrieved documents; strip unverified claims.
5. **Confidence & Human Escalation (`FR-05`):** Low classification confidence, weak retrieval similarity, empty/filtered-out evidence, or contradictory retrieved resolutions must set `requires_human_review = true`, suppress unsupported recommendations, and provide an `escalation_reason`.
6. **Synthetic / De-identified Data Hygiene:** Use only synthetic or de-identified data in `data/` and tests, with generated labels clearly marked.

### 5. Python Code Quality Conventions
- Keep functions small and single-purpose with shallow nesting and explicit Pydantic models across module boundaries.
- Mock Groq API network calls in unit tests so `pytest` runs deterministically offline while keeping optional live checks separate.
- Use structured logging with `request_id` correlation and `processing_time_ms` measurement without logging secrets or sensitive payloads.
