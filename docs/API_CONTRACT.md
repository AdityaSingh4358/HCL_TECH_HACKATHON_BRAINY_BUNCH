# ResolveIQ REST API contract

## Express to FastAPI

Express calls `POST http://localhost:8000/analyze` with `Content-Type: application/json` and `Accept: application/json`. The configured local base URL defaults to `http://127.0.0.1:8000`. Express appends `/analyze` to that base. This version defines the JSON fields for the FastAPI implementation. The executable validators are [`analysisRequestSchema` and `analysisResponseSchema`](../backend/src/ai/schemas.js).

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

The browser sends and receives JSON over the same-origin `/api` path. Authentication, ticket creation, listing, detail, status changes, and manual resolution are implemented. AI analysis, feedback, audit history, and MTTR analytics are defined for later implementation.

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
| `POST /api/tickets` | Employee role. Required `title` and `description`, with optional `symptoms`, `affectedService`, `application`, `assignmentGroup`, and `environment`. | `201` with the stored ticket, server-set `createdAt` and `createdBy`, and a `Location` header. The initial status is `open`. |
| `GET /api/tickets/:ticketId` | Ticket ID in the path. | `200` with ticket details, current status, and resolution summary when available. |
| `POST /api/tickets/:ticketId/analysis` | Ticket ID in the path. Express reads the saved ticket and builds the authorized upstream request. | `201` with `analysisId`, `ticketId`, `analyzedAt`, and the adapter envelope described below. |
| `POST /api/tickets/:ticketId/feedback` | `analysisId`, `targetType` (`match` or `recommendation`), `targetId`, `decision` (`useful`, `incorrect`, or `unresolved`), and optional `comment`. | `201` with the recorded review. Express verifies that the target belongs to the analysis and ticket. |
| `GET /api/tickets` | Optional `q`, `application`, `category`, `status`, `assignmentGroup`, `environment`, `from`, `to`, `limit`, and `cursor`. `q` searches title and description. `limit` defaults to `25` and accepts `1` to `100`. | `200` with `{ items, nextCursor }`. Send `nextCursor` with the same filters to fetch the next page. `nextCursor` is `null` when results are exhausted. |
| `PATCH /api/tickets/:ticketId/status` | Analyst role and `{ status }` with `open` or `in_progress`. | `200` with the updated ticket. A resolved ticket returns `409`. |
| `POST /api/tickets/:ticketId/resolution` | Analyst role and `{ resolutionSummary }`. | `201` with `{ id, ticketId, mode, resolutionSummary, resolvedAt }`. Express records `manual` mode and sets the ticket status to `resolved`. A repeated resolution returns `409`. |
| `GET /api/tickets/:ticketId/audit` | Ticket ID in the path and optional `limit` and `cursor`. | `200` with `{ items, nextCursor }`. Authorized entries cover the analysis input, classification, evidence, recommendation, and reviewer decisions. |
| `GET /api/analytics/mttr` | Optional `from` and `to` covering resolution time. | `200` with assisted and manual baseline sample counts and mean resolution durations in seconds. An empty cohort has a count of `0` and a `null` mean. |

Ticket IDs, analysis IDs, and feedback target IDs are opaque application identifiers. Use UTC timestamps in ISO 8601 format. Date filters use an inclusive `from` and an exclusive `to`. Ticket search filters the creation timestamp and returns newest tickets first. Audit history returns newest events first. Both use stable ordering with the record ID as a tie-breaker.

MTTR measures elapsed time from `createdAt` to `resolvedAt` for resolved tickets in each cohort. Express records `recommendedAt` separately when it saves a recommendation. Evaluation defines the assisted and manual cohorts. A human resolving an AI-assisted ticket still counts as assisted under that assignment. Exclude synthetic mock results from measured evaluation cohorts.

Application errors use `{ error: { code, message } }`. Validation errors may include a `details` array with field messages. The API returns `400` for malformed input, `401` for unauthenticated requests, `403` when a role cannot perform an operation, `404` for missing or inaccessible tickets, and `409` for state conflicts. For AI analysis, use `502` for a failed or invalid upstream response and `504` for an upstream timeout. A valid low-confidence result follows the normal analysis response and includes the review or escalation state. Persisted tickets remain available after upstream failures.

## AI adapter behavior

| Variable | Default | Behavior |
| --- | --- | --- |
| `AI_MODE` | `real` | `real` calls FastAPI. `mock` returns a fixed account-lockout fixture without sending a network request. Use the synthetic `ticketId` `FIXTURE-NEEDS-REVIEW` to exercise the clarification fixture. |
| `NODE_ENV` | Unset | Mock mode requires an explicit `development` or `test` value. Backend startup rejects mock mode in all other environments. |
| `AI_SERVICE_URL` | `http://127.0.0.1:8000` | HTTP(S) base URL. A configured path prefix is retained when appending `/analyze`. |
| `AI_TIMEOUT_MS` | `30000` | Deadline for real-mode requests, including reading the response body. Accepts integers from `1` through `120000`. |

`createAiAdapter().analyze(ticket)` selects its mode from the environment at construction. Real mode returns `{ source: "fastapi", result }` and surfaces failures without switching mode. Mock mode returns `{ source: "mock", fixture: "SYNTHETIC_TEST_FIXTURE", result }`. Both modes validate `ticket` and `result` with the shared schemas. `source` and `fixture` are Express-side provenance fields outside the FastAPI payload. Keep the fixture label with the result when exposing it to the UI or audit history.
