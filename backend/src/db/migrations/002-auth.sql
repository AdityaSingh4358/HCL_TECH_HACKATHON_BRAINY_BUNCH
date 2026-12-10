ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'employee' CHECK (role IN ('employee', 'analyst'));
ALTER TABLE users ADD COLUMN assignment_group TEXT;

CREATE TABLE auth_sessions (
  token_hash TEXT PRIMARY KEY NOT NULL,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL
) STRICT;

CREATE INDEX auth_sessions_user_idx ON auth_sessions(user_id);
CREATE INDEX auth_sessions_expiry_idx ON auth_sessions(expires_at);
