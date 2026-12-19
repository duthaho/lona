CREATE TABLE sources (
  id TEXT PRIMARY KEY,                 -- src_<ulid>
  kind TEXT NOT NULL CHECK (kind IN ('url','note','voice','file','evidence_url')),
  url TEXT, url_sha256 TEXT UNIQUE,    -- URL đã chuẩn hoá; capture trùng URL thì link vào source cũ
  title TEXT, lang TEXT,
  content_path TEXT,                   -- vault/sources/...
  content_sha256 TEXT,
  status TEXT NOT NULL CHECK (status IN ('queued','fetched','distilled','unprocessable','budget_paused','failed')),
  fail_reason TEXT,                    -- 'http_403','timeout','paywall',...; AC5
  redactions_json TEXT NOT NULL DEFAULT '[]',  -- [{"type":"github_pat","count":1}], không bao giờ lưu giá trị
  tg_message_id INTEGER,
  captured_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE wiki_pages (              -- index dẫn xuất từ vault, dựng lại được
  id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
  path TEXT NOT NULL, lang TEXT, last_commit TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE page_aliases (alias TEXT PRIMARY KEY, page_id TEXT NOT NULL REFERENCES wiki_pages(id));  -- chống trang trùng (AC3)
CREATE TABLE page_sources (page_id TEXT REFERENCES wiki_pages(id), source_id TEXT REFERENCES sources(id),
  added_at TEXT NOT NULL, PRIMARY KEY (page_id, source_id));
CREATE TABLE contradictions (
  id TEXT PRIMARY KEY, page_id TEXT NOT NULL REFERENCES wiki_pages(id),
  source_a TEXT NOT NULL REFERENCES sources(id), source_b TEXT NOT NULL REFERENCES sources(id),
  statement TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('open','resolved')), created_at TEXT NOT NULL);
CREATE VIRTUAL TABLE wiki_fts USING fts5(slug UNINDEXED, title, aliases, body, tokenize='unicode61 remove_diacritics 2');

CREATE TABLE skills (
  id TEXT PRIMARY KEY,                 -- sk_<slug>
  parent_id TEXT REFERENCES skills(id),
  name TEXT NOT NULL, description TEXT,
  track TEXT NOT NULL CHECK (track IN ('staff','ai_agents')),
  level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 5),
  target_level INTEGER CHECK (target_level BETWEEN 1 AND 5),
  status TEXT NOT NULL CHECK (status IN ('active','removed')),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE evidence (
  id TEXT PRIMARY KEY,                 -- ev_<ulid>; mã ngắn cho one-tap = e<rowid>
  skill_id TEXT NOT NULL REFERENCES skills(id),
  kind TEXT NOT NULL CHECK (kind IN ('pr','post','video','design_doc','source','other')),
  url TEXT NOT NULL, title TEXT, source_id TEXT REFERENCES sources(id),
  external_key TEXT,                   -- 'gh:duthaho/talentflow#123'
  origin TEXT NOT NULL CHECK (origin IN ('github','distill','manual')),
  status TEXT NOT NULL CHECK (status IN ('proposed','confirmed','rejected','removed')),
  occurred_at TEXT, proposed_at TEXT NOT NULL, decided_at TEXT,
  UNIQUE (external_key, skill_id)      -- không đề xuất lại cùng một PR cho cùng skill
);
CREATE TABLE level_changes (           -- AC15
  id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id),
  from_level INTEGER NOT NULL, to_level INTEGER NOT NULL, justification TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL, period TEXT NOT NULL,          -- '2026-12'
  status TEXT NOT NULL CHECK (status IN ('proposed','confirmed','rejected')),
  created_at TEXT NOT NULL, decided_at TEXT
);

CREATE TABLE review_items (            -- thẻ spaced repetition (FSRS)
  id TEXT PRIMARY KEY, page_id TEXT NOT NULL REFERENCES wiki_pages(id), skill_id TEXT REFERENCES skills(id),
  question TEXT NOT NULL, reference_answer TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('new','learning','review','relearning')),
  due_at TEXT NOT NULL, stability REAL, difficulty REAL, reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
  last_reviewed_at TEXT, retired_at TEXT, created_at TEXT NOT NULL
);
CREATE INDEX review_due ON review_items(due_at) WHERE retired_at IS NULL;
CREATE TABLE review_log (
  id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES review_items(id),
  asked_at TEXT NOT NULL, answered_at TEXT, answer_text TEXT,      -- đã redact
  grade TEXT CHECK (grade IN ('again','hard','good','easy')), explanation TEXT, llm_call_id TEXT
);
CREATE TABLE practice_sessions (       -- AC11/AC13
  local_date TEXT PRIMARY KEY, sent_at TEXT, item_ids_json TEXT NOT NULL, reminder_sent_at TEXT
);

CREATE TABLE jobs (                    -- hàng đợi bền
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('fetch','distill','ask','grade','gen_items','propose_evidence','gh_poll','review_weekly','review_monthly')),
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed','budget_paused')),
  run_after TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE llm_calls (               -- budget ledger (AC21)
  id TEXT PRIMARY KEY, job_id TEXT REFERENCES jobs(id), job_kind TEXT NOT NULL,
  provider TEXT NOT NULL, model TEXT NOT NULL, generation_id TEXT,
  prompt_tokens INTEGER, completion_tokens INTEGER,
  cost_usd REAL NOT NULL, cost_source TEXT NOT NULL CHECK (cost_source IN ('provider_reported','price_table','free','unpriced')),
  month TEXT NOT NULL,                 -- 'YYYY-MM' theo GROWTH_BRAIN_TZ
  created_at TEXT NOT NULL
);
CREATE INDEX llm_calls_month ON llm_calls(month);
CREATE TABLE budget_months (
  month TEXT PRIMARY KEY, budget_usd REAL NOT NULL, exhausted_at TEXT, notice_sent_at TEXT   -- notice đúng 1 lần/tháng
);
CREATE TABLE outbound_messages (       -- map reply của owner về đúng item
  tg_message_id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('quiz','evidence_proposal','level_proposal','skill_map_draft','reply')),
  ref_id TEXT NOT NULL, sent_at TEXT NOT NULL
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- schema_version, gh_cursor, practice_paused, onboarding_state

-- Durable idempotency and outbound delivery; additive stage-1 operational state.
CREATE TABLE inbound_receipts (message_id TEXT PRIMARY KEY, source_id TEXT REFERENCES sources(id));
CREATE TABLE deliveries (id TEXT PRIMARY KEY, text TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('queued','sending','sent')), created_at TEXT NOT NULL);

PRAGMA user_version=1;
