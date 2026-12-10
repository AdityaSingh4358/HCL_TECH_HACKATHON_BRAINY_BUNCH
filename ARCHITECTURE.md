# ResolveIQ architecture

```mermaid
flowchart LR
    React[React / Vite app] -->|HTTP /api| Express[Node.js / Express]
    Express -->|better-sqlite3| SQLite[(Application SQLite)]
    Express -->|REST / JSON| FastAPI[External Python / FastAPI]
    FastAPI --> RAG[LangChain / Groq / Hugging Face embeddings / ChromaDB]
```

## Responsibilities

| Layer | Responsibility |
| --- | --- |
| React and Tailwind CSS | Ticket workflow, evidence and low-confidence states, analyst feedback, search and filtering, audit views, and dashboards. The current shell displays application readiness. |
| Node.js and Express | Authenticates users with expiring SQLite-backed bearer sessions and enforces ticket ownership and analyst queue access. Implements ticket intake, retrieval, status updates, and manual resolution. AI analysis, feedback, audit history and MTTR endpoints are planned. |
| SQLite and `better-sqlite3` | Stores users, tickets, historical references, analysis snapshots, feedback, audit events, and resolutions. Opening the database applies the schema migration, enables foreign keys, and enables write-ahead logging for file-backed databases. |
| External FastAPI | The teammate owns Python, LangChain orchestration, Groq inference, Hugging Face embeddings, and ChromaDB retrieval. The application integrates through HTTP JSON. |

## Repository structure

```text
frontend/
  index.html                 Vite HTML entry point
  vite.config.js             React, Tailwind, and /api proxy
  src/
    main.jsx                 React entry point
    App.jsx                  Application shell
    styles.css               Tailwind entry and base styles
    features/system-status/  Readiness display
backend/
  src/
    server.js                Configuration, SQLite startup, and HTTP listener
    app.js                   Express app factory and routes
    auth/                    Password hashing, session storage, and access control
    config/                  Environment configuration
    db/                      SQLite connection, migrations, repository, and seed data
    routes/                  Health endpoints
```

Add frontend features under `frontend/src/features/`. Add backend route, service, and database code as each feature introduces those responsibilities.

## Database records and timestamps

- Ticket status changes, analyses, feedback, and resolutions are written with their audit events in the same transaction. Analysis snapshots preserve the complete validated request and result, including classification, evidence, confidence, review state, and mock provenance. Ranked historical matches also have reference rows for lookup.
- All timestamps use UTC with milliseconds. A ticket records its creation time and first recommendation time. Each ready analysis records when its recommendation became available. Its resolution record supplies `resolved_at` and a `manual` or `ai_assisted` mode. An assisted resolution links to a ready analysis on the same ticket. A manual resolution has no selected analysis.

## Planned REST integration

1. React submits a ticket to Express. Express verifies the user's access and stores the ticket with its creation timestamp.
2. The Express adapter validates the authorized ticket fields and sends them to `POST /analyze`. `AI_SERVICE_URL` supplies the base URL. The [API contract](docs/API_CONTRACT.md) defines payloads, confidence states, source evidence, failure handling, and local mock configuration.
3. Express stores the analysis with its source evidence and recommendation timestamp. React displays classification and confidence, ranked matches, evidence excerpts and rationale, resolution paths, and any human-review or escalation state.
4. Express records feedback against the reviewed match or recommendation and captures the eventual resolution timestamp for the audit and MTTR dashboard.

Apply authorization to ticket access and returned evidence, including exports. The integration must preserve allowed source identifiers and define how the AI service scopes retrieval to authorized data. Keep upstream failures distinct from legitimate low-confidence analysis so analysts can understand why a recommendation is unavailable. Persist the ticket independently of the AI call so an upstream outage does not interrupt intake once that workflow is implemented.

## Local runtime

Vite serves the frontend on `127.0.0.1:5173` and proxies `/api` to Express at `127.0.0.1:5000`. Express opens `backend/data/resolveiq.sqlite` by default. The external AI base URL defaults to `http://127.0.0.1:8000`. The current application starts and reports readiness independently of FastAPI. Serve the built frontend with a same-origin `/api` route to Express when deploying it. See [README.md](README.md) for setup and endpoint details.
