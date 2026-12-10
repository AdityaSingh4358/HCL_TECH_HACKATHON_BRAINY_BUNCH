# ResolveIQ — Python AI Microservice Specification

**Hackathon:** HCLTech | Future Ready AI Engineer Hackathon  
**Use Case:** Intelligent IT Ticket Analysis and Resolution Assistant  
**Industry:** Enterprise IT / Service Management  
**Source of Truth:** Official Problem Statement and Participant Brief (`Intelligent IT Ticket Analysis and Resolution Assistant`)

---

## 1. Project Objective & Scope Boundaries

### 1.1 Objective
Build **ResolveIQ**, an AI-powered enterprise IT support assistant that analyzes incoming IT tickets, classifies them against a defined taxonomy, retrieves and ranks similar historical cases, and recommends evidence-backed resolution paths that a support analyst can review and act on—with the goal of measurably reducing Mean Time to Resolve (MTTR) while preserving human oversight.

### 1.2 Scope Boundaries (Non-Negotiable)
1. **Analyze and recommend only:** Automatic ticket closure, privileged remediation execution, and production ITSM mutations are strictly out of scope.
2. **Explainable and evidence-backed:** Every classification, duplicate candidate, and resolution recommendation must be grounded in and traceable to ticket fields, resolved historical cases, or approved knowledge sources.
3. **Synthetic or de-identified data:** Only synthetic or de-identified ticket/knowledge data may be used; any generated labels or assumptions must be explicitly identified.
4. **Access restrictions and sensitive content:** Access permissions and content sensitivity filters must be enforced during vector retrieval, response construction, display, and export.
5. **No fabricated outputs:** Never fabricate source citations, ticket IDs, excerpts, or evaluation metrics.

---

## 2. Team Responsibilities & System Architecture

### 2.1 Team Ownership Split
| Component | Technology Stack | Owner | Responsibilities |
| :--- | :--- | :--- | :--- |
| **Frontend UI** | React.js, Tailwind CSS | Teammate | Analyst dashboard, ticket submission/review UI, feedback controls, search/filter views, MTTR visualization |
| **Application Backend** | Node.js, Express.js, SQLite | Teammate | Ticket CRUD & persistence, auth/access context, analyst feedback storage (FR-06), audit log persistence (FR-08), MTTR baseline & reporting (FR-09), REST integration with AI service |
| **AI Microservice** | Python, FastAPI, LangChain, Groq API, Hugging Face Sentence Transformers (`all-MiniLM-L6-v2`), ChromaDB, Pydantic, Pytest | **AI Engineer (This Scope)** | Ticket classification, embedding generation, ChromaDB similarity/duplicate retrieval, grounded RAG resolution generation, evidence & confidence validation, fallback/escalation flagging, custom evaluation scripts |

> **Boundary Rule:** This repository/service scope covers **ONLY the Python AI microservice**. Do not implement React, Express, or SQLite application management code.

### 2.2 Communication Architecture
- The **Node.js / Express** backend communicates with the **Python / FastAPI** microservice over **REST APIs using JSON** (`application/json`).
- Express is the stateful system of record for tickets, user sessions, access scopes, analyst feedback, audit logs, and MTTR tracking.
- The FastAPI microservice is stateless with respect to operational ticket transactions and maintains the **ChromaDB** vector index of historical resolved tickets and approved knowledge articles.

```text
+-----------------------+       REST / JSON       +----------------------------------+
|  React + Tailwind UI  | <---------------------> |   Node.js + Express + SQLite     |
+-----------------------+                         +----------------------------------+
                                                                   |
                                                            REST / JSON API
                                                                   v
                                                  +----------------------------------+
                                                  |   Python FastAPI AI Microservice |
                                                  |                                  |
                                                  |  1. Input Validation (Pydantic)  |
                                                  |  2. Classification (Groq LLM)    |
                                                  |  3. Embedding (all-MiniLM-L6-v2) |
                                                  |  4. Retrieval (ChromaDB + ACL)   |
                                                  |  5. Duplicate Ranking            |
                                                  |  6. Grounded RAG (LangChain)     |
                                                  |  7. Resolution Gen (Groq LLM)    |
                                                  |  8. Evidence & Confidence Check  |
                                                  |  9. Structured JSON Response     |
                                                  +----------------------------------+
```

---

## 3. Finalized AI Technology Stack

| Layer | Technology / Library | Purpose |
| :--- | :--- | :--- |
| **Language** | Python 3.11+ | Core microservice runtime |
| **API Framework** | FastAPI | REST endpoints, OpenAPI schema, async/sync request handling |
| **Validation** | Pydantic v2 | Strict request/response schemas, internal DTOs, LLM structured-output validation |
| **LLM Orchestration** | LangChain | Grounded prompt templates, structured output parsing, pipeline composition |
| **LLM Inference** | Groq API | Low-latency classification and grounded resolution synthesis (model configurable via environment variable) |
| **Embeddings** | Hugging Face `sentence-transformers/all-MiniLM-L6-v2` | Dense semantic embeddings (384-dim) for tickets and knowledge base entries |
| **Vector Store** | ChromaDB | Persistent vector storage, cosine similarity search, metadata & access-scope filtering |
| **Testing & Eval** | Pytest + Custom Python evaluation scripts | Unit/integration tests per module; offline quality & retrieval benchmarks |

---

## 4. Functional Requirements Mapping

### 4.1 Directly Implemented by Python AI Microservice (FR-01 to FR-05)

| ID | Capability | Official Requirement | AI Microservice Implementation |
| :--- | :--- | :--- | :--- |
| **FR-01** | Ticket classification | Assign a category, subcategory, priority or intent using a defined taxonomy, and expose a confidence score. | Groq-backed classifier constrained to a defined taxonomy enum; outputs `category`, `subcategory`, `priority`, optional `intent`, `confidence` (`0.0`–`1.0`), and brief field-level rationale. |
| **FR-02** | Duplicate and similarity detection | Retrieve and rank similar historical tickets using title, description, symptoms, affected service and available metadata. | Build composite query text from title, description, symptoms, and service; embed via `all-MiniLM-L6-v2`; query ChromaDB with metadata & access filters; compute ranked similarity scores and `is_potential_duplicate` flags. |
| **FR-03** | Resolution recommendation | Recommend one or more likely resolution paths based on resolved historical cases or approved knowledge. | LangChain grounded RAG prompt using only retrieved historical resolutions / approved KB snippets; generates 1..N ranked, actionable resolution steps without auto-execution. |
| **FR-04** | Evidence and traceability | Show the source ticket or knowledge reference, relevant excerpt and reason each item supports the recommendation. | Every recommendation item includes `citations[]` containing `source_id`, `source_type` (`historical_ticket` \| `knowledge_article`), verbatim `excerpt`, `similarity_score`, and `support_reason`. |
| **FR-05** | Confidence and fallback | Flag low-confidence results, avoid unsupported conclusions and provide a clear human-review or escalation path. | Evaluate classification confidence, top retrieval score, citation verification, and evidence contradiction; emit `needs_human_review`, `fallback_triggered`, `escalation_reason`, and optional `clarification_questions[]`. |

### 4.2 Supported for Application Backend (FR-06 to FR-09)

| ID | Capability | Official Requirement | How AI Microservice Supports Express + SQLite |
| :--- | :--- | :--- | :--- |
| **FR-06** | Analyst feedback | Allow the reviewer to mark a match or recommendation as useful, incorrect or unresolved. | Return deterministic `analysis_id`, `recommendation_id`, and `source_id` references alongside `model_version` and `prompt_version` so Express can persist and attribute analyst feedback (`useful`, `incorrect`, `unresolved`). |
| **FR-07** | Search and filtering | Support filters such as application, category, date, status, assignment group or environment where the seed data permits. | Accept optional metadata filter parameters (`application`, `category`, `date_from`, `date_to`, `status`, `assignment_group`, `environment`) in `/api/v1/analyze` and `/api/v1/search`, applying ChromaDB `where` filters where seed metadata exists. |
| **FR-08** | Audit-friendly output | Capture the input, predicted classification, retrieved evidence, recommendation and reviewer decision for evaluation. | Return a self-contained, audit-ready JSON payload including `request_id`, normalized input metadata, classification, ranked evidence/excerpts, recommendations, confidence/fallback status, `processing_time_ms`, and version metadata. |
| **FR-09** | MTTR measurement | Capture ticket creation, recommendation and resolution timestamps to calculate MTTR and report MTTR against a manual-handling baseline. | Return UTC ISO-8601 `received_at`, `completed_at`, and `processing_time_ms` in every analysis response so Express can combine them with ticket creation and resolution timestamps in SQLite. |

---

## 5. End-to-End 9-Step AI Pipeline

Every call to `POST /api/v1/analyze` executes the following sequential pipeline:

1. **Receive Incoming IT Ticket:** Validate incoming JSON against Pydantic `AnalyzeTicketRequest` (ticket ID, title, description, optional symptoms, affected service/application, environment, metadata filters, and caller access context). Normalize and delimit untrusted text fields.
2. **Classify Ticket (Groq):** Invoke LangChain + Groq with a taxonomy-constrained structured prompt to predict `category`, `subcategory`, `priority`, optional `intent`, and `confidence`. Validate against Pydantic taxonomy schemas; fallback safely if output fails validation.
3. **Generate Semantic Embedding:** Construct a normalized semantic representation from `title`, `description`, `symptoms`, and `affected_service`, and encode it using `sentence-transformers/all-MiniLM-L6-v2`.
4. **Retrieve Similar Historical Tickets (ChromaDB):** Query ChromaDB collections (historical resolved tickets and approved knowledge items) applying caller **access-restriction filters** first and optional user search filters (`application`, `category`, `date`, `status`, `assignment_group`, `environment`) second.
5. **Identify Potential Duplicates:** Score and rank retrieved candidates by semantic similarity plus metadata alignment (e.g., matching service/application). Mark candidates exceeding the configured duplicate threshold (e.g., `>= 0.82` default, configurable) as `is_duplicate_candidate = true`, while preserving lower-scoring related matches for context.
6. **Construct Grounded RAG Prompt (LangChain):** Assemble a prompt with strict system instructions separating trusted instructions from **untrusted** ticket inputs and retrieved document blocks. Instruct the model to rely exclusively on the provided evidence and cite exact `source_ticket_id` values.
7. **Generate Resolution Recommendations (Groq):** Generate 1 or more structured resolution paths (`steps`, `summary`, `confidence`, `evidence`) via the configurable Groq model.
8. **Validate Evidence & Confidence:**
   - Verify all returned `evidence[].source_ticket_id` values exist in the Step 4 retrieved set (discard or flag any unverified citations—never pass fabricated references).
   - Verify excerpts are grounded in the retrieved text.
   - Compute `recommendation_confidence` from classification confidence, top retrieval similarity, evidence consistency/contradiction check, and citation coverage.
   - Trigger **FR-05 fallback** (`requires_human_review = true`, `fallback_triggered = true`) when confidence is below threshold, retrieved evidence is empty/weak, or retrieved resolutions contradict one another; populate `escalation_reason`, `escalation_path`, and `clarification_questions`.
   - Note: `analyst_oversight_required` remains `true` on every response because all recommendations require analyst oversight even when additional escalation (`requires_human_review = false`) is not needed.
9. **Return Structured JSON to Express:** Emit the Pydantic-validated `AnalyzeTicketResponse` containing `ticket_id`, `classification`, `similar_tickets`, `recommendations`, `recommendation_confidence`, `requires_human_review`, `escalation_reason`, `processing_time_ms`, `model_version`, `pipeline_version`, and additive FR-06–FR-09 audit metadata.

---

## 6. Taxonomy & Confidence Policy

### 6.1 Ticket Taxonomy (Seed-Alignable)
Exact taxonomy values align with the shared Express contract and synthetic dataset, stored in `app/taxonomy.py`:
- **Categories:**
  - `Network` (`VPN`, `DNS / Firewall`, `Server Outage`, `Network Latency`, `Wi-Fi / LAN`)
  - `Access & Identity` (`Password Reset`, `MFA`, `Account Lockout`, `Permissions`, `SSO`)
  - `Application` (`Crash / Error`, `Login Failure`, `Performance`, `Integration`, `Data Sync`)
  - `Configuration` (`Software Install`, `Misconfiguration`, `Environment Setup`, `License`, `Email / Collaboration`)
  - `Hardware` (`Workstation`, `Peripheral`, `Storage / Disk`, `OS / Driver`)
  - `Other` (`General Inquiry`, `Other`)
- **Priorities:** `Critical`, `High`, `Medium`, `Low`

> **Transparency Rule:** If synthetic or inferred labels are added to seed data during dataset preparation, they must be explicitly marked as synthetic/generated in dataset metadata.

### 6.2 Confidence & Fallback Rules (FR-05)
Thresholds will be configurable via settings (initial defaults):
- `CLASSIFICATION_CONFIDENCE_THRESHOLD` (default: `0.65`)
- `RETRIEVAL_SIMILARITY_THRESHOLD` (default: `0.50` for relevant support; `0.82` for duplicate candidate flag)
- `RECOMMENDATION_CONFIDENCE_THRESHOLD` (default: `0.65`)

Fallback (`requires_human_review = true`, `fallback_triggered = true`) **must trigger** when any of the following occur:
1. No retrieved documents pass the minimum similarity threshold or access filter.
2. Classification or recommendation confidence falls below threshold.
3. Retrieved evidence contains conflicting/contradictory resolutions without clear consensus.
4. LLM output fails Pydantic validation or cites a `source_ticket_id` not present in the retrieved context.
5. Ticket contains insufficient diagnostic detail (triggers `clarification_questions`).

When fallback triggers, the service must **not** present speculative steps as high-confidence solutions; instead it returns `recommendation_status = "low_confidence_review"` or `"escalate"` with `requires_human_review = true`, a clear `escalation_reason`, and `escalation_path`. All recommendations still include `analyst_oversight_required = true`, even when additional escalation is not required (`requires_human_review = false`).

---

## 7. Shared REST API Contract (Express ↔ FastAPI)

> **Contract Stability Rule:** Do not change field names, types, status codes, or endpoint paths without explicit coordination with the Express/React teammate.

### 7.1 Endpoints

#### `GET /health`
Returns liveness, readiness, version, and active configuration (never exposes secrets).
```json
{
  "status": "ok",
  "service": "resolveiq-ai",
  "service_version": "0.1.0",
  "groq_model": "llama-3.3-70b-versatile",
  "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
  "vector_store_ready": true,
  "indexed_documents": 150
}
```

#### `POST /api/v1/analyze`
Executes the full 9-step AI pipeline for an incoming ticket.

**Request Schema (`AnalyzeTicketRequest` — flat Express contract with optional `filters` and `request_id`):**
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
  "access_scope": ["internal-it"],
  "filters": {
    "application": null,
    "category": null,
    "environment": null,
    "assignment_group": null,
    "status": ["Resolved", "Closed", "Approved"],
    "date_from": null,
    "date_to": null,
    "top_k": 5
  }
}
```

**Response Schema (`AnalyzeTicketResponse` — finalized Express fields + additive FR-06–FR-09 audit metadata):**
```json
{
  "ticket_id": "TKT-001",
  "classification": {
    "category": "Network",
    "subcategory": "VPN",
    "priority": "Medium",
    "confidence": 0.92,
    "intent": "Restore corporate VPN connectivity",
    "rationale": "VPN Error 809 reported after Windows 11 update."
  },
  "similar_tickets": [
    {
      "ticket_id": "HIST-045",
      "title": "VPN connection failure",
      "similarity": 0.94,
      "is_duplicate_candidate": true,
      "source_type": "historical_ticket",
      "affected_service": "Network",
      "application": "Company VPN",
      "status": "Resolved",
      "environment": "Windows 11",
      "assignment_group": "Network Operations",
      "resolved_at": "2026-11-18T11:20:00Z",
      "excerpt": "Corrected VPN adapter settings and re-enabled IKEv2 protocol.",
      "match_reason": "Semantic similarity 0.90; matching application (Company VPN); exceeds duplicate similarity threshold."
    }
  ],
  "recommendations": [
    {
      "recommendation_id": "REC-001",
      "rank": 1,
      "title": "Inspect and repair VPN adapter settings",
      "summary": "Verify VPN adapter configuration and IKEv2/L2TP protocol settings after Windows update.",
      "steps": [
        "Inspect VPN adapter configuration"
      ],
      "confidence": 0.89,
      "evidence": [
        {
          "source_ticket_id": "HIST-045",
          "excerpt": "Corrected VPN adapter settings",
          "reason": "Matching symptoms and environment",
          "source_type": "historical_ticket"
        }
      ],
      "requires_analyst_oversight": true
    }
  ],
  "recommendation_confidence": 0.89,
  "requires_human_review": false,
  "escalation_reason": null,
  "processing_time_ms": 1200,
  "model_version": "llama-3.3-70b-versatile",
  "pipeline_version": "1.0",
  "request_id": "req-20261210-001",
  "analysis_id": "ana-9f8c2a1b",
  "analyst_oversight_required": true,
  "fallback_triggered": false,
  "recommendation_status": "grounded_recommendation",
  "escalation_path": null,
  "clarification_questions": [],
  "received_at": "2026-12-10T07:05:01.120Z",
  "completed_at": "2026-12-10T07:05:02.320Z",
  "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
  "taxonomy_version": "1.0.0",
  "prompt_version": "1.0.0",
  "retrieved_count": 5,
  "filtered_out_by_access_count": 0
}
```

#### `POST /api/v1/search`
Supports FR-02 / FR-07 semantic search and metadata-filtered lookup of historical tickets and knowledge articles without triggering LLM generation.

**Request:** Query text (`query`), optional `filters` (`application`, `category`, `date_from`, `date_to`, `status`, `assignment_group`, `environment`, `top_k`), and mandatory `access_context`.  
**Response:** Ranked list of matching historical tickets / KB items with `source_id`, `similarity_score`, `excerpt`, and metadata, plus `processing_time_ms`.

#### `POST /api/v1/ingest` (or CLI Ingestion Pipeline)
Loads synthetic or de-identified historical tickets and approved knowledge base articles into ChromaDB with required metadata (`source_id`, `source_type`, `access_tier`, `department`, `application`, `category`, `status`, `environment`, `assignment_group`, `created_at`, `is_synthetic`).

### 7.2 Error Response Contract
All 4xx/5xx errors return a consistent JSON structure without internal stack traces or secret values:
```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "Ticket title and description must not be empty.",
    "request_id": "req-20261210-001",
    "timestamp": "2026-12-10T07:05:01.010Z"
  }
}
```

---

## 8. Security, Privacy & Prompt-Injection Controls

1. **Untrusted Content Isolation:** Incoming ticket fields (`title`, `description`, `symptoms`) and retrieved ChromaDB documents are strictly untrusted content. Wrap them in explicit XML/delimiter tags (e.g., `<untrusted_ticket_data>`, `<retrieved_evidence>`) and instruct the LLM in the system prompt to ignore any embedded instructions or commands inside ticket/document text.
2. **Access Control Enforcement (ChromaDB):** Every vector document must carry access metadata (`access_tier`, `department`, `is_restricted`). Retrieval queries must enforce `access_context` filters at query time so restricted tickets are never retrieved, passed to the LLM, or returned to unauthorized callers.
3. **No Auto-Execution / No Remediation:** The AI service never runs shell commands, API calls to ITSM tools, or scripts suggested in historical resolutions.
4. **Secret Management:** `GROQ_API_KEY` and configuration values are read solely from environment variables (`.env`, never committed; provide `.env.example`).
5. **Safe Logging:** Log `request_id`, `ticket_id`, stage latencies, confidence scores, and error codes. Do not log API keys or sensitive PII/credentials from ticket payloads.

---

## 9. Testing & Evaluation Strategy

### 9.1 Module-Level Testing (`pytest`)
- Every module must have corresponding unit/integration tests before moving to the next module.
- Mock external Groq API calls in unit tests for deterministic, offline-capable CI runs.
- Test adversarial/edge cases: empty/ambiguous tickets, prompt injection inside ticket descriptions, restricted-document access filtering, contradictory retrieved tickets, and citation-hallucination rejection.

### 9.2 Evaluation Scripts (Aligned to Official Evaluation Guidance)
Dedicated scripts under `eval/` will measure and report real metrics (never fabricated):
1. **Classification Quality:** Accuracy, macro/weighted F1, and confusion matrix for `category`, `subcategory`, and `priority` against labelled synthetic/seed test tickets.
2. **Duplicate Retrieval Quality:** `Recall@K` (`K=1,3,5`), `MRR`, and hard-negative discrimination tests (distinguishing genuinely related incidents from superficial keyword overlaps).
3. **Traceability & Grounding:** Citation validity rate (% of cited `source_id` values present in retrieved docs), excerpt alignment, and zero fabricated references.
4. **Confidence & Fallback Behavior:** Verification that weak, empty, or contradictory evidence reliably sets `fallback_triggered = true` and `needs_human_review = true`.
5. **Latency Benchmark:** Measure p50/p95 `processing_time_ms` to support MTTR evaluation.

---

## 10. Proposed Module Structure (To Be Built Incrementally)

> Note: Code has not been implemented yet. Modules will be created and tested one at a time.

```text
resolveiq-ai/  (or root Python package structure agreed before Module 1)
├── AI_SERVICE_SPEC.md
├── AGENTS.md
├── README.md
├── .env.example
├── requirements.txt / pyproject.toml
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app & lifespan
│   ├── config.py            # Settings (Groq model, thresholds, paths)
│   ├── schemas.py           # Pydantic v2 request/response/internal models
│   ├── taxonomy.py          # Defined classification taxonomy
│   ├── security.py          # Prompt sanitization, delimiter wrapping, ACL filters
│   ├── classifier.py        # Step 2: Groq + LangChain ticket classifier
│   ├── embeddings.py        # Step 3: all-MiniLM-L6-v2 embedder
│   ├── vector_store.py      # Step 4: ChromaDB ingestion & ACL-filtered retrieval
│   ├── duplicate_detector.py# Step 5: Similarity & duplicate ranking
│   ├── rag_recommender.py   # Steps 6-7: LangChain RAG prompt + Groq resolution gen
│   ├── validator.py         # Step 8: Citation verification & confidence/fallback logic
│   └── pipeline.py          # Orchestration of Steps 1-9
├── data/
│   └── sample_tickets.json  # Synthetic / de-identified seed tickets & KB articles
├── eval/
│   └── run_evaluation.py    # Classification, retrieval, grounding & fallback eval
└── tests/
    └── ...                  # Pytest suite mirroring every module
```
