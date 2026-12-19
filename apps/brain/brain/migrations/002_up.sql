-- D7: provenance, replay conflict detection and durable ingress quotas.
ALTER TABLE sources ADD COLUMN origin TEXT NOT NULL DEFAULT 'hook' CHECK (origin IN ('hook'));
-- Empty legacy fingerprints fail closed: their original payload cannot be proven after fetch.
ALTER TABLE inbound_receipts ADD COLUMN content_sha256 TEXT NOT NULL DEFAULT '';
CREATE TABLE inbound_rate_events (occurred_at REAL NOT NULL);
CREATE INDEX inbound_rate_time ON inbound_rate_events(occurred_at);
PRAGMA user_version=2;
