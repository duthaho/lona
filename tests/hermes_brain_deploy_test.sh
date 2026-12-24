#!/usr/bin/env bash
# Real deploy actions against a private fake-Docker sandbox; no shared databases.
# shellcheck source=tests/helpers.sh
source "$(dirname "$0")/helpers.sh"
sandbox_setup
trap 'sandbox_teardown' EXIT
mkdir -p "$SANDBOX/apps" "$SANDBOX/data/hermes"
cp -r "$REPO_ROOT/apps/brain" "$SANDBOX/apps/brain"
touch "$SANDBOX/data/hermes/.env"
cat > "$SANDBOX/scripts/doctor.sh" <<'DOCTOR'
#!/usr/bin/env bash
exit 0
DOCTOR
fake_docker_setup
cd "$SANDBOX" || exit
export EDITOR=:
bash ./deploy.sh hermes up > deploy.log 2>&1
cat >> .env <<'ENV'
GROWTH_BRAIN_ENABLED=true
GROWTH_BRAIN_OWNER_ID=1111
HERMES_DASHBOARD_BIND=0.0.0.0
ENV
bash ./deploy.sh hermes brain-token --client hermes > token.log
bash ./deploy.sh hermes up >> deploy.log 2>&1
python3 - <<'PY'
import yaml
from pathlib import Path
assert yaml.safe_load(Path('data/hermes/config.yaml').read_text())['mcp_servers']['brain']['enabled'] is False
PY
# Removing the second allowed user enables recall, without changing Telegram toolsets.
sed -i 's/TELEGRAM_ALLOWED_USERS=1111,2222/TELEGRAM_ALLOWED_USERS=1111/' .env
for action in up sync config; do
  bash ./deploy.sh hermes "$action" >> deploy.log 2>&1
  python3 - <<'PY'
import yaml
from pathlib import Path
config = yaml.safe_load(Path('data/hermes/config.yaml').read_text())
assert config['mcp_servers']['brain']['enabled'] is True
assert config['mcp_servers']['brain']['headers']['Authorization'] == 'Bearer ${BRAIN_MCP_TOKEN}'
assert config['platform_toolsets']['telegram'] == yaml.safe_load(Path('config/hermes/config.yaml').read_text())['platform_toolsets']['telegram']
PY
done
grep -q 'HERMES_DASHBOARD_BIND is not loopback' deploy.log || fail 'dashboard bind missing warning'
grep -q 'GROWTH_BRAIN_MCP_INTERNAL_HOST=brain' .env || fail 'internal Host not enabled'
# Quotes are dotenv syntax, consistent across Python, deploy and cron audit.
for quoted in '"true"' "'true'"; do
  sed -i "s/^GROWTH_BRAIN_ENABLED=.*/GROWTH_BRAIN_ENABLED=$quoted/" .env
  bash ./deploy.sh hermes up >> deploy.log 2>&1
  python3 - <<'PYQUOTE'
import yaml
from pathlib import Path
assert yaml.safe_load(Path('data/hermes/config.yaml').read_text())['mcp_servers']['brain']['enabled'] is True
assert 'GROWTH_BRAIN_MCP_INTERNAL_HOST=brain' in Path('.env').read_text()
PYQUOTE
done
# Existing pairing stores and private dotenv grants override safe root allowlists.
for relative in platforms/pairing/telegram-approved.json pairing/telegram-approved.json; do
  mkdir -p "data/hermes/$(dirname "$relative")"
  printf '{"2222": {"user_name": "PRIVATE-ACCESS-CANARY"}}' > "data/hermes/$relative"
  bash ./deploy.sh hermes sync >> deploy.log 2>&1
  python3 - <<'PAIRING'
import yaml
from pathlib import Path
config = yaml.safe_load(Path('data/hermes/config.yaml').read_text())
assert config['mcp_servers']['brain']['enabled'] is False
assert config['platforms']['telegram']['extra']['unauthorized_dm_behavior'] == 'ignore'
PAIRING
  rm "data/hermes/$relative"
done
printf 'TELEGRAM_ALLOWED_USERS=1111,2222\n' > data/hermes/.env
bash ./deploy.sh hermes sync >> deploy.log 2>&1
python3 - <<'LOCAL'
import yaml
from pathlib import Path
assert yaml.safe_load(Path('data/hermes/config.yaml').read_text())['mcp_servers']['brain']['enabled'] is False
LOCAL
: > data/hermes/.env
printf '{}' > data/hermes/pairing/telegram-approved.json
chmod 000 data/hermes/pairing/telegram-approved.json
bash ./deploy.sh hermes sync >> deploy.log 2>&1
python3 - <<'UNREADABLE'
import yaml
from pathlib import Path
assert yaml.safe_load(Path('data/hermes/config.yaml').read_text())['mcp_servers']['brain']['enabled'] is False
UNREADABLE
chmod 600 data/hermes/pairing/telegram-approved.json
rm data/hermes/pairing/telegram-approved.json
bash ./deploy.sh hermes config >> deploy.log 2>&1
python3 - <<'RECOVER'
import yaml
from pathlib import Path
assert yaml.safe_load(Path('data/hermes/config.yaml').read_text())['mcp_servers']['brain']['enabled'] is True
RECOVER
# Exact opt-in: all action paths overwrite an old enabled:true after template merge.
for flag in false TRUE 1 ''; do
  sed -i "s/^GROWTH_BRAIN_ENABLED=.*/GROWTH_BRAIN_ENABLED=$flag/" .env
  for action in up sync config; do
    bash ./deploy.sh hermes "$action" >> deploy.log 2>&1
    python3 - <<'PY'
import yaml
from pathlib import Path
assert yaml.safe_load(Path('data/hermes/config.yaml').read_text())['mcp_servers']['brain']['enabled'] is False
assert 'GROWTH_BRAIN_MCP_INTERNAL_HOST=\n' in Path('.env').read_text()
PY
  done
done
python3 - <<'PY'
from pathlib import Path
secret_file = Path('data/hermes/secrets/brain_mcp.env')
token = secret_file.read_bytes().strip().split(b'=', 1)[1]
for path in Path('.').rglob('*'):
    if path.is_file() and path != secret_file:
        assert token not in path.read_bytes(), 'Hermes token leaked outside secret file'
PY
echo '   Brain deploy up/sync/config gate, exact opt-in and count-only secret scan ok'
