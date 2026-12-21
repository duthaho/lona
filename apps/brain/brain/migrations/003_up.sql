-- Ask receipts persist replay/conflict protection without creating capture sources.
CREATE TABLE ask_receipts (
  message_id TEXT PRIMARY KEY,
  question TEXT NOT NULL,
  job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id)
);
PRAGMA user_version=3;
