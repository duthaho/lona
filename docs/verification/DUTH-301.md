# DUTH-301 implementation evidence

2026-12-24 UTC; initial dashboard probe at `0a4e66f`, with code-review follow-up
checks recorded below on PR #53; based on
`main` `4176725`. All fixtures were private; no production database, provider or
Telegram account was used. Container state and the run-specific Brain image were
removed after the smoke test.

## Outcome and dashboard decision

Brain credentials/Host controls, Hermes wiring and exposure gate, cron
monitoring/notifications, memory policy/checker and operational docs are
implemented. Hoàng-Security accepted authenticated dashboard responses as an
owner-equivalent Low residual, with three conditions now covered:

1. Native authenticated GET `/api/config` → PUT `/api/config` preserves the exact
   placeholder. Canary hits are 0 in live YAML, config snapshots and every
   extracted manual backup member. No literal was persisted, so the conditional
   guard/rotation path is not required on this version.
2. The real dashboard app returns 401 to GET with no credentials and no canary.
   The privileged round-trip uses its native authenticated session header.
3. Doctor and deploy warn when `HERMES_DASHBOARD_BIND` is non-loopback, even with
   Brain disabled. Unit tests cover wildcard/external binds and loopback IPv4/IPv6.

The original authenticated-response exposure remains documented: one canary
occurrence in the returned config object. CLI and log non-disclosure stay in
scope. The pinned-image probe also exercises Hermes's real HTTP transport under
401/429/timeout at debug level and asserts zero canary log occurrences.

`DUTH-301-dashboard-config.patch` remains evidence only. No native patch or image
override is installed. The upstream report is drafted using fake values at
`DUTH-301-upstream-report.md`; it has not been sent. duthaho owns approval/submission.

## Executed checks

| Command | Actual result |
| --- | --- |
| `TMPDIR="$(cd ../test-tmp && pwd)" PATH="$PWD/.venv/bin:$PATH" bash tests/run.sh` | 26 shell suites pass, 0 fail |
| `PYTHONPATH=apps/brain .venv/bin/python -m unittest discover -s apps/brain/tests -v` | 155 pass |
| `.venv/bin/python -m unittest discover -s tests -p 'test_hermes_brain_*.py' -q` | 18 pass (also selected by shell wrappers) |
| `bash scripts/verify_hermes_brain.sh` | Pass on stock v1.1.0: unauth 401; round-trip placeholder preserved; YAML/config-backup/tar canary hits 0; HTTP error/debug logs 0 |
| `docker build -t lona-brain-duth301-543d0761 -f apps/brain/Dockerfile .` | Pass |
| `PYTHONPATH=apps/brain .venv/bin/python tests/brain_mcp_container_test.py lona-brain-duth301-543d0761` | Pass; exact test container removed; image tag then removed |
| Ruff check and format check on changed Python files | Pass |
| `bash -n deploy.sh scripts/*.sh tests/*.sh` | Pass |
| `shellcheck -x scripts/hermes_brain_check.sh tests/hermes_brain_doctor_test.sh tests/hermes_brain_deploy_test.sh tests/hermes_brain_config_test.sh` | Pass |
| `shellcheck deploy.sh scripts/doctor.sh scripts/selfupdate.sh` | Existing SC2043, SC2015, SC2155; no new diagnostic class |
| `bandit -q -r apps/brain/brain scripts/hermes_memory_check.py scripts/hermes_brain.py scripts/hermes_brain_cron.py` | 7 existing findings in unchanged bind/default-token/urlopen/subprocess sites; no new helper finding |
| `pip-audit -r ../brain-audit-requirements.txt --progress-spinner off` | No known vulnerabilities; installed dependencies PyYAML 6.0.5, fsrs 6.3.4, typing-extensions 4.16.0 |
| `gitleaks detect --source . --log-opts 'origin/main..HEAD' --redact --no-banner` | No leaks in implementation commits; rerun over final PR head before delivery |

The code-review follow-up re-ran all 154 Brain tests after changing CLI token
publication order, all 26 shell suites, and all 14 host Hermes Brain tests.
The earlier Docker auth/Host/Origin smoke and stock-image dashboard probe remain
evidence for unchanged server/transport behavior; those image checks are not
claimed as fresh executions for this follow-up. Audit image selection and quoted
dotenv values are covered by new host regressions. Dependencies are unchanged
since pip-audit. Gitleaks is rerun over the final commits before handoff.

Hermes image: `nousresearch/hermes-agent:v1.1.0`, id
`sha256:33935c28e77a282086c6e976adb9887221b846fa7f8ef775a93b8b5d47f0c84e`.
Built Brain image manifest:
`sha256:52c50b161c0411448283d72250ed6ca6ee1447c0d03c2962330304d54abdd1e3`.

The pre-existing startup test now asserts the foreground distill's call count,
model and receipt before the worker can process unrelated practice jobs. The
same assertions and real worker remain; no skip, retry or relaxed count was added.
The doctor keeps its existing no-free-model explanatory output while still
checking platform health, including cron, in that case.

## Verified boundaries

- Named token rotation/revocation is immediately visible to the running Brain
  listener; legacy/other clients survive. Symlinks, public/malformed files,
  unsafe client names, directory modes and the 32-client cap are covered.
- Internal `brain:8771` is accepted with a valid token, including over the
  published listener as explicitly accepted at plan; every internal Origin is
  rejected. Candidate tokens and container logs are checked without printing them.
- The deploy matrix exercises `up`, `sync`, `config`, repeat runs and true→off
  transitions. Only an exact true opts in; owner-only/no-group exposure gates are
  enforced and deep merge cannot reset the final value. Telegram toolsets remain
  unchanged. Group routing exceptions are not enabled.
- Q1 terminal/execute_code actual child processes lack the token. CLI config/MCP
  output has zero canary hits. Q2 helper-before-interpolation and all ten team
  profiles' non-inheritance pass. Authenticated dashboard exposure and round-trip are reported above.
- Cron default resolution excludes Brain. Per-job exposure/aliases, `no_mcp`,
  explicit empty lists, invalid ids/types and unknown toolsets are tested in the
  real pinned-image resolver. Doctor rc=1, stateful owner notification, bad output
  suppression, and absent monitoring warnings have shell regression coverage.
- Manual and pre-update tar members exclude Hermes secrets; restored plaintext
  is absent. The deploy sandbox scans for its generated canary outside the one
  allowed secret file, including YAML/env/logs. No raw secret values are printed.
- MEMORY.md checks cover exact 80%, just over, overflow, Unicode, § delimiters,
  absent/invalid dates, unreadable input under the unprivileged workspace user,
  symlinks and capped/invalid input. SOUL preserves owner-confirmed promotion.

## Live verification still required

AC1 recall/citation, AC4 model injection (including exfiltration, terminal,
memory-poisoning and secret-draft canaries), AC8/10 promotion and confirmation,
and AC14 end-to-end model degradation remain QA work against the unchanged pinned image. Offline transport checks do not replace those transcripts. AC7 remains
PENDING until seven days of ordinary owner use; follow-up belongs to Phương-CTO/QA
as agreed. Full long-lived Hermes 401/timeout/debug log scanning is also pending.

## Code-review follow-up

The rollback regression fails on pre-fix `2f86f35` with a missing live Brain
credential, and passes after preserving the current secret directory before the
restore swap. Coverage also checks a credential refreshed during canary, modes
600/700, and refusal of symlinked directories/files with their targets untouched.
Manual/pre-update tar contents still exclude plaintext.

The CLI failed-secret-write regression also fails on `2f86f35` (old digest was
replaced first) and passes with secret-first publication. Quote parsing is
consistent for `GROWTH_BRAIN_ENABLED` across deploy/update/audit/Python. The audit
honors shell → dotenv → default `HERMES_IMAGE`; a stub checks dotenv and shell
overrides without pulling any image. These checks are offline and isolated.

Doctor's empty-chain branch intentionally continues health/subscription/Brain
checks instead of returning success early. It retains the no-model explanation;
health issues can now affect its exit status in that branch. The PR description
records this behavior change for subscription-only configurations.

## Security-review follow-up: persisted Telegram grants

The gate now reads the root allowlists, `data/hermes/.env`, and both current and
legacy `telegram-approved.json` stores. Any non-owner grant, unreadable file,
invalid encoding/JSON, oversized content, symlink or non-regular state disables
recall at sync. Optional missing stores are allowed. Warnings omit ids and
contents. Quoted/exported dotenv values and malformed multiline values are
covered; unsupported access syntax fails closed.

The new persisted-allowlist regression fails on pre-fix `a627792` and passes with
the guard. Host tests also cover owner-only stores, both layouts and recovery.
Shell deploy regressions confirm saved `brain.enabled: false`; doctor regressions
simulate a grant after enabling recall and assert rc=1, `telegram=BRAINEXPOSE`,
stateful Telegram notification and no private fixture contents in output.
Doctor detects changes without rewriting owner grants; owner revocation and sync
are still required. Detection is bounded by the installed doctor's schedule.

The stock-image probe was re-run for this security follow-up with no network.
Real `PairingStore.generate_code` / `approve_code` grants a private fake peer:
`exposure_reason` rejects both the updated dotenv and the remaining store after
resetting dotenv, and sync disables Brain. Native revocation recovers the gate.
`GatewayConfig.get_unauthorized_dm_behavior(Platform.TELEGRAM)` confirms the sync
key resolves to `ignore` on v1.1.0. Existing Q1/Q2, cron, dashboard round-trip,
unauthenticated 401 and zero-canary disk/backup/debug assertions still pass.

The unsafe legacy-token regression verifies a valid named credential continues
to work while logging only `Brain MCP unsafe token file: default`. No token value
is logged. Runs API/Cohub's accepted Low boundary and the future webhook
`no_mcp` requirement are recorded in spec Risks. Dependencies are unchanged.
The current follow-up re-ran 155 Brain tests, 18 host Hermes Brain tests, the full
shell suite and focused Ruff, shell syntax, shellcheck and Bandit checks; final
results are listed above. A directory scan has only the pre-existing empty
`GROWTH_BRAIN_GITHUB_TOKEN=` example at `.env.example:81` flagged as a false
positive; the final PR commit scan is separately checked. Earlier Docker build/container auth checks remain
prior evidence for unchanged request-serving behavior.
