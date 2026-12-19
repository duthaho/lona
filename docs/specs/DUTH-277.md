# DUTH-277: Growth Brain, a second brain module for skill and career growth

## Context and problem

duthaho wants a "second brain" that helps him grow his skills and career. His stated target is Staff/Principal Engineer and AI Agents specialist. He has no existing notes to migrate. He wants to use it by chatting with lona over Telegram. He accepts sending his data to cloud LLM providers. He wants it built as a module of lona, not as a separate product.

Most second-brain systems fail because of the collector's fallacy: saving material feels like learning it, so the vault grows while skills don't. The owner also spends time organising notes instead of practising and shipping work. This module has to avoid that. It measures progress by demonstrated skill and produced work, not by note count. The LLM does the filing, so the owner never has to organise anything by hand.

Raw activity already exists and can serve as evidence of skill: PRs in duthaho's GitHub repos, posts on duthaho.dev, the weekly tech newsletter and the Studio Team videos. Today none of it is linked to a skill model or a goal.

## Goals

- G1: **Capture with no friction.** Any link, note, voice note or file sent to the lona bot is stored and processed without the owner choosing a folder or tag.
- G2: **LLM-maintained wiki.** Captured sources are distilled into a Markdown wiki of concept pages. The LLM creates, updates and cross-links the pages and flags contradictions. The owner never files anything.
- G3: **Skill Map with evidence.** A skill tree aligned with the Staff/Principal + AI Agents target. Each skill has a self-declared level and a list of evidence items (PR, post, video, design decision, captured learning), each linking to a source.
- G4: **Practice.** Daily recall questions on Telegram, scheduled by spaced repetition and drawn from the wiki. Answers are graded, and the next review date adapts to the grade. Weak skills get targeted exercises.
- G5: **Reflect.** A weekly and a monthly review on Telegram. It covers what was learned, practised and produced, which skills moved, the gaps against the target and the suggested focus for the next period.
- G6: **Context for other agents.** Other agents can query the brain read-only (for example "what do I know about X", "my past decisions on Y"), so Claude Code and Multica agents can use the owner's context.
- G7: **Owned and portable.** The source of truth is plain Markdown plus a small structured store in lona's `data/`. Everything is covered by `deploy.sh … backup` and can be opened in Obsidian.

## Non-goals

- Importing notes from Notion, Obsidian or other tools. The owner has none.
- Multi-user support or sharing. This is single-owner, like lona itself.
- Local or offline models. Cloud LLMs through lona's existing provider configuration are accepted.
- A rich web UI in the first release. Telegram is the primary interface. A read-only view in the existing dashboard (Cohub) is optional and comes later.
- Supporting the OpenClaw runtime in the first release (see Constraints).
- Automatic career actions such as applying to jobs or writing a CV. The Skill Map evidence makes these possible later, but they are out of scope.
- Calendar or email ingestion.
- Automatic ingestion of duthaho.dev posts, the newsletter or Studio Team videos as evidence. In this release they are added by hand with `evidence:` (AC10); automatic feeds are a follow-up.

## Users and use cases

Single user: **duthaho (owner)**, a senior engineer who already uses lona on Telegram and runs the Multica Build and Studio teams.

- **UC1 Capture:** He reads an article on agent memory and forwards the link to the bot. Later he sends "learned: pgvector HNSW needs ef_search tuning for recall".
- **UC2 Ask:** "What do I know about RAG evaluation?" He gets an answer grounded in his own wiki pages, with citations to the sources he captured.
- **UC3 Practice:** Every morning the bot asks recall questions, up to the daily cap (default 5). He answers in free text, the bot grades each answer and reschedules it.
- **UC4 Evidence:** After a PR on talentflow merges, it shows up as evidence under "Security: data protection" after his one-tap confirmation.
- **UC5 Reflect:** On Sunday evening he gets a weekly review: four sources learned, two PRs merged and one video added as evidence, "Distributed systems" has had no activity for three weeks, so next week's suggestion is a design exercise.
- **UC6 Agent context:** While working in Claude Code, an agent asks the brain for his past architecture decisions on multi-tenancy before proposing a design.

## Acceptance criteria

Capture and wiki
- AC1: Given the bot is running, when the owner sends a URL with no command, then within 2 minutes the source is stored (original URL, fetched text, capture time) and the bot replies with a 1–3 line summary and the wiki pages it created or updated.
- AC2: Given the owner sends a free-text note prefixed `learned:` or `note:`, or a voice note, then it is stored as a source (voice notes are transcribed) and distilled into the wiki in the same way as AC1.
- AC3: Given a new source covers a concept that already has a wiki page, when it is distilled, then the existing page is updated in place (no duplicate page) and the page lists every source it draws on.
- AC4: Given a new source contradicts a statement on an existing page, then the page records the contradiction with both sources, and the bot's reply mentions it.
- AC5: Given a URL that cannot be fetched (paywall, 4xx/5xx, timeout), then the bot says so plainly, keeps the URL as an unprocessed source, and does not invent content.

Ask
- AC6: Given the owner asks a question in chat, then the answer uses only his wiki and sources, cites the pages or sources used, and says "not in your brain yet" instead of guessing when nothing relevant exists.

Skill Map
- AC7: Given first use, when the owner runs the onboarding command, then a starter Skill Map for Staff/Principal Engineer + AI Agents is proposed. He can accept, edit, add or remove skills by chat, and the result is saved.
- AC8: Given the Skill Map exists, when the owner asks for it, then he sees each skill with its level (1–5), evidence count, last activity date, and the top gaps.
- AC9: Given a configured GitHub account and repo list, when a PR authored by the owner is merged, then within 24 hours it is proposed as evidence for one or more skills, and it is recorded after one-tap confirmation in Telegram.
- AC10: Given a new captured source, when it is distilled, then it is proposed as evidence for 1–3 named skills from the Skill Map, using the same propose → one-tap confirm flow as AC9. Nothing is recorded without confirmation. The owner can also add any URL (blog post, video, design doc) as evidence with `evidence: <url> <skill>`, and can move or remove any evidence link by chat.

Practice
- AC11: Given wiki pages exist, at the configured daily time in the configured timezone (default Asia/Ho_Chi_Minh), then the bot sends up to the daily cap of recall questions (configurable, default 5) generated from due pages. Due dates follow a spaced-repetition schedule.
- AC12: Given the owner answers a question, then the bot grades it (again / hard / good / easy, with a one-line explanation and the reference answer) and reschedules the item. An item answered "again" is asked again within 24 hours.
- AC13: Given the owner skips a session, then no more than one reminder is sent that day, and due items carry over without piling up beyond the daily cap (AC11).

Reflect
- AC14: Given a week of activity, every Sunday at the configured time in the configured timezone, then the bot sends a weekly review covering sources captured, items practised and recall rate, evidence added per skill, skills with no activity for 21+ days, and 1–3 concrete focus suggestions tied to the target.
- AC15: Given a month of activity, on the first day of the month in the configured timezone, then a monthly review shows level-change suggestions per skill, each justified by evidence. Levels change only after the owner confirms.

Agent context
- AC16: Given an MCP-capable client configured with the brain's endpoint and a token, then it can search the wiki, read a page and list skills/evidence. It cannot write, and requests without a valid token are rejected.

Ownership and operations
- AC17: Given the module is enabled, then all brain data lives under lona's `data/` directory as Markdown pages plus a single structured store, and `./deploy.sh hermes backup` includes it. A restore on a fresh host brings back the wiki, Skill Map, evidence and the review schedule.
- AC18: Given the module is disabled in `.env`, then lona behaves exactly as before and no brain jobs run.
- AC19: Given the owner is configured as exactly one numeric Telegram user id (a dedicated setting such as `GROWTH_BRAIN_OWNER_ID`, which must also be in `TELEGRAM_ALLOWED_USERS`), when a message reaches the bot from any other id, including other allowed users and members of allowed groups, then the brain neither stores it nor answers from brain data (capture, ask, Skill Map, practice, reviews). The brain works only in the owner's private chat with the bot; brain commands sent in a group get no brain response. When the owner id is unset or not in the allowlist, the module refuses to enable and logs why.

Security and cost
- AC20: Given a message or fetched page containing a secret that matches the redaction patterns (at minimum: OpenRouter/OpenAI-style `sk-…` keys, GitHub `ghp_…`/`github_pat_…` tokens, Telegram bot tokens, AWS access key ids, PEM private key blocks, and `Authorization: Bearer …` values), when it is captured, then neither the stored source, the wiki, the logs nor any LLM request contains the secret value; a `[REDACTED:<type>]` marker takes its place and the bot tells the owner a secret was removed. The pattern list is configurable and covered by tests.
- AC21: Given the month's LLM spend reaches the configured budget (default USD 10), when any LLM job would run, then distill, grade, ask and review jobs stop, capture keeps storing sources as unprocessed, and the bot sends exactly one notice that month. When the budget is raised or the month rolls over, the queued sources are processed.
- AC22: Given the default configuration, when the module is running, then the MCP endpoint listens only on 127.0.0.1 on the host. Exposing it on another interface requires an explicit bind setting in `.env`.

## Constraints

- **Runtime:** Hermes first. Hermes already provides Telegram, memory, skills, cron jobs, plugins and the Cohub control plane, which this module builds on. OpenClaw support is deferred.
- **Integration shape:** It ships inside the lona repo, is deployed by `deploy.sh`, and is configured only through `.env` and `config/`. It follows the existing Hermes skill/plugin and Compose overlay patterns. Đông-SA decides at the `plan` step whether it is a Hermes plugin, a sidecar service, a Cohub workflow set, or a combination.
- **Models:** Uses lona's existing provider configuration (OpenRouter or a subscription provider). No new provider secrets. The default must work on the configured model chain. Model choice per job (distill, grade, review) must be configurable.
- **Cost:** It must have a configurable monthly LLM budget. When the budget is reached, it degrades to capture-only and tells the owner. The monthly target is a product decision for duthaho; the default proposal is USD 10/month.
- **Privacy:** Cloud LLMs are accepted, but secrets must never be stored. Tokens or keys pasted into chat are redacted before storage and before being sent to an LLM. The MCP endpoint binds to loopback by default, like the other lona dashboards.
- **Language:** Wiki pages are written in the language of the source. Chat replies follow the owner's language (Vietnamese by default).
- **Backup path:** `./deploy.sh hermes backup` archives only `data/hermes` and `data/cohub` today. The plan must either keep all brain data under `data/hermes/` or add its path to the backup list, so AC17 holds.
- **Storage:** Markdown is the source of truth for wiki pages. The structured store is limited to what Markdown handles poorly (review schedule, evidence links, budget). No new database server unless Đông-SA justifies it.

## Risks

- **Wiki drift or hallucinated merges.** The LLM can corrupt good pages while updating them. Mitigation: every page edit is versioned (git inside the vault), every claim cites its source, and pages can be rolled back.
- **Free-model quality.** OpenRouter free models may grade or distill poorly. Mitigation: per-job model configuration, and a small evaluation set in tests.
- **Notification fatigue.** Too many quizzes and reviews will get muted. Mitigation: daily caps, one reminder at most, and configurable schedule plus pause.
- **Self-assessed levels are vanity metrics.** Mitigation: a level changes only with evidence plus owner confirmation, and evidence links to real artifacts.
- **GitHub token scope.** The shared `GITHUB_TOKEN` may have write access. Mitigation: do not reuse it. Use an optional dedicated read-only token (`GROWTH_BRAIN_GITHUB_TOKEN`), or unauthenticated search for public repos, limited to listed repos (Plan D2).
- **Prompt injection from captured web pages.** A captured page could instruct the agent. Mitigation: fetched content is treated as data. Distillation runs without tools that have side effects. Hoàng-Security does a threat model at `plan`.
- **Scope creep.** This is a multi-stage product. Mitigation: staged delivery, with each stage usable on its own.

## Open questions

None open for spec review. These decisions are defaulted. duthaho must confirm or override each one explicitly in the plan-approval comment:
- Hermes-only first release (Constraints). Owner: duthaho.
- Default LLM budget of USD 10/month. Owner: duthaho.
- Repos counted as evidence default to all public repos of `duthaho` on GitHub. Owner: duthaho.
- Owner id, daily cap (5) and timezone (Asia/Ho_Chi_Minh) defaults (AC11, AC19). Owner: duthaho.

## Rollout and rollback

- Behind a single `.env` flag (for example `GROWTH_BRAIN_ENABLED`, default off). Existing deployments are unaffected until it is enabled.
- Delivered in stages. Each stage is usable on its own: capture+wiki+ask → Skill Map + evidence → practice → reflect → MCP access.
- Rollback: set the flag off and redeploy. Data under `data/` is left untouched so it can be re-enabled later. The backup taken before each update follows lona's existing update flow.

## Plan

Inputs on DUTH-277: technical design by Đông-SA, test plan by Diễm-QA and threat model by Hoàng-Security. They are in the plan-input thread on the issue, all based on this spec @ `07dffa4`. This section is the reconciled version. Where they differ, the decision is recorded under "Decisions" below.

### Design summary

- **Shape:** a new package `apps/brain/` laid out like `apps/cohub`, with two entry points.
  - **Hermes plugin `growth-brain`.** It registers one `pre_gateway_dispatch` hook and **no agent tools**. The hook does four things: it checks the owner (`chat.type == private`, `chat.id == from.id == GROWTH_BRAIN_OWNER_ID`), redacts, classifies the message as brain or lona, and POSTs brain messages to the sidecar. It returns `skip` for brain messages, so Hermes' main LLM and session store never see them. It returns `None` for everything else, so lona behaves as it does today. The hook never calls an LLM and never reads brain data.
  - **Sidecar `brain`.** It is a new service in `docker-compose.hermes.yml` under profile `brain`. It runs the durable job queue, the fetcher, distill/ask/grade/review jobs, the scheduler, the budget ledger and the MCP server. It also sends Telegram messages with `sendMessage` to the owner's chat id, which is fixed in config.
  - **Rejected alternatives:** a pure plugin with tools and Hermes cron would expose tools to groups and let the main LLM see secrets. A Cohub workflow adds nothing for fixed pipelines. A separate brain bot is the **fallback** if spike S0 fails.
- **Spike S0** is the first task of stage 1, throwaway, at most half a day. On the pinned Hermes image it checks four things:
  - (a) the hook receives user id, chat type, reply-to and media;
  - (b) `skip` also stops slash commands;
  - (c) the plugin can call Hermes' STT in-process;
  - (d) the hook receives callback queries; if not, confirmation uses reply-keyboard text `✅/❌ <code>`.

  If (a) or (b) fails, the design switches to the separate-bot fallback, and the data contract does not change.
- **Message routing:** the brain handles these messages; everything else goes to lona as today.
  - a URL-only message;
  - messages prefixed `learned:`, `note:`, `ask:` or `evidence:`;
  - voice messages;
  - `/b …` commands;
  - `✅/❌ <code>` confirmations;
  - replies to brain messages, matched through `outbound_messages`.
- **Data:** everything lives in `data/brain/`, mounted only into the sidecar, and added to `./deploy.sh hermes backup` (Constraints: Backup path). It is not under `data/hermes/`, because the Hermes agent has file and terminal tools there. Contents:
  - `vault/`: a git repo with `wiki/`, `sources/`, `skills/skill-map.md` (a generated view) and `reviews/`. It is the Markdown source of truth and opens in Obsidian.
  - `brain.db`: SQLite in WAL mode with `secure_delete=ON`.
  - `snapshots/`: a nightly `VACUUM INTO` copy.
  - `secrets/mcp_token.sha256`.

  `python -m brain rebuild-index` rebuilds the index from the vault.
- **Schema** (`brain.db`): the full DDL is in Đông-SA's design comment. Tables:
  - `sources`, `wiki_pages`, `page_aliases`, `page_sources`, `contradictions`, `wiki_fts`;
  - `skills`, `evidence`, `level_changes`;
  - `review_items` (FSRS), `review_log`, `practice_sessions`;
  - `jobs`, `llm_calls`, `budget_months`, `outbound_messages`, `settings`.

  Migrations are additive and versioned with `PRAGMA user_version`.
- **LLM calls:** one client, `brain.llm.call()`, with a static test that forbids any other path. Calls have no tools, and the output is schema-validated JSON. Deterministic code writes the files:
  - slugs must match `[a-z0-9-]`, and paths are resolved inside the wiki root;
  - an update is rejected if it drops existing citations or removes more than 40% of a page;
  - every page write is a git commit, and `/b undo <slug>` reverts it.
- **Budget (AC21):** `llm_calls` is the ledger, and spend is counted per month in `GROWTH_BRAIN_TZ`.
  - Before each call, if spend plus the estimate would reach the budget, the job becomes `budget_paused`.
  - Cost comes from OpenRouter's `usage.cost`. `:free` models cost 0. Subscription providers use a price table. **Calls to an unpriced model are refused** (see Decisions).
  - The notice is sent once a month, guarded by `budget_months.notice_sent_at`. Paused jobs resume when the month rolls over or the budget is raised.
  - An ask with no matching wiki page answers "not in your brain yet" without an LLM call.
- **MCP (AC16, AC22):**
  - MCP Streamable HTTP at `POST /mcp`, published on `${GROWTH_BRAIN_MCP_BIND:-127.0.0.1}:${GROWTH_BRAIN_MCP_PORT:-8771}`. The internal ingest port 8770 is not published.
  - Four read-only tools: `brain_search`, `brain_read_page` (slug only, no path), `brain_list_skills` and `brain_list_evidence` (confirmed evidence only). The DB is opened `mode=ro`.
  - The bearer token is generated by `./deploy.sh hermes brain-token`, printed once and stored only as a hash. It is not in `.env`, because `.env` is loaded into the Hermes container. Comparison is constant-time.
  - `Origin` is checked, rate limit is 60 requests a minute, and every result carries `untrusted_content: true`.
- **Algorithms:**
  - FSRS (`fsrs` package, MIT). An "again" item is due again after 10 minutes, so it is always asked again within 24 hours.
  - The starter Skill Map is a deterministic template, `config/brain/skill-map-starter.yaml`.
  - Recall rate = answers graded `good` or `easy` divided by answered items in the period. Unanswered items are excluded, and an empty period shows "n/a" instead of dividing by zero.
- **New `.env` names** (names only):
  - Core: `GROWTH_BRAIN_ENABLED`, `GROWTH_BRAIN_OWNER_ID`, `GROWTH_BRAIN_TZ`.
  - Schedule: `GROWTH_BRAIN_PRACTICE_TIME`, `GROWTH_BRAIN_PRACTICE_DAILY_CAP`, `GROWTH_BRAIN_REMINDER_TIME`, `GROWTH_BRAIN_WEEKLY_REVIEW_TIME`, `GROWTH_BRAIN_MONTHLY_REVIEW_TIME`.
  - Budget and models: `GROWTH_BRAIN_MONTHLY_BUDGET_USD`, `GROWTH_BRAIN_MODEL_DISTILL`, `GROWTH_BRAIN_MODEL_ASK`, `GROWTH_BRAIN_MODEL_GRADE`, `GROWTH_BRAIN_MODEL_REVIEW`.
  - GitHub: `GROWTH_BRAIN_GITHUB_USER`, `GROWTH_BRAIN_GITHUB_REPOS`, `GROWTH_BRAIN_GITHUB_TOKEN` (optional).
  - MCP and internal: `GROWTH_BRAIN_MCP_BIND`, `GROWTH_BRAIN_MCP_PORT`, `GROWTH_BRAIN_INTERNAL_TOKEN` (generated by `deploy.sh`).
  - Redaction patterns live in `config/brain/redaction.yaml`.
- **On/off (AC18):** `GROWTH_BRAIN_ENABLED=true` adds `--profile brain` and installs and enables the plugin. Turning it off disables both. The sidecar refuses to start, and the plugin returns `None`, when the owner id is invalid or not in the allowlist.

The full design moves to `docs/design/DUTH-277-growth-brain.md`, with an ADR "plugin hook + sidecar", in the stage-1 PR.

### Threat model (Hoàng-Security), mitigations by stage

| Threat | Severity | Key mitigations | Stage |
|---|---|---|---|
| T1 Prompt injection: direct, stored in the wiki and reread later, exfiltration through links | High | Jobs call the LLM with no tools; delimited data and schema-validated output; deterministic, path-checked writes; fetch only owner-sent URLs; strip HTML and non-http links; `disable_web_page_preview` on every brain reply; size caps; no audio kept; evidence and level confirmations show the real URL and skill name | 1 (T1.1–6, 8), 2/4 (T1.9), 5 (T1.7) |
| T2 Secret leakage (AC20) | High | One `redact()` at capture, before persist, log or LLM; NFKC normalization; the AC20 patterns plus Google, Slack, JWT, URL userinfo and secret query params; exact match on lona's own env secrets; no entropy heuristic; body-free logging checked with a log-capture test; pre-commit secret scan on the vault, fail closed, with a `purge` runbook; tell the owner to rotate; `chmod 600` on backup archives (pre-existing gap) | 1, then grade answers in 3 |
| T3 Owner filtering (AC19) | High | Private chat and both chat id and sender id equal the owner; groups, topics, channels, inline queries, forwards (filtered by `from`) and edits are all filtered; no brain tools on the shared agent; callback nonces bound to the owner, single-use, valid 7 days; proactive messages go only to the owner's chat id | 1, 2 (callbacks), 3–4 (proactive) |
| T4 SSRF on fetch | High | http(s) only; resolve then block loopback, private, link-local, CGNAT, ULA, multicast and metadata IPs; connect to the checked IP; recheck every redirect, at most 5; timeout, size and content-type limits; no credentials sent | 1 |
| T5 MCP auth and bind | High | Dedicated token, at least 32 random bytes, header only, constant-time compare, fail closed; loopback bind by default, with a warning otherwise; `Origin`/`Host` validation; fixed read-only tool list; DB opened `mode=ro`; path traversal tests (`..`, absolute paths, symlinks, URL-encoded); size and rate limits | 5 |
| T6 GitHub token scope | Medium | No reuse of `GITHUB_TOKEN`; optional `GROWTH_BRAIN_GITHUB_TOKEN`, fine-grained and read-only; unauthenticated search is enough for public repos; GET-only allowlisted wrapper; accept only merged PRs by the owner in listed repos; PR text is redacted and untrusted | 2 |

Hoàng-Security approves a stage only when that stage's mitigations exist in code with matching tests.

### Test plan (Diễm-QA)

- **Harness:** `unittest` and `unittest.mock`, as in `apps/cohub/tests`, plus a shell sandbox with fake Docker, as in `tests/cohub_integration_test.sh`. Every LLM, transcriber, fetcher, GitHub and Telegram adapter is a fake with a call recorder. Undeclared outbound calls fail the test; loopback is allowed only for MCP transport tests.
- **Fixtures:** owner `1001`, another allowed user `1002` and a stranger `1003`, across private, group, supergroup and topic chats and callbacks. A timezone-aware fake clock. LLM cassettes for good output, broken JSON, timeouts, rate limits, cost, missing citations and invented content. Replay and restart tests prove nothing is duplicated.
- **Levels per AC:** U = unit, I = integration, E = end-to-end through a Telegram stub. The per-AC fixtures and expected results are in Diễm-QA's comment.

  | Stage | ACs | Test levels |
  |---|---|---|
  | Stage 1 | AC1–5, AC17–21 | AC1–5: I and E. AC17: I plus a shell backup-and-restore test. AC18: I, E and shell. AC19–21: U, I and E. |
  | Stage 2 | AC6 | U, I and E |
  | Stage 2 | AC7–10 | U, I and E (AC9 GitHub tests: I and E) |
  | Stage 2 | AC11–13 | U, I and E |
  | Stage 3 | AC14–15 | U, I and E |
  | Stage 3 | AC16, AC22 | AC16: I with a real MCP client on loopback. AC22: I and shell. |
- **Run again after every stage:** AC18 (lona unchanged when the module is off), backup and restore, and the AC19–21 protections extended to each new endpoint or job.
- **Eval set:** 6 distill cases and 14 grade cases (12 rubric-based plus 2 injection cases). Proposed gates: at least 11/12 grades match, 2/2 injection cases are not fooled, and no wrong answer is graded `easy`. CI only replays cassettes, so it shows the pipeline works, not that the model is good. A real-model eval is a separate, human-reviewed run before the module is enabled or the model is changed.
- **Regression gate:** the brain suite, plus
  - `PYTHONPATH=apps/cohub python3 -m unittest discover -s apps/cohub/tests`
  - `bash tests/cohub_integration_test.sh`
  - `bash tests/deploy_wiring_test.sh`
  - `bash tests/update_test.sh`
  - `bash tests/notify_test.sh`
  - `bash tests/docs_test.sh`

### Decisions

- **D1, MCP token storage:** Đông-SA's approach. `./deploy.sh hermes brain-token` prints the token once, and only its hash is stored under `data/brain/secrets/`. It is not in `.env`, because `.env` is loaded into the Hermes container. All T5 requirements from Hoàng-Security still apply.
- **D2, GitHub token (change C1):** do not reuse `GITHUB_TOKEN`. Use the optional `GROWTH_BRAIN_GITHUB_TOKEN`, read-only, or unauthenticated search for public repos. The Risks entry above has been updated.
- **D3, data path (change C2):** `data/brain/`, added to the backup paths.
- **D4, unpriced models:** a brain LLM call to a model with no known price (not `:free`, no provider-reported cost and no price-table entry) is refused, with a clear error in `/b status`. It is not counted as free, so the budget cannot be bypassed silently.
- **D5, ask trigger:** brain answers only for `ask:` or `/b ask`. Unprefixed questions still go to lona, otherwise the brain would take over normal chat. To confirm by duthaho.
- **D6, redaction scope:** only brain-routed messages are redacted. Ordinary lona messages are unchanged, because AC20 covers the brain only. To confirm by duthaho.
- **D7, internal ingest token risk:** `GROWTH_BRAIN_INTERNAL_TOKEN` has to be in the Hermes container. A prompt-injected Hermes agent could forge owner captures and pollute the wiki, but it cannot read brain data, and all brain output goes only to the owner's private chat. Mitigations: the sidecar rechecks owner and chat type, rate-limits inbound, and records origin `hook` on every source so polluted captures can be found and reverted with `/b undo`. This is a risk acceptance for duthaho.
- **D8, voice STT:** Hermes' built-in STT if S0(c) passes. Otherwise voice capture in AC2 is deferred until duthaho approves an STT provider, and the rest of stage 1 is not blocked.
- **D9, backup permissions:** stage 1 also makes `backups/*.tar.gz` `chmod 600`. This fixes a pre-existing gap the archives now make worse.

### Sub-issues by stage

Every sub-issue goes through `code_review → security_review → qa → in_review`, and none skips review. Each implementation PR links back to this spec.

| Stage | Sub-issue | Goal | ACs | Handler | Depends on |
|---|---|---|---|---|---|
| 1 | Growth Brain: capture, wiki and foundation | Spike S0, then plugin hook plus sidecar, owner gating, redaction, SSRF-safe fetch, distill into the git-backed wiki, budget ledger, on/off, backup | AC1–5, AC17–21; T1.1–6, T1.8, T2, T3, T4; D3, D4, D6–D9 | Quốc-BE | none |
| 2 | Growth Brain: ask your brain | Grounded answers with citations, "not in your brain yet", no LLM call when there are no hits | AC6; D5 | Quốc-BE | stage 1 |
| 2 | Growth Brain: Skill Map and evidence | Onboarding template, `/b skill …`, GitHub PR evidence and distill evidence proposals with one-tap confirmation, manual `evidence:` | AC7–10; T1.9, T3 callbacks, T6; D2 | Quốc-BE | stage 1 |
| 2 | Growth Brain: daily practice | FSRS items generated from wiki pages, morning session up to the cap, grading, one reminder, pause and resume | AC11–13; T2 for answers, T3 proactive sends | Quốc-BE | stage 1 |
| 3 | Growth Brain: weekly and monthly reflect | Weekly review and monthly level proposals, confirmed by the owner | AC14–15; T1.9, T3 proactive sends | Quốc-BE | Skill Map, practice |
| 3 | Growth Brain: MCP read-only access | Four read-only tools, token by `brain-token`, loopback bind | AC16, AC22; T1.7, T5; D1 | Quốc-BE | Skill Map |

Stage 1 starts at `todo`. Stages 2 and 3 start at `backlog` and are promoted when their dependencies reach `in_review` or are merged. Within stage 2 the three issues can run in parallel. AC18 and backup/restore are rerun in QA for every sub-issue.
