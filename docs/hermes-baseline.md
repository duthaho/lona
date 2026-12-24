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
matching MCP tools. GitHub tool names containing create/update/delete/merge/
add/remove/write/submit also ask, covering writes that lack send/post/push in
their names. These explicit rules apply even in yolo/off mode. Ordinary
Telegram assistant replies are gateway output, not `send_message` tool calls.
The broad email pattern also prompts for matching email reads until a later
integration defines its policy. Denies take precedence over ask rules.

Tool-name globs are not an OS sandbox: terminal commands, scripts, interpreters
and tools with unrelated names can perform network actions. Keep the terminal
trust boundary in mind when installing skills. The terminal's smart approval
and destructive-command deny rules remain active; these patterns do not claim
to require approval for every possible outbound shell program.

### Outbound shell floors (DUTH-315)

Root config, all ten specialist templates and baseline migration now deny Git
pushes, GitHub PR writes (create/comment/review/close/edit/reopen/ready/lock/
unlock/update-branch/merge), issue writes (including delete/transfer/pin/develop),
repository create/delete/edit/fork/rename/archive/unarchive/sync/deploy-key writes,
workflow run/enable/disable, gist create/edit/delete/rename, and all release and
secret subcommands. Label create/edit/delete/clone, variable set/delete and
run rerun/cancel/delete also have deny floors. Category write rules cover inherited flags before the verb
as well as global flags before the category. `gh api` POST/PUT/PATCH/DELETE
(`-X` or `--method`) also remain denied.

Curl denies include POST requests, data arguments, `--json`, `--form` (including
`--form-string`), `-F`, `-T` and `--upload-file`. Wget denies include `--post*`,
`--method*` and `--body-*`.
GitHub fields (`-f`, `-F`, `--field`, `--raw-field`) and `--input` are also
denied because they imply POST without an explicit method. This deliberately
blocks some read-only uses too: e.g. `gh api -X GET -f ...`, wget with an explicit
GET method, release/secret list, and curl short options containing `d`/`f`/`t`.
Hermes command globs are case-insensitive, so curl `-f` and `-t` are also denied
by the upload floors for `-F`/`-T`. Normal git status/diff, GitHub API reads
without fields, PR/issue/repo views, curl HEAD and wget spider remain allowed.
Short curl options and gh API `-f`/`-F` are matched at argument boundaries.
Curl recognizes `d`/`F`/`T` and `X POST` after zero, one or two short flags
within a token (including digit/progress-bar flags). Tokens starting with four
short-option characters are denied entirely, covering `-sSLd`, `-sXPOST` and
arbitrarily longer bundles without an unbounded glob scanning into a URL.
This deliberately denies a harmless bundle such as `-sSLI`; split it into
shorter tokens to make a read request. Long options start with `--` and are
unaffected by this bundle-length floor. First options and later options are
both covered, while URLs such as
`https://example.invalid/admin-dashboard` and `repos/owner/my-files` are not
blocked for merely containing `-d` or `-f`. Existing runtime deny entries are
still preserved by migration, including an older overly broad rule if one
was previously installed; removing such a rule needs operator review.

The v1.1.0 command policy has an explicit `deny` list; per-tool rules can also
match argument values (e.g. `terminal(command=...)` with ask). We choose command
deny floors here so standalone command guards, isolated terminal backends and
yolo/off remain blocked, even with a permanent command allowlist grant. There
is no interactive override for a matching deny. Review an intended write and
execute it outside the agent, or use a separately reviewed tool with approval.
The existing migration unions these floors with operator denies and preserves
manual mode and stricter tool denies; it needs no new migration code.

**Terminal decision:** retain terminal in the existing general/developer
profiles because their coding, build and installed skill workflows need it.
This change does not grant any outbound credentials. A credential-bearing
mailbox/digest profile should instead run without terminal, interpreters or
shell-backed skills, with credentials isolated from coding profiles; review
that boundary in DUTH-302/DUTH-303 before provisioning tokens. Removing only
the Telegram terminal toolset is not credential isolation: delegated processes,
plugins and other execution tools must also be considered. Command globs cover
the listed operations, not arbitrary programs, alternate HTTP clients,
GET query exfiltration or arbitrary script bodies. Hoàng-Security review is
required before these credentials are enabled.

```sh
python3 -m unittest discover -s tests -p test_hermes_baseline.py
bash tests/update_test.sh
bash scripts/verify_hermes_outbound.sh
```

The outbound probe uses the pinned image, a read-only template mount, an
unprivileged disposable home, no network and no credentials. It checks policy
parity for all eleven configs, calls the real `approvals test` handler for the
full command/tool matrix in fresh smart/off processes, and invokes the actual
CLI for each required operation. `tests/hermes_outbound_cases.json` also defines
a generated curl matrix: every combination of one to three `s`/`S`/`L` prefix
flags, additional digit/progress-bar prefixes, four outbound options, grouped
and separated flags, attached/separated arguments, and options before/after the
URL. Read cases use the same flag combinations with URLs containing `d`, `F`,
`T` and `XPOST`, including dash-prefixed substrings. This tests both bypasses
and false positives. It verifies deny beats permanent grants,
GitHub-write tools ask, and ordinary reads remain allowed. All shell commands
in the fixture are strings passed to dry-run evaluators; none are executed.
It finishes with `hermes config check`. No new secrets or environment variables
are required. To plan an existing-home migration without writing:

```sh
python3 scripts/hermes_baseline.py --home data/hermes --check
```

For rollback, restore pre-migration YAML from the approved backup procedure
below; reverting template changes alone does not remove runtime deny entries.
Restoring the older policy reopens the outbound gap, so first revoke or isolate
any credentials introduced afterward. Do not roll back live policy without
owner approval.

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
