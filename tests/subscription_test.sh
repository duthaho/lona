#!/usr/bin/env bash
# Codex doctor privacy, auxiliary isolation and rollback credential rotation.
source "$(dirname "$0")/helpers.sh"
sandbox_setup
trap 'stub_stop; sandbox_teardown' EXIT
cd "$SANDBOX"
stub_start
export OPENROUTER_BASE_URL="$STUB_URL/api/v1" DOCTOR_PROBE_BACKOFF=0
echo '{"data":[{"id":"nvidia/nemotron-3-ultra-550b-a55b:free"},{"id":"nvidia/nemotron-3.5-super-vl:free"},{"id":"nvidia/nemotron-3.5-lightning:free"}]}' > "$STUB_DIR/models.json"
mkdir -p data/hermes bin
cp config/hermes/config.yaml data/hermes/config.yaml
cat > bin/docker <<'SH'
#!/usr/bin/env bash
case "$1" in
  inspect) echo "${AUTH_CONTAINER:-running}" ;;
  compose)
    echo "openai-codex: ${AUTH_STATUS:-logged out}"
    echo 'private-account@example.invalid fake-identity-secret' # must never escape
    exit "${AUTH_RC:-0}" ;;
esac
SH
chmod +x bin/docker
export PATH="$PWD/bin:$PATH"
rc=0; out="$(scripts/doctor.sh hermes --quick)" || rc=$?
assert_eq 2 "$rc" '(missing login)'
assert_contains "$out" NOLOGIN
assert_contains "$out" './deploy.sh hermes cli auth add openai-codex'
case "$out" in *private-account*|*fake-identity-secret*) fail 'identity leaked' ;; esac
export AUTH_STATUS='logged in'
rc=0; out="$(scripts/doctor.sh hermes --quick)" || rc=$?
assert_eq 0 "$rc" '(logged in)'
printf 'synthetic-current\n' > data/hermes/auth.json
chmod 644 data/hermes/auth.json
rc=0; out="$(scripts/doctor.sh hermes --quick)" || rc=$?
assert_eq 1 "$rc" '(credential mode degraded)'
assert_contains "$out" AUTHMODE
chmod 600 data/hermes/auth.json
python3 - <<'PY'
import sys
from pathlib import Path
import yaml
sys.path.insert(0, 'scripts')
from hermes_subscription import audit
config = yaml.safe_load(Path('data/hermes/config.yaml').read_text())
auth = Path('data/hermes/auth.json')
assert any('AUTHMODE' in result for result in audit(config, auth, auth.stat().st_uid + 1))
link = Path('data/hermes/auth-link.json')
link.symlink_to('auth.json')
assert any('AUTHMODE' in result for result in audit(config, link, auth.stat().st_uid))
PY
python3 - <<'PY'
import yaml
from pathlib import Path
p = Path('data/hermes/config.yaml')
c = yaml.safe_load(p.read_text())
del c['auxiliary']['compression']['provider']
c['auxiliary']['vision']['model'] = 'paid/model'
p.write_text(yaml.safe_dump(c))
PY
rc=0; out="$(scripts/doctor.sh hermes --quick)" || rc=$?
assert_eq 1 "$rc" '(auxiliary leak degraded)'
assert_contains "$out" 'AUXLEAK auxiliary.compression'
assert_contains "$out" 'AUXLEAK auxiliary.vision'
export AUTH_RC=1
rc=0; out="$(scripts/doctor.sh hermes --quick)" || rc=$?
assert_eq 2 "$rc" '(auth command failure)'
assert_contains "$out" ERROR

# Real selfupdate flow with synthetic credentials, never a subscription claim.
fake_docker_setup
export UPDATE_CANARY_WAIT=1 UPDATE_CANARY_INTERVAL=1
printf old-image > "$DOCKER_STATE/container_image"
printf new-image > "$DOCKER_STATE/pull_id"
printf restarting > "$DOCKER_STATE/status"
printf synthetic-refreshed > "$DOCKER_STATE/refreshed_auth"
rc=0; scripts/selfupdate.sh hermes > update.log 2>&1 || rc=$?
assert_eq 4 "$rc" '(canary failure rollback)'
assert_eq synthetic-refreshed "$(cat data/hermes/auth.json)" '(keep refreshed auth)'
assert_eq 600 "$(stat -c %a data/hermes/auth.json)" '(keep mode)'
assert_eq 700 "$(stat -c %a backups)" '(private snapshots)'
printf newer-image > "$DOCKER_STATE/pull_id"
touch "$DOCKER_STATE/logout_on_up"
rc=0; scripts/selfupdate.sh hermes > update.log 2>&1 || rc=$?
assert_eq 4 "$rc" '(logout rollback)'
[ ! -e data/hermes/auth.json ] || fail 'rollback resurrected logged-out token'

# Sync from the old template removes retired keys while preserving custom data.
python3 - <<'PY'
from pathlib import Path
import yaml
p = Path('data/hermes/config.yaml')
c = yaml.safe_load(p.read_text())
c['fallback_model'] = {'provider': 'openrouter', 'model': 'old:free'}
c['auxiliary']['session_search'] = {'max_concurrency': 2}
c['custom'] = {'keep': True}
p.write_text(yaml.safe_dump(c))
PY
bash ./deploy.sh hermes sync > sync.log
python3 - <<'PY'
from pathlib import Path
import yaml
c = yaml.safe_load(Path('data/hermes/config.yaml').read_text())
assert 'fallback_model' not in c
assert 'session_search' not in c['auxiliary']
assert c['custom'] == {'keep': True}
assert c['model']['provider'] == 'openai-codex'
assert c['auxiliary']['compression']['provider'] == 'openrouter'
assert len(c['fallback_providers']) == 2
assert Path('data/hermes/auth.json').exists() is False
PY
echo '   subscription doctor and rollback ok'
