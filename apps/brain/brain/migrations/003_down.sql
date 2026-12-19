DROP INDEX review_unanswered;
DROP TABLE practice_deliveries;
DROP TABLE practice_generation;
DROP TABLE practice_receipts;
ALTER TABLE review_items DROP COLUMN fsrs_json;
PRAGMA user_version=2;
