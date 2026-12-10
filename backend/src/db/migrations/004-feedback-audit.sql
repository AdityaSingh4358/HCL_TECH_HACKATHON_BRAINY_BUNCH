ALTER TABLE tickets ADD COLUMN trace_id TEXT;
UPDATE tickets SET trace_id = lower(hex(randomblob(16)));
CREATE UNIQUE INDEX tickets_trace_id_idx ON tickets(trace_id);

ALTER TABLE audit_logs ADD COLUMN trace_id TEXT REFERENCES tickets(trace_id);
UPDATE audit_logs SET trace_id = (SELECT trace_id FROM tickets WHERE tickets.id = audit_logs.ticket_id);
UPDATE audit_logs SET details_json = json_remove(details_json, '$.comment', '$.summary')
WHERE action IN ('feedback_recorded', 'ticket_resolved');
CREATE INDEX audit_trace_id_idx ON audit_logs(trace_id, created_at DESC, id DESC);

ALTER TABLE ai_analyses ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1);
WITH versions AS (
  SELECT id, row_number() OVER (PARTITION BY ticket_id ORDER BY created_at, id) AS version FROM ai_analyses
)
UPDATE ai_analyses SET version = (SELECT version FROM versions WHERE versions.id = ai_analyses.id);
CREATE UNIQUE INDEX analyses_ticket_version_idx ON ai_analyses(ticket_id, version);
CREATE UNIQUE INDEX analyses_feedback_version_idx ON ai_analyses(id, ticket_id, version);

CREATE TABLE analyst_feedback_v4 (
  id TEXT PRIMARY KEY NOT NULL,
  ticket_id TEXT NOT NULL,
  analysis_id TEXT NOT NULL,
  analysis_version INTEGER NOT NULL,
  analyst_id TEXT NOT NULL REFERENCES users(id),
  target_type TEXT NOT NULL CHECK (target_type IN ('match', 'recommendation')),
  target_id TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('useful', 'incorrect', 'unresolved')),
  comment TEXT,
  created_at TEXT NOT NULL CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', created_at, '+0 seconds') IS created_at),
  FOREIGN KEY (analysis_id, ticket_id, analysis_version) REFERENCES ai_analyses(id, ticket_id, version)
) STRICT;

INSERT INTO analyst_feedback_v4 (id, ticket_id, analysis_id, analysis_version, analyst_id, target_type, target_id, decision, comment, created_at)
SELECT f.id, a.ticket_id, f.analysis_id, a.version, f.analyst_id, f.target_type, f.target_id, f.decision, f.comment, f.created_at
FROM analyst_feedback f JOIN ai_analyses a ON a.id = f.analysis_id;

DROP TABLE analyst_feedback;
ALTER TABLE analyst_feedback_v4 RENAME TO analyst_feedback;
CREATE INDEX feedback_analysis_idx ON analyst_feedback(analysis_id, created_at, id);
CREATE INDEX feedback_analyst_idx ON analyst_feedback(analyst_id);
