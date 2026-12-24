# DUTH-304 verification

Verified 2026-12-24 using disposable fixture homes; no production data,
credentials, plugin install, gateway restart or real Telegram delivery.

## Local checks

```text
bash tests/hermes_usage_test.sh
Ran 11 tests ... OK

ruff check scripts/hermes_usage.py scripts/hermes_usage_setup.py tests/test_hermes_usage.py tests/hermes_usage_image.py
All checks passed!

ruff format --check scripts/hermes_usage.py scripts/hermes_usage_setup.py tests/test_hermes_usage.py tests/hermes_usage_image.py
4 files already formatted

bash -n scripts/verify_hermes_usage.sh tests/hermes_usage_test.sh
exit 0

python3 -m py_compile scripts/hermes_usage.py scripts/hermes_usage_setup.py tests/test_hermes_usage.py tests/hermes_usage_image.py
exit 0

git diff --check
exit 0
```

Unit fixtures verify daily deltas across existing/new sessions, cache accounting,
unknown/included costs and quota, missing/reset/deleted/imported sessions,
timezone boundaries, retention, native log formats, recovered cron failures and
delivery failures. Adversarial names/prompts/errors remain absent from output.
CLI errors withhold input/path/SQL details; symlinks and invalid counters fail.
Setup dry-run changes no files, installation preserves stricter policy, and
operator-edited scripts fail preflight without replacement.

## Full shell regression

```text
bash tests/run.sh
26 passed, 1 failed
Failing suite: tests/brain_integration_test.sh
ModuleNotFoundError: No module named 'fsrs'
```

The host lacked the existing Brain dependency installed by CI. Rechecked only
that failed suite with the dependency available in an isolated Python 3.12 venv:

```text
uv venv --python python3.12 --system-site-packages ../usage-check-venv
uv pip install --python ../usage-check-venv/bin/python 'fsrs==6.3.4'
PATH="$PWD/../usage-check-venv/bin:$PATH" bash tests/brain_integration_test.sh
Brain integration and backup/restore ok
exit 0
```

All 27 shell suites passed across the initial run and that dependency-corrected
recheck. No test or dependency declaration was changed to obtain this result.

## Pinned runtime

```text
bash scripts/verify_hermes_usage.sh
hermes config check: passed
native state.db schema: read-only counter deltas and content exclusion passed
usage-snapshot: native no-agent runner, wrapper output and Telegram:123:14 resolver passed
usage-report: native no-agent runner, wrapper output and Telegram:123:14 resolver passed
native file guard: all usage scripts protected
Offline only: no production state, model calls, secrets or real Telegram sends.
```

Image: `nousresearch/hermes-agent:v1.1.0`, local image ID
`sha256:33935c28e77a282086c6e976adb9887221b846fa7f8ef775a93b8b5d47f0c84e`.
The test runs with `--network none`, the invoking UID/GID and read-only repo
mount. It uses the native job builder and no-agent runner, real installed
wrappers and database schema. Only delivery preparation and the scheduler's
script-launch seam are replaced; the replacement actually runs each wrapper
in a subprocess. Telegram routing is checked through the native resolver,
without contacting Telegram. A deprecation warning applies to the fixture's
`hermes_state.SessionDB` initializer; production scripts use stdlib SQLite.

## Dry-run plan

The setup unit test exercises `--home <fixture> --chat 123 --ops 14` without
`--apply` and checks that config bytes remain identical and no scripts directory
is created. Planned commands (synthetic owner/topic IDs):

```bash
./deploy.sh hermes cli cron create '0 0 * * *' --name usage-snapshot --timezone Asia/Ho_Chi_Minh --script usage-snapshot.py --no-agent --no-wrap-response --deliver telegram:123:14 --paused
./deploy.sh hermes cli cron create '10 0 * * 0' --name usage-report --timezone Asia/Ho_Chi_Minh --script usage-report.py --no-agent --no-wrap-response --deliver telegram:123:14 --paused
```

## Operator acceptance still required after review

Follow `docs/hermes-usage.md` to install on the deployment, create the two paused
jobs once, run them on demand, verify a real private Ops-topic report, then
resume them. No approval to modify a production deployment was assumed here.
The first measured daily delta needs the next snapshot; a complete week needs
eight samples. Quota remains unavailable, API costs are estimates, and retained
logs/latest cron stamps provide explicitly limited failure coverage.

No new environment variables, secrets, dependencies, services or ports.
Rollback is pausing/removing the two recorded jobs, restoring the config backup
without undoing later changes, and removing only this feature's three installed
scripts and snapshot directory. Security and QA review remain required.
