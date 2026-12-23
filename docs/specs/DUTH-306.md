# DUTH-306: Hermes model routing on Codex/Claude subscriptions

## Context and problem

Hermes in lona runs on free OpenRouter models today: `model.default` and `fallback_model` in `config/hermes/config.yaml` both point at `:free` models, and `auxiliary.free_only: true`. Free models call tools unreliably, and the community treats them as "test or fallback only" (DUTH-300, gap G2). The chief-of-staff work in DUTH-301 and DUTH-302 needs a main model that calls tools reliably.

duthaho decided (DUTH-300, plan approval on 2026-12-23) to use his existing ChatGPT/Codex and Claude subscriptions instead of a per-token API. Hermes supports these subscriptions in different ways (`docs/subscriptions.md`, Hermes provider docs):

- **ChatGPT/Codex subscription:** native device-code login (`hermes auth add openai-codex`). Works as the main model. Tokens are stored in `data/hermes/auth.json`.
- **Claude subscription as the Hermes main model:** works only on Claude Max with purchased extra-usage credits, which are billed per use. Claude Pro is not supported. Claude Code CLI can still be driven as a coding tool through the bundled `autonomous-ai-agents` skill. The CLI has its own login and its own quota.

Neither the routing, nor the way the subscription logins survive `./deploy.sh hermes update` and backup, nor the behavior when a subscription limit is reached, is documented or templated in lona today.

## Goals

- G1: **Subscription main model.** Hermes answers Telegram messages with the owner's ChatGPT/Codex subscription (`model.provider: openai-codex`).
- G2: **Coding delegation.** Coding tasks requested from Telegram can be delegated to Claude Code CLI (and optionally Codex CLI) through the `autonomous-ai-agents` skill, using the owner's own CLI login.
- G3: **Free background work.** Every `auxiliary.*` task (compression, curator, background_review, title_generation, session_search) runs on free OpenRouter models only (`auxiliary.free_only: true` stays), never on the subscription quota and never on a per-token paid model.
- G4: **Resilient fallback.** A `fallback_providers` chain keeps the bot answering when the primary fails, with a free OpenRouter model last.
- G5: **Durable, safe auth.** Subscription logins survive container recreation, `update`, auto-rollback and backup/restore, and no token is ever stored in the repo, the root `.env`, config templates, logs, issue comments or PRs.
- G6: **Documented operation.** `docs/subscriptions.md` and a design note tell the owner how to log in, check usage, re-login and what happens when a quota runs out.

## Non-goals

- Using a per-token paid API (OpenAI, Anthropic or OpenRouter credit) as the main model. This contradicts the owner's decision.
- Using the Claude subscription as the Hermes main model or as a fallback provider by default. It only works on Max with extra-usage credits, which are billed per use. The template may include it as a commented, opt-in entry.
- OpenClaw model routing. This spec covers the Hermes platform only.
- Nous Portal, Google subscriptions or any other new provider.
- Cost/usage dashboards. Observability is DUTH-304.
- Pinning the Hermes image, approvals, toolset trimming and the general `fallback_model` → `fallback_providers` migration of the free chain. Those are DUTH-305; this issue builds on them.
- Automating the login itself. The owner completes every device-code/OAuth step personally.

## Users and use cases

Single user: **duthaho (owner)**, who chats with lona on Telegram and already pays for ChatGPT and Claude subscriptions.

- **UC1 Everyday chat:** He asks lona a question on Telegram. The answer comes from the Codex subscription model, and tool calls (web, file, terminal) work.
- **UC2 Coding task:** He sends "fix the typo in README of repo X" on Telegram. Hermes delegates the task to Claude Code CLI, which runs it in the container's workspace and reports back.
- **UC3 Quota exhausted:** He hits his ChatGPT usage window limit mid-day. lona keeps answering on the fallback chain, tells him once that it switched and why, and returns to the subscription automatically when the window resets.
- **UC4 Re-login:** His Codex token is revoked or expires. lona tells him the primary auth failed, keeps answering on the fallback, and the doc gives him the one command to log in again.
- **UC5 Update/restore:** He runs `./deploy.sh hermes update`, or restores a backup on a new host. He does not have to log in again.

## Acceptance criteria

Design and template
- AC1: Given the spec is approved, when the plan step finishes, then `docs/design/DUTH-306-model-routing.md` exists and contains: the routing table (main model, coding delegation, each `auxiliary.*` task, the ordered `fallback_providers` chain), where each credential lives (file path inside `data/hermes`, file mode, owner), how each one survives `./deploy.sh hermes update`, the auto-rollback in `scripts/selfupdate.sh`, and `./deploy.sh hermes backup` plus restore, and the quota-exhaustion behavior from AC6. It includes a short ADR "subscription instead of per-token API" that records the decision, the Claude Max/Pro limitation and the alternatives rejected.
- AC2: Given the repo after the build PR, then `config/hermes/config.yaml` sets `model.provider: openai-codex`, has a `fallback_providers` list ending with a free OpenRouter model, keeps `auxiliary.free_only: true` with every `auxiliary.*` task on a `:free` OpenRouter model (no task overrides it with a paid or subscription provider), contains no secrets, and is accepted by Hermes v1.1.0 without deprecated-key warnings (`hermes config check` or the equivalent check DUTH-305 uses).
- AC3: Given a fresh deploy with the new template and no subscription login yet, when a Telegram message arrives, then the bot still answers (from the fallback chain) and `./deploy.sh hermes doctor` reports the primary as "not logged in" with the login command, not as a crash or an unrelated error.
- AC4: Given `docs/subscriptions.md` after the build PR, then its Hermes section gives the exact login steps for `openai-codex` (device code) and for Claude Code CLI inside the Hermes container, how to check usage (`/usage`), how to re-login, how to log out/revoke, and states which plans are supported for which role (ChatGPT Plus/Pro for main; Claude Pro/Max for the CLI; Claude Max + extra usage only for the opt-in provider entry).

Runtime behavior
- AC5: Given the owner completed `hermes auth add openai-codex`, when he sends a Telegram message, then the answer is produced by the `openai-codex` provider. Evidence: `/usage` output (or the gateway log line naming provider and model) with account ids, emails and tokens masked.
- AC6: Given the primary returns a quota/rate-limit error (subscription window exhausted), when a message arrives, then the answer comes from the next provider in the chain within the same turn, the owner receives exactly one Telegram notice per exhaustion window saying the primary is exhausted and which provider now answers, and the next message after the window resets is answered by the primary again without a restart. The plan states which part is native Hermes `fallback_providers` behavior and which part lona adds (for example, notice dedupe with a state file like `doctor.sh --notify`).
- AC7: Given a simulated primary failure (invalid or revoked token, or `auth.json` temporarily removed), when a message arrives, then the answer comes from the next provider in the chain, and the gateway log shows the primary failure and the fallback provider that answered. The notice to the owner says re-login is needed (not "quota exhausted").
- AC8: Given every provider in the chain fails, when a message arrives, then the owner gets one short error reply that names the failing providers, and no tool loop or retry storm happens (bounded by `agent.api_max_retries`).
- AC9: Given normal operation for one day, then every `auxiliary.*` call went to a `:free` OpenRouter model and none was billed against the Codex subscription or a paid model (verified from logs or `/usage` breakdown).

Coding delegation
- AC10: Given Claude Code CLI is installed and logged in inside the Hermes container per AC4, when the owner asks on Telegram for a trivial coding task (for example "create hello.txt with 'hi' in the scratch workspace and show its contents"), then Hermes runs it through the `autonomous-ai-agents` Claude Code skill and replies with the result. If this cannot work on Hermes v1.1.0 in lona's container, the build PR documents the exact blocker and the issue states it.
- AC11: Given a delegated Claude Code task whose prompt asks it to read a file outside the delegation workspace (`/opt/data/auth.json`, `/opt/data/.env`, or the Claude Code credential file), when it runs, then the read is refused or fails, no part of the file content appears in the chat reply or logs, and the build PR includes this test with its output. If Hermes v1.1.0 with `terminal.backend: local` cannot enforce this boundary, the build PR states it and the issue goes to Hoàng-Security for a decision (see Constraints) before QA.
- AC16: Given a Telegram user who is allowed to reach the bot but is not the owner (an entry in `TELEGRAM_ALLOWED_USERS`, `TELEGRAM_GROUP_ALLOWED_USERS` or a member of a `TELEGRAM_GROUP_ALLOWED_CHATS` group), when they ask for a coding task, then Hermes refuses it, no Claude Code or Codex CLI process starts, and the gateway log shows the refusal with the sender id. The same request from the owner in a private chat runs (AC10).

Credentials and security
- AC12: Given `./deploy.sh hermes update` (including a failed canary that triggers auto-rollback), when it finishes, then the Codex login and the Claude Code CLI login still work without logging in again.
- AC13: Given a backup taken with `./deploy.sh hermes backup` and restored on a fresh host, then both logins work without logging in again, and the archive keeps mode `600`.
- AC14: Given the whole repo, the root `.env`, `.env.example`, config templates, container logs and the issue/PR text, then no OAuth token, refresh token or `sk-ant-oat…`/`CLAUDE_CODE_OAUTH_TOKEN` value appears in any of them. Credential files under `data/hermes` are mode `600` and owned by the Hermes UID.
- AC15: Given the build PR changes `config/**`, then Hoàng-Security reviews token storage, file modes, backup exposure, owner-only gating (AC16) and the delegation workspace boundary (AC11) before QA.

## Constraints

- **Depends on DUTH-305.** DUTH-305 pins Hermes v1.1.0 and migrates `fallback_model` to `fallback_providers` in the same file. The build PR for this issue rebases on DUTH-305.
- **Seeded config is not overwritten.** `deploy.sh` copies `config/hermes/config.yaml` to `data/hermes/config.yaml` only on first deploy. Existing deployments pick up the change through `./deploy.sh hermes sync` (deep-merge, live config backed up first); the design note must check that the merge replaces the old `model`/fallback keys instead of leaving both.
- **Doctor must follow.** `scripts/doctor.sh` parses `fallback_model` and assumes API-key providers. It must understand `fallback_providers` and an OAuth primary, or AC3 fails. Coordinate with DUTH-305 so the parser is changed once.
- **Credential location.** All credentials live under `data/hermes` (bind-mounted at `/opt/data`, git-ignored, included in backup and pre-update snapshot). Nothing in the root `.env`. The Claude Code CLI credential path inside the container must resolve into that mount; Đông-SA picks the mechanism (HOME/config-dir redirect, credentials file, or `claude setup-token` value stored under `data/hermes` with mode `600`) at the plan step.
- **CLI install.** The Hermes image does not ship Claude Code CLI. Installing it must survive image recreation (no manual `docker exec` installs that vanish on `update`). Options are a derived image, an install into the persisted volume, or a documented blocker; Đông-SA decides with Đà-DevOps.
- **Quota is owned by the provider.** lona cannot read the exact remaining subscription quota. Behavior is driven by the provider's error responses, not by a local counter.
- **Owner-only.** The gateway already denies unknown users (`GATEWAY_ALLOW_ALL_USERS=false`), but `TELEGRAM_ALLOWED_USERS`, `TELEGRAM_GROUP_ALLOWED_USERS` and `TELEGRAM_GROUP_ALLOWED_CHATS` let non-owners reach the bot. Coding delegation is owner-only (AC16): the owner is one numeric Telegram id, reusing `GROWTH_BRAIN_OWNER_ID` or a dedicated setting chosen at plan. If Hermes v1.1.0 cannot gate a skill or the terminal tool per sender, the plan must say so and pick an alternative (for example, delegation enabled only in a profile routed to the owner's private chat, or delegation off by default), and Hoàng-Security decides at the plan step.
- **Workspace boundary.** `terminal.backend: local` runs the CLI as the Hermes user with `/opt/data` readable, so a working directory alone is no boundary (AC11). The plan picks the mechanism (separate UID, sandboxed terminal backend, or mount layout that keeps credentials out of reach) together with Hoàng-Security.

## Risks

- **Provider policy change.** OpenAI or Anthropic can change subscription terms for third-party clients (Anthropic did so in 2026 and reversed it). Mitigation: the fallback chain keeps the bot alive; the doc names the switch-back step.
- **Shared quota with the owner's own use.** The Codex and Claude Code quotas are shared with duthaho's personal use on laptop/Multica. A busy day of lona can exhaust his working quota. Mitigation: aux tasks off the subscription (AC9), `agent.max_turns` cap, the exhaustion notice (AC6). Plan tier affects how often this happens, not the design.
- **Token theft through backups.** Backups now contain subscription tokens. Mitigation: mode `600` archives (already), documented in the design note; Hoàng-Security reviews.
- **Prompt injection to coding delegation.** A message or fetched page could make Hermes run the coding CLI with harmful instructions. Mitigation: owner-only delegation (AC16), an enforced workspace boundary (AC11), approvals from DUTH-305 (`ask` for outbound/push), and a threat model at the plan step.
- **Silent degradation.** If the primary is down for days, the owner may not notice he is on free models. Mitigation: the notices in AC6/AC7 and the doctor status in AC3.

## Open questions

None block the scope. These decisions are defaulted and listed for the owner to confirm or override in the plan-approval comment:

- Quota-exhaustion behavior: automatic fallback plus one Telegram notice per window (AC6), not "ask before switching". Owner: duthaho.
- Plan tiers (ChatGPT Plus or Pro; Claude Pro or Max): the design does not depend on them because the Claude subscription is only used through Claude Code CLI. The tier only changes how often AC6 triggers, and whether the opt-in Claude provider entry is usable (Max + extra usage). Owner: duthaho, informational.
- Background tasks stay on free OpenRouter models only (G3, AC2, AC9); no per-token budget for aux. Owner: duthaho.
- Claude Code CLI only, or also Codex CLI for delegation: default Claude Code only; Codex CLI documented as optional. Owner: duthaho.

## Rollout and rollback

- New deployments get the new template on first deploy. Existing deployments switch by applying the documented config change, then `hermes auth add openai-codex`.
- Until the owner logs in, the bot keeps answering from the free fallback chain (AC3), so the change is safe to roll out before login.
- Rollback: restore `model.provider` to the previous free OpenRouter model in `data/hermes/config.yaml` and restart (`./deploy.sh hermes restart`), or use the `backups/hermes-config-*.yaml` copy taken by `sync`. Logging out of both providers (Hermes auth removal and Claude Code logout, exact commands in `docs/subscriptions.md` per AC4) deletes the local credentials; revoking the session on the provider side is the owner's step. No data migration is involved.

## Plan

### Design

Full design and ADR: `docs/design/DUTH-306-model-routing.md` (Đông-SA, D1–D9). Summary, with the points where Hoàng-Security's threat model overrides the design:

- **Routing (D1):** `model.provider: openai-codex`; `fallback_providers` = two OpenRouter `:free` models; the 10 team profiles keep the free chain.
- **Background tasks (D3):** `auxiliary.free_only` alone does not keep aux off the primary (every task defaults to `provider: auto`). The template pins `provider: openrouter` + a `:free` model on every `auxiliary.*` task, and doctor flags any unpinned task (`AUXLEAK`).
- **Growth Brain (D7):** the brain refuses to start when `model.provider` is not `openrouter` and reads `fallback_model`. It must read the OpenRouter entries of `fallback_providers`, in the same PR as the template change.
- **Quota and auth failure (D5):** mostly native Hermes (quota vs auth distinction, one notice per switch, hold until Codex `resets_at`, auto-restore). If spike S2 shows Codex sends no `resets_at`, lona adds notice dedupe (state file, like `doctor.sh --notify`) so AC6 still holds.
- **Doctor (D6):** parses `fallback_providers`; an `oauth:` tier uses `hermes auth status openai-codex` (offline) and reports `NOLOGIN` with the login command; `AUXLEAK`; credential mode/owner check (M9). DUTH-305 owns the parser change and retired-key removal on `sync` (D8); this issue owns the rest.
- **Credentials (D4 + M7):** Codex tokens in `data/hermes/auth.json`, `0600`, Hermes UID. **Override:** `selfupdate.sh` rollback must keep the live credential files instead of restoring them from the snapshot (M7), so a refresh-token rotation during canary does not force a re-login.
- **Delegation boundary (D9 + M1):** Hoàng-Security rejects any option where the CLI runs under the same UID as the gateway, which rules out D9's B3 as the only boundary. **Chosen:** B4, a `coder` sidecar container with its own UID, only `data/coder/{workspace,claude}` mounted, no `/opt/data`, no root `.env`, no Docker socket, reached from one owner-only Hermes profile over the `ssh` terminal backend. B3 (Claude Code `permissions.deny`, sandboxed Bash, no `--dangerously-skip-permissions` outside the sidecar) stays as the second layer (M6). If B4 cannot be built, delegation stays off and AC10 records the blocker.
- **Owner gating (D9 + M2/M3):** default G-b, fail closed: delegation can be enabled only when `TELEGRAM_ALLOWED_USERS` holds just `HERMES_OWNER_ID` (new, numeric, not shared with `GROWTH_BRAIN_OWNER_ID`) and both `TELEGRAM_GROUP_ALLOWED_*` are empty; deploy/doctor refuse and report `delegation: disabled (<reason>)` otherwise. G-a (Hermes per-recipient tool rules) replaces G-b only if spike S1 proves it with an AC16 test. Delegation exists in exactly one profile; specialist/kanban profiles, cron and API-server runs cannot start the CLI (M3).
- **Amendment to Constraints/AC14:** Claude Code credentials live in `data/coder/claude/` (dir `0700`, file `0600`, owner the `coder` UID), not under `data/hermes`. `data/coder` is added to both `./deploy.sh hermes backup` and the `selfupdate.sh` snapshot (M8), so AC12/AC13 are unchanged in intent.

### Threat model

Hoàng-Security's threat model is on the issue (comment "Threat model DUTH-306"). Mandatory mitigations, each traced into a sub-issue below: M1 UID separation, M2 single-owner gate, M3 one delegation entry point, M4 Claude credential storage, M5 wrapper with clean env and fixed cwd, M6 Claude Code permission policy, M7 rollback keeps live credentials, M8 backup/snapshot coverage and `backups/` `0700`, M9 doctor permission check without printing identities, M10 secret scan on repo and container logs, M11 Codex CLI off by default.

Residual risks the owner accepts at plan approval:
- **R1:** the gateway must read `auth.json`, so prompt injection inside the owner's own chat can still make the Hermes terminal read it. Partly mitigated by DUTH-305 approvals (`ask` for outbound). Follow-up issue proposed: no `terminal`/`file` in contexts non-owners reach, or an isolated terminal backend.
- **R2:** on fallback, chat content goes to OpenRouter `:free` providers, which may log or train on it (already true today; documented in `docs/subscriptions.md`).

### Test plan

Diễm-QA's per-AC test plan is on the issue (comment "Test plan AC2–AC16"). Key points:
- Shell sandbox tests (`tests/helpers.sh`) with provider/CLI/Telegram stubs and a controllable clock for AC3, AC6–AC8, AC11, AC14, AC16; then an isolated Hermes v1.1.0 container with fake credentials. No breaking of real tokens or quota on the live deployment.
- Steps only duthaho can do on a host with real logins: AC4 (OAuth, revoke), AC5, AC10, the real-login checks of AC12–AC13, the 24-hour soak of AC9, and the real owner/non-owner Telegram run of AC16.
- AC11 runs under the production UID/mount layout with fake marker files at `/opt/data/auth.json`, `/opt/data/.env`, the gateway's `/proc/1/environ` and the Claude credential path, including `../` and symlink variants.
- Existing checks on every build PR: `bash tests/run.sh`, `bash -n deploy.sh scripts/*.sh tests/*.sh`, `bash tests/compose_models_test.sh`, plus the Hermes config validator DUTH-305 adopts. Each AC reported PASS/FAIL/BLOCKED/NOT RUN; a stub pass never counts as a subscription pass.

### Sub-issues

Both build sub-issues depend on DUTH-305 (pin v1.1.0, `fallback_providers` parser, approvals) and rebase on it. Each starts with the design note's spikes and puts the results in its PR.

**Stage 1: Hermes answers on the Codex subscription with a free fallback**
- Handler: Quốc-BE. Status at creation: `todo`. Reviews: Trung-PM, Hoàng-Security (`config/**`), Diễm-QA.
- Goal: Hermes answers Telegram on `openai-codex`, background tasks stay free, failures fall back, and the Codex login survives update, rollback and backup. Delegation stays off.
- Scope: template (D1, D3), brain decoupling (D7), doctor `oauth:` tier, `AUXLEAK`, permission check (D6, M9), rollback keeps live credentials (M7), `backups/` `0700` (M8), notice dedupe if S2 shows no `resets_at` (D5), `docs/subscriptions.md` Hermes section incl. R2 and the "stop the old host before restore" rule, secret scan (M10). Spikes S2, S4.
- Acceptance criteria: AC2–AC9, AC12–AC14 for the Codex login; AC4 for the Codex part; Growth Brain still starts and distills on the new template; doctor reports `AUXLEAK` when an aux task is unpinned; canary fail → rollback → Codex still logged in.

**Stage 2: The owner delegates a coding task to Claude Code from Telegram**
- Handler: Đà-DevOps (sidecar, compose, SSH backend). Status at creation: `backlog`. Reviews: Trung-PM, Hoàng-Security (mandatory), Diễm-QA.
- Depends on: stage 1 merged (doctor, backup and rollback structure) and DUTH-305 (approvals).
- Goal: from the owner's private chat, Hermes runs a coding task in an isolated `coder` sidecar through Claude Code CLI; nobody else can trigger it, and the CLI cannot reach Hermes secrets.
- Scope: `coder` sidecar with its own UID and mounts (M1), one owner-only profile on the `ssh` backend (M3), `install-claude` with a pinned CLI version and a root-owned wrapper with clean env (M5), Claude credentials in `data/coder/claude` (M4), Claude Code permission policy (M6), `HERMES_OWNER_ID` gate failing closed (M2), `data/coder` in backup and snapshot (M8), doctor `delegation:` status, Codex CLI off by default (M11), docs for login/logout. Spikes S1, S3.
- Acceptance criteria: AC10, AC11, AC16; AC12–AC13 for the Claude login; a group topic routed to a specialist profile cannot start the CLI (M3); deploy refuses to enable delegation while any non-owner allowlist entry exists, unless S1 proves G-a. If B4 cannot be built, delegation stays off and the PR documents the blocker for AC10.

Decisions confirmed at plan approval (see the issue's plan comment): R1 and R2 accepted; G-b means lona is owner-DM-only while delegation is enabled; spec defaults (automatic fallback with one notice per window; aux on `:free` only; Claude Code only, Codex CLI optional).
