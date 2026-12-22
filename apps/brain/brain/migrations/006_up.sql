-- Reflection snapshots make period boundaries and proposals stable across retries.
CREATE TABLE reflect_runs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('weekly','monthly')),
  period TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  report TEXT,
  completed_at TEXT,
  UNIQUE(kind,period)
);
CREATE TABLE reflect_actions (
  nonce_hash TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  level_id TEXT NOT NULL UNIQUE REFERENCES level_changes(id),
  expires_at REAL NOT NULL,
  used_at REAL
);
PRAGMA user_version=6;
