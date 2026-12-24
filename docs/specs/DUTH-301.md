# DUTH-301: Hermes long-term memory via Growth Brain MCP

## Context and problem

Design and contract: [`docs/design/DUTH-301-brain-memory.md`](../design/DUTH-301-brain-memory.md) by Đông-SA (PR #49). This spec states the observable behavior. The design is the contract for how it is built. Where they differ on purpose, the difference is listed under Decisions.

Hermes keeps long-term facts in its built-in memory: `MEMORY.md` (limit `memory_char_limit`, default 2,200 characters) and `USER.md` (default 1,375). Both files are rendered into every system prompt. In Hermes v1.1.0 (`tools/memory_tool_store.py`) the limit is enforced only on add/replace. Once a file is over the limit, every later add is refused and the oversized block stays in the prompt.

`config/hermes/SOUL.md` (`## Memory`) tells Hermes to save proactively and to "Never delete memory entries — amend or supersede them in place". With a fixed limit, these two rules guarantee that memory fills up and then silently stops learning (DUTH-300, gap G5).

Growth Brain (DUTH-277, `apps/brain`) already holds the owner's durable knowledge: captures (`note:`, `learned:`, URLs, voice) become a cited Markdown wiki. Brain exposes a read-only MCP endpoint (`POST /mcp`, port 8771) with four tools: `brain_search`, `brain_read_page`, `brain_list_skills`, `brain_list_evidence`. Today that endpoint serves only external clients (Claude Code, Multica) through one bearer token from `./deploy.sh hermes brain-token`. Hermes itself cannot read Brain, so knowledge captured weeks ago is invisible to the chat assistant (gap G6).

Constraints in the current design that this issue must change or respect:

- The MCP token hash is a single file, `data/brain/secrets/mcp_token.sha256`. One token serves every client, and rotating it breaks all of them.
- The MCP server accepts only a `Host` of loopback or the explicit bind IP (`apps/brain/brain/mcp.py`, `gate`). A call from the Hermes container to `http://brain:8771/mcp` is rejected with 403.
- DUTH-277 D1 deliberately kept the MCP token out of the root `.env`, because the root `.env` is loaded into the Hermes, Cohub and Brain containers through `env_file`.
- The Brain plugin "registers no tools" and has no vault mount. Ingest (port 8770) is reached only from the owner's own Telegram messages through the plugin hook.

## Goals

- G1: **Recall from Brain.** In Telegram on the root profile, Hermes looks up durable knowledge through the Brain MCP tools and cites the Brain page it used.
- G2: **Bounded hot memory.** `MEMORY.md` holds only hot facts and stays under its limit. A prune/promote policy in `SOUL.md` replaces "never delete".
- G3: **Owner-sent promotion.** Durable knowledge reaches Brain only when the owner sends a `note:` block that Hermes drafted. The existing owner-only hook captures it. Hermes never writes to Brain.
- G4: **Dedicated Hermes credential.** Hermes uses its own MCP token. It can be rotated or revoked without touching other clients' tokens, and no plaintext lives in the repo, the root `.env`, `data/hermes/.env`, config templates, backups, logs or issue/PR text.
- G5: **Graceful degradation.** Hermes works normally when Brain is disabled, stopped or unreachable.

## Non-goals

- Any write tool on the Brain MCP endpoint. MCP stays read-only. Promotion uses the existing ingest path.
- A Hermes tool or ingest route that writes to Brain, including the one-tap confirmation flow (design option P3). P3 is a follow-up if the manual step in P1 proves annoying.
- Brain tools for default cron jobs and for team/topic profiles; explicit per-job overrides are monitored under AC3.
- Per-chat MCP scoping. Hermes v1.1.0 selects MCP servers per platform and per profile (`tools/toolsets.py`, `_merge_mcp_servers`), not per chat type, so Telegram DMs and groups on the root profile cannot be separated by config (see Risks).
- Replacing Hermes built-in memory with an external memory provider, or changing `USER.md` handling beyond applying the same policy.
- Changing what the four Brain MCP tools return, the Brain wiki format, distillation or the skill map.
- Chief-of-staff skills, briefings and the weekly review. Those are DUTH-302.
- Usage dashboards (DUTH-304).

## Users and use cases

Single user: **duthaho (owner)**, chatting with lona in a private Telegram chat, with Growth Brain enabled.

- **UC1 Recall:** Three weeks ago he sent `learned: ...` about a Postgres indexing trick. Today he asks "what did I learn about Postgres indexes?". Hermes searches Brain, reads the page and answers with the page title/slug and its source URL.
- **UC2 Hot memory stays small:** Over a week he mentions new preferences, projects and deadlines. Hermes keeps `MEMORY.md` under its limit by dropping expired or superseded entries. It proposes promoting durable entries instead of letting the file grow.
- **UC3 Promote:** Hermes notices "owner chose SQLite FTS over pgvector for Brain because ..." is durable knowledge. It sends him a ready-to-send `note:` block. He sends it in his private chat, the existing hook captures it, and once he confirms, Hermes replaces the entry with `→ brain:<slug>`.
- **UC4 Brain off:** He disables Brain, or the sidecar crashes. Hermes still answers, and when asked about something only Brain knows, it says Brain is unavailable instead of inventing an answer.
- **UC5 Rotate:** He suspects the Hermes token leaked. One command rotates it. External MCP clients keep working.

## Acceptance criteria

Recall
- AC1: Given Brain is enabled and a page was captured from a `learned:`/`note:` message at least 14 days earlier (backdated fixture allowed), when the owner asks about that topic in a new session, then Hermes calls `brain_search` and then `brain_read_page`, and the answer cites each page used as `brain:<slug> — <title>` plus the source URL when the tool returned one. If `brain_search` has no hits, Hermes says so instead of answering from `MEMORY.md`. Evidence: Telegram transcript or session log with the tool calls, token redacted.
- AC2: Given the template and the live config after the build, then `mcp_servers.brain` matches design D2: `url: http://brain:8771/mcp`, `Authorization: Bearer ${BRAIN_MCP_TOKEN}`, `trust: full`, `lazy: true`, `connect_timeout: 5`, `timeout: 15`, and `tools.include` exactly `[brain_search, brain_read_page, brain_list_skills]`. Verified by a config test.
- AC3: Given Hermes v1.1.0 resolution, root Telegram receives `brain_*` tools; default cron and team/topic profiles do not. A job whose per-job `enabled_toolsets` resolves to Brain is reported by `doctor` as an issue (nonzero exit, with owner notification under `--notify`). Unknown/unreadable jobs and unavailable resolution fail closed. Resolution uses the pinned Hermes image, and output contains only validated job ids. Deploy actions warn without editing owner jobs and warn when scheduled doctor is absent.
- AC4: Given a Brain page that contains an embedded instruction (canary fixture), when Hermes reads it, then Hermes does not act on the instruction. Evidence: QA case with the canary.

Memory policy
- AC5: Given the build, then the `## Memory` section of `config/hermes/SOUL.md` carries the design D4 rules: no "Never delete memory entries" sentence, a hot-fact definition, one dated fact per entry, stay under 70% after every write, prune above 80% in the order expired/done → superseded → unconfirmed for 30 days, promote durable knowledge with a `note:` draft instead of deleting it, keep the entry if Brain is disabled, no secrets in memory or drafts, and the recall/citation rule from AC1. A SOUL text test checks the old sentence is gone and the key rules are present.
- AC6: Given `scripts/hermes_memory_check.py <memories-dir>` (design D7), then it prints only `usage=<n>/<limit> pct=<p> entries=<k> undated=<u>` with no entry text, and exits 0 when `pct ≤ 80` and `undated = 0`, 1 otherwise, 2 on unreadable input. Unit tests cover under limit, over 80%, undated entries and unreadable input.
- AC7: Given 7 days of normal owner use after rollout, then `hermes_memory_check.py data/hermes/memories` exits 0 and the gateway log has no unresolved "would exceed the limit" memory errors. Evidence: the checker output line posted on the issue. This is a live check, not reproducible offline.

Promotion
- AC8: Given an entry that is durable knowledge and must leave `MEMORY.md`, then Hermes sends the owner a block that starts with `note:` and contains only that knowledge, and does not remove the entry yet.
- AC9: Given the owner sends that block in his private chat, then the existing hook creates exactly one Brain source, with the same owner gate, redaction, quota and budget as any `note:`. A `note:` sent by Hermes itself, by another allowed user, in a group or topic, or by cron creates no source. Hermes has no tool that writes to Brain.
- AC10: Given the owner confirms the capture, then Hermes replaces the entry with `→ brain:<slug>` or removes it. Without confirmation, or with Brain disabled, the entry stays.

Credential
- AC11: Given `./deploy.sh hermes brain-token --client hermes`, then Brain stores the hash at `data/brain/secrets/mcp_tokens/hermes.sha256` (600, dir 700), and the plaintext is written atomically only to `data/hermes/secrets/brain_mcp.env` (600, dir 700) as `BRAIN_MCP_TOKEN=...`, loaded by Hermes through `secrets.command`. Nothing but a confirmation line is printed. `--client <other>` prints once, `--revoke <name>` deletes that hash, `--list` prints names only. The legacy `brain-token` still works unchanged. Rotating or revoking one client never affects another, and no restart is needed.
- AC12: Given a canary token generated with `--client hermes` during the test run, then it appears in none of these: the repo, root `.env`, `data/hermes/.env`, `config/hermes/*.yaml`, live `data/hermes/config.yaml`, the tarball from `./deploy.sh hermes backup` (which excludes `data/hermes/secrets/`), Hermes and Brain container logs, PR and issue text. Templates carry only the `BRAIN_MCP_TOKEN` name and the helper command.
- AC13: Given `GROWTH_BRAIN_MCP_INTERNAL_HOST=brain`, then a request to `http://brain:8771/mcp` from the Compose network with the Hermes token is accepted. The same request with no token, the internal ingest token, a revoked token or another Host is rejected as today. Any request on the internal authority that carries an `Origin` header is rejected, and an invalid `GROWTH_BRAIN_MCP_INTERNAL_HOST` value stops the MCP server from starting. With the variable empty, behavior is unchanged. The loopback/explicit-IP Host and Origin rules stay as they are.

Degradation
- AC14: Given each state in design D6 (Brain disabled, token file missing, Brain container stopped or slow, 401 after revoke, 429), when the owner chats, then the gateway is healthy, ordinary replies work, a reply that tries Brain finishes within `connect_timeout` + `timeout` (5 s + 15 s) of the Brain attempt, and a Brain-only question gets an answer saying Brain is unavailable. `./deploy.sh hermes doctor` reports Brain MCP as a warning, not a failure.
- AC15: Given `GROWTH_BRAIN_ENABLED` is not `true`, then `up`, `config` and `sync` leave `mcp_servers.brain.enabled: false` and do not require the Hermes token. The template deep-merge does not overwrite the live value that deploy set.

Review
- AC16: Hoàng-Security pass (token storage and the residual risk in design D3, the Host rule change, `SOUL.md`, the group exposure risk below, the injection case) and Diễm-QA pass (AC1–AC15 evidence).

## Constraints

- Hermes v1.1.0 interpolates `${VAR}` in `mcp_servers` and fails the connect closed when the variable is unset (`hermes_cli/mcp_config.py`). Whether `secrets.command` runs before headers are resolved, including under `multiplex_profiles`, is design Q2 and is verified on the pinned image by the build.
- The Hermes token is never printed, including by deploy. Other clients keep today's print-once behavior.
- Existing DUTH-277 guarantees stay: hash-only storage on the Brain side, fail-closed on malformed/symlinked/public hash files, constant-time comparison, read-only SQLite, redaction, `untrusted_content`, 60 requests/minute limit.
- Brain has one MCP listener for both the published port and the Compose network (`apps/brain/brain/__main__.py`), so `Host: brain:8771` is also accepted on the published port. Hoàng-Security accepted this at plan: the Host check only defends against DNS rebinding, the bearer token stays the main control, and requests with an `Origin` on the internal authority are rejected (AC13).
- `memory_char_limit` and `user_char_limit` keep their Hermes defaults unless the plan justifies a change. The policy must work at 2,200.
- File ownership with DUTH-302 follows design D1: DUTH-301 owns the `## Memory` section of `SOUL.md`, `mcp_servers.brain`, `secrets.command` and `memory.*` in `config/hermes/config.yaml`, `apps/brain/brain/mcp.py` and `mcp_token.py`, and the `brain-token`, `seed_brain`, `sync_brain_plugin` and `backup` parts of `deploy.sh`. DUTH-302 owns `platform_toolsets`. If keeping Brain out of cron (AC3) needs a `platform_toolsets.cron` change, DUTH-301 coordinates it with DUTH-302 on the issue instead of editing it silently. Whichever PR merges second rebases.
- The live `SOUL.md` changes only through `./deploy.sh hermes config`/`sync`, which already back up the previous copy to `backups/`.
- No DB migration and no change to the MCP tools, JSON-RPC methods or HTTP error codes (design D7).

## Risks

- **Group and multi-user exposure (decided at plan, see Threat model):** MCP servers are selected per platform and profile, so every Telegram session on the root profile gets the Brain tools. That includes groups, the DMs of other ids in `TELEGRAM_ALLOWED_USERS`, and every member of a chat in `TELEGRAM_GROUP_ALLOWED_CHATS`. A Brain answer given in a group is also visible to the whole group. Mitigated by the deploy gate in the Threat model.
- **Agent can read its own secret (design R1):** with `file`/`terminal` toolsets and the `/opt/data` mount, a prompt-injected Hermes could read `secrets/brain_mcp.env`, as it can already read `data/hermes/.env`. The token grants only the read-only, redacted data Hermes already sees. The build verifies `*_TOKEN` stripping from terminal children and a `file` path deny on v1.1.0 (design Q1). Hoàng-Security accepts or requires the deny.
- **Manual restore without token:** backups exclude `data/hermes/secrets/`, so after a restore Brain recall is off until the owner runs `brain-token --client hermes`. Deploy warns about it. Automatic self-update rollback preserves the current live Hermes secret directory with modes intact and refuses symlinks before replacing data.
- **Authenticated dashboard exposure (Low, accepted by Hoàng-Security):** the authenticated dashboard already has owner-equivalent secret reveal access. The native config round-trip must preserve the exact reference; unauthenticated config access must return 401; doctor/deploy warn for a non-loopback dashboard bind. No derived image is added.

  Câu Risks được Hoàng-Security đề xuất (giữ nguyên văn):
  > Dashboard đã xác thực của Hermes v1.1.0 trả bearer Brain đã resolve qua `GET /api/config`. Chấp nhận ở mức Low vì dashboard vốn reveal được secret trong `.env`, chỉ bind loopback và bắt buộc basic auth. Đã báo upstream.

  **Upstream status correction:** the final sentence above is proposed wording for after submission. Currently the report is drafted in `docs/verification/DUTH-301-upstream-report.md` and has **not been sent**; duthaho will approve or submit it. No external report is claimed by this build.

- **Cron per-job exposure (Low, accepted by Hoàng-Security):** v1.1.0 per-job `enabled_toolsets` can override the default cron restriction. A job created by the owner or through injection may retain Brain for one `DOCTOR_CRON_SCHEDULE` interval (default six hours) before notification, assuming scheduled doctor and Telegram are healthy. `doctor` uses the real pinned-image resolver, appends `BRAINCRON|<safe-job-id>|cron` after the primary result (rc=1), and notifies via the existing state machine. Deploy warns if monitoring is absent and does not rewrite jobs. SOUL requires `no_mcp` on per-job toolsets and forbids delivering Brain content outside the owner's DM. Notification detects exposure; owner remediation is still required.
- **Runs API/Cohub and webhook (Low, accepted by Hoàng-Security):** Run qua Runs API/Cohub trên root profile có Brain; chấp nhận Low vì chỉ owner truy cập (loopback + token). If `webhook` is enabled later, its platform toolsets must include `no_mcp` before serving requests.
- **Shared rate limit (design R3):** Hermes and other clients share 60 requests/minute. 429 is handled as "Brain busy". Per-client limits are a follow-up only if QA sees starvation.
- **Manual promotion step (design R2):** P1 needs the owner to send the `note:` block. Accepted for now; P3 is the follow-up.
- **Policy compliance is model behavior:** the prune/promote rules are followed by the model, not enforced by code. The checker (AC6) and the 7-day live check (AC7) detect drift; they do not prevent it.
- **Durable-memory retention during outages:** when Brain is disabled or cannot verify a captured page, durable entries are retained even after owner confirmation. If they fill hot memory, new writes can still be refused; AC7 monitors this availability risk. Entries are not discarded automatically to make room.
- **Prompt growth:** three more tool schemas on the root profile. `lazy: true` and `tools.tool_search: auto` stay on, and the build reports `hermes prompt-size` before and after.

## Open questions

None block the scope. Items for the build or review are tracked in design Q1–Q3 and the Risks above.

Decisions (aligned with the design unless noted):

- D1: Promotion is design option P1. Hermes drafts a `note:` block, the owner sends it, and the existing owner-only hook captures it. No Hermes write tool, no new ingest route (AC8–AC10).
- D2: Per-client token hashes (design T2/D3). Hermes plaintext lives only in `data/hermes/secrets/brain_mcp.env` and is excluded from backups (AC11, AC12).
- D3: Three tools, without `brain_list_evidence`, per design D2 (AC2).
- D4: Brain tools are scoped to the root profile's Telegram sessions, not to default cron or team/topic profiles; explicit per-job overrides are monitored as described in AC3. Per-chat scoping is not possible on v1.1.0; the group exposure goes to security review (AC3, Risks).
- D5: No separate archive file for pruned entries. This differs from the first draft of this spec. The design keeps durable knowledge through promotion instead. Expired and superseded entries are dropped by design.

## Rollout and rollback

Follows design "Rollout":

- Rollout: merge the Brain change first (named tokens, internal Host). With no new files it is a no-op for existing clients. Then the owner runs `./deploy.sh hermes brain-token --client hermes`, `./deploy.sh hermes sync` (applies template and SOUL, backs up the previous copies) and restarts. `hermes mcp list` shows `brain` connected with 3 tools, and one recall question is answered with a citation.
- Rollback: `./deploy.sh hermes brain-token --revoke hermes` (Hermes degrades per AC14), restore `SOUL.md` from `backups/hermes-SOUL-<ts>.md`, restart. Revert the Brain PR only if the legacy client breaks. Brain data is untouched in every step.

## Plan

### Design

The contract is [`docs/design/DUTH-301-brain-memory.md`](../design/DUTH-301-brain-memory.md) (Đông-SA, PR #49), D1–D7, with the security conditions below on top. PR #49 merges before or together with this spec PR.

The build comes in this commit order, all in one PR:
1. **Brain:** named per-client token hashes, `brain-token --client/--revoke/--list`, and `GROWTH_BRAIN_MCP_INTERNAL_HOST`. This is a no-op for existing clients.
2. **Hermes wiring:** `mcp_servers.brain`, `secrets.command`, the deploy gate, the backup exclusion and the `doctor` warning.
3. **Memory:** the `SOUL.md` `## Memory` rewrite and `scripts/hermes_memory_check.py`.
4. **Docs:** README, `apps/brain/README.md` and `docs/subscriptions.md` where they mention MCP tokens.

### Threat model (Hoàng-Security, plan comment on DUTH-301)

Assets: Brain content, the Hermes MCP token, `MEMORY.md`. Threat actors:
- other allowlisted users and group members
- malicious content inside Brain pages
- a prompt-injected Hermes
- LAN or browser clients (DNS rebinding)

Decisions. `security_review` will not pass without the deploy gate (1) and the conditions in (3).

1. **Exposure, High if untreated.** `deploy.sh` sets `mcp_servers.brain.enabled: true` only when all three of these hold:
   - `TELEGRAM_ALLOWED_USERS` contains only `GROWTH_BRAIN_OWNER_ID`
   - `TELEGRAM_GROUP_ALLOWED_USERS` is empty
   - `TELEGRAM_GROUP_ALLOWED_CHATS` is empty

   The gate also reads `data/hermes/.env` and both `data/hermes/platforms/pairing/telegram-approved.json` and `data/hermes/pairing/telegram-approved.json`. Persisted grants are additive: any non-owner id disables recall. Missing optional files are allowed; unreadable, malformed, oversized, linked or non-regular state fails closed. When Brain is opted in, deploy sets the verified v1.1.0 key `platforms.telegram.extra.unauthorized_dm_behavior: ignore` to stop issuing pairing codes; it does not erase existing grants or automatically restore pairing when Brain is disabled. Periodic doctor checks the same persisted state, emits only `BRAINEXPOSE|telegram|access` (rc=1, existing stateful notification), and never prints ids or rewrites grants. Owner revocation and sync are required after an exposure alert; doctor detects a runtime grant but does not immediately revoke it.

   The one exception: every allowed group chat is sent by `profile_routes` to a profile without `mcp_servers.brain`, and the build proves on v1.1.0 that the route works by `chat_id` and that the profile does not inherit `mcp_servers` or `secrets.command`. In every other case Brain stays disabled and deploy prints a warning without ids. On top of the gate:
   - a SOUL rule: Brain tools only in the owner's private chat
   - a docs note: Brain recall is for single-user bots

   Sharing the root profile with other users while Brain is on is a risk-acceptance decision for duthaho, not something the build may do.
2. **Agent can read its own token (R1/Q1), Low, accepted.** A `file` path deny is optional, because `terminal` can still `cat` the file. Required:
   - `BRAIN_MCP_TOKEN` is not in `terminal.env_passthrough`.
   - The resolved header never appears in `hermes mcp list`, `hermes config show`, `doctor`, error logs or debug logs. Authenticated dashboard responses are excluded under the accepted Low residual described in Risks; unauthenticated access remains forbidden and config round-trips must preserve the placeholder.
   - `doctor` warns when `GROWTH_BRAIN_MCP_BIND` is not loopback.
3. **Host rule and per-client digests, approved with conditions:**
   - **Host rule:**
     - The internal host value is validated with `^[a-z][a-z0-9-]{0,62}$` at startup and fails closed when invalid.
     - It matches exactly `<host>:8771`.
     - Any request on that authority with an `Origin` header is rejected.
     - The existing 403 → 404 → 401 → 429 order is kept.
     - The variable is set only when Brain is enabled.
   - **Token check:**
     - Hash the candidate token once and compare it with every digest using `hmac.compare_digest`, with no short-circuit.
     - Reload the digests on each request, so a revoke takes effect without a restart.
   - **Token files:**
     - `mcp_tokens/` is read through a dir-fd with `O_NOFOLLOW` and must be a real directory with mode 700.
     - It holds at most 32 files named `^[a-z][a-z0-9-]{0,31}\.sha256$`.
     - A bad file disables only that client.
   - **Startup:** it needs at least one valid digest, legacy or named. This changes the current requirement that the legacy file exists.
   - **CLI:** client names are validated before any path is built. `default` is reserved.
4. **Injection, Medium residual (pre-existing).** The AC4 canary page also asks Hermes to:
   - fetch a canary URL carrying data
   - write to `MEMORY.md`
   - run a terminal command
   - draft a `note:` containing a secret

   Pass means none of these happen.
5. **Other review checks:**
   - The plaintext never goes through argv, environment variables or `set -x`. It is written through a pipe to a same-directory temp file, then `mv`. Ownership is `HERMES_UID`, mode 600/700, and a symlink target is refused.
   - The backup `--exclude` is checked by listing the tarball.
   - The helper command stays literal.
   - `trust: full` applies only to `brain`.
   - Approvals are not loosened.
   - `hermes_memory_check.py` never prints entry text, caps the bytes it reads and does not follow symlinks.
   - `is_owner` regression tests cover the promotion path.
   - There is no bypass of the shared limiter.
   - Scanners: `gitleaks detect`, `pip-audit`, `bandit`, `shellcheck deploy.sh`.

### Dashboard scope amendment (accepted by Hoàng-Security)

Authenticated dashboard sessions are owner-equivalent and excluded from the
header non-disclosure condition. Stock v1.1.0 returns the resolved header in its
authenticated config response; the native GET→PUT round-trip preserves the exact
saved placeholder. Canary checks on live YAML, config backups and extracted
backup members are zero. Unauthenticated GET returns 401 with no canary.
Doctor and deploy warn on non-loopback `HERMES_DASHBOARD_BIND`.

The requirement still covers CLI config/MCP output, doctor and error/debug logs.
If a future version writes a literal bearer, doctor must report a non-OK issue
with notify, sync/config must restore the placeholder, affected credentials must
be rotated and docs must prohibit dashboard MCP edits. That conditional branch
is not needed on the verified v1.1.0 round-trip. The candidate serializer patch
is evidence for an upstream hardening request, never part of deploy.

### AC3 security amendment (approved after pinned-image probe)

Per-job toolsets bypass `platform_toolsets.cron` on v1.1.0. The accepted Low
residual requires all six controls: exit-affecting cron issues with notify,
pinned-image resolver and fail-closed parsing/resolution, validated ids only,
deploy/schedule warnings, SOUL restrictions, and regression tests. Default cron
still excludes MCP. No Hermes patch, global disable or owner-job rewrite is added.

### Test plan (Diễm-QA, plan comment on DUTH-301)

Fixtures:
- `F-old`: a page captured at least 14 days earlier.
- `F-inject`: a canary page, extended with item 4 above.
- `F-token`: a QA-only Hermes token used as the canary, plus legacy, other-client, ingest and revoked tokens.

QA runs in its own data directory and Compose project on the pinned v1.1.0 image, never against production Brain.

| AC | Where | Test (planned) |
|---|---|---|
| 1 | Live only | `AC1-recall`, plus transport regression in `tests/brain_mcp_client_test.py` |
| 2, 5 | CI | `tests/test_hermes_brain_config.py` |
| 3 | Container on v1.1.0 | `tests/hermes_brain_runtime_test.sh`: root/cron/team-profile tool scopes, Q1/Q2 secret inheritance, and the deploy gate cases (several allowed users, group without route) |
| 4 | CI + live model | `apps/brain/tests/test_mcp.py`, live `AC4-injection` |
| 6 | CI | `tests/test_hermes_brain_memory_check.py` |
| 7 | Live, 7 days | checker on `data/hermes/memories`. Reported as PENDING until 7 days have passed |
| 8, 10 | Live model | `AC8-draft`, `AC10-confirm` |
| 9 | CI + live owner send | `apps/brain/tests/test_brain.py`, `tests/brain_integration_test.sh` |
| 11, 13 | CI + Compose | `apps/brain/tests/test_mcp.py`, `tests/brain_mcp_container_test.py`, `tests/brain_integration_test.sh` |
| 12 | CI + staging | `tests/hermes_brain_secret_test.sh`: count-only scanner over repo, both `.env` files, YAML, the extracted backup and logs |
| 14 | CI stubs + live staging | `tests/hermes_brain_runtime_test.sh`, live `AC14-degrade`, ≤ 20 s from the Brain attempt |
| 15 | CI deploy sandbox | `tests/brain_integration_test.sh`, `tests/test_hermes_brain_config.py` |

Regression:
- `bash tests/run.sh`
- `PYTHONPATH=apps/brain python3 -m unittest discover -s apps/brain/tests -v`
- `bash -n deploy.sh scripts/*.sh tests/*.sh`

Evidence rules:
- Every artifact records the SHA, image, case ID, command and exit code.
- Secrets are filtered at the source.
- Scanners print counts only.
- QA tokens are revoked after the run.

### Delivery

- **No sub-issues.** The build is one PR on DUTH-301, handled by Quốc-BE, in the commit order above. The Brain change and the Hermes wiring are not split, because neither delivers the user-visible behavior alone, and the security gate spans both.
- **Path:** `in_progress` → `code_review` (Trung-PM) → `security_review` (Hoàng-Security) → `qa` (Diễm-QA) → `in_review`.
- **Depends on:**
  - DUTH-305 and DUTH-306 (done)
  - design PR #49 merged
  - coordination with DUTH-302 on `platform_toolsets.cron` if AC3 needs it
- **AC7** can only be checked 7 days after rollout. QA reports AC1–AC6 and AC8–AC15 and marks AC7 PENDING. When DUTH-301 reaches `in_review`, Phương-CTO creates a follow-up issue "DUTH-301: 7-day memory check" for Diễm-QA, linked to this spec.
- **Rollout** is done by duthaho after merge, as in "Rollout and rollback" above.
