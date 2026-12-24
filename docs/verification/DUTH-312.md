# DUTH-312 verification and host handoff

Implementation covers Codex routing, free auxiliary tasks, Brain compatibility,
doctor and credential-preserving rollback. Delegation belongs to DUTH-313.
This is not a subscription E2E sign-off.

## Pinned-image spikes

Run `bash scripts/verify_codex_routing.sh` (offline, disposable unprivileged
container, no real credentials or network).

Image: `nousresearch/hermes-agent:v1.1.0`, local image ID
`sha256:33935c28e77a282086c6e976adb9887221b846fa7f8ef775a93b8b5d47f0c84e`.

- **S4 PASS (offline):** `hermes_cli.codex_models.DEFAULT_CODEX_MODELS[0]` is
  `gpt-6-sol`. The template matches all 19 provider-bearing auxiliary tasks in
  `hermes_cli.config_defaults.DEFAULT_CONFIG`, and both fallbacks are free
  OpenRouter models. Account-specific model availability remains unverified.
- **S2 PARTIAL:** executing `agent.provider_error_resets.body_reset` and
  `agent.credential_pool_errors._normalize_error_context` retains `resets_at`
  when supplied; a body without metadata has no reset inferred. This is a
  controlled parser test, not a captured Codex 429. Live S2 is **BLOCKED** on an
  owner-authenticated test host; do not consume quota just to force a 429.
- **AC6 unresolved:** `agent.fallback_notice.announce_fallback_switch` emits a
  status per switch. `hermes_cli.plugins.VALID_HOOKS` has no status-notice
  suppression hook. Native reset handling does not prove once-per-window
  notices across restarts/sessions or missing metadata. No dedupe is installed.
  Phương-CTO needs to settle a supported Hermes integration/upstream change
  for durable notice dedupe if live S2 lacks reset metadata. Do not accept
  repeat notices as a silent change to the approved AC.

## Local checks

```bash
bash tests/run.sh
bash -n deploy.sh scripts/*.sh tests/*.sh
bash tests/compose_models_test.sh
python -m unittest discover -s apps/brain/tests -q
ruff check scripts/hermes_subscription.py apps/brain/brain/__main__.py apps/brain/tests/test_ask.py
ruff format --check scripts/hermes_subscription.py apps/brain/brain/__main__.py apps/brain/tests/test_ask.py
bash scripts/verify_codex_routing.sh
```

Use Python 3.12 with `uv pip install --python <venv>/bin/python -e ./apps/brain PyYAML`
and put that venv's `bin` on `PATH` for shell tests. No runtime dependency added.
The image runs `hermes config check`; it reports optional unconfigured services
and template version `0 → 61`, with no deprecated-key warning.

New offline tests cover `NOLOGIN`, safe auth-output handling, command failure,
`AUXLEAK`, credential mode, rotated credentials during canary failure and logout
preservation. Brain tests exclude the subscription primary, preserve per-kind
overrides and fail closed with no OpenRouter route. These tests never stand in
for the real-login ACs below.

## Owner checks — BLOCKED until duthaho runs them

Run only on a dedicated test host with its own test bot/login, not a concurrent
production gateway. Do not share auth output, archives or raw logs.

**AC3/AC5 and AC4:** with the configured OpenRouter key, send a Telegram message
before login and check fallback; then log in privately and send another message
and harmless tool request. Inspect `/usage` for `openai-codex` / model, redacting
identities from any shared evidence.

```bash
./deploy.sh hermes sync
./deploy.sh hermes restart
./deploy.sh hermes doctor --quick
./deploy.sh hermes cli auth add openai-codex
./deploy.sh hermes doctor --quick
```

**AC9:** run for 24 real hours on that host. Trigger every auxiliary task and
verify each task's provider/model from task-labelled request telemetry. Record
start/end times and per-task counts; a task with zero calls is NOT RUN. `/usage`
without task attribution is insufficient. Enable private diagnostic telemetry
only if it does not log prompt/token contents. There is no accelerated substitute
for this soak; lack of per-task telemetry remains a blocker.

**AC12:** on the logged-in test host send a message and check `/usage`, run
`./deploy.sh hermes update`, then repeat the message and `/usage`. An
"already up to date" result does not verify recreation. For an actual failed
canary without fake Docker responses, temporarily select an image that cannot
execute the gateway command on this disposable host:

```bash
# ONLY the dedicated test host. Changes the local busybox image tag on rollback.
HERMES_IMAGE=busybox:1.37 ./deploy.sh hermes update
# Expected exit 4: real failed gateway followed by old-image/data rollback.
./deploy.sh hermes doctor --quick
docker pull busybox:1.37  # restore the public image tag changed by rollback
```

Send another Telegram message and verify `/usage` without logging in again.
The synthetic test separately verifies token rotation during failure; the live
check must demonstrate the OAuth session remains usable. Do not manufacture
refresh-token rotation by editing real token contents.

**AC13:** on the source test host:

```bash
./deploy.sh hermes backup
stat -c '%a' backups backups/hermes-<timestamp>.tar.gz
./deploy.sh hermes down
```

Transfer the archive privately to a new test host. Stop the source before
starting the restored gateway; from the new repo root:

```bash
tar xzf backups/hermes-<timestamp>.tar.gz
# Set the destination HERMES_UID/HERMES_GID and fix file ownership locally.
chmod 600 data/hermes/auth.json
./deploy.sh hermes up
./deploy.sh hermes doctor --quick
```

Send a message and check `/usage` without re-login. Required modes: directory
`0700`, archive and credential `0600`, credential owned by the container UID.

**AC14/M10:** repeat the repository scan and a value-free credential-pattern scan
of `docker logs lona-hermes` on the logged-in host. Report only PASS/FAIL and
locations/counts, never matching text. This workspace's scan cannot certify the
owner's deployment logs or root `.env`. Review sanitized PR/issue text too.

**AC6–AC8:** authenticated primary/fallback/notice/recovery E2E is NOT RUN here.
Use an isolated provider fault-injection test environment; never invalidate
production tokens or intentionally exhaust the subscription. Capture a naturally
occurring 429's reset-field presence only (no raw body), correlate primary failure
with fallback provider, count notices and verify recovery. All-provider failure
must produce a bounded final error. Offline parser tests are not this evidence.

**Logout/revoke:** on the test session run
`./deploy.sh hermes cli auth logout openai-codex`, revoke it in account security
settings, verify fallback, then repeat `auth add openai-codex` privately.

Security and QA verdicts remain pending on the implementation SHA. No migrations,
new environment variables, credential changes or production operations are part
of this PR. To revert routing, restore the saved free-model config and restart;
leave current credentials intact.
