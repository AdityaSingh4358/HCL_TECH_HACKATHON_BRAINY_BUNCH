# ResolveIQ REST API contract

## Express to FastAPI

Express calls `POST http://localhost:8000/analyze` with `Content-Type: application/json` and `Accept: application/json`. The configured local base URL defaults to `http://127.0.0.1:8000`. Express appends `/analyze` to that base. This version defines the JSON fields for the FastAPI implementation. The executable validators are [`analysisRequestSchema` and `analysisResponseSchema`](../backend/src/ai/schemas.js).

The [application client](../backend/services/aiService.js) sends the saved ticket ID, title, description, symptoms, affected service, and available application or environment values. It excludes account fields, assignment group, and arbitrary ticket metadata. Best-effort redaction removes recognizable credentials, authorization and cookie headers, emails, IPv4 addresses, common phone formats, and URLs from the allowed text fields. Express preserves the original ticket and stores the exact redacted request and validated AI response in the analysis snapshot. The FastAPI deployment must use an approved corpus whose evidence can be shown to authorized readers of the ticket.

### Request body

| Field | Type | Required |
| --- | --- | --- |
| `ticketId` | Opaque application ticket ID | Yes |
| `title`, `description` | Strings | Yes |
| `symptoms` | Array of strings | No |
| `affectedService` | String | No |
| `metadata` | Object with optional string fields `application`, `assignmentGroup`, and `environment` | No |

```json
{
  "ticketId": "TKT-001",
  "title": "Account locked after failed sign-ins",
  "description": "The user cannot sign into the employee portal after repeated failed attempts.",
  "symptoms": ["Account locked message"],
  "affectedService": "Identity and access",
  "metadata": {
    "application": "Employee portal",
    "assignmentGroup": "Service desk",
    "environment": "Demo"
  }
}
```

### Successful response body

Both result states use HTTP `200` and the same six top-level fields. Objects reject unknown fields. Strings must contain a non-whitespace character. Scores are JSON numbers between `0` and `1`, inclusive. Omit unavailable optional fields.

| Field | Shape |
| --- | --- |
| `status` | `recommendation_ready` or `needs_review` |
| `confidence` | Overall analysis score |
| `classification` | Object with taxonomy `category`, classification `confidence`, and a `basis` explaining the relevant ticket fields. Taxonomy `subcategory`, `priority`, and `intent` are optional. `null` is allowed only for `needs_review`. |
| `matches` | Array ordered by descending `similarity` score. Each match has a historical `ticketId`, `title`, `similarity` score, and `reason`. Use `[]` when no matches qualify. |
| `recommendations` | Each resolution path has an `id`, `title`, one or more `steps`, and one or more `evidence` entries. Every evidence entry has a `sourceType` of `ticket` or `knowledge`, a stable `sourceId`, a relevant `excerpt`, and a `rationale` connecting it to the recommendation. Each ready response has at least one recommendation. A response requiring review uses `[]`. |
| `review` | `null` for `recommendation_ready`. For `needs_review`, an object with `action` (`human_review`, `clarify`, or `escalate`) and a `reason`. |

FastAPI supplies the confidence score and chooses the status. Weak or contradictory evidence should lead to `needs_review`; thresholds and taxonomy values are evaluated with the AI implementation. Use source IDs from the approved retrieval corpus. When the application starts sending restricted data, retrieval must be scoped to sources authorized for the request before their excerpts or recommendations can be displayed.

Ready result example with synthetic data

```json
{
  "status": "recommendation_ready",
  "confidence": 0.91,
  "classification": {
    "category": "Access",
    "subcategory": "Account lockout",
    "priority": "P3",
    "confidence": 0.94,
    "basis": "The description reports repeated sign-in failures followed by a lockout message."
  },
  "matches": [
    {
      "ticketId": "FIXTURE-HIST-001",
      "title": "Synthetic account lockout case",
      "similarity": 0.89,
      "reason": "The synthetic case has the same symptoms and affected service."
    }
  ],
  "recommendations": [
    {
      "id": "FIXTURE-REC-001",
      "title": "Review the account lockout runbook",
      "steps": ["Check the approved runbook for the next analyst review step."],
      "evidence": [
        {
          "sourceType": "ticket",
          "sourceId": "FIXTURE-HIST-001",
          "excerpt": "The analyst confirmed the lockout state before following the runbook.",
          "rationale": "The synthetic case shows the verification step for this symptom."
        }
      ]
    }
  ],
  "review": null
}
```

Human review example with synthetic data

```json
{
  "status": "needs_review",
  "confidence": 0.25,
  "classification": null,
  "matches": [],
  "recommendations": [],
  "review": {
    "action": "clarify",
    "reason": "Ask the reporter for the affected service and the error message."
  }
}
```

### Upstream failures

FastAPI can use its standard `422` response for invalid request data and non-`200` responses for service errors. Express treats the error body as opaque. The [adapter](../backend/src/ai/adapter.js) exposes `AI_UPSTREAM_ERROR` for non-`200` responses, `AI_INVALID_RESPONSE` for malformed JSON or a schema mismatch, and `AI_UNAVAILABLE` for a connection failure. These map to application HTTP `502`. An expired request timeout maps to `504` with `AI_TIMEOUT`. Express validates the request before sending it and surfaces validation failures separately from upstream failures.

## Browser to Express

The browser sends and receives JSON over the same-origin `/api` path. Authentication, ticket creation, listing, detail, status changes, AI analysis, analyst feedback, audit history, resolution, and MTTR analytics are implemented.

### Authentication and access

| Method and path | Request | Success |
| --- | --- | --- |
| `POST /api/auth/login` | JSON with `email` and `password`. | `200` with `{ token, expiresAt, user }`. The session lasts eight hours. |
| `GET /api/auth/me` | Bearer session. | `200` with `{ id, email, displayName, role, assignmentGroup }`. |
| `POST /api/auth/logout` | Bearer session. | `204` after revoking the session. |

Send `Authorization: Bearer <token>` on every authenticated request. Employees can create tickets and view tickets they created. Analysts can view and update unassigned tickets and tickets in their own assignment group. An analyst without a group sees the unassigned queue. Group names match exactly. A request for a ticket outside the caller's scope returns `404`. An attempt to perform an operation reserved for the other role returns `403`. Accounts are provisioned from the backend CLI.

### Tickets and analytics

| Method and path | Request | Success |
| --- | --- | --- |
| `POST /api/tickets` | Employee role. Required `title` and `description`, with optional `symptoms`, `affectedService`, `application`, `assignmentGroup`, `environment`, and `businessImpact` (up to 2,000 characters). Send an optional `Idempotency-Key` header for safe retries. | `201` with the stored ticket, server-set `createdAt` and `createdBy`, a `Location` header, and employee-visible analysis status. The ticket is created even if AI analysis fails. Replaying the same key and normalized body returns `200` with the existing ticket. |
| `GET /api/tickets/:ticketId` | Ticket ID in the path. | `200` with ticket details, current ticket and analysis states, and analysis and resolution data when available. |
| `POST /api/tickets/:ticketId/analysis` | Bearer session with ticket access. Takes the ticket ID in the path and reads data from the saved ticket. | `201` for a new result, `200` for a saved result, or `202` while another attempt is in progress. A result includes `analysisId`, `analysisVersion`, `ticketId`, `analyzedAt`, `recommendedAt`, and the adapter envelope. |
| `POST /api/tickets/:ticketId/feedback` | Analyst role. Send `analysisId`, `targetType` (`match` or `recommendation`), `targetId`, `decision` (`useful`, `incorrect`, or `unresolved`, case insensitive), and an optional `comment` of up to 2,000 characters. | `201` with the stored feedback, including `ticketId`, `traceId`, `analysisId`, `analysisVersion`, `targetType`, `targetId`, `analystId`, `decision`, `comment`, and `createdAt`. |
| `GET /api/tickets` | Bearer session with optional search, filter, sort, and pagination parameters described below. | `200` with `{ items, nextCursor }`. Only tickets in the caller's scope are included. Each item includes the ticket and analysis states. |
| `PATCH /api/tickets/:ticketId/status` | Analyst role and `{ status }` with `open` or `in_progress`. | `200` with the updated ticket. A resolved ticket returns `409`. |
| `POST /api/tickets/:ticketId/resolution` | Analyst role and `{ resolutionSummary }`. Use `{ resolutionSummary, mode: "ai_assisted", analysisId }` when the analyst used a ready recommendation for that ticket. | `201` with `id`, `ticketId`, `mode`, `resolutionSummary`, `resolvedAt`, and `analysisId` for assisted resolutions. Defaults to `manual` mode. A repeated resolution returns `409`. |
| `GET /api/tickets/:ticketId/audit` | Analyst role. Ticket ID in the path and optional `limit` and `cursor`. `limit` defaults to `25` and accepts `1` to `100`. | `200` with `{ traceId, items, nextCursor }`. Send `nextCursor` to retrieve the next page. |
| `GET /api/analytics/mttr` | Analyst role. Optional `dataset`, `from`, and `to` covering resolution time. | `200` with manual and AI-assisted sample counts and mean resolution times in seconds, and the percentage change relative to the manual baseline. |
| `GET /api/analytics/summary` | Analyst role. Optional `dataset`, `from`, and `to`. | `200` with ticket counts, distributions, feedback, AI latency, and an `mttr` comparison. |

Ticket IDs, analysis IDs, and feedback target IDs are opaque application identifiers. Use UTC timestamps in ISO 8601 format. Audit history returns newest events first, with the record ID as the tie-breaker.

Employees can view the submission and recorded resolution of their own tickets. For employee requests, any returned `analysis.result` contains only `status`. Full analysis snapshots, historical matches, recommendations, and evidence are available to authorized analysts. `businessImpact` stays on the application ticket and is excluded from the FastAPI request.

### Ticket search (FR-07)

| Parameters | Behavior |
| --- | --- |
| `q` | Literal substring search over ticket ID, title, and description. SQLite ignores ASCII letter case. |
| `category`, `subcategory`, `priority`, `application`, `assignmentGroup`, `affectedService`, `environment` | Exact matches against the corresponding fields. Combine filters to narrow results. |
| `status` | `open`, `in_progress`, or `resolved`. |
| `from`, `to` | Ticket creation date range with inclusive `from` and exclusive `to`. Accepts timestamps with a UTC offset or `YYYY-MM-DD` at midnight UTC. For March 10 only, use `from=2026-03-10&to=2026-03-11`. |
| `sortBy`, `sortOrder` | Sort by `createdAt` (default), `title`, `priority`, or `status`, with `desc` (default) or `asc`. Titles and priority labels are ordered as case-insensitive text. Tickets without an assigned priority appear last in both directions. Ticket IDs break ties in the selected direction. |
| `limit`, `cursor` | `limit` defaults to `25` and accepts `1` to `100`. Send the returned `nextCursor` with the same filters and sorting to request the next page. |
| `includeFilterOptions=true` | Analyst role. Adds scoped distinct values under `filterOptions` for application, category, priority, assignment group, and environment. Options come from the analyst's visible queue before applying search filters. |

Example request

```http
GET /api/tickets?q=remote&category=Access&subcategory=VPN&priority=P2&status=open&sortBy=createdAt&sortOrder=desc&limit=10
```

If no authorized records match, the API returns `{ "items": [], "nextCursor": null }`.

Analyst list items include the latest overall `confidence`, `potentialDuplicateCount`, and an `isSynthetic` flag. A historical match becomes a potential duplicate at a similarity score of `0.80` or greater. Analyst analysis details include `potentialDuplicateThreshold` for consistent highlighting. The dashboard flags `needs_review` analyses as escalated for manual attention.

### Ticket analysis state

`analysisStatus` is `not_requested`, `in_progress`, `recommendation_ready`, or `needs_review`. Ticket responses include `analysisErrorCode`, which is `null` for valid results, and ticket details include `analysis`, which is `null` until a result is saved. Both a valid low-confidence result and an upstream failure can require review. For a valid result, inspect `analysis.result.review`. For a failure, inspect `analysisErrorCode` and use the manual workflow or retry the saved ticket with `POST /api/tickets/:ticketId/analysis`. An interrupted attempt shows `needs_review` with `AI_INTERRUPTED` when its claim expires. Express records `recommendedAt` only when a validated recommendation is saved.

Use a new `Idempotency-Key` for each new ticket submission and reuse it for network retries. Keys are scoped to the submitting employee. They accept up to 128 letters, digits, underscores, hyphens, periods, or colons. Reusing a key with different ticket fields returns `409`. An upstream failure during submission returns `201` because the ticket was created. An explicit analysis attempt surfaces an upstream failure as `502` or `504` after the ticket has been marked for review.

### Analyst feedback and audit history

For a match, use the historical match's `ticketId` as `targetId`. For a recommendation, use its `id`. Express derives the analyst from the session and the version from the saved analysis. Versions start at `1` per ticket. A missing or cross-ticket analysis returns `404`, and a target absent from that analysis returns `400`.

Audit entries include `id`, `ticketId`, `traceId`, `actorId`, `action`, `createdAt`, an allowlisted `details` object, and the `analysisId` and `analysisVersion` when the event is linked to a saved analysis. The ticket detail response carries the same `traceId`. The event sequence covers submission, classification, retrieved evidence, recommendations, confidence, escalation when needed, analyst feedback, and resolution. Analysis events link to the saved request and result snapshots. Audit responses expose outcomes, counts, and scores while omitting ticket text, raw snapshots, evidence excerpts, feedback comments, resolution notes, and credentials. Existing audit records receive trace IDs during migration and retain their original event types.

### MTTR and dashboard analytics (FR-09)

Analytics include only tickets the analyst is authorized to view. Both routes return `dataset`, `isSimulated`, `label`, and `period`. The default `dataset=measured` excludes synthetic tickets and tickets with mock analyses. Select `dataset=demo` for those records, labelled **Simulated demonstration data**. In the seeded database, an analyst in `Demo service desk` can see both demonstration resolution modes.

- Each MTTR cohort returns `{ sampleSize, meanSeconds }`. MTTR uses the actual `resolvedAt` minus `createdAt`. A ticket must be resolved and have a valid, nonnegative recorded duration to contribute. The cohorts use the resolution mode recorded by the analyst. `reductionPercentage` is `(manual mean − assisted mean) / manual mean × 100`. It is `null` when either cohort is empty or manual MTTR is zero. A negative value means the observed assisted mean was higher.
- `totalTickets`, `openTickets`, `resolvedTickets`, `escalatedTickets`, `categoryDistribution`, and `priorityDistribution` describe tickets created in the selected period. Open includes `open` and `in_progress`. Escalated counts distinct tickets with a recorded review or escalation. Distributions include a `null` bucket for missing labels. `totalTickets` is their sample size.
- `feedback` reports `sampleSize` and counts for `useful`, `incorrect`, and `unresolved`, filtered by feedback time. `aiLatency` reports `{ sampleSize, averageMs }` using the elapsed request time for successful, validated FastAPI calls, filtered by analysis time. Mock and unmeasured historical latencies contribute no samples. Recommendation time remains a separate timestamp.
- Date bounds are inclusive `from` and exclusive `to`. MTTR uses the resolution timestamp for filtering. An empty sample has a count of `0` and a `null` mean.

Application errors use `{ error: { code, message } }`. Validation errors may include a `details` array with field messages. The API returns `400` for malformed input, `401` for unauthenticated requests, `403` when a role cannot perform an operation, `404` for missing or inaccessible tickets, and `409` for state conflicts.

## AI adapter behavior

| Variable | Default | Behavior |
| --- | --- | --- |
| `AI_MODE` | `real` | `real` calls FastAPI. `mock` returns a fixed account-lockout fixture without sending a network request. Use the synthetic `ticketId` `FIXTURE-NEEDS-REVIEW` to exercise the clarification fixture. |
| `NODE_ENV` | Unset | Mock mode requires an explicit `development` or `test` value. Backend startup rejects mock mode in all other environments. |
| `AI_SERVICE_URL` | `http://127.0.0.1:8000` | HTTP(S) base URL. A configured path prefix is retained when appending `/analyze`. |
| `AI_TIMEOUT_MS` | `30000` | Deadline for real-mode requests, including reading the response body. Accepts integers from `1` through `120000`. |

`createAiAdapter().analyze(ticket)` selects its mode from the environment at construction. Real mode returns `{ source: "fastapi", result }` and surfaces failures without switching mode. Mock mode returns `{ source: "mock", fixture: "SYNTHETIC_TEST_FIXTURE", result }`. Both modes validate `ticket` and `result` with the shared schemas. `source` and `fixture` are Express-side provenance fields outside the FastAPI payload. Keep the fixture label with the result when exposing it to the UI or audit history.
