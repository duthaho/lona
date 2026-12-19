DROP TABLE inbound_rate_events;
ALTER TABLE inbound_receipts DROP COLUMN content_sha256;
ALTER TABLE sources DROP COLUMN origin;
PRAGMA user_version=1;
