#!/usr/bin/env bash
# Real doctor reporting/rc/notify; Docker resolver transport is stubbed here.
# shellcheck source=tests/helpers.sh
source "$(dirname "$0")/helpers.sh"
sandbox_setup
trap 'stub_stop; sandbox_teardown' EXIT
cd "$SANDBOX" || exit
stub_start
export OPENROUTER_BASE_URL="$STUB_URL/api/v1"
export TELEGRAM_API_BASE="$STUB_URL"
export DOCTOR_HTTP_TIMEOUT=2
mkdir -p data/hermes
cat > data/hermes/config.yaml <<'YAML'
model: {provider: openrouter, default: 'alpha/one:free'}
mcp_servers:
  brain: {enabled: false}
YAML
sed -i 's/TELEGRAM_ALLOWED_USERS=1111,2222/TELEGRAM_ALLOWED_USERS=1111/' .env
printf '\nGROWTH_BRAIN_OWNER_ID=1111\n' >> .env
printf '\nGROWTH_BRAIN_ENABLED="true"\nHERMES_IMAGE="registry.invalid/hermes:review"\n' >> .env
printf '{"data":[{"id":"alpha/one:free"}]}' > "$STUB_DIR/models.json"
mkdir -p "$SANDBOX/bin"
unset HERMES_IMAGE
export CRON_ARG_LOG="$SANDBOX/docker-args.log"
export CRON_FIXTURE="$SANDBOX/cron-result"
cat > bin/docker <<'DOCKER'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$CRON_ARG_LOG"
cat "$CRON_FIXTURE"
DOCKER
cat > bin/crontab <<'CRON'
#!/usr/bin/env bash
printf '# lona-doctor-hermes\n'
CRON
chmod +x bin/*
export PATH="$SANDBOX/bin:$PATH"
printf 'BRAINCRON|job-7|cron\n' > "$CRON_FIXTURE"
rc=0
bash scripts/doctor.sh hermes --notify > issue.log 2>&1 || rc=$?
assert_eq 1 "$rc" 'Brain cron affects fallback-level status'
grep -Fxq 'registry.invalid/hermes:review' "$CRON_ARG_LOG" || fail 'audit ignored dotenv image'
HERMES_IMAGE=registry.invalid/hermes:override bash scripts/hermes_brain_check.sh --warn > override.log 2>&1
grep -Fxq 'registry.invalid/hermes:override' "$CRON_ARG_LOG" || fail 'audit ignored shell image override'
grep -q 'job-7' issue.log || fail 'job id not reported'
grep -q 'sendMessage' "$STUB_DIR/requests.log" || fail 'cron exposure did not notify owner'
grep -q 'job-7=BRAINCRON' data/doctor-state-hermes || fail 'cron issue not in notification state'
printf 'OK|brain-cron|cron\n' > "$CRON_FIXTURE"
bash scripts/doctor.sh hermes --notify > healthy.log 2>&1
# Unavailable/unparseable resolver output fails closed without echoing it.
printf 'PRIVATE-CANARY prompt and destination\n' > "$CRON_FIXTURE"
rc=0
bash scripts/doctor.sh hermes > invalid.log 2>&1 || rc=$?
assert_eq 1 "$rc" 'unsafe resolver output fails closed'
! grep -q 'PRIVATE-CANARY' invalid.log || fail 'resolver output leaked'
printf 'BRAINCRON|unreadable|cron\n' > "$CRON_FIXTURE"
rc=0
bash scripts/doctor.sh hermes > unreadable.log 2>&1 || rc=$?
assert_eq 1 "$rc" 'unreadable job affects status'
# Deploy's warning form must preserve a successful action status.
bash scripts/hermes_brain_check.sh --warn > warn.log 2>&1
grep -q 'unreadable' warn.log || fail 'warning form omitted issue'
cat > bin/crontab <<'CRON'
#!/usr/bin/env bash
exit 1
CRON
bash scripts/hermes_brain_check.sh --warn > no-schedule.log 2>&1
grep -q 'without scheduled doctor' no-schedule.log || fail 'missing monitoring not warned'
python3 - <<'CONFIG'
import yaml
from pathlib import Path
path = Path('data/hermes/config.yaml')
config = yaml.safe_load(path.read_text())
config['mcp_servers']['brain']['enabled'] = True
path.write_text(yaml.safe_dump(config))
CONFIG
# Pairing after deployment must be an actionable doctor issue, not just stderr.
printf 'OK|brain-cron|cron\n' > "$CRON_FIXTURE"
for relative in platforms/pairing/telegram-approved.json pairing/telegram-approved.json; do
  mkdir -p "data/hermes/$(dirname "$relative")"
  printf '{"2222":{"user_name":"PRIVATE-ACCESS-CANARY"}}' > "data/hermes/$relative"
  rm -f data/doctor-state-hermes
  : > "$STUB_DIR/requests.log"
  rc=0
  bash scripts/doctor.sh hermes --notify > exposed.log 2>&1 || rc=$?
  assert_eq 1 "$rc" 'pairing exposure must affect doctor status'
  grep -q 'telegram=BRAINEXPOSE' data/doctor-state-hermes || fail 'exposure not in notification state'
  grep -q 'sendMessage' "$STUB_DIR/requests.log" || fail 'exposure did not notify'
  ! grep -Eq '2222|PRIVATE-ACCESS-CANARY' exposed.log || fail 'access state leaked'
  rm "data/hermes/$relative"
done
printf 'TELEGRAM_ALLOWED_USERS=1111,2222\n' > data/hermes/.env
rc=0
bash scripts/doctor.sh hermes > persisted.log 2>&1 || rc=$?
assert_eq 1 "$rc" 'persisted allowlist must affect status'
! grep -q '2222' persisted.log || fail 'persisted id leaked'
: > data/hermes/.env
printf '{}' > data/hermes/pairing/telegram-approved.json
chmod 000 data/hermes/pairing/telegram-approved.json
rc=0
bash scripts/doctor.sh hermes > inaccessible.log 2>&1 || rc=$?
assert_eq 1 "$rc" 'unreadable access state must affect status'
chmod 600 data/hermes/pairing/telegram-approved.json
rm data/hermes/pairing/telegram-approved.json
bash scripts/doctor.sh hermes > recovered.log 2>&1
echo '   Brain cron status, notify, failure privacy and schedule warning ok'
