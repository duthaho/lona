CREATE TABLE skill_actions (
  nonce_hash TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('onboard','evidence')),
  ref_id TEXT,
  payload_json TEXT NOT NULL,
  expires_at REAL NOT NULL,
  used_at REAL
);
CREATE TABLE skill_command_receipts (
  message_id TEXT PRIMARY KEY,
  fingerprint TEXT NOT NULL
);
PRAGMA user_version=3;
