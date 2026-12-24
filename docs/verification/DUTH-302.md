# DUTH-302 verification

Implementation is opt-in; no production home, chat, bot or database was changed.
No new dependency. Secret name: `CHIEF_GITHUB_TOKEN` (dedicated read-only token).

| Acceptance criterion | Local evidence | Remaining acceptance check |
| --- | --- | --- |
| Cron runs on demand and reaches its topic | Five real native jobs created in disposable Hermes v1.1.0 state; native delivery resolver selects Learning/12, Work/11, Ops/14, Blog/13, Learning/12; native Telegram adapter binds all four topic skills | Run each paused job with `cron run ID` on the owner's deployment; record run status and message/thread for each |
| Unchanged watcher sends no message | Release baseline/unchanged/change/failure tests; native `_is_cron_silence_response` accepts the exact unchanged marker; watcher is `--no-agent` so no model can rewrite it | Run twice with unchanged releases; confirm second run has no Telegram message |
| Voice becomes a blog idea | UTF-8 transcript passed via file to real capture CLI; appended `source=voice` record preserves existing ideas and inert shell-like text; config enables local STT and Blog skill | Send an actual voice note in Blog, verify local transcription and idea capture; empty transcript must ask for a repeat |
| External mutations require approval | Native Hermes policy evaluates outbound/shell/code tools plus write_file, patch and skill_manage as `ask`; the three mutation gates block without human approval; file guards protect chief.py and both cron wrappers; unit tests preserve existing `deny`, operator patterns and unattended denial | Security reviews custom enabled tools and checks one approved/rejected outbound attempt interactively |
| Security + QA pass | Source audit and regression tests below | Hoàng-Security and Diễm-QA reviews still required |

These checks do **not** claim live Telegram delivery, live subscription inference,
real audio transcription or private GitHub access. Owner chat/topic IDs, token,
local whisper setup and an accessible Growth Brain review URL are required for
those checks. Follow `docs/chief-of-staff.md`; no credentials go in evidence.

The review revision adds regression coverage for a failed run superseded by a
success, an in-flight replacement, independent workflows/branches, rerun
attempts, 100 repeated historical runs versus full result pages, and per-repo
404/403/network/malformed-response errors. Five healthy repositories still
produce findings and exception text is withheld. CI remains explicitly scoped
to the recent 100-run sample. The setup guide requires DUTH-315 to merge before
provisioning `CHIEF_GITHUB_TOKEN`.
The three regressions for recovered CI, repeated-history truncation and per-repo
failure isolation were also run against the original `b236365` helper; each
rejects that implementation and passes with the fix.

The security revision enables protected instruction files, merges `chief*.py`
without dropping operator patterns and puts `write_file`, `patch`, `skill_manage`
behind `ask` (preserving `deny`). `file` is retained only because the weekly Blog
job needs `read_file` for ideas; image tests verify reads remain ungated while
unapproved writes/skill changes fail closed. The setup guide records that approved
shell/code subprocesses can read `CHIEF_GITHUB_TOKEN`; no token isolation is claimed.
The image harness aligns its write-safe root with its disposable Hermes home,
so these tests exercise approval/protected-file gates rather than an unrelated
outside-root denial.

Commands and results (targeted suite, image and lint rerun for the review
revision; the full shell suite results are from the initial implementation):

```text
bash tests/chief_of_staff_test.sh
  PASS: install/reinstall, preservation of operator edits, plan-only, config apply,
  wrappers, five cron command plans and 16 Python behavior tests.

bash scripts/verify_hermes_chief.sh
  PASS: pinned image, network disabled, unprivileged disposable container.
  hermes config check: passed
  chief-morning -> Learning/12; chief-dev -> Work/11
  chief-releases -> Ops/14; chief-blog -> Blog/13; chief-weekly -> Learning/12
  native Telegram topic binding: all four skills passed
  nine representative outbound/shell/code/file/skill tools: native policy -> ask
  write_file/patch/skill_manage: native gate blocks mutation without human approval
  chief.py/chief-dev.py/chief-releases.py: native file guard blocks unapproved modification
  ideas.jsonl: writes require approval; read_file remains usable
  unchanged release: native cron silence filter suppresses delivery

bash tests/run.sh
  20 passed, 1 failed: Brain integration lacked pre-existing fsrs dependency.
uv run --with 'fsrs>=6.3.4,<7' --with 'PyYAML>=6.0.1,<7' bash tests/brain_integration_test.sh
  PASS: Brain integration and backup/restore. All 21 shell suites passed across
  the original run and dependency-corrected rerun; no test was weakened/skipped.

ruff check scripts/hermes_chief.py tests/test_hermes_chief.py tests/hermes_chief_image.py config/hermes/bundled-skills/chief-of-staff/scripts/chief.py
ruff format --check scripts/hermes_chief.py tests/test_hermes_chief.py tests/hermes_chief_image.py config/hermes/bundled-skills/chief-of-staff/scripts/chief.py
  PASS
shellcheck -S warning scripts/skills.sh scripts/verify_hermes_chief.sh tests/chief_of_staff_test.sh
bash -n scripts/skills.sh scripts/verify_hermes_chief.sh tests/chief_of_staff_test.sh
  PASS
python3 scripts/audit_team_bundle.py --templates config/hermes
  PASS: 83 text files, no credential signatures or symlinks.
git diff --check
  PASS
git diff --cached | docker run --rm -i --network none ghcr.io/gitleaks/gitleaks:v8.24.3 stdin --redact --no-banner
  PASS: no leaks found in staged changes.
```

Known limits: GitHub endpoint pages are bounded; `truncated` counts distinct
CI workflow/branch results after grouping, not repeated history rows. `ci_scope`
states the recent-sample limitation separately. Watcher
checkpoints advance before delivery; failed delivery needs a manual replay of
saved cron output. Jobs are created manually once from printed commands, paused
until validated; rerunning creation commands without inspecting existing IDs can
create duplicates. Configuration narrows the cron toolset; shell-backed cron
workflows need separate review. Rollback is documented in the setup guide.
