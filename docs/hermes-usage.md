# Hermes usage digest

DUTH-304 uses a local numerical sampler and a weekly Telegram Ops digest.
Neither job calls an LLM or installs a telemetry plugin. Existing `/usage` and
`/insights` remain useful interactively; the scheduled report reads explicit
counter columns rather than forwarding their potentially richer output.

## Option selected

The official Langfuse plugin entry in the pinned `v1.1.0` image's
`plugin-catalog/langfuse.yaml` identifies plugin version `2.1.1`, source revision
`a42a3b2208a9ea3ab20e9a48b9878ed18a51f9d2`. It provides per-turn/API/tool traces;
its default content mode is sanitized, **not** metadata-only. No plugin code was
downloaded or enabled for this change.

| Option | Operational cost and privacy | Decision |
| --- | --- | --- |
| Official plugin → self-hosted Langfuse | Additional service to operate, project credentials, trace retention and content-mode review; richer tracing than this digest requires | Defer; if added, bind dashboard to loopback and review data capture first |
| Official plugin → cloud | Hosted traces leave the host; plan pricing and retention need a separate evaluation | Requires duthaho approval; set issue `blocked` before enabling |
| Local sampler + Telegram digest | Reuses Hermes Python, SQLite and cron; no new service, dependency, credential or model call; Telegram receives only bounded numeric summaries and opaque internal references | Selected as the lowest additional operating overhead for the requested summary |

This is an operating-overhead comparison, not a cloud price quote. No new paid
subscription is required. A digest does not provide full tracing or provider
billing/quota telemetry.

## Install and dry-run

On the operator's deployment checkout, back up `data/hermes/config.yaml` first.
Use the allowed owner's **positive private DM chat ID** and existing Ops thread
ID from [chief-of-staff setup](chief-of-staff.md). Keep
`TELEGRAM_ALLOWED_USERS` restricted to that owner. Do not use a group or someone
else's topic: scheduled delivery is explicitly addressed, not selected from an
incoming message.

```bash
python3 scripts/hermes_usage_setup.py --chat 123 --ops 14
```

This validates inputs and prints two paused cron creation commands; it writes
nothing and sends nothing. Add `--apply` to install three scripts under the
Hermes home's `scripts/` and merge script protection/approval rules into local
config. It preserves models, topic bindings, credentials, existing protection
patterns and stricter deny/manual rules. Script names match `usage*.py` in
`security.protected_instruction_extra_patterns`; file writes, patching, skill
mutation, terminal and code execution require approval. Unattended contexts
deny approval requests. These are local config changes for review, not a claim
of isolation from an operator-approved shell command.

Unchanged installation can be repeated. Changed installed scripts fail
preflight without overwriting them; back them up and explicitly remove only
those installed copies before a deliberate upgrade. The helper does not create
jobs, restart the gateway or change production on its own. Restart Hermes after
applying config, before resuming any jobs.

Create the printed jobs **once**, after checking
`./deploy.sh hermes cli cron list` for existing `usage-*` jobs:

| Job | Schedule (default `Asia/Ho_Chi_Minh`) | Output |
| --- | --- | --- |
| usage-snapshot | Daily 00:00 | `[SILENT]`, except a fixed diagnostic on failure |
| usage-report | Sunday 00:10 | Prior seven local calendar days, Telegram Ops |

Both commands use native `--script --no-agent --paused --no-wrap-response`.
The script's stdout goes directly to cron delivery; no prompt, skill or model
interprets the report. `--timezone` sets both schedule and snapshot date. Do
not mix timezones between jobs or reuse old snapshots after changing timezone.

Record each returned job ID. Run the snapshot once to establish a baseline,
then run the report once and verify delivery in the intended private Ops topic:

```bash
./deploy.sh hermes cli cron run SNAPSHOT_ID
./deploy.sh hermes cli cron runs SNAPSHOT_ID
./deploy.sh hermes cli cron run REPORT_ID
./deploy.sh hermes cli cron runs REPORT_ID
```

The first report explicitly says that daily deltas are unavailable. After the
next daily snapshot, it reports the first measured interval. Only resume the
recorded IDs after inspecting results and destination:

```bash
./deploy.sh hermes cli cron resume SNAPSHOT_ID
./deploy.sh hermes cli cron resume REPORT_ID
```

No new environment variables/secrets. Existing **TELEGRAM_BOT_TOKEN** and
**TELEGRAM_ALLOWED_USERS** are used by native gateway delivery.
**HERMES_HOME** remains the runtime's existing profile-home setting. These
scripts do not read credentials. Operator permissions must allow the runtime
user to read its database/logs and write its local `usage-digest/` directory.

## Metrics and limits

- Only the current Hermes home/profile is covered. The SQLite connection uses
  `mode=ro`, `query_only` and explicit numeric columns. There is no query of
  message bodies, session titles, model names, provider URLs, auth or config.
- Hermes stores cumulative usage per session/model, not a timestamp for each
  counter increment. Daily **snapshot differences** count input + output +
  cache-read + cache-write, matching its canonical usage. Reasoning is already
  part of output and is not added twice. Sessions spanning days are included.
  The report displays actual boundary times: late/manual samples measure those
  intervals, not exact midnight-to-midnight calls. Changes after today's sample
  wait for the next sample.
- Both boundaries are required for every day. Missing/corrupt snapshots are
  unavailable, never zero. Newly seen sessions that predate the earlier sample,
  decreasing counters and deleted sessions are counted as incomplete coverage;
  their unknown usage is not guessed. Full seven-day reporting needs eight
  daily snapshots. There is no backfill from conversation contents.
- Top three sessions by sampled tokens and, separately, by known positive API
  estimate are shown with SHA-256-derived 16-hex internal refs. To investigate a
  ref locally, compare `fingerprint(session_id)` from `scripts/hermes_usage.py`
  against your own session ID, without posting IDs or contents to chat. These
  refs are pseudonymous operational identifiers, not anonymization of the
  underlying database. Never substitute names, titles or Telegram IDs.
- Costs are differences of Hermes's stored `estimated_cost_usd` only when
  `cost_status == estimated` at both boundaries. They are labeled **API
  estimates**, never invoices. Included/unknown subscription costs and provider
  quota remaining are explicitly unavailable. Tokens cannot determine dollars,
  remaining daily allowance or subscription reset time.
- Cron failures use `cron/jobs.json`'s retained `last_failure.at`, even after
  recovery, plus latest-run delivery failures. Counts describe jobs/latest
  stamps in the week, **not every failing execution**. Error details, job names,
  prompts and IDs never enter the report. Missing/unreadable job state is called
  unavailable, not healthy.
- Tool-loop hard stops count native `Turn ended: reason=guardrail_halt`
  diagnostics in `logs/agent.log` and rotations `.1`–`.5`. Only timestamps and
  the fixed reason are parsed; no log lines are emitted. Log timestamps use the
  runtime process timezone (the same timezone the native logger uses). Counts
  are a **lower bound** because rotation, format changes, missing files or
  crashes can lose diagnostics. Missing logs are explicitly unavailable.
  Failed turns are also counted from the fixed `fails_turn=True` prefixes in
  the pinned `agent/turn_failure_copy.py`; advisory exits and ordinary completed
  turns are excluded. This is recognized-failure coverage, not a complete
  audit of all possible provider failures. No dynamic reason/error text is sent.
- Source reads reject symlinks and oversized files (32 MB per file); SQLite
  reads have a progress budget and cap of 100,000 sessions. Exceeding the DB
  budget fails collection with a fixed, content-free error. The operator can
  inspect logs/state locally; this is not an instruction to upload raw logs.

Snapshots contain only timestamp, timezone, pseudonymous session references,
start timestamps, token counters and optional cost estimates. Files use mode
0600 in a new mode-0700 directory. The first successful snapshot per date wins,
including concurrent retries. Successful new samples prune only this feature's
dated snapshots older than 35 days. Keep Hermes-home backups private as before.

## Verification and rollback

```bash
bash tests/hermes_usage_test.sh
bash scripts/verify_hermes_usage.sh
```

The second command uses disposable state in `nousresearch/hermes-agent:v1.1.0`,
`--network none` and a read-only repository mount. It checks native database
schema, `config check`, paused/no-agent cron jobs, output/silence, Telegram
chat/thread resolution and native protection of the installed scripts. It
does not send Telegram messages. Actual delivery requires the operator run
above; no production state or credentials are part of automated evidence.

Rollback: pause/remove only the two recorded `usage-*` job IDs. Restore the
config backup (or revert only this feature's protection changes, preserving
later changes such as DUTH-303) and restart Hermes. Back up then remove only
`scripts/usage-digest.py`, `scripts/usage-snapshot.py`, `scripts/usage-report.py`
and `usage-digest/` under the chosen home. There is no schema migration, new
port or external service to roll back.
