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

(added at the `plan` step: design summary or link, test plan, threat model, sub-issues by stage)
