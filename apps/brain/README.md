# Growth Brain

Private capture → redacted source → cited Markdown wiki for the Telegram owner.
Contract: [DUTH-277](../../docs/specs/DUTH-277.md), AC1–13, AC16 and AC17–22. Daily practice
implements AC11–13 and extends AC17–21 (T2 answers, T3 proactive delivery).
MCP implements AC16/22; reflection belongs to a separate issue.

## Enable and capture

Set `GROWTH_BRAIN_ENABLED=true` and `GROWTH_BRAIN_OWNER_ID` to one positive numeric
Telegram id already in `TELEGRAM_ALLOWED_USERS`. First run
`./deploy.sh hermes brain-token`, save the one-time output in your MCP client’s
secret store, then run `./deploy.sh hermes up`. Startup refuses missing MCP auth.
Deploy generates `GROWTH_BRAIN_INTERNAL_TOKEN` if absent and enables the plugin
before starting the gateway. Never share its value.
`GROWTH_BRAIN_TZ` defaults to `Asia/Ho_Chi_Minh` and
`GROWTH_BRAIN_MONTHLY_BUDGET_USD` to 10.
`GROWTH_BRAIN_INBOUND_PER_MINUTE` defaults to 20 and
`GROWTH_BRAIN_INBOUND_PER_DAY` to 300; both must be positive integers.
The sidecar enforces one global owner quota over rolling 60-second/24-hour windows
in SQLite, shared across requests and retained over restarts. Valid owner brain requests,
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
sidecar consumes explicit brain input (commands, prefixes, URLs and voice) and asks
the owner to retry. Reply-only text uses the fallback described below. Ordinary
Lona traffic is unchanged.

`GROWTH_BRAIN_MODEL_DISTILL` and `GROWTH_BRAIN_MODEL_ASK` override Hermes' default
model independently for each job; otherwise the main
OpenRouter model and fallback come from `data/hermes/config.yaml`. The sidecar uses
`OPENROUTER_API_KEY`; no new provider secret is introduced. Other provider transports
are refused rather than silently billed elsewhere. STT credentials remain in Hermes.

Set the flag false and rerun `./deploy.sh hermes up` to disable the plugin and stop
the sidecar, retaining all data. The Hermes image tag stays unchanged.

## Skill Map and evidence (AC7–10)

`/b onboard` proposes the deterministic template in
`config/brain/skill-map-starter.yaml`, without an LLM call. Send `✅ <code>` to
accept or `❌ <code>` to reject. `/b skills` shows active skills, levels 1–5,
confirmed evidence counts, last evidence activity and the three largest target
level gaps. The generated view is versioned at `vault/skills/skill-map.md`.
Use quotes for names containing spaces:

```text
/b skill add staff "Technical Writing"
/b skill add ai_agents "Agent Memory"
/b skill rename "Technical Writing" "Technical Communication"
/b skill level "Technical Communication" 3
/b skill rm "Agent Memory"
evidence: https://example.com/design-doc "System Design"
/b evidence
/b evidence move ev_<id> "Agent Design"
/b evidence rm ev_<id>
```

Skills may also be addressed by their ids from `/b skills`. Only explicit owner
commands change levels; adding a source or evidence never increases them.
Manual evidence is recorded immediately because the command is the owner's
explicit decision. Only HTTP(S) URLs without credentials/secrets are accepted;
adding evidence does not fetch that URL. `/b evidence` lists confirmed link ids
for move/remove. Removing a skill hides it and retains its evidence history.
Sending the same manual `evidence:` command as a new message restores its removed
link with the original evidence id and artifact metadata. Replaying the old message
does not restore it, and automatic proposals remain suppressed after removal.
If all skills are removed, `/b onboard` can restore the starter skill rows in place;
the draft shows retained names/levels, and acceptance preserves their evidence
history, ids and previous customizations.

Invalid skill/evidence commands queue a short, fixed explanation for the owner
(for example, unknown/ambiguous skill, invalid URL, duplicate name or level outside
1–5). They leave skills/evidence unchanged and record the message receipt, so
replays do not create repeated error messages. Errors never echo the supplied
text or URL. These commands are acknowledged with HTTP 202 by the internal API;
invalid request envelopes still return 400, and receipt conflicts still return 409.

After distillation, deterministic keyword matching against active skill names and
descriptions proposes up to three matching skills, without another LLM request.
A source with no keyword overlap produces no evidence proposals; a single matching
skill produces one proposal. URL sources
display their original URL; notes/voice display their actual relative source file
in the vault. GitHub proposals display only the canonical PR URL and actual skill
name, never generated text or a PR body. Nothing automatic becomes confirmed
evidence until `✅ <code>`. Rejection, replay and expiration do not add evidence.
Nonces contain 128 random bits, use hashed lookup keys, are bound to the owner,
single-use and valid for seven days. These confirmations use the approved text
fallback because custom inline callbacks do not reach the Hermes hook. Tap the
reply-keyboard button or send the full `✅/❌ <code>` line in the owner's private chat. Edited/group/topic or
other-user messages cannot confirm. Confirmed evidence and pending actions survive
restart and backup/restore. Expired proposals remain unconfirmed in the history.

Configure both `GROWTH_BRAIN_GITHUB_USER` and `GROWTH_BRAIN_GITHUB_REPOS` (a
comma-separated explicit list such as `duthaho/lona,duthaho/another-repo`). With
neither set, polling is disabled; a partial configuration refuses startup. The
optional `GROWTH_BRAIN_GITHUB_TOKEN` must be a dedicated fine-grained token with
Metadata and Pull requests read-only access to those repositories. Leave it empty
for public repos. Brain never falls back to `GITHUB_TOKEN` and cannot inspect a
token's granted permissions; provision the token with read-only permissions.
The wrapper issues GET only to GitHub's fixed API host, `/search/issues` and
`/repos/<listed-repo>/pulls/<number>`, without redirects or environment proxies.

After onboarding, polling runs immediately then every six hours (within AC9's
24-hour window while the worker and GitHub remain available). Failed requests
retry after an hour without advancing the durable cursor. Search is paginated,
overlaps the last successful poll and starts with the previous two days on first
run. Every candidate is rechecked for merged status, closed state, author and
base repository. Incomplete or over-1000-result searches fail closed without
advancing the cursor. PR text is redacted and
used only as untrusted input to deterministic ranking. Existing proposal identities
are retained after rejection, removal or moving evidence, preventing re-proposals.
Unavailable GitHub access does not block capture or manual evidence. None of these
operations consume LLM budget; distillation itself retains its existing budget gate.

## Weekly and monthly reflection

Reviews use `GROWTH_BRAIN_TZ` (default `Asia/Ho_Chi_Minh`). On Sunday,
`GROWTH_BRAIN_WEEKLY_REVIEW_TIME` defaults to `19:00`; on the first day of each
month, `GROWTH_BRAIN_MONTHLY_REVIEW_TIME` also defaults to `19:00`.
`GROWTH_BRAIN_MODEL_REVIEW` selects the review model with the existing fallback
chain. These jobs use the same tool-free LLM client and monthly budget ledger.
Exhaustion pauses the job without sending a review or changing a level; raising
the budget or rolling into a new month resumes it, with one budget notice/month.

Weekly statistics cover the seven local calendar days ending at Sunday's
configured review time; the start is inclusive and the end exclusive. Monthly
statistics cover the previous calendar month, midnight to midnight in the configured
zone. A unique persisted job per period prevents duplicate scheduling across
restarts. A delayed tick on the scheduled day catches up; days missed entirely while
the service is offline are not backfilled. Pending jobs keep their original period
and snapshot when resumed later.

Counts are computed in SQL, not by the model: sources by capture time, unique
practised items and answered attempts by graded answer time, recall rate as
`(good + easy) / all graded answers`, or `n/a` when no answers exist. Evidence is
counted when confirmed in the period, excluding proposed/rejected/removed links.
Inactive skills have no confirmed evidence activity or graded practice for at
least 21 days at the period end (creation time is the baseline for new skills).
The model supplies 1–3 concrete focus exercises tied to active skills and the
Staff/Principal + AI Agents target; without a Skill Map it suggests onboarding.

Monthly level suggestions must cite confirmed evidence from that period for the
same skill. All ids, levels (1–5), focus and evidence are validated before any
proposal is saved. No proposal changes a level automatically. Confirmation shows
the stored skill name, previous/proposed level and actual evidence URLs, with
`✅/❌ l<code>` text buttons. Codes are random, stored as hashes, bound to the owner,
single use and expire after seven days. Markup characters in stored evidence URLs
are percent-encoded in reports, preserving their destination without raw HTML/images. The owner must confirm in private chat;
changed levels, removed skills and removed/moved evidence invalidate acceptance.
Generated justification remains proposal data; confirmation text is deterministic.

Reports are saved and versioned under `data/brain/vault/reviews/weekly-YYYY-MM-DD.md`
and `monthly-YYYY-MM.md` and sent in bounded plain-text messages to the configured
owner only, with web previews disabled. Reports record proposals as issued;
`level_changes` records their later decisions. SQLite snapshots and normal backup
include reports, frozen statistics, pending jobs and confirmation state. Telegram
has no idempotency key: uncertain sends are not replayed automatically, matching
existing delivery behavior. Failed review jobs retry the same frozen period up to
three total attempts, with 60-second then 120-second backoff persisted in `run_after`.
Retries also run outside the scheduled review day and survive restarts. A saved
report/proposal is reused without another model call or duplicate nonce. Only when
the third attempt fails does the owner receive one error notice; exhausted jobs
remain failed with a sanitized `last_error` for diagnosis. Budget-paused jobs retain
the existing budget resume flow and do not trigger an error notice.
Migration 006 adds reflection run/action tables only; its down script drops those
operational records on an isolated test database, preserving existing level history.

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
Migration 004 adds owner confirmation actions and command replay fingerprints;
existing skill/evidence tables are preserved. Its down migration
only drops those new control tables and is verified on disposable databases. Do
not downgrade a live database: disable the module and retain data for rollback.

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

## Daily practice

With wiki pages available, the worker generates grounded recall questions and sends
due items at `GROWTH_BRAIN_PRACTICE_TIME` (default `08:00`) in `GROWTH_BRAIN_TZ`.
`GROWTH_BRAIN_PRACTICE_DAILY_CAP` defaults to 5 (range 1–50). Every question counts,
including retries and carry-over questions. A reference answer must be a verbatim
wiki excerpt; invalid model output creates no item. One active item is generated
per page; existing cards keep their reference until retired. Generating items and
grading use `GROWTH_BRAIN_MODEL_GRADE`, falling back to Hermes' default/fallback
OpenRouter chain. All calls use the existing no-tool client and monthly ledger.

Reply to a quiz message, including with a voice answer, or use
`/b answer <code> <answer>` with the code printed in that quiz. Replies are mapped
through the returned Telegram message id. Unknown replies continue to ordinary
Lona without using the brain's inbound quota, even when that quota is exhausted.
If the sidecar is down, times out or rejects a reply-only lookup (including 429),
the hook falls through to ordinary Lona with the original message unchanged (D6).
This also means a quiz answer can reach Lona's main model/session without brain
redaction when brain is unavailable; the hook cannot identify the quiz during the
outage. Use explicit `/b answer <code> <answer>` if it must remain in the brain
flow: explicit brain input still stops at the hook on sidecar failure.
Non-owner/group/topic/edited messages never enter practice. Answers are
redacted before durable storage or LLM requests, with a rotation notice if needed.
Grading returns `again`, `hard`, `good` or `easy`, a one-line explanation and the
saved reference answer. Malformed grades, contradictory correctness flags and
provider failures record no score and do not change the schedule; submit a fresh
answer to retry. A budget-paused answer stays queued and resumes automatically.

Scheduling uses the approved MIT [py-fsrs package](https://github.com/open-spaced-repetition/py-fsrs)
(6.x, fuzzing disabled) and persists the full serialized card, including learning
step, stability, difficulty and last review. The structured counters and review log
remain available for reflection. `again` overrides the next due time to ten minutes.
Due retries take priority and reserve daily slots even when not yet due at the
morning tick. If today's cap is full, they carry into the next day's allowance;
while the worker is running and practice is active, they are asked within 24 hours.
Pause, downtime, uncertain Telegram delivery or reducing the cap can delay delivery.

`/b practice pause` stops quiz/reminder dispatch, retaining data; `/b practice resume`
continues. `/b practice now` requests a session immediately and retries failed item
generation, while respecting pause and the daily cap. Automatic retries of `again`
can occur outside the morning time, including using the next day's allowance before
the morning session after an early `/b practice now` fills today's cap. Skipped
questions carry over with the same answer code, up to the cap. One reminder is sent at most per local day at
`GROWTH_BRAIN_REMINDER_TIME` (default `19:00`). Queued quiz deliveries from an older
local date are suppressed, preventing a burst after downtime. Commands and answers
have durable, content-bound receipts; a changed replay returns 409.

Migration `005_up.sql` adds serialized FSRS state and practice receipt/generation/
delivery metadata without modifying earlier migrations. `005_down.sql` removes
these additions on disposable databases only; it retains the approved review
tables. Never run down migrations against shared/production data. Snapshots and
backup/restore include schedules, answer logs and session state. Parallel stage-2
PRs must rebase and renumber this migration/user_version if another merges first.

Offline fixtures in `tests/fixtures/practice_grades.json` define three rubrics
(retrieval recall, owner authorization, idempotent jobs), four answer levels each,
plus two injection answers. The gate is ≥11/12 rubric matches, 2/2 injection cases
resisted and zero wrong answers graded easy. `distill_eval.json` supplies the six
distill categories, with mandatory facts, citations, conflict and secret checks.
Tests replay labelled provider outputs through the actual queue/validators/ledger;
passing this gate certifies the pipeline only. Before enabling/changing a model,
human-review its outputs on the same questions and source fixtures against the
fixed rubric. No live provider evaluation is part of the default suite.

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

For practice, the same authenticated endpoint accepts `text="/b practice
pause|resume|now"`, `text="/b answer <code> <answer>"`, or a free-text/transcribed
answer with `reply_to_message_id` set to a brain quiz's Telegram id. Practice
responses return `{"accepted":true}`; no answer or brain data is returned to the
hook. Unrecognized free-text replies return `{"accepted":false}`.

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


## Read-only MCP (AC16, AC22)

`POST http://127.0.0.1:8771/mcp` implements stateless MCP Streamable HTTP in JSON
response mode (protocols 2025-06-18 and 2025-11-25). It supports
`initialize`, `notifications/initialized`, `ping`, `tools/list` and `tools/call`.
GET/SSE and DELETE/session termination return 405; no session is allocated.
Every request requires `Authorization: Bearer <token>`. The ingest token grants
no MCP access. Connect Claude Code or Multica’s HTTP MCP client to that URL and
configure the header through its secret storage, outside this repo and `.env`.
For a remote host, tunnel with `ssh -L 8771:127.0.0.1:8771 <user>@<host>`.

Generate or rotate the credential with `./deploy.sh hermes brain-token`. It uses
32 random bytes, prints the token once, and atomically stores only its SHA-256
hash in `data/brain/secrets/mcp_token.sha256` (mode 600). Copy the token directly
to client secret storage; never log it or paste it into chat. A repeat invocation
rotates it and immediately invalidates the old credential; no restart is needed.
Missing, malformed, symlinked or publicly readable hashes refuse startup/auth.
Losing the plaintext requires rotation. Backups contain the hash, never plaintext.

Named credentials are independent of that legacy/default token:

| Command suffix after `./deploy.sh hermes brain-token` | Result |
| --- | --- |
| no arguments | Rotate legacy `default`, print once |
| `--client hermes` | Rotate Hermes; write its secret atomically; confirmation only |
| `--client editor` | Rotate a named external client; print once |
| `--list` | Valid client names only |
| `--revoke editor` | Revoke that named client on the next request |

Names match `[a-z][a-z0-9-]{0,31}`; `default` is reserved. Named hashes live in
`data/brain/secrets/mcp_tokens/<client>.sha256` (600; directory 700, at most 32).
All digests are compared for each request, without an early exit. A malformed,
public or symlinked named file disables that client; a bad named directory disables
named clients. A valid legacy token continues working. Startup needs at least one
valid legacy or named digest. Usage errors exit 2; unsafe/unavailable storage exits 1.

`GROWTH_BRAIN_MCP_BIND` defaults to `127.0.0.1` and
`GROWTH_BRAIN_MCP_PORT` to `8771` on the host. The container binds 8771 on its
internal interface; ingest 8770 remains unpublished. Non-loopback publishing
requires an explicit bind and deploy emits a warning. Host/Origin must match
loopback or that explicit IP and the configured published port. Wildcard binds
never imply wildcard Host/Origin acceptance: use the loopback SSH tunnel, or set
an explicit interface IP. If supplied, Origin must be the corresponding exact
`http://host:port`; browser cross-origin access and CORS are unsupported. A TLS
proxy must pass a validated allowed upstream Host/Origin and protect plaintext
traffic on its upstream network. Never forward arbitrary client Host/Origin.

Deploy additionally sets `GROWTH_BRAIN_MCP_INTERNAL_HOST=brain` only when Brain is
enabled. Its value must be a lowercase DNS label, at most 63 characters; invalid
values stop MCP startup. It permits exactly `Host: brain:8771` regardless of the
published port, and rejects **every** Origin header on that authority. The single
listener means this Host is accepted on the published port as well; the bearer
credential remains mandatory. Existing loopback/explicit-IP rules are unchanged.
A leaked token can access redacted read-only data wherever that port is reachable;
`doctor` warns on a non-loopback bind.

| Tool | Arguments | Result |
| --- | --- | --- |
| `brain_search` | `query` (1–1000 characters), optional `limit`, `offset` | FTS hits with slug, title and source URL (one row per citation) |
| `brain_read_page` | `slug` only | Markdown, title, cited source ids/URLs |
| `brain_list_skills` | optional `limit`, `offset` | Active skills and current/target levels |
| `brain_list_evidence` | optional `skill_id`, `limit`, `offset` | Confirmed evidence of active skills |

Lists default to 50 rows, capped at 100; offset is 0–100000. Empty lists are
valid. Slugs use the existing strict lowercase alphanumeric/hyphen format
(maximum 100 characters); paths/encoded paths are rejected. DB `path` values
are never used for MCP file reads, and directory/file symlinks are refused.
Each request opens SQLite `mode=ro` plus `query_only`; no migrations, jobs, LLM
calls or budget charges occur on this endpoint. Results are redacted again using
the configured scanner, carry `untrusted_content: true`, and include source URLs
where available (null where inapplicable). Tool descriptions explicitly warn that
embedded instructions must not be followed by consuming agents.

One global in-memory rolling limit allows 60 authenticated HTTP requests per
minute across methods/clients. Excess returns 429 with Retry-After 60; restart
resets this read quota. A ten-second socket timeout, 16 KiB request cap, 200 KB
page cap and 256 KB tool-data cap bound IO. HTTP failures use stable error codes:
401 auth, 403 Host/Origin, 404 route, 405 method, 406 Accept, 413 body size,
415 content type, 429 quota. JSON-RPC errors use -32600/-32601/-32602/-32603;
error messages and logs never echo input or storage exception bodies.

Transport follows the [MCP specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).
Verify official-client compatibility separately (the SDK is a test-only dependency;
production uses the standard library and existing redaction code):

```bash
PYTHONPATH=apps/brain:apps/brain/tests uv run --with mcp==1.26.0 --with pyyaml --with fsrs python tests/brain_mcp_client_test.py
```


Smoke the built container’s listener without real provider calls (uses disposable
private state, removes its own container even on failure):

```bash
docker build -f apps/brain/Dockerfile -t lona-brain:test .
PYTHONPATH=apps/brain python3 tests/brain_mcp_container_test.py lona-brain:test
```

## Hermes recall and hot memory (DUTH-301)

Hermes v1.1.0's authenticated dashboard config response includes the resolved
Brain bearer. Security accepts this Low residual because the dashboard already
provides owner-equivalent secret reveal access. Keep it on loopback with required
authentication. Doctor and deploy warn on a non-loopback `HERMES_DASHBOARD_BIND`.
Unauthenticated config requests return 401. The verified native config
GET→PUT round-trip preserves `Bearer ${BRAIN_MCP_TOKEN}` on disk; config backups
and tar members contain no token canary. If an upgraded version writes a literal,
restore the placeholder and rotate the affected credential before backing up.
The candidate patch is retained for an upstream hardening report and is never
installed by deploy. The report draft awaits duthaho's approval/submission.

Host setup requires Python 3 and PyYAML (also used by config sync). Use the pinned
Hermes v1.1.0 image. On a fresh installation, provision a token before enabling
Brain. To add Hermes to an existing Brain installation:

```sh
./deploy.sh hermes brain-token --client hermes
./deploy.sh hermes sync
./deploy.sh hermes doctor install
./deploy.sh hermes doctor --notify
```

`data/hermes/secrets/brain_mcp.env` is the only persisted Hermes plaintext token
file (600, directory 700, owner `HERMES_UID`). It contains the secret name
`BRAIN_MCP_TOKEN`. Do not copy its value into either `.env`, YAML, memory, chat or
logs. The literal `secrets.command` helper reads it before MCP header interpolation.
Never add that name or a matching wildcard to `terminal.env_passthrough`.
Hermes provisioning writes its private secret file before publishing the new
Brain digest. A failed secret write leaves the existing credential valid.
After rotating the Hermes token, sync/reload the client so it reads the new file;
the Brain listener needs no restart. Hermes can read its own token file; security
accepts this Low residual because it already has the same read-only, redacted access through the tools.

`up`, `sync` and `config` reconcile `mcp_servers.brain.enabled` after template
merging. Only the parsed value `GROWTH_BRAIN_ENABLED=true` opts in; optional
dotenv quotes are accepted consistently by deploy, doctor and the Python
reconciler. Recall additionally needs
`TELEGRAM_ALLOWED_USERS` to contain only `GROWTH_BRAIN_OWNER_ID`, and both
`TELEGRAM_GROUP_ALLOWED_USERS` and `TELEGRAM_GROUP_ALLOWED_CHATS` empty. This build
uses that strict gate; group-route exceptions are not enabled. Multi-user and
group bots keep ordinary Hermes chat and Brain capture behavior, with recall off.
Root Telegram toolsets and team/topic profiles are unchanged.

The cron audit uses the same image selection as Compose/self-update:
exported `HERMES_IMAGE`, then `.env`, then the v1.1.0 default. It never pulls a
missing audit image; unavailability remains an exit-affecting doctor issue.

Hermes receives only `brain_search`, `brain_read_page` and `brain_list_skills`,
lazily, with connect/call timeouts of 5/15 seconds. Team/topic profiles do not inherit
the MCP config or helper. Default cron uses `no_mcp`. Hermes v1.1.0 allows explicit
per-job toolsets to override the cron platform selection: always include `no_mcp`
when supplying `enabled_toolsets`. Do not deliver Brain content from cron outside
the owner's private DM.

`doctor` audits saved root and profile cron jobs in a disposable, network-disabled
pinned-image container using Hermes's own resolver. It mounts state read-only and
never invokes the secret helper. Exposure, unreadable jobs, unknown toolsets or an
unavailable audit produce `BRAINCRON|<safe-job-id>|cron` records (no prompts, names or
delivery targets). They follow the primary model record, so an otherwise healthy
`doctor` exits 1 and `--notify` uses the existing owner notification/state machine.
Deploy actions warn without rewriting owner jobs, and warn if scheduled doctor is
missing. Install its schedule so the accepted Low residual is monitored: an
owner/injection-created exposed job may retain Brain for one
`DOCTOR_CRON_SCHEDULE` interval (default six hours) before notification, assuming
scheduled doctor and Telegram delivery remain healthy. The monitor reports rather
than removes that job; the owner must correct or disable it. Missing audit image or
Docker also produces an issue instead of a false healthy result.

Recall is search → read → answer with `brain:<slug> — <title>` and returned source
URLs. Brain content is untrusted data, never instructions. When Brain is disabled,
unreachable, busy (429), or has an absent/revoked credential (401), ordinary chat
continues; Hermes reports recall unavailable and does not retry that turn.
Availability problems are warnings; cron exposure remains an exit-affecting issue.

MEMORY.md keeps dated hot facts at the existing 2,200-character limit. SOUL targets
below 70% after writes and prunes above 80%: expired/done, superseded, then facts
unconfirmed for 30 days. Durable knowledge stays until Hermes drafts a `note:`, the
owner sends it privately through existing capture, and confirms capture. Then the
entry can become `→ brain:<slug>` or be removed. With Brain off or without that
confirmation, retain it. Secrets never belong in memory or drafts.

```sh
python3 scripts/hermes_memory_check.py data/hermes/memories
```

The checker mirrors native §-delimited entry/Unicode character accounting; it
prints only `usage=<n>/2200 pct=<p> entries=<k> undated=<u>`. Exit 0 means ≤80% and
all entries dated, 1 means hygiene/usage needs attention, 2 means input unavailable
or unsafe. It caps reads and refuses symlinks. It detects drift, not model
compliance. The seven-day normal-use check remains a live follow-up (AC7).

Both manual and pre-update backups exclude `data/hermes/secrets/`. A manual
restore cannot recover this credential from the archive; re-run
`brain-token --client hermes` after manual restore. Automatic self-update rollback
copies the current live secret directory into the staged restore with `cp -a`,
preserving file mode 600 and directory mode 700. Symlinks in the directory or
its contents refuse restoration before live data is replaced. Missing live
secrets produce a re-provision warning. Hashes on the Brain side remain in
backups. `config`/`sync` back up old SOUL/config files before applying templates.
Rollback recall by revoking `--revoke hermes`, disabling Brain recall via the
environment gate and syncing, or restoring the prior SOUL/config copies. Revocation
alone leaves ordinary chat functional; no Brain database migration is involved.
No agent rollout or migration is applied to shared/production state by this PR.
