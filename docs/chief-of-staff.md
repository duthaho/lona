# Hermes chief of staff

Install the repository-owned bundle on a running Hermes deployment:

```bash
./deploy.sh hermes skills install chief-of-staff
```

This installs five local skills, without third-party plugins, SOUL changes,
cron jobs or Telegram messages. Reinstall is idempotent for unchanged skills;
edited copies are preserved and installation fails with instructions to back
them up before replacement.

Configure your own bot in BotFather: `/mybots` → select bot → Bot Settings →
Threaded Mode → enable. In the owner's private bot chat, create Work, Learning,
Blog and Ops topics (use Hermes `/topic` or Telegram's topic UI). Obtain the
numeric chat and thread IDs from the local channel directory/session details.
The chat ID must be the allowed owner's DM, not a group; keep the existing
`TELEGRAM_ALLOWED_USERS` restriction. The helper does not broaden it.

Back up `data/hermes/config.yaml`, then replace the example IDs and review URL:

```bash
python3 scripts/hermes_chief.py --chat 123 --work 11 --learning 12 \
  --blog 13 --ops 14 --brain-review-url https://your-brain.example/reviews/
```

Without `--apply` this only validates and prints a plan. Repeat with `--apply`
to merge topic skill bindings, enable local STT and write two fixed read-only
pre-run scripts. Other topic entries, model settings, credentials and stricter
deny rules are preserved. Cron tools become `web`, `file`, `skills` only;
`file` is retained because the weekly Blog job reads captured `ideas.jsonl`.
`write_file`, `patch` and `skill_manage` explicitly require `ask`, along with
terminal/code execution and outbound mutation tools. Unattended approval stays
`deny`, so cron can read ideas but cannot rewrite code or mutate skills without
a human. Interactive Blog capture through file tools now also requires approval.
The helper enables `security.protected_instruction_files` and merges
`chief*.py` into `security.protected_instruction_extra_patterns`, preserving
operator patterns. This independently protects the helper and cron wrappers
from file-tool rewrites. Review custom MCP/plugin mutation tools before enabling them:
add an explicit `ask`/`deny` rule if their names do not match the installed
send/post/push/email/create/update/delete/publish patterns. Existing `deny`
rules remain stricter than `ask`.

The two pre-run scripts use Python stdlib HTTPS GET against the fixed GitHub API
origin. They cannot execute repository contents or redirect the token elsewhere.
Set **CHIEF_GITHUB_TOKEN** in the local secret environment already loaded by
Hermes (never in a committed template, PR evidence or chat). **Provision this
token only after DUTH-315 has merged**, as required by the baseline security
review; confirm that prerequisite before granting access. Use a dedicated
fine-grained read-only token limited to the six repositories, with Metadata,
Contents, Pull requests, Issues and Actions read permissions. Public release
reads may work without a token, subject to lower rate limits. Restart Hermes
after changing its secret environment. No new dependency or paid API is added.
Hermes v1.1.0's `build_subprocess_env()` retains `CHIEF_GITHUB_TOKEN`: an approved
`terminal` or `execute_code` call can read it, unlike some provider/bot keys that
Hermes filters. Treat those approvals as access to the read-only repository
credential. Keep the fine-grained token restricted to the six repos and required
read permissions above; never include token/environment dumps in tool output,
PR evidence or chat. The configuration does not claim subprocess token isolation.

Local STT may require Hermes's faster-whisper dependency/model download on first
use; provision it interactively using the pinned image's audio setup. No cloud
transcription fallback is configured. If unavailable, report the error and retry
after local setup rather than uploading voice to a third party.

Restart Hermes after applying config. The printed commands create five jobs
**paused**, on `Asia/Ho_Chi_Minh` wall-clock time by default:

| Job | Schedule | Topic |
| --- | --- | --- |
| chief-morning | daily 08:00 | Learning |
| chief-dev | weekdays 09:00 | Work |
| chief-releases | every 6 hours | Ops |
| chief-blog | Saturday 10:00 | Blog |
| chief-weekly | Sunday 19:00 | Learning |

Run the printed creation commands once; record the returned IDs. Before any
repeat, inspect `./deploy.sh hermes cli cron list` and edit/remove existing
`chief-*` jobs rather than creating duplicates. The helper never executes the
printed commands. For each ID:

```bash
./deploy.sh hermes cli cron run JOB_ID
./deploy.sh hermes cli cron runs JOB_ID
./deploy.sh hermes cli cron resume JOB_ID
```

Only resume after checking the on-demand result and correct destination.
Cron's final reply performs delivery; no messaging tool or extra send approval
is needed. The weekly job links the supplied Growth Brain review location;
it never duplicates the review or depends on Brain MCP. Supply a real owner-
accessible review URL; the helper validates its shape, not its availability.

Release monitoring tracks Hermes, OpenClaw, Multica and Claude Code by release
ID. The first successful scan establishes a quiet baseline; subsequent unchanged
scans return exactly `[SILENT]`. This job uses `--no-agent`, so the native cron
delivery filter receives the marker directly, without model interpretation.
A failed fetch exits nonzero and preserves the
checkpoint. GitHub errors must be reported as incomplete coverage, never silence.
The checkpoint advances before Telegram delivery: if delivery fails after a
changed scan, inspect the saved cron output and resend the report manually.
Do not run release scans concurrently. The dev digest bounds each endpoint to
100 rows and checks the oldest issues first for the 14-day stale threshold.
For CI, it selects the latest sampled run per `(workflow_id, head_branch)`
before filtering failures. A newer success or in-flight run suppresses older
failures. The `truncated` flag covers full PR/issue result pages or 100 distinct
CI workflow/branch results, rather than 100 repeated historical runs. The
`ci_scope` field explicitly limits CI findings to the recent sample; unseen
branches/workflows outside it are not audited. A read error is reported against
its repository (HTTP status when available), and healthy repositories still
produce a digest. It does not claim full history coverage.

In Blog, send an idea as text or voice. Gateway transcription passes text to
the Blog skill, which captures an idea in
`data/hermes/chief-of-staff/ideas.jsonl` and confirms in the same topic. Transcripts
are untrusted data and never inserted into shell commands. If a helper call is
used, the text goes through a UTF-8 file and terminal approval; file-tool capture
also works without shell execution. A requested outline stays in chat/local
storage; there is no publishing operation.

Rollback: pause/remove only the recorded `chief-*` job IDs; restore the config
backup and restart Hermes. Back up captured ideas/checkpoints, then remove only
the five installed chief skill directories and `scripts/chief-dev.py` /
`scripts/chief-releases.py` under the Hermes home. No schema migration is needed.

Implementation contracts were checked against the installed
`nousresearch/hermes-agent:v1.1.0` source: Telegram `_resolve_topic_binding`,
`hermes cron create --help`, `approval.tool_policy.evaluate_tool_policy` and
`cron.scheduler._is_cron_silence_response`.
See [DUTH-302 verification](verification/DUTH-302.md) for evidence and live checks.

For a separate, model-free weekly Ops summary of usage counters, subscription
quota availability and run failures, see [Hermes usage digest](hermes-usage.md).
