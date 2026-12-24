# Using your subscriptions instead of API keys

Free OpenRouter models are fine for chat, but weak for agentic **coding** (tool-calling quality, long context, patch discipline). If you already pay for **ChatGPT Plus/Pro** or **Claude Pro/Max**, both platforms can use those subscriptions directly — no per-token API billing. Everything below is officially supported (verified against docs, Aug 2026).

**Recommended pattern:** subscription model as `primary`, free models as fallbacks.

---

## OpenClaw

### ChatGPT Plus/Pro (native OAuth — easiest)

OpenClaw has first-class "Sign in with ChatGPT" (PKCE OAuth, provider id `openai`), headless-friendly: the wizard prints an auth URL, you open it on your laptop, then paste the redirect URL/code back.

```bash
./deploy.sh openclaw cli models auth login --provider openai
```

Then edit config (`./deploy.sh openclaw config`):

```json5
model: {
  primary: "openai/gpt-5.3-codex-spark",   // OAuth-only codex model
  fallbacks: [ "openrouter/openrouter/free" ],
}
```

OpenClaw runs `openai/*` subscription routes through the official **Codex harness** (app-server) — you get real Codex coding behavior inside your assistant. Chat controls: `/codex bind`, `/codex threads`.

### Claude Pro/Max (setup-token — best for VPS)

No browser OAuth for Anthropic; two official paths. The **setup-token** path needs nothing installed in the container:

```bash
# 1. On your LAPTOP (where Claude Code is installed and logged in):
claude setup-token          # prints a long-lived sk-ant-oat01-... token

# 2. On the VPS — paste the token when prompted:
./deploy.sh openclaw cli models auth login --provider anthropic --method setup-token
```

Then set `primary: "anthropic/claude-opus-5"` (keep free fallbacks).

Alternative (heavier): install Claude Code *inside* the container and use `--method cli` — requires persisting the full container home; docs: [Claude CLI backend in Docker](https://docs.openclaw.ai/install/docker#claude-cli-backend-in-docker).

> ⚠️ OpenClaw's docs note: subscription usage draws from your plan limits, and for always-on gateways an API key is "the most predictable choice". Anthropic can change `claude -p` billing behavior. After a widely-reported 2026 enforcement wave against OpenClaw-style Claude subscription use, Anthropic reversed course and the Claude CLI route is **officially allowed again** — OpenClaw documents it as a supported auth path ([providers/anthropic](https://docs.openclaw.ai/providers/anthropic); Claude Code ≥ 2.1.206 required for the CLI-reuse route). Policies move — keep free fallbacks configured.

Auth tokens persist in `data/openclaw/agents/…` + encryption key in `data/openclaw-secret/` (both git-ignored, both mounted by compose — don't delete them).

---

### ⚠️ Google subscriptions: don't OAuth them through OpenClaw

There are documented cases of Google **restricting Google AI Pro/Ultra accounts** that connected their subscription to OpenClaw via OAuth ([discussion](https://discuss.ai.google.dev/t/account-restricted-without-warning-google-ai-ultra-oauth-via-openclaw/122778)). Use a **Google AI Studio API key** (`GOOGLE_API_KEY` in `.env`) instead — it's free-tier, sanctioned, and what Lona's templates are wired for. Never route a Google *subscription* login through the gateway.

---

## Hermes Agent

### One subscription for everything: Nous Portal

If you'd rather not collect separate keys for the model, web search, image generation, TTS, and a cloud browser, [Nous Portal](https://portal.nousresearch.com) covers all of them under one subscription (300+ models + tool gateway):

```bash
./deploy.sh hermes cli setup --portal    # OAuth login, sets provider, enables tool gateway
./deploy.sh hermes cli portal info       # see what's wired up
```

You can still bring your own keys per-tool — the gateway is per-backend, not all-or-nothing.

### ChatGPT Plus/Pro (device-code — fully headless, zero tunnels)

Hermes runs its own **device-code** flow: it prints a code, you open `https://auth.openai.com/codex/device` on any browser/phone, enter the code — done. No localhost callback, no SSH tricks.

```bash
./deploy.sh hermes cli auth add openai-codex
```

New deployments already select `openai-codex` / `gpt-6-sol`, the pinned
Hermes v1.1.0 image's offline default. Existing installations apply the template
with `./deploy.sh hermes sync` (backs up the live config), then
`./deploy.sh hermes restart`. `./deploy.sh hermes cli model` lists the models
available to your account; the offline default does not prove account access.
Use ChatGPT Plus or Pro for this primary route. Quota is shared with your own
Codex use. Until login, Hermes attempts the two free OpenRouter fallbacks;
`OPENROUTER_API_KEY` must still be configured.

In Telegram send a normal message, then `/usage` to check provider/model and
subscription use. Do not share raw usage or auth output: redact account ids,
email addresses and tokens. `./deploy.sh hermes doctor --quick` checks login
offline and prints only a status. `NOLOGIN` includes the login command;
`AUXLEAK` means a background task is not pinned to OpenRouter `:free`;
`AUTHMODE` means the credential file is not a regular file with mode `0600`
and owner `HERMES_UID`. A stopped container is `SKIP`, not proof of login.

Re-login after expiry or revocation:

```bash
./deploy.sh hermes cli auth logout openai-codex
./deploy.sh hermes cli auth add openai-codex
./deploy.sh hermes restart
```

To stop using the subscription, run `./deploy.sh hermes cli auth logout openai-codex`.
Also revoke the session in the provider's account security settings if the
credential or a backup may have leaked; local logout alone does not revoke a
copied token. Do not put device codes, OAuth tokens or refresh tokens in `.env`,
chat, logs or an issue. Tokens live only in `data/hermes/auth.json` (git-ignored,
`0600`, owned by the Hermes UID). Use a separate device login rather than copying
your personal Codex CLI credential file.

All 19 auxiliary tasks are explicitly pinned to free OpenRouter models; team
profiles keep their free chain. Growth Brain reads only the OpenRouter routing
entries (or its explicit `GROWTH_BRAIN_MODEL_<KIND>` overrides), never the Codex
primary. Keep any overrides on free models if you want zero per-token spend.

Hermes can separately read that redacted Brain wiki using its dedicated MCP
credential (`./deploy.sh hermes brain-token --client hermes`). This is independent
of Codex OAuth and the OpenRouter ingest/distillation path: no new model provider
or paid API is added. Its file-only credential is excluded from manual/pre-update
backups and must be re-provisioned after restore. See the
[Brain recall guide](../apps/brain/README.md#hermes-recall-and-hot-memory-duth-301)
for the accepted authenticated-dashboard residual, single-owner gating, cron
monitoring and the memory promotion policy.

**Fallback privacy (R2):** on quota/auth/provider failure, chat content is sent
to the configured OpenRouter free providers. They may log it or use it for
training. Hermes handles fallback and recovery. A quota failure with reset
metadata holds the primary until that reset; without reset metadata, repeated
switch notices are an unresolved AC6 gap. This release does not claim one notice
per window in that case. Auth failures need re-login rather than more quota.

**Update and restore:** `./deploy.sh hermes update` snapshots data; if canary
fails, rollback keeps the live `auth.json`, including refreshed credentials or
an intentional logout, rather than restoring an older token. For a backup run
`./deploy.sh hermes backup`. Archives have mode `0600` under `backups/` mode
`0700` and grant access to the account: protect them like passwords.

**Stop the old host before restoring a backup elsewhere.** Two hosts refreshing
one token can invalidate each other. On the stopped test/new host, extract your
chosen archive from the repo root (`tar xzf backups/hermes-<timestamp>.tar.gz`),
set `HERMES_UID`/`HERMES_GID` for the new host and repair ownership and mode
(`chmod 600 data/hermes/auth.json`) before `./deploy.sh hermes up`. Verify with
doctor and a Telegram message plus `/usage`; file presence alone does not prove
the login still works. Never attach an archive containing real credentials.
See [DUTH-312 verification](verification/DUTH-312.md) for outstanding host checks.

Opt-in power mode: `model.openai_runtime: codex_app_server` hands entire turns to Codex's own runtime ([docs](https://hermes-agent.nousresearch.com/docs/user-guide/features/codex-app-server-runtime)).

### Claude subscription — ⚠️ read this first

Hermes has a native Claude OAuth (paste-the-code, headless-safe):

```bash
./deploy.sh hermes cli auth add anthropic --type oauth
```

**But per official docs it only works on Claude Max with purchased extra-usage credits** — usage bills against the *extra* credits, never the base allowance. **Claude Pro cannot use this path** ([providers doc](https://hermes-agent.nousresearch.com/docs/integrations/providers#anthropic-native)). If you're on Pro: use ChatGPT for Hermes's main model, or an Anthropic API key.

### Bonus: let Hermes *drive* Claude Code / Codex CLI as coding tools

Independent of the main-model provider, Hermes ships bundled skills (`autonomous-ai-agents`) that delegate coding to the real CLIs via its terminal tool (`claude -p '…'`, `codex …`). The CLIs must be installed and logged in inside the container's environment — their own login, their own quota. Docs: [claude-code skill](https://hermes-agent.nousresearch.com/docs/user-guide/skills/bundled/autonomous-ai-agents/autonomous-ai-agents-claude-code), [codex skill](https://hermes-agent.nousresearch.com/docs/user-guide/skills/bundled/autonomous-ai-agents/autonomous-ai-agents-codex).

Lona delegation remains off in DUTH-312: no CLI is installed or enabled here.
DUTH-313 supplies an isolated `coder` sidecar and owner gating before enabling
Claude Code on Claude Pro/Max. Do not install it alongside gateway credentials.

---

## Headless login cheat-sheet (the CLIs themselves, on a VPS)

| CLI | Headless flow |
|---|---|
| **Claude Code** | Login prints a URL → open on laptop → **paste code back**. No tunnel ever needed. Or copy `~/.claude/.credentials.json` from laptop → VPS. `claude setup-token` gives a portable `sk-ant-oat01-…` token (`CLAUDE_CODE_OAUTH_TOKEN`). |
| **Codex CLI** | Preferred: `codex login --device-auth` (enable device auth in security settings). Or tunnel the OAuth callback: `ssh -L 1455:localhost:1455 user@vps` then `codex login`. Or copy `~/.codex/auth.json` laptop → VPS (treat like a password). |

## Which subscription for which platform (TL;DR)

| You have | OpenClaw | Hermes |
|---|---|---|
| ChatGPT Plus/Pro | ✅ native OAuth, Codex harness | ✅ device-code, zero-friction |
| Claude Pro | ✅ via setup-token | ❌ (API key only) |
| Claude Max | ✅ via setup-token / CLI reuse | ⚠️ only with extra-usage credits |
