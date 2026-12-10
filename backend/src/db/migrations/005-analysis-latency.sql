ALTER TABLE ai_analyses ADD COLUMN latency_ms REAL CHECK (latency_ms >= 0);
