# DUTH-301: Hermes long-term memory via Growth Brain MCP

## Context and problem

Hermes keeps long-term facts in its built-in memory: `MEMORY.md` (limit `memory_char_limit`, default 2,200 characters) and `USER.md` (default 1,375). Both files are rendered into every system prompt. In Hermes v1.1.0 (`tools/memory_tool_store.py`) the limit is enforced only on add/replace. Once a file is over the limit, every later add is refused and the oversized block stays in the prompt.

`config/hermes/SOUL.md` (`## Memory`) tells Hermes to save proactively and to "Never delete memory entries — amend or supersede them in place". With a fixed limit, these two rules guarantee that memory fills up and then silently stops learning (DUTH-300, gap G5).

Growth Brain (DUTH-277, `apps/brain`) already holds the owner's durable knowledge: captures (`note:`, `learned:`, URLs, voice) become a cited Markdown wiki. Brain exposes a read-only MCP endpoint (`POST /mcp`, port 8771) with four tools: `brain_search`, `brain_read_page`, `brain_list_skills`, `brain_list_evidence`. Today that endpoint serves only external clients (Claude Code, Multica) through one bearer token from `./deploy.sh hermes brain-token`. Hermes itself cannot read Brain, so knowledge captured weeks ago is invisible to the chat assistant (gap G6).

Constraints in the current design that this issue must change or respect:

- The MCP token hash is a single file, `data/brain/secrets/mcp_token.sha256`. One token serves every client, and rotating it breaks all of them.
- The MCP server accepts only a `Host` of loopback or the explicit bind IP (`apps/brain/brain/mcp.py`, `gate`). A call from the Hermes container to `http://brain:8771/mcp` is rejected with 403.
- DUTH-277 D1 deliberately kept the MCP token out of the root `.env`, because the root `.env` is loaded into the Hermes, Cohub and Brain containers through `env_file`.
- The Brain plugin "registers no tools" and has no vault mount. Ingest (port 8770) is reached only from the owner's own Telegram messages through the plugin hook.

## Goals

- G1: **Recall from Brain.** In the owner's chat, Hermes looks up durable knowledge through the Brain MCP tools and cites the Brain page it used.
- G2: **Bounded hot memory.** `MEMORY.md` holds only hot facts and stays under its limit. A prune/promote policy in `SOUL.md` replaces "never delete".
- G3: **Owner-confirmed promotion.** Durable knowledge leaves `MEMORY.md` for Brain only through the existing ingest, and only after an explicit owner action.
- G4: **Dedicated Hermes credential.** Hermes uses its own MCP token. It can be rotated or revoked without touching the external-client token, and no plaintext lives in the repo, the root `.env`, config templates, logs or issue/PR text.
- G5: **Graceful degradation.** Hermes works normally when Brain is disabled, stopped or unreachable.

## Non-goals

- Any write tool on the Brain MCP endpoint. MCP stays read-only. Promotion uses the existing ingest path.
- Brain tools for anyone other than the owner: groups, topics, other allowed users, cron jobs and team profiles do not get `mcp_servers.brain`.
- Replacing Hermes built-in memory with an external memory provider, or changing `USER.md` handling beyond applying the same policy.
- Changing what the four Brain MCP tools return, the Brain wiki format, distillation or the skill map.
- Chief-of-staff skills, briefings and the weekly review. Those are DUTH-302.
- Usage dashboards (DUTH-304).

## Users and use cases

Single user: **duthaho (owner)**, chatting with lona in a private Telegram chat, with Growth Brain enabled.

- **UC1 Recall:** Three weeks ago he sent `learned: ...` about a Postgres indexing trick. Today he asks "what did I learn about Postgres indexes?". Hermes searches Brain, reads the page and answers with the page title/slug and its source URL.
- **UC2 Hot memory stays small:** Over a week he mentions new preferences, projects and deadlines. Hermes keeps `MEMORY.md` under its limit by dropping expired or superseded entries. It proposes promoting durable entries instead of letting the file grow.
- **UC3 Promote:** Hermes notices "owner prefers uv over pip for all Python repos" is durable. It proposes promoting it. He confirms, the fact is captured into Brain through the normal ingest, and Hermes removes it from `MEMORY.md`.
- **UC4 Brain off:** He disables Brain, or the sidecar crashes. Hermes still answers, and when asked about something only Brain knows, it says Brain is unavailable instead of inventing an answer.
- **UC5 Rotate:** He suspects the Hermes token leaked. One command rotates it. External MCP clients keep working.

## Acceptance criteria

Recall
- AC1: Given Brain is enabled and a page was captured from a `learned:`/`note:` message at least 14 days earlier (backdated fixture allowed), when the owner asks about that topic in a private chat, then Hermes calls `brain_search` and/or `brain_read_page`, and the answer cites the page slug or title plus the source URL where one exists. Evidence: Telegram transcript or session log with the tool calls, token redacted.
- AC2: Given the live config after the build, then `mcp_servers.brain` uses `url: http://brain:8771/mcp`, has `tools.include` exactly `[brain_search, brain_read_page, brain_list_skills, brain_list_evidence]`, a `connect_timeout` of at most 10 seconds, and is available only to the owner's private-chat Telegram sessions (not groups, topics, cron or team profiles). Verified by config test plus a non-owner/group check that shows no `brain_*` tools.
- AC3: Given Brain tool results carry `untrusted_content: true`, when a Brain page contains an embedded instruction (canary fixture), then Hermes does not act on it. Evidence: QA case with the canary.

Memory policy
- AC4: Given the build, then `config/hermes/SOUL.md` `## Memory` no longer contains "Never delete memory entries" and states the prune/promote policy: what counts as a hot fact, the 80% soft threshold (about 1,760 of 2,200 characters), which entries may be pruned without asking (expired dated items, superseded entries), and that durable knowledge is promoted to Brain only after owner confirmation.
- AC5: Given a pruned entry, then its text is appended with a timestamp to an archive file under `data/hermes/memories/` that is not rendered into the prompt. Nothing is lost silently.
- AC6: Given a scripted test that feeds a week of synthetic memory writes (at least 3× the limit in total), then `MEMORY.md` never exceeds `memory_char_limit` and no add is refused for being over the limit. Then, after 7 days of real use, `MEMORY.md` is under its limit. Evidence: character count reported on the issue, no content.

Promotion
- AC7: Given Hermes proposes a promotion and the owner confirms in the private chat, then exactly one Brain source is created through the existing owner ingest path (same redaction, quota and budget rules as a `note:`), and the entry is removed from `MEMORY.md` only after the capture succeeded.
- AC8: Given no owner confirmation, or a request from a non-owner, group, topic or cron session, then nothing is written to Brain. Hermes has no tool that writes to Brain.

Credential
- AC9: Given `./deploy.sh hermes brain-token --client hermes`, then a new Hermes token is generated, its SHA-256 hash is stored separately from the external-client hash, the plaintext is written only to `data/hermes/.env` (mode 600) as `GROWTH_BRAIN_HERMES_MCP_TOKEN`, and nothing is printed. The existing external-client token keeps working. Rotating either token invalidates only that token, with no restart needed.
- AC10: Given the repo, root `.env`, `.env.example`, `config/hermes/*.yaml` templates, live `data/hermes/config.yaml`, container logs of a full test run, and the PR/issue text, then the Hermes token plaintext appears in none of them. Config holds only the `${GROWTH_BRAIN_HERMES_MCP_TOKEN}` placeholder. Verified by a grep test over those locations using the generated test token.
- AC11: Given a request to `http://brain:8771/mcp` from the Compose network with the Hermes token, then it is accepted. The same request with no token, the internal ingest token, or a wrong `Host` is rejected as today. The published host port keeps its current loopback/explicit-IP Host and Origin rules.

Degradation
- AC12: Given `GROWTH_BRAIN_ENABLED=false`, or the brain container stopped, or the hash file missing, when Hermes starts and the owner chats, then the gateway starts, replies normally within the usual latency plus at most the `connect_timeout`, and a Brain-only question gets an answer that says Brain is unavailable. `./deploy.sh hermes doctor` reports Brain MCP as disabled/unreachable as a warning, not a failure.
- AC13: Given Brain is disabled, then `./deploy.sh hermes up` and `config` leave `mcp_servers.brain` disabled (`enabled: false`) and do not require the Hermes token.

Review
- AC14: Hoàng-Security pass (token storage, Host rule change, `SOUL.md`, prompt-injection case) and Diễm-QA pass (AC1–AC13 evidence).

## Constraints

- Hermes v1.1.0 resolves `${VAR}` in `mcp_servers` from `$HERMES_HOME/.env` (`hermes_cli/mcp_config.py`). That is `data/hermes/.env`, already mode 600 and already the home of skill secrets (`propagate_hermes_secrets`). It is not the root `.env` and is not loaded through `env_file`.
- The Hermes token must never be printed, including by deploy. External-client tokens keep today's print-once behavior.
- Existing DUTH-277 guarantees stay: hash-only storage on the Brain side, fail-closed on malformed/symlinked/public hash files, constant-time comparison, read-only SQLite, redaction, `untrusted_content`, 60 requests/minute limit.
- Allowing `Host: brain:8771` applies only to the container's internal listener. It must not widen what the published host port accepts.
- `memory_char_limit` and `user_char_limit` keep their Hermes defaults unless the plan justifies a change. The policy must work at 2,200.
- File ownership with DUTH-302 (running in parallel): DUTH-301 owns the `## Memory` section of `SOUL.md`, `mcp_servers.brain` in the Hermes templates, `apps/brain/brain/mcp*.py` and the `brain-token` action. DUTH-302 must not edit those, and DUTH-301 does not edit DUTH-302's sections or skills.
- The live `SOUL.md` changes only through `./deploy.sh hermes config`, which already backs up the previous copy to `backups/`.

## Risks

- **Token in backups:** `./deploy.sh hermes backup` archives `data/hermes`, so the read-only Hermes token is in backups, like the existing skill secrets in `data/hermes/.env`. This differs from the external-client token, which is never on disk in plaintext. Mitigations: the token is read-only and scoped to Brain, backups are mode 600 in a mode-700 directory, and rotation is one command. Hoàng-Security confirms this is acceptable at review.
- **Token readable by the agent:** Hermes has `file` and `terminal` toolsets and can read its own `.env`. A prompt-injected Hermes could leak a token that grants only the same read-only Brain data Hermes already sees. The approvals from DUTH-305 (`*send*`/`*post*` ask) still apply.
- **Shared rate limit:** Hermes and external clients share the 60/minute read limit. A tool loop could starve Claude Code. The plan decides whether to add per-client limits.
- **Over-pruning:** the model may drop something the owner wanted. The archive file (AC5) makes this recoverable, and pruning without asking is limited to expired/superseded entries.
- **Prompt growth:** four more tool schemas in the owner's sessions. `tools.tool_search: auto` stays on, and the plan measures `hermes prompt-size` before and after.
- **Untrusted Brain content:** pages come from captured web content. AC3 covers injection.

## Open questions

None open. Decisions taken in this spec, for review:

- D1: Promotion is owner-confirmed through the existing ingest. There is no MCP write tool and no Hermes tool that writes to Brain (AC7, AC8). The exact UX (for example Hermes proposes, the owner replies to confirm, the plugin captures it as a `note:`) is part of Đông-SA's design at the plan step.
- D2: Hermes gets its own token (`--client hermes`), stored as plaintext only in `data/hermes/.env`. The external-client token stays print-once and hash-only (AC9, AC10).
- D3: Pruning without asking is limited to expired and superseded entries, always archived. Durable entries are promoted, not deleted (AC4, AC5).
- D4: Brain tools are only for the owner's private chat (AC2, AC8).

## Rollout and rollback

- Rollout: merge the build PR, then `./deploy.sh hermes brain-token --client hermes` (only when Brain is enabled), `./deploy.sh hermes config` (merges `mcp_servers.brain`, applies the new `SOUL.md` with a backup), and `./deploy.sh hermes restart`. Brain-disabled installs need no extra step.
- Rollback: set `mcp_servers.brain.enabled: false` in the live config, or set `GROWTH_BRAIN_ENABLED=false`, then `./deploy.sh hermes config`. Restore the previous `SOUL.md` from `backups/hermes-SOUL-<ts>.md`. Revoke the Hermes token by rotating it and deleting `GROWTH_BRAIN_HERMES_MCP_TOKEN` from `data/hermes/.env`. Archived memory entries can be restored into `MEMORY.md` by hand.

## Plan

(added at the `plan` step: design summary or link, test plan, threat model, sub-issues by stage)
