-- Disposable migration verification only; runtime never removes ask history.
DROP TABLE ask_receipts;
PRAGMA user_version=2;
