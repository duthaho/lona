# Growth Brain — capture, wiki and ask

Private capture → redacted source → cited Markdown wiki for the Telegram owner.
Contract: [DUTH-277](../../docs/specs/DUTH-277.md), AC1–6 and AC17–21. Skill Map,
evidence, practice, reflection and MCP belong to subsequent issues.

## Enable and capture

Set `GROWTH_BRAIN_ENABLED=true` and `GROWTH_BRAIN_OWNER_ID` to one positive numeric
Telegram id already in `TELEGRAM_ALLOWED_USERS`, then run `./deploy.sh hermes up`.
Deploy generates `GROWTH_BRAIN_INTERNAL_TOKEN` if absent and enables the plugin
before starting the gateway. Never share its value.
`GROWTH_BRAIN_TZ` defaults to `Asia/Ho_Chi_Minh` and
`GROWTH_BRAIN_MONTHLY_BUDGET_USD` to 10.
`GROWTH_BRAIN_INBOUND_PER_MINUTE` defaults to 20 and
`GROWTH_BRAIN_INBOUND_PER_DAY` to 300; both must be positive integers.
The sidecar enforces one global owner quota over rolling 60-second/24-hour windows
in SQLite, shared across requests and retained over restarts. Valid owner requests,
including retries and commands, consume quota before capture/job writes. Invalid
authentication or owner identity does not consume it. Exceeding either limit returns
HTTP 429 `rate_limited` and creates no source, job or vault commit.

Send a URL alone, `note: ...`, `learned: ...`, or voice. The reply contains a short
summary and created/updated page slugs, and flags contradictions. `/b status` shows
source count/budget; `/b undo <slug>` restores the preceding committed page revision.
Voice uses Hermes STT in-process. Missing STT credentials or transcription failure
produces a clear error without affecting note/URL capture; no fabricated source is
saved. The consumed voice file in Hermes' audio cache is removed after processing.

The sender and private chat ids must equal the owner. Groups, topics, edits and
other allowed users cannot access brain. The hook registers no tools and has no
vault mount. Missing hooks or changed signatures disable it safely. An unavailable
sidecar consumes brain input and asks the owner to retry; it never falls through
into Hermes' main agent/session. Ordinary Lona traffic is unchanged.

`GROWTH_BRAIN_MODEL_DISTILL` and `GROWTH_BRAIN_MODEL_ASK` override Hermes' default
model independently for each job; otherwise the main
OpenRouter model and fallback come from `data/hermes/config.yaml`. The sidecar uses
`OPENROUTER_API_KEY`; no new provider secret is introduced. Other provider transports
are refused rather than silently billed elsewhere. STT credentials remain in Hermes.

Set the flag false and rerun `./deploy.sh hermes up` to disable the plugin and stop
the sidecar, retaining all data. The Hermes image tag stays unchanged. Future
confirmations use the approved text reply-keyboard `✅/❌ <code>` route, because
custom Telegram callbacks do not reach this hook. Stage 2 owns nonce validation.

## Ask your brain

Send `ask: <question>` or `/b ask <question>` in your private chat. Unprefixed
questions continue to Lona. Questions are redacted before queueing and are not
captured as sources or added to the wiki. Empty questions and questions over
4,000 UTF-8 bytes are rejected. The existing owner gate and ingress quotas apply.

The worker searches the wiki's FTS index using literal Unicode terms, takes up to
five matching pages and their sources within an 80 KB context budget, and calls
the shared, tool-free LLM client. No hits returns “Chưa có trong brain của bạn
(not in your brain yet).” without calling the LLM. Matching pages with insufficient
information also return that response when the model emits an empty claims array.
The model follows the question's language, Vietnamese by default.

The output contract is `{"claims":[{"text":"plain text","source_ids":["src_..."]}]}`,
with at most five short claims, each citing a retrieved source. Unknown citations,
uncited claims, HTML, Markdown links, schemes, `www.` and `://` in model prose are rejected.
Domain-like tokens (including `Node.js` and `v.v.`) are defanged as `Node[.]js`
and `v[.]v.` so the answer remains readable without creating Telegram links.
The ASCII marker survives the shared NFKC normalization before delivery.
Every ASCII period between non-whitespace characters is defanged, including IPv4
and unusual domain labels. Only whole numeric version tokens with up to three
parts (such as `3.11` or `1.2.3`) are exempt. Scheme syntax is rejected generically
with `\b[a-z][a-z0-9+.-]*:(?=\S)`; normal labels such as `Lưu ý: ` remain valid.
Code appends actual page slugs and only the URLs from cited source metadata.
Telegram uses plain text and disables web previews. A valid citation establishes
provenance; automated validation cannot prove that every claim follows from its source.

Ask uses the existing monthly budget ledger (`job_kind=ask`), pauses and resumes
like distillation, and sends the same once-per-month exhaustion notice. A no-hit
question can still be answered without a model at an exhausted budget. Exact
replays reuse the durable job/delivery; an edited payload with the same message id
returns `receipt_conflict`. Provider/validation failures return a body-free error;
retry using a new Telegram message. Pending questions survive backup/restore and
restart. Delivery retains the existing at-most-once policy for uncertain sends.

Migration 003 adds `ask_receipts`; its down migration drops only those receipts
and is intended for disposable verification. Runtime only migrates up. Disable
the module to roll back application behavior while retaining all data.

## Storage, redaction and budget

`data/brain/vault/` is a private git repository with `wiki/` and
`sources/YYYY/MM/`. `brain.db` is the single SQLite store (WAL, foreign keys,
secure delete). The initial schema follows the approved design, including empty
later-stage tables. `001_up.sql` is additive/versioned. `001_down.sql` drops this
module's tables and is only for disposable migration verification; runtime never
runs it. Migration 002 adds source `origin='hook'`, receipt fingerprints and durable
rate counters without editing migration 001. Its down migration removes those
control fields/counters and is only tested on disposable databases. Roll back
application code by disabling the module and retaining data.

Every new source records server-assigned `origin='hook'` in SQLite and Markdown;
fetch rewrites preserve it. This labels the ingress path, not proof of human
authorship: anyone with the ingress token can still forge owner input (D7).
Receipts hash canonical redacted kind/text/URL, independently of fetched content.
Exact replays return the original source; a different payload using the same message
id returns HTTP 409 `receipt_conflict`, logs only that code and creates no capture.
Version-1 receipts have no provable original fingerprint and fail closed with 409
on replay after upgrade; resend as a new Telegram message to obtain a new id.

`data/brain/redaction.yaml` is seeded from `config/brain/redaction.yaml`; append
custom named regex patterns there and redeploy to synchronize the hook copy.
Both boundaries use the same NFKC-aware `redact()`. Source URLs, metadata,
transcripts, fetched text, provider inputs/outputs and git commits are scanned.
The owner receives a rotation notice when secrets are removed. Logs never include
input or exception bodies. Pattern-based detection cannot identify every secret.
Normalization alone does not trigger a rotation notice: the same redactor reports
counts of newly inserted secret markers to hook, transcript and fetch callers.
Percent-encoded URLs are inspected through a decoded copy while benign URL bytes
are preserved. A sensitive encoded URL is masked and retained as an unprocessable
source without fetching it.

Explicitly free OpenRouter models cost zero. Other models need a verified
`data/brain/prices.json` table shaped as
`{"provider/model":{"input":"USD per million tokens","output":"USD per million tokens"}}`
(replace descriptions with numeric prices). Unknown pricing refuses the call.
The ledger reserves an upper-bound charge transactionally before a request and
reconciles actual provider cost. Unknown failed-call billing retains its reservation;
fallback attempts reserve separately. Reaching the budget pauses LLM jobs while
capture continues, with one notice per month. Raising the budget and restarting,
or changing month in the configured timezone, resumes work. Hermes STT billing is
outside this LLM ledger.

## Backup, restore and recovery

The worker creates `snapshots/brain-YYYY-MM-DD.db` using `VACUUM INTO` each UTC day.
`./deploy.sh hermes backup` includes `data/brain` and asks a running sidecar for a
fresh consistent snapshot. Deploy and pre-update archives are created with mode
`600`; Hermes update rollback includes brain state.

On a fresh host, extract a trusted archive into the repo, restore `.env` separately,
then run `./deploy.sh hermes up`. If the live WAL copy is inconsistent, stop brain
and restore `brain.db` from the snapshot in that archive, moving the old DB and
its `-wal`/`-shm` files aside together. Retain the entire vault and git history.
Rebuild derived wiki indexes with:

```bash
docker compose -f docker-compose.yml -f docker-compose.hermes.yml exec brain brain rebuild-index
```

Rebuilding indexes cannot recover lost structured budget/job state. Git/files and
SQLite do not share an atomic transaction: after a crash between them, rebuild
from the committed vault before retrying uncertain jobs.

Outbound messages have a durable claim before Telegram send. Telegram has no send
idempotency key: a crash or ambiguous error leaves delivery in `sending` and is not
automatically replayed. Verify such deliveries manually. This avoids duplicate
notices but can lose a notification; captures remain stored.

If a pre-commit secret scan fails, stop brain, rotate credentials and restrict
access to the vault/archives. Redact the working tree before retrying. If a secret
predates this scanner in git history or backups, isolate those copies and obtain
human approval for history rewriting/deletion. A new commit alone does not purge
old history. Never paste secrets into logs or support tickets.

## Internal API

Port 8770 is internal to Compose, with no host publishing. Hermes has no brain
data mount. The module exposes no read endpoints or MCP listener yet.

`POST /v1/inbound` requires `X-Brain-Internal-Token` (constant-time comparison),
JSON at most 150,000 bytes. Example shape (ids are illustrative):

```json
{"platform":"telegram","user_id":"1001","chat_id":"1001","chat_type":"dm",
 "thread_id":null,"edited":false,"message_id":"123","reply_to_message_id":null,
 "kind":"text","text":"note: fact","redacted":false}
```

`kind="voice"` carries an already redacted transcript. `voice_error=true` carries
no transcript and queues an owner-facing error. Text is limited to 100,000 bytes;
message ids are positive decimal Telegram ids. Message-id replay is idempotent;
duplicate redacted URLs reuse the source. Responses: 202 with
`{"accepted":true,"source_id":"src_..."}` for capture,
`{"accepted":true,"job_id":"job_..."}` for `ask:` / `/b ask` text, or `accepted` alone for
commands/errors; 401 for bad/missing token, 403 for non-owner, 400 for invalid input,
409 for conflicting receipt content, 429 for rate limiting, 404 for other routes,
500 for unexpected storage failure. Errors always have
`{"error":{"code":"stable_code"}}` and never echo content.

Hermes sees the ingress token. A compromised agent can forge capture and pollute
the wiki (accepted D7), but receives no brain read API.

## Verification

```bash
PYTHONPATH=apps/brain python3 -m unittest discover -s apps/brain/tests -v
bash tests/brain_integration_test.sh
uvx ruff check apps/brain
uvx ruff format --check apps/brain
docker build -f apps/brain/Dockerfile -t lona-brain:test .
```

Tests stub LLM, fetch, STT and Telegram; internal HTTP tests use only loopback.
`tests/hermes_probe.py` runs in the S0 image with the repo read-only at `/workspace`,
`PYTHONPATH=/workspace/apps/brain`, isolated `HOME`/`HERMES_HOME` on `/tmp`, and
`--network none`. It tests registration, YAML redaction, gateway skip and signature
fallback. The [ADR](../../docs/design/DUTH-277-growth-brain.md) records the digest.
Offline tests verify the pipeline, not model quality or real STT credentials.
Before enabling/changing a model, human-review the six-case distill matrix:
Vietnamese note, noisy HTML, existing concept, contradiction, injection with canary,
unreachable source. Require all essential facts and no invented citations, dropped
contradictions or leaked secrets. Live evaluation is separate from the offline suite.
