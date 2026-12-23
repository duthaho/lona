# DUTH-306 design: Hermes model routing on subscriptions

Contract: [DUTH-306 spec](../specs/DUTH-306.md) at `5147ebe` (approved by Trung-PM,
round 2). This note answers AC1 and the questions Phương-CTO raised at the `plan`
step. The threat model and the final choice of mitigations for AC11/AC16 belong to
Hoàng-Security; this note lays out the options and gives a recommendation.

**Evidence base.** Hermes behaviour below was read from the source in the locally
available image `nousresearch/hermes-agent:latest`, digest `bc79a80fc9cb` (built
2026-11-28, before v1.1.0), plus the hermesagent.com docs and the v1.1.0 release
notes. Items marked **[verify on v1.1.0]** must be rechecked by the build PR on the
pinned image from DUTH-305 before anyone relies on them.

## ADR: subscription instead of per-token API (accepted)

**Decision.** Hermes's main model is the owner's ChatGPT/Codex subscription
(`openai-codex`, device-code OAuth). Coding work goes to Claude Code CLI on the
owner's Claude subscription, through the bundled `autonomous-ai-agents` skill. All
background (`auxiliary.*`) work and every fallback stay on free OpenRouter models.
No per-token paid API is used anywhere.

**Why.** duthaho already pays for both subscriptions and decided on 2026-12-23 not
to add per-token spend. Free models call tools unreliably (DUTH-300, G2), so they
are only good enough for fallback and background work.

**Claude limitation.** Hermes can use a Claude subscription as a provider only on
Claude Max with purchased extra-usage credits. That usage is billed per call, so it
is a per-token API in practice. Claude Pro cannot be used as a provider at all. The
Claude subscription is therefore used only through Claude Code CLI, which has its
own login and quota. The `anthropic` OAuth provider stays as a commented, opt-in
entry in the template.

**Alternatives rejected.**
- *Per-token API (OpenAI, Anthropic or OpenRouter credit) as main.* Most
  predictable, but it contradicts the owner's decision.
- *Claude (Max + extra usage) as main.* Billed per use, and impossible on Pro.
- *Stay on free models.* Tool calling is too unreliable for DUTH-301/302.
- *Nous Portal subscription.* A new paid service, which needs a separate owner
  decision. Out of scope.
- *`model.openai_runtime: codex_app_server`.* This hands whole turns to Codex's own
  runtime, which bypasses Hermes approvals and toolset trimming (DUTH-305). It can
  be revisited later.

**Consequences.** The quota is shared with the owner's own Codex and Claude Code
use. Exhaustion is handled by fallback (AC6), not prevented. Background tasks must
be pinned explicitly to free models, because Hermes's default sends them to the main
model (see D3). Provider terms for third-party clients can change; the fallback
chain keeps lona alive if they do.

## D1: Routing table

| Role | Config key (Hermes) | Provider / model | Quota used |
|---|---|---|---|
| Main chat, tool calls | `model.provider`, `model.default` | `openai-codex` / `gpt-6-sol` **[verify on v1.1.0]**: the Codex route has no implicit default, so the build PR sets the id from `hermes model` on the owner's plan | ChatGPT subscription |
| Hermes subagents (`delegate_task`) | `delegation.*` (unset, inherits main) | same as main | ChatGPT subscription |
| Coding delegation | skill `autonomous-ai-agents/claude-code` → terminal → `claude -p` | Claude Code CLI | Claude subscription (CLI login) |
| Fallback 1 | `fallback_providers[0]` | `openrouter` / `nvidia/nemotron-3-ultra-550b-a55b:free` | free |
| Fallback 2 (last) | `fallback_providers[1]` | `openrouter` / `nvidia/nemotron-3.5-super-vl:free` | free |
| Background tasks | `auxiliary.<task>.provider/model`, each pinned (D3) | `openrouter` / `nvidia/nemotron-3.5-lightning:free`; `vision` uses `nvidia/nemotron-3.5-super-vl:free` | free |
| Enterprise team profiles (`profiles/*`) | per-profile `model`, `fallback_*` | unchanged free chain | free |
| Growth Brain sidecar | reads `data/hermes/config.yaml` (D7) | free OpenRouter entries only | free (its own $ budget) |

Template shape (`config/hermes/config.yaml`; values other than keys are illustrative):

```yaml
model:
  provider: openai-codex
  default: gpt-6-sol            # set from `hermes model` at build; see D1
  # Opt-in, Claude Max + purchased extra usage only (billed per use):
  # provider: anthropic        # after: hermes auth add anthropic --type oauth

fallback_providers:             # tried in order; legacy fallback_model removed
  - provider: openrouter
    model: nvidia/nemotron-3-ultra-550b-a55b:free
  - provider: openrouter
    model: nvidia/nemotron-3.5-super-vl:free

auxiliary:
  free_only: true
  openrouter_model: nvidia/nemotron-3.5-lightning:free
  compression:       {provider: openrouter, model: nvidia/nemotron-3.5-lightning:free, max_concurrency: 2, reasoning_effort: low}
  title_generation:  {provider: openrouter, model: nvidia/nemotron-3.5-lightning:free, max_concurrency: 2}
  vision:            {provider: openrouter, model: nvidia/nemotron-3.5-super-vl:free}
  # ...and the same pin for every task listed in D3.
```

Facts behind the shape (read in the image source, `hermes_cli/fallback_config.py`):

- A `fallback_providers` entry is `{provider, model}`. Optional fields are
  `base_url`, `api_mode`, and `key_env`/`api_key`. `key_env` is never used here,
  because OpenRouter already reads `OPENROUTER_API_KEY` from the process env.
- Hermes still reads a legacy `fallback_model` and appends it after
  `fallback_providers`, removing duplicates. A stale `fallback_model` therefore does
  not break routing, but D8 removes it so that AC2's "no deprecated keys" check
  passes.

## D2: Claude Code CLI install: inside the persisted volume

**Decision.** Install the CLI into `data/hermes/.local` (container path
`/opt/data/.local`) with a new lona command, `./deploy.sh hermes install-claude`. It
runs inside the running container as the `hermes` user:

1. `npm install --prefix /opt/data/.local/share/claude-code @anthropic-ai/claude-code@<pinned>`.
   The version is pinned in the script and bumped on purpose.
2. It writes a wrapper at `/opt/data/.local/bin/claude`, mode `0755`, which:
   - sets `CLAUDE_CONFIG_DIR=/opt/data/claude`;
   - sets `DISABLE_AUTOUPDATER=1`;
   - `exec`s the pinned `cli.js` with the image's `node`.
3. It creates `/opt/data/claude`, mode `0700`.

**Why this works without compose or image changes.**
- The image's `PATH` already contains `/opt/data/.local/bin`.
- The image ships `node`/`npm` (v26 in the local image).
- The `hermes` user's home is `/opt/data`.

Everything therefore lives on the bind mount. It survives image recreation,
`update`, auto-rollback (it is in the snapshot) and backup/restore, with no work
from Đà-DevOps.

**Why the wrapper.** The terminal tool controls `HOME` for subprocesses
(`terminal.home_mode`), so `~/.claude` could resolve to different places in
different runs. Setting `CLAUDE_CONFIG_DIR` in the wrapper gives one fixed
credential path, whatever `HOME` the skill runs with **[verify on v1.1.0]**.

**Rejected options.**
- *Derived image (`FROM nousresearch/hermes-agent:v1.1.0` plus the CLI).*
  `scripts/selfupdate.sh` is built around `pull` → recreate → canary → retag of
  the old image id. A locally built image would need a build step, its own canary
  and rollback retagging, so the update flow gets a larger blast radius. It is
  worth reconsidering only if D2 breaks on a Node change in the image.
- *Manual `docker exec npm i -g`.* Writes to the root filesystem, which resets on
  recreate (the spec forbids this).
- *Mark it as a blocker.* Not needed; D2 is feasible.

**Risks.**
- **Node changes in the image.** A Hermes image bump could change the Node major
  and break the pinned CLI. D6 makes doctor run `claude --version` so this is
  noticed. The fix is to re-run `install-claude`.
- **Backup size.** `node_modules` adds roughly 100–200 MB to each backup and
  pre-update snapshot. This is accepted: excluding it would make restore depend on
  the network.

Codex CLI follows the same pattern behind `install-claude --codex`. It stays
optional (spec open question; default is off).

## D3: Background tasks never touch the subscription

**Finding (changes the template).** In the image source
(`agent/auxiliary_client.py`, `hermes_cli/config_defaults.py`), every
`auxiliary.<task>` defaults to `provider: auto`, which means "use the main
provider and model first". `auxiliary.free_only: true` only limits the OpenRouter
step of that automatic chain. The current template pins nothing, so after the
switch every background call would bill the Codex subscription, and AC9 would
fail.

**Decision.** The template pins `provider: openrouter` and a `:free` model on every
task block in the v1.1.0 defaults:

- `vision` (on the `-vl` model)
- `compression`, `approval`, `review`, `mcp`, `title_generation`
- `memory_query_rewrite`, `tts_audio_tags`, `voice_chat`
- `triage_specifier`, `kanban_decomposer`, `profile_describer`
- `goal_judge`, `group_router`, `curator`, `monitor`
- `background_review`, `moa_reference`, `moa_aggregator`

The build PR takes the exact list from `hermes config show` on v1.1.0
**[verify on v1.1.0]**.

The leftover `auxiliary.session_search` block is ignored by Hermes and is removed
(D8).

**Accepted cost.** `background_review` loses its warm-cache replay on the main
model. Hermes documents the free-model path as a cheaper "digest" replay.

Doctor enforces the pinning statically (D6).

## D4: Credentials: path, mode, owner, lifecycle

The container's `hermes` user is remapped to `HERMES_UID`/`HERMES_GID` at boot.
`deploy.sh` writes these from the host user on first deploy. The image's stage2
hook runs `usermod` and fixes volume ownership.

| Credential | Host path | Container path | Mode / owner | Written by |
|---|---|---|---|---|
| Codex OAuth tokens, credential pool state (cooldowns, `last_error_reset_at`) | `data/hermes/auth.json` | `/opt/data/auth.json` | `0600`, `HERMES_UID` (Hermes writes atomically at `0600` under an flock) | `hermes auth add openai-codex` |
| Claude Code OAuth | `data/hermes/claude/.credentials.json` | `/opt/data/claude/.credentials.json` | `0600` in a `0700` dir, `HERMES_UID` | `claude` login via the D2 wrapper |
| Claude Code settings and state | `data/hermes/claude/` (e.g. `settings.json`) | `/opt/data/claude/` | `0600`/`0700`, `HERMES_UID` | `install-claude` (settings), CLI |
| OpenRouter key (unchanged) | root `.env` → compose `env_file` | process env only | `.env` `0600` | `deploy.sh` |
| Backups, pre-update snapshots | `backups/hermes-*.tar.gz` | n/a | `0600` (`umask 077` + `chmod 600`), host user | `deploy.sh backup`, `selfupdate.sh` |

Notes:
- No credential goes into the root `.env`, `data/hermes/.env`, the template or
  logs. `CLAUDE_CODE_OAUTH_TOKEN` / `claude setup-token` is not used, because an
  env var would leak into skill subprocess environments.
- Hermes has a profile-mode fallback: profiles under `data/hermes/profiles/*` can
  read the global `auth.json` read-only. They stay on `provider: openrouter`, so
  they do not use it. Pointing a profile at `openai-codex` would share the owner's
  quota and is out of scope.
- `install-claude` and doctor check the modes above and repair them
  (`chmod 600/700`) if needed. AC14 then checks them.

**Survival (AC12, AC13).**

| Event | Codex login | Claude Code login | Mechanism |
|---|---|---|---|
| `./deploy.sh hermes update`, canary passes | kept | kept, CLI binary kept | the image swap does not touch `data/hermes` |
| Update, canary fails → auto-rollback | kept, with one edge case | kept | `restore_backup` replaces `data/hermes` with the pre-update snapshot |
| `./deploy.sh hermes backup`, restore on a new host | kept | kept | `tar` keeps the files and their modes; the new host's `deploy.sh` sets `HERMES_UID` and the stage2 hook fixes ownership |
| `./deploy.sh hermes sync` | untouched | untouched | sync only edits `config.yaml` and `SOUL.md` |

Edge case for auto-rollback. If Hermes refreshed the Codex token during the canary
window and the provider rotates refresh tokens, the restored older refresh token
may already be invalid. The result is a one-time re-login, which AC7's notice and
the doctor `NOLOGIN` status (D6) report. The window is minutes long, so this is
accepted and documented. QA runs AC12 with a forced canary failure soon after a
fresh login.

Restore procedure (documented in `docs/subscriptions.md`, because there is no
`deploy.sh restore` command):

1. Stop the old host first. Two hosts refreshing the same token pair will
   invalidate each other.
2. `tar xzf backups/hermes-<ts>.tar.gz` in the repo root.
3. `./deploy.sh hermes up`.

## D5: Quota exhaustion and auth failure: Hermes native vs lona (AC6–AC8)

Hermes provides this natively (read in `agent/fallback_notice.py`,
`agent/agent_runtime_helpers.py`, `agent/credential_pool.py`;
**[verify on v1.1.0]**):

| Behaviour | Native mechanism |
|---|---|
| Classify quota vs auth | Errors are classified as `billing`/`rate_limit`/`auth`. A Codex "usage limit reached" (429, or HTTP 200 with `response.status: failed`) counts as quota. |
| Switch within the same turn | `fallback_providers` is walked in order before the fallback model is called. |
| Notice to the user | One status line per switch, of kind `fallback`, with the reason label: "billing or quota exhausted" for quota, "authentication failed" for auth. Telegram edits it in place. It is not posted on background wake turns, so cron and watchers do not spam during an outage. |
| Stay on fallback for the whole window | A Codex 429 stores the provider's `resets_at` as `last_error_reset_at` in the credential pool, persisted in `auth.json` and kept across restarts. Each turn starts by trying `restore_primary_runtime`, which stays blocked while the cooldown is in the future. |
| Return to primary | When the cooldown expires, the next turn restores the primary without a restart and posts "✅ Primary model restored". |
| Auth failure | A 401 first tries an OAuth refresh. A terminal refresh error marks the credential dead, Hermes shows its re-auth message, and the fallback answers. |
| Every provider fails | The chain is bounded by `agent.api_max_retries: 1` (unchanged) plus the chain length; the user gets one terminal error. |

lona adds only two things:

1. **Doctor auth tier and alert (AC3, AC7, "silent degradation" risk).** The
   existing `doctor.sh --notify` cron reports primary `NOLOGIN` once per state
   change. It uses the existing state-file dedupe in `data/doctor-state-hermes`,
   and its message includes the login command. This covers outages that last for
   days, which the in-chat notice cannot.
2. **Nothing in the gateway path.** No plugin or wrapper re-implements fallback.

Known gap. If Codex sends no `resets_at`, a sole credential cools down for only
60 s (`EXHAUSTED_TTL_SOLE_CREDENTIAL_SECONDS`). Hermes would then retry the primary
on each turn that starts after the 60 s, and each retry adds a new switch notice,
which breaks "exactly one per window". QA checks AC6 with a real or simulated 429.
If notices repeat, the build PR records it and the issue asks the owner to accept
it; the alternative is a Hermes-side fix upstream. lona does not patch the gateway.

## D6: `scripts/doctor.sh` with `fallback_providers` and an OAuth primary (AC3)

Changes to `scripts/doctor.sh`:

1. **Parser (`extract_chain_hermes`).** Read `model` first, then the
   `fallback_providers` list items in order, then legacy `fallback_model` (still
   honoured, as Hermes does), then `auxiliary.openrouter_model`. Duplicates are
   removed by provider and model.
2. **OAuth tier.** When `model.provider` is a subscription provider
   (`openai-codex`, `anthropic` OAuth, `nous`), the chain begins with
   `oauth:<provider>`. That entry is probed with
   `docker compose exec -T hermes hermes auth status <provider>`, which works
   offline and spends no quota. The local image prints, for example,
   `openai-codex: logged out (… Run hermes auth add openai-codex --type oauth …)`.
   Mapping:

   | `auth status` result | doctor status |
   |---|---|
   | logged in | `OK` |
   | logged out, or a dead credential | `NOLOGIN` (primary unusable, rc 2) |
   | container not running | `SKIP` |

   The report line ends with `run: ./deploy.sh hermes cli auth add openai-codex`.
   OpenRouter probing then treats the first free entry as a fallback, not as the
   primary. The "no free models → exit 0" shortcut keeps working.
3. **Static pin check (AC9).** If the main provider is a subscription and any
   `auxiliary.<task>` from D3 has `provider` `auto` or unset, doctor reports
   `AUXLEAK <task>` (degraded, rc 1). This needs no network.
4. **Delegation checks**, run only when `install-claude` has been run:
   - `claude --version` succeeds;
   - the credential files have mode `0600`;
   - the owner-only allowlist invariant from D9 holds.
   A failure is reported as degraded.

**Overlap with DUTH-305.** DUTH-305 changes the same parser (`fallback_model` →
`fallback_providers`), the 10 profile configs, the sync script and the shell-test
fixtures (`tests/extract_test.sh`, `probe_test.sh`, `notify_test.sh`). Proposal:

- **DUTH-305 owns:** item 1 (parser), the profile migration, and D8 (retired keys
  in sync).
- **DUTH-306 owns:** items 2–4.
- **Order:** the DUTH-306 build PR rebases on DUTH-305, as the spec already says.

If DUTH-305 lands without item 1, the DUTH-306 build adds it.

## D7: Growth Brain is coupled to Hermes's `model.*` (new finding)

`apps/brain/brain/__main__.py` reads the mounted `data/hermes/config.yaml`:

- It raises `BrainError("unsupported_provider")` unless `model.provider` is
  `openrouter`.
- It uses `model.default` and `fallback_model.model` as its own OpenRouter chain.

With `model.provider: openai-codex`, the brain sidecar fails to start whenever
`GROWTH_BRAIN_ENABLED=true`. Removing `fallback_model` (DUTH-305) also drops its
fallback.

**Decision.** Brain stops depending on the main model:

- Keep the `GROWTH_BRAIN_MODEL_<KIND>` env override.
- Its default chain becomes the `openrouter` entries of `fallback_providers` in
  order, then legacy `fallback_model`, then `auxiliary.openrouter_model`.
- `model.*` is used only when `model.provider` is `openrouter`.
- Drop the `unsupported_provider` error.
- Brain keeps its own monthly USD budget; free models cost $0.

This touches `apps/brain` and its tests (`apps/brain/tests/test_brain.py` stubs
`/config/hermes.yaml`). It must ship in the same build PR as the template switch,
or before it, otherwise AC5 breaks the brain.

## D8: Applying the template to existing deployments (`sync`)

`deploy.sh hermes sync` deep-merges the template into the live config:

- `model.provider` and `model.default` are replaced, as wanted.
- The new `fallback_providers` list replaces the live one, because lists are
  replaced, not merged.
- Retired keys are **never deleted**, so the live `fallback_model` and
  `auxiliary.session_search` would remain.

**Decision.** The sync merge gets an explicit retired-keys list
(`fallback_model`, `auxiliary.session_search`), deleted after the merge and printed
in its output. The live config is already backed up first. This is shared with
DUTH-305; whichever lands first adds the mechanism.

**Known trade-off.** A model the owner picked with `hermes model` (a live
`model.default`) is overwritten by the template on sync. This is documented; the
owner re-runs `hermes model` after sync if needed.

## D9: Delegation boundary and owner gating: options for Hoàng-Security

### Facts

- **The terminal runs as `hermes`.** `terminal.backend: local` runs commands as the
  `hermes` user, which can read all of `/opt/data`, including `auth.json`, `.env`
  and `claude/`. Hermes docs: "same filesystem access as your user account".
- **No way to switch user.** The container drops root and has no `sudo`, so a
  different UID cannot be started from inside the terminal.
- **The CLI's own credential is always in its reach.** Claude Code must read its
  own credential, so no OS-level layout can hide that file from the CLI process.
  For that file, AC11 can only be met by CLI policy: Claude Code `permissions.deny`
  and its sandboxed Bash.
- **The Telegram allowlists only gate access.** They decide who may talk to the
  bot, not which tools run. Hermes v1.1.0 announces "allow, ask or deny for any
  tool, down to one recipient", but the config keys are unconfirmed **[verify on
  v1.1.0, spike S1]**.

### Workspace boundary options (AC11)

| Option | Boundary | Cost | Verdict |
|---|---|---|---|
| B1. Local backend, cwd only | none | none | fails AC11 |
| B2. `terminal.backend: docker` (Docker-out-of-Docker) | strong | mounts `docker.sock` into Hermes, which is root on the host | reject |
| B3. Claude Code policy: `/opt/data/claude/settings.json` with `permissions.deny` on `Read`/`Edit`/`Bash` for `/opt/data/*` except `/opt/data/workspace/**`; Claude Code sandboxed Bash; skill invoked with `--allowedTools` without unrestricted `Bash` and `workdir=/opt/data/workspace` | enforced by the CLI, not the OS | small, all in `install-claude` | **recommended baseline** |
| B4. A coder sidecar container (only `data/coder/{workspace,claude}` mounted, no `/opt/data`), reached by a dedicated Hermes profile with `terminal.backend: ssh` | strong, OS-level, for everything that profile runs | new service plus an SSH key, Đà-DevOps compose work; terminal-backed skills that need `/opt/data` do not work in that profile | upgrade path if Security rejects B3 |

B3 is also what the Hermes `claude-code` skill itself advises: keep permission
prompts on, and do not use `--dangerously-skip-permissions` outside isolated
environments.

### Owner gating options (AC16)

| Option | Mechanism | Verdict |
|---|---|---|
| G-a. v1.1.0 per-recipient tool rules (deny `terminal`, or the skill, for non-owner senders) | native, if the keys exist | preferred if spike S1 confirms it |
| G-b. Owner-only reach: delegation can be installed only while every Telegram allowlist contains nothing but the owner id (`HERMES_OWNER_ID`, defaulting to `GROWTH_BRAIN_OWNER_ID`), and `TELEGRAM_GROUP_ALLOWED_CHATS` is empty. `install-claude` refuses otherwise, and doctor flags drift (D6). | config invariant; no non-owner can reach the bot at all | **recommended fallback**; simple and testable |
| G-c. A lona `pre_gateway_dispatch` plugin that rejects coding requests from non-owners (the Growth Brain hook is the precedent) | text classification of the intent | reject: bypassable by rephrasing, and the hook cannot change toolsets |
| G-d. Delegation off by default | `install-claude` not run | the shipped default either way: the CLI exists only after the owner runs the command |

## Proposed implementation split (for Phương-CTO)

Both slices depend on DUTH-305.

1. **Subscription routing.** Template (D1, D3), sync retired keys (D8, if DUTH-305
   has not added them), doctor items 2–3 (D6), the brain decoupling (D7) and the
   `docs/subscriptions.md` Hermes section. Verified by AC2–AC9, AC12–AC14.
   Merges on its own, and delegation stays off.
2. **Claude Code delegation.** `install-claude` with the wrapper and settings (D2,
   B3), owner gating (G-a or G-b), doctor item 4, and docs. Verified by AC10, AC11,
   AC16, and AC12/AC13 for the CLI login. It needs Hoàng-Security's mitigation
   list in its AC.

Spikes for the build agent, before code. Each is a few commands on the pinned
image; results go in the PR.

- **S1:** do the per-recipient tool rule keys exist in v1.1.0, and can they gate
  `terminal` for one sender?
- **S2:** does a Codex 429 carry `resets_at`? If not, the gap in D5 applies.
- **S3:** in a terminal subprocess, does the wrapper's `CLAUDE_CONFIG_DIR` win, and
  what is `HOME` under `terminal.home_mode: auto`?
- **S4:** the Codex model id for `model.default` on the owner's plan, and the full
  `auxiliary.*` task list from `hermes config show`.

## Open questions

| Question | Owner | Blocks |
|---|---|---|
| Accept B3 (CLI policy) as the AC11 boundary, or require B4? | Hoàng-Security | slice 2 |
| G-a vs G-b for AC16, and whether G-b's "owner-only reach" is acceptable to the owner (it disables group use of lona while delegation is installed) | Hoàng-Security, then duthaho | slice 2 |
| Accept the auto-rollback re-login edge case (D4) | Hoàng-Security | no |
| Accept repeated fallback notices if S2 shows Codex sends no `resets_at` (D5) | duthaho | no |
| Codex model id for the owner's plan (S4) | build agent, confirmed by duthaho at login | slice 1 merge |
