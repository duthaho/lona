-- Practice operational state; keep the approved review tables and v1/v2 intact.
ALTER TABLE review_items ADD COLUMN fsrs_json TEXT;
CREATE TABLE practice_receipts (
  message_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL
);
CREATE TABLE practice_generation (
  page_id TEXT PRIMARY KEY REFERENCES wiki_pages(id), job_id TEXT NOT NULL REFERENCES jobs(id)
);
CREATE TABLE practice_deliveries (
  delivery_id TEXT PRIMARY KEY REFERENCES deliveries(id), log_id TEXT NOT NULL REFERENCES review_log(id), local_date TEXT NOT NULL
);
CREATE INDEX review_unanswered ON review_log(item_id, answered_at);
PRAGMA user_version=3;
