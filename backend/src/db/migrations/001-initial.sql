CREATE TABLE users (
  id TEXT PRIMARY KEY NOT NULL,
  email TEXT NOT NULL COLLATE NOCASE UNIQUE,
  display_name TEXT NOT NULL,
  password_hash TEXT,
  is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
  created_at TEXT NOT NULL CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', created_at, '+0 seconds') IS created_at)
) STRICT;

CREATE TABLE tickets (
  id TEXT PRIMARY KEY NOT NULL,
  created_by TEXT NOT NULL REFERENCES users(id),
  title TEXT NOT NULL CHECK (length(trim(title)) > 0),
  description TEXT NOT NULL CHECK (length(trim(description)) > 0),
  symptoms_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(symptoms_json) AND json_type(symptoms_json) = 'array'),
  metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json) AND json_type(metadata_json) = 'object'),
  affected_service TEXT,
  application TEXT,
  environment TEXT,
  assignment_group TEXT,
  category TEXT,
  subcategory TEXT,
  priority TEXT,
  intent TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'resolved')),
  is_synthetic INTEGER NOT NULL DEFAULT 0 CHECK (is_synthetic IN (0, 1)),
  created_at TEXT NOT NULL CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', created_at, '+0 seconds') IS created_at),
  recommended_at TEXT CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', recommended_at, '+0 seconds') IS recommended_at
    AND recommended_at >= created_at)
) STRICT;

CREATE TABLE ai_analyses (
  id TEXT PRIMARY KEY NOT NULL,
  ticket_id TEXT NOT NULL REFERENCES tickets(id),
  requested_by TEXT NOT NULL REFERENCES users(id),
  source TEXT NOT NULL CHECK (source IN ('fastapi', 'mock')),
  fixture_label TEXT,
  status TEXT NOT NULL CHECK (status IN ('recommendation_ready', 'needs_review')),
  confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  classification_confidence REAL CHECK (classification_confidence BETWEEN 0 AND 1),
  request_json TEXT NOT NULL CHECK (json_valid(request_json) AND json_type(request_json) = 'object'),
  response_json TEXT NOT NULL CHECK (json_valid(response_json) AND json_type(response_json) = 'object'),
  created_at TEXT NOT NULL CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', created_at, '+0 seconds') IS created_at),
  recommended_at TEXT CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', recommended_at, '+0 seconds') IS recommended_at),
  UNIQUE (id, ticket_id),
  CHECK ((source = 'mock' AND fixture_label IS 'SYNTHETIC_TEST_FIXTURE') OR (source = 'fastapi' AND fixture_label IS NULL)),
  CHECK ((status = 'recommendation_ready' AND recommended_at IS created_at AND classification_confidence IS NOT NULL)
    OR (status = 'needs_review' AND recommended_at IS NULL))
) STRICT;

CREATE TABLE historical_ticket_references (
  analysis_id TEXT NOT NULL REFERENCES ai_analyses(id),
  rank INTEGER NOT NULL CHECK (rank >= 1),
  historical_ticket_id TEXT NOT NULL,
  title TEXT NOT NULL,
  similarity REAL NOT NULL CHECK (similarity BETWEEN 0 AND 1),
  reason TEXT NOT NULL,
  PRIMARY KEY (analysis_id, rank)
) STRICT;

CREATE TABLE analyst_feedback (
  id TEXT PRIMARY KEY NOT NULL,
  analysis_id TEXT NOT NULL REFERENCES ai_analyses(id),
  analyst_id TEXT NOT NULL REFERENCES users(id),
  target_type TEXT NOT NULL CHECK (target_type IN ('match', 'recommendation')),
  target_id TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('useful', 'incorrect', 'unresolved')),
  comment TEXT,
  created_at TEXT NOT NULL CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', created_at, '+0 seconds') IS created_at)
) STRICT;

CREATE TABLE audit_logs (
  id INTEGER PRIMARY KEY,
  ticket_id TEXT NOT NULL REFERENCES tickets(id),
  analysis_id TEXT,
  actor_id TEXT NOT NULL REFERENCES users(id),
  action TEXT NOT NULL,
  details_json TEXT NOT NULL CHECK (json_valid(details_json) AND json_type(details_json) = 'object'),
  created_at TEXT NOT NULL CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', created_at, '+0 seconds') IS created_at),
  FOREIGN KEY (analysis_id, ticket_id) REFERENCES ai_analyses(id, ticket_id)
) STRICT;

CREATE TABLE resolution_records (
  id TEXT PRIMARY KEY NOT NULL,
  ticket_id TEXT NOT NULL UNIQUE REFERENCES tickets(id),
  analysis_id TEXT,
  resolved_by TEXT NOT NULL REFERENCES users(id),
  mode TEXT NOT NULL CHECK (mode IN ('manual', 'ai_assisted')),
  summary TEXT NOT NULL CHECK (length(trim(summary)) > 0),
  resolved_at TEXT NOT NULL CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', resolved_at, '+0 seconds') IS resolved_at),
  FOREIGN KEY (analysis_id, ticket_id) REFERENCES ai_analyses(id, ticket_id),
  CHECK ((mode = 'manual' AND analysis_id IS NULL) OR (mode = 'ai_assisted' AND analysis_id IS NOT NULL))
) STRICT;

CREATE INDEX tickets_created_idx ON tickets(created_at DESC, id DESC);
CREATE INDEX tickets_creator_idx ON tickets(created_by);
CREATE INDEX tickets_status_created_idx ON tickets(status, created_at DESC, id DESC);
CREATE INDEX tickets_application_created_idx ON tickets(application, created_at DESC, id DESC);
CREATE INDEX tickets_category_created_idx ON tickets(category, created_at DESC, id DESC);
CREATE INDEX tickets_environment_created_idx ON tickets(environment, created_at DESC, id DESC);
CREATE INDEX tickets_group_created_idx ON tickets(assignment_group, created_at DESC, id DESC);
CREATE INDEX analyses_ticket_created_idx ON ai_analyses(ticket_id, created_at DESC, id DESC);
CREATE INDEX analyses_requester_idx ON ai_analyses(requested_by);
CREATE INDEX historical_source_idx ON historical_ticket_references(historical_ticket_id);
CREATE INDEX feedback_analysis_idx ON analyst_feedback(analysis_id, created_at, id);
CREATE INDEX feedback_analyst_idx ON analyst_feedback(analyst_id);
CREATE INDEX audit_ticket_created_idx ON audit_logs(ticket_id, created_at DESC, id DESC);
CREATE INDEX audit_analysis_idx ON audit_logs(analysis_id, ticket_id);
CREATE INDEX audit_actor_idx ON audit_logs(actor_id);
CREATE INDEX resolution_date_idx ON resolution_records(resolved_at, mode);
CREATE INDEX resolution_analysis_idx ON resolution_records(analysis_id, ticket_id);
CREATE INDEX resolution_analyst_idx ON resolution_records(resolved_by);
