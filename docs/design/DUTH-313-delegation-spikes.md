# DUTH-313: delegation spikes and M3 blocker

Delegation remains disabled. The approved owner-only allowlist (G-b) is
necessary but does not isolate the owner's SSH authority from specialist,
kanban, cron or API-server runs in the same gateway. Those runs share its UID.
This PR provides reproducible S1/S3 evidence, not the sidecar implementation or
an AC10/AC16 pass. No credentials, SSH keys, CLI, route or service are installed.

## Reproduce

From an isolated checkout with Docker and the pinned Hermes image available:

```sh
bash tests/delegation_spike.sh
```

The container runs without a network, capabilities or privilege escalation,
as the calling user's UID/GID (the production `HERMES_UID` convention). Only a
new scratch directory and the read-only spike script are mounted. It uses a
synthetic key and synthetic secret; scratch files and the container are removed
when the command finishes. Never mount a live `data/` or `.env` for this spike.

## Observed results

Local image ID:
`sha256:33935c28e77a282086c6e976adb9887221b846fa7f8ef775a93b8b5d47f0c84e`
(`nousresearch/hermes-agent:v1.1.0`, linux/arm64). Test UID/GID: `1001:1001`.
This ID identifies the tested local image, not a portable registry digest.

```text
S1/M3: developer local terminal can read owner SSH key (0600/0700)
S3: TERMINAL_HOME=/spike/hermes/profiles/developer/home
S3: wrapper HOME/config-dir win; inherited synthetic secret removed
S1: gateway adapter override definitions: /opt/hermes/gateway/platforms/webhook.py, /opt/hermes/gateway/platforms/base.py
S1: Telegram plugin has no toolsets_for_source override; G-a not proven
RESULT: delegation must remain disabled pending an M3 authorization boundary
```

### S1: retain G-b, but it does not establish M3

`gateway/run_turn.py:_resolve_enabled_toolsets_for_source` uses the adapter's
`toolsets_for_source` override or `platform_toolsets`. The base adapter returns
`None`; the Telegram plugin has no override. The override in `webhook.py` is
for webhook routes. No per-Telegram-sender gate was demonstrated, so G-a must
not replace the approved G-b allowlist requirement.

More importantly, a profile directory and `0600` key are not an OS boundary
between profiles sharing a UID. The spike binds the developer profile's home
and executes the real Hermes `LocalEnvironment` backend. `test -r` succeeds on
a fixture key in the owner profile's `0700` directory. There is no real SSH
server or CLI in this experiment; no real sender or group delivery is tested.
This reproduces the access needed to bypass a profile-only SSH restriction,
not a complete Telegram exploit or actual CLI spawn.

Removing `autonomous-ai-agents` from specialist skills would not revoke that
authority. A local terminal can read the owner's key, choose the SSH host
explicitly and invoke the same remote wrapper. Restricting the coder server
to a fixed wrapper and using `env -i` do not authenticate the originating
Telegram sender or distinguish a cron/API run from the owner DM. A numeric
owner ID supplied in shell argv or environment can also be copied by a caller
with that terminal authority.

### S3: explicit wrapper environment works

Under `terminal.home_mode: auto`, a container's terminal HOME resolves to the
served profile's `home/`. A fixed `env -i` wrapper overrides that HOME and an
inherited, deliberately wrong `CLAUDE_CONFIG_DIR`; it also drops a synthetic
secret. These checks execute through the real terminal backend.

This validates shell environment precedence only. The probe wrapper emits
metadata instead of running Claude. It does not establish CLI credential-path
behavior, OAuth survival, remote SSH behavior or credential-read denial.

## Decision needed before implementation

Phương-CTO and Hoàng-Security need to specify an enforceable M3 authorization
boundary; duthaho must approve any change to the accepted architecture. One
candidate for their evaluation is a separate owner gateway/process with a
different OS identity and exclusive SSH authority, rather than a profile in
the multiplexed gateway. Another would require an authenticated delegation
broker tied to verified gateway events. Neither is implemented or accepted by
this PR. A shared-key wrapper that trusts caller-provided session variables
would leave the demonstrated bypass open.

The decision must explain how specialist/group, kanban, cron and API-server
runs are denied **before CLI spawn**, while the owner's private Telegram
request is permitted. It must also retain the approved coder UID/mount
isolation, `HERMES_OWNER_ID` single-owner gate, clean wrapper environment and
credential policy. Do not enable delegation or add the SSH key while this is
unresolved. This is an M3 design blocker, not missing host login credentials.

## Acceptance and host follow-up

| Item | Result |
| --- | --- |
| S1 per-sender gating | Not demonstrated; keep G-b fail closed |
| M3 profile-only SSH authority | Blocker reproduced with synthetic key |
| S3 HOME/config-dir precedence | Passed for probe wrapper |
| AC10, AC11, AC16 | Not run: no sidecar/CLI or real Telegram requests |
| AC12–AC13 Claude OAuth | Not run: no sidecar/CLI or login |
| Security/QA review | Pending; no sign-off claimed |

duthaho can run `bash tests/delegation_spike.sh` on a test host without logging
in. Real Claude login/logout and owner/non-owner host commands must be supplied
with the eventual working sidecar PR: no `coder` service or `install-claude`
command exists yet, so presenting those as runnable now would be misleading.
Credentials must stay on that host. Do not run `setup-token` into `.env`.

## Rollback and environment

Revert this PR's spike scripts and note. It changes no running service, Compose
model, credential, backup or gateway configuration. No new production secret
or environment variable is introduced. `SPIKE_FAKE_SECRET` exists only in the
ephemeral, offline test container and has a fixed synthetic value.
