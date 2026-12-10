ALTER TABLE tickets ADD COLUMN analysis_attempt_id TEXT;
ALTER TABLE tickets ADD COLUMN analysis_lease_until TEXT;
ALTER TABLE tickets ADD COLUMN analysis_error_code TEXT;
ALTER TABLE tickets ADD COLUMN submission_key TEXT;
ALTER TABLE tickets ADD COLUMN submission_fingerprint TEXT;

CREATE UNIQUE INDEX tickets_submission_key_idx ON tickets(created_by, submission_key) WHERE submission_key IS NOT NULL;
