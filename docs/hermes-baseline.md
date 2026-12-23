# Hermes v1.1 baseline

Compose, `.env.example` and the transactional updater default to
`nousresearch/hermes-agent:v1.1.0`. An existing `HERMES_IMAGE` override in the
shell or `.env` takes precedence: change an old `:latest` override to the pinned
tag before updating. No new environment variables or secrets are required.

## Update and migration

Use host Python 3 with PyYAML (the same dependency as team sync). The Hermes
doctor now parses real YAML rather than indentation-dependent text; install
PyYAML before running either doctor or update on an existing home.

```sh
python3 scripts/hermes_baseline.py --check
./deploy.sh hermes update
./deploy.sh hermes doctor
./deploy.sh hermes cli config check
```

`--check` reports the count of configs that would change without writing or
printing their contents. When an image changes, update snapshots `data/hermes`
and then migrates the root and existing specialist configs before recreating
the service. It converts `fallback_model` into `fallback_providers`, preserving
an already-defined chain, including an explicitly empty one. Brain's config
reader accepts both forms so this shared-config migration retains its fallback.
Models, credentials, routes, extensions and custom Telegram toolsets survive.

Migration removes the old root-delete and heredoc pre-approvals, applies the
shared `config/hermes/baseline.yaml` policy, and preserves stricter manual mode,
existing deny commands and per-tool denies. It disables prompt suggestions,
proactive cron suggestions and LSP. YAML comments/formatting are normalized;
the original bytes are in the pre-update archive. Invalid configs abort before
recreation; a failed migration restores the archive. A failed canary restores
both the previous image and the original config/state.

New installations seed these defaults directly. An update with the same image
is a no-op; if migrating an already-pinned installation or one with no running
container, first take `./deploy.sh hermes backup`, then explicitly run
`python3 scripts/hermes_baseline.py` and `./deploy.sh hermes restart`.
Review that migration plan before applying to a shared/live installation.

## Approval defaults

All eleven profiles use smart approvals. Cron, single-query and unattended
dangerous commands default to deny. `rm`, `rmdir`, `shred`, `mkfs`, `dd`, hard
resets, cleans and force pushes have explicit deny globs. These are deliberately
conservative: even deleting a build directory with `rm` is denied. An operator
can review and narrow the patterns in the live config.

Tools matching `*send*`, `*post*`, `*push*` or `*email*` require approval, including
matching MCP tools. These explicit rules apply even in yolo/off mode. Ordinary
Telegram assistant replies are gateway output, not `send_message` tool calls.
The broad email pattern also prompts for matching email reads until a later
integration defines its policy. Denies take precedence over ask rules.

Tool-name globs are not an OS sandbox: terminal commands, scripts, interpreters
and tools with unrelated names can perform network actions. Keep the terminal
trust boundary in mind when installing skills. The terminal's smart approval
and destructive-command deny rules remain active; these patterns do not claim
to require approval for every possible outbound shell program.

## Prompt budget and compatibility

The default Telegram set drops `todo` and `connections`. Kanban remains because
the existing enterprise-team workflow needs it; web, vision, file, terminal,
skills, memory, session search, cron and clarify also remain. Custom runtime
toolsets are preserved. `tools.tool_search: auto` is explicit in all templates.
Top-level `multiplex_profiles` and `profile_routes` are supported by v1.1.0.

An offline comparison using the same v1.1.0 image, template configs and empty
skills/memory directories produced:

| Metric | Before | After |
| --- | ---: | ---: |
| System prompt bytes | 6,013 | 6,013 |
| Tool schema bytes | 51,208 | 46,693 |
| Exposed tools | 30 | 29 |

Schema bytes fell 4,515 (8.8%). These are bytes, not measured tokens or billable
costs. Plugins, skills and personal memory will change a live installation's
numbers. Removed groups can also have no active tools in this offline fixture.

```sh
bash scripts/verify_hermes_baseline.sh origin/main
```

This uses disposable containers, read-only fixture mounts, no network, no live
credentials and no model calls. Logs and before/after JSON are under
`out/duth-305/`. Approval tests dry-run root deletion and synthetic send/post/
push/email calls; nothing is deleted or sent. `hermes config check` may report
the template's unrecorded migration version and optional credential names;
it reports no deprecated keys. The production model-chain doctor still needs
working provider credentials/network. The shell suite exercises it against
local HTTP fixtures, including healthy and degraded cases.

The skill source removal affects `skills-sh/` and `clawhub/` installs. Lona's
enterprise skills are vendored and copied locally; its three bundles install
plugins, not those removed sources. Plugin installation now explicitly selects
the Hermes Compose overlay, matching the restart path. Tests cover all three
bundles with a Docker shim; actual remote plugin installation still requires
network access and operator review of the selected plugins.

## Rollback

Canary failure automatically retags the old image and restores the pre-update
archive. For manual rollback, stop the Hermes stack, restore the chosen
`backups/hermes-*-preupdate.tar.gz` into the repo root, set `HERMES_IMAGE` to the
previous known-good image/digest and start Hermes again. Preserve both old
image and backup until acceptance. Reverting the Git commit alone does not
revert migrated runtime YAML. Never run migrations against the restored older
version's home. Rollback of shared/live services requires owner approval.

Sources: [v1.1.0 release notes](https://github.com/NousResearch/hermes-agent/releases/tag/v1.1.0),
[tagged approval documentation](https://github.com/NousResearch/hermes-agent/blob/v1.1.0/apps/docs/content/en/user-guide/security.md),
[fallback schema](https://github.com/NousResearch/hermes-agent/blob/v1.1.0/apps/docs/content/en/user-guide/features/fallback-providers.md),
[gateway config keys](https://github.com/NousResearch/hermes-agent/blob/v1.1.0/hermes_cli/config.py).
