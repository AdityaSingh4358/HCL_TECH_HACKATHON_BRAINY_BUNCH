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
| React and Tailwind CSS | Provides login, role-gated workspaces, a ticket list and read-only details, and service status. The same-origin API client restores the current session through Express and handles expired credentials. |
| Node.js and Express | Authenticates users with expiring SQLite-backed bearer sessions and enforces ticket ownership and analyst queue access. Implements ticket intake, AI analysis, search, filtering, status updates, resolution, feedback, audit history, and scoped analytics. |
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
    features/                Login, authorized ticket views, and service status
backend/
  services/aiService.js      Allowlisted and redacted request client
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
- A stable ticket trace ID links audit events. Feedback stores the analysis ID and version it reviewed. Analysts can retrieve the audit timeline within their ticket scope. The audit API returns event summaries and references, while free-text content stays in its source records.
- All timestamps use UTC with milliseconds. A ticket records its creation time and first recommendation time. Each ready analysis records when its recommendation became available. Its resolution record supplies `resolved_at` and a `manual` or `ai_assisted` mode. An assisted resolution links to a ready analysis on the same ticket. A manual resolution has no selected analysis.

## Ticket and analysis flow

1. React submits a ticket to Express. Express verifies the user's access and stores the ticket with its creation timestamp.
2. Express makes a time-limited claim in SQLite to prevent duplicate attempts, then validates and sends the redacted ticket fields to `POST /analyze`. `AI_SERVICE_URL` supplies the base URL. The [API contract](docs/API_CONTRACT.md) defines payloads, confidence states, source evidence, failure handling, and local mock configuration.
3. Express stores the validated result, returns it for display, and records a timestamp when recommendations are present. If the upstream request fails, the saved ticket stays available with a review state. Analysts can manually resolve tickets through the existing API.
4. Analysts can record feedback, inspect audit history, and record whether a resolution used an AI recommendation. Analytics compare the two modes using actual resolution durations and report measured FastAPI latency separately.

Express checks ticket access before submitting or returning analysis. The Python service should retrieve evidence from a corpus approved for ticket readers. If the corpus later includes restricted sources, the shared contract must carry the required retrieval scope before those sources can be used.

## Local runtime

Vite serves the frontend on `127.0.0.1:5173` and proxies `/api` to Express at `127.0.0.1:5000`. Express opens `backend/data/resolveiq.sqlite` by default. The external AI base URL defaults to `http://127.0.0.1:8000`. The current application starts and reports readiness independently of FastAPI. Serve the built frontend with a same-origin `/api` route to Express when deploying it. See [README.md](README.md) for setup and endpoint details.
