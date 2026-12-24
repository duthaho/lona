#!/usr/bin/env bash
# Stage 1: deploy opt-in, private data mounts, backup permissions and fresh-host restore.
# shellcheck source=tests/helpers.sh
source "$(dirname "$0")/helpers.sh"
sandbox_setup
trap 'sandbox_teardown' EXIT
cp "$REPO_ROOT/.env.example" "$SANDBOX/"
cp "$REPO_ROOT/docker-compose.hermes.yml" "$SANDBOX/"
mkdir -p "$SANDBOX/apps" "$SANDBOX/data/hermes"
cp -r "$REPO_ROOT/apps/brain" "$SANDBOX/apps/brain"
touch "$SANDBOX/data/hermes/.env"
# Deploy's doctor is an external-network adapter; this suite is fully offline.
cat > "$SANDBOX/scripts/doctor.sh" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
fake_docker_setup
cd "$SANDBOX" || exit
printf 'fixture\n' > data/hermes/state.txt

# Disabled means no plugin, no brain data and no profile.
PATH="$PATH" bash ./deploy.sh hermes up > disabled.log
[ ! -d data/brain ] || fail "disabled module created data"
[ ! -d data/hermes/plugins/growth-brain ] || fail "disabled module installed plugin"

cat >> .env <<'EOF'
GROWTH_BRAIN_ENABLED=true
GROWTH_BRAIN_OWNER_ID=1111
EOF
# Fail closed on opt-in until an explicit one-time token is generated.
if bash ./deploy.sh hermes up > missing-token.log 2>&1; then
  fail 'enabled module started without MCP token'
fi
bash ./deploy.sh hermes brain-token > mcp-token.private
python3 - <<'TOKEN'
import base64, hashlib
from pathlib import Path
value = Path('mcp-token.private').read_text().strip()
assert len(base64.urlsafe_b64decode(value + '=')) == 32
assert Path('data/brain/secrets/mcp_token.sha256').read_text().strip() == hashlib.sha256(value.encode()).hexdigest()
assert value not in Path('.env').read_text()
assert Path('data/brain/secrets/mcp_token.sha256').stat().st_mode & 0o777 == 0o600
TOKEN
bash ./deploy.sh hermes brain-token --client hermes > hermes-token.log
bash ./deploy.sh hermes up > enabled.log
token="$(sed -n 's/^GROWTH_BRAIN_INTERNAL_TOKEN=//p' .env)"
[ "${#token}" -ge 32 ] || fail "missing strong internal token"
! grep -Fq "$token" enabled.log || fail "internal token printed"
[ -f data/hermes/plugins/growth-brain/brain/hermes_plugin.py ] || fail "plugin not installed"
[ ! -f data/hermes/plugins/growth-brain/pyproject.toml ] || fail "sidecar dependencies leaked into Hermes plugin"
cmp data/brain/redaction.yaml data/hermes/plugins/growth-brain/brain/redaction.yaml
python3 - "$DOCKER_STATE/cmd.log" <<'PY'
import sys
from pathlib import Path
lines = Path(sys.argv[1]).read_text().splitlines()
pull = max(i for i, line in enumerate(lines) if line == 'compose pull')
run = next(i for i in range(pull + 1, len(lines)) if lines[i] == 'compose run')
up = next(i for i in range(pull + 1, len(lines)) if lines[i] == 'compose up')
assert run < up, 'plugin must be enabled before the gateway starts'
PY

# Seed real Markdown, git history, queue and DB state. All provider calls remain stubbed.
PYTHONPATH=apps/brain python3 - <<'PY'
from pathlib import Path
from datetime import datetime
from fsrs import Card
from brain.store import Store
from brain.skills import Skills
from brain.wiki import apply
store = Store(Path('data/brain'))
source = store.capture('1', 'note', 'fixture fact retrieval RAG security agents', None, False)
apply({'summary': 'fixture', 'pages': [{'slug': 'fixture', 'title': 'Fixture', 'aliases': [],
       'sources': [source], 'markdown': f'fixture fact [^{source}]', 'contradictions': []}]}, store, source)
page = store.db.execute('SELECT id FROM wiki_pages').fetchone()[0]
due = '2030-01-02T01:00:00+00:00'
card = Card(due=datetime.fromisoformat(due))
store.db.execute("""INSERT INTO review_items
    (id,page_id,question,reference_answer,state,due_at,created_at,fsrs_json)
    VALUES ('restore-item',?,'Question?','fixture fact','new',?,?,?)""", (page,due,due,card.to_json()))
store.db.execute("INSERT INTO practice_sessions VALUES ('2030-01-01',?,'[\"restore-item\"]',NULL)", (due,))
skills = Skills(store, '1111')
skills.command('10', '/b onboard')
import re
draft = store.db.execute("SELECT text FROM deliveries WHERE id='command:10'").fetchone()[0]
code = re.search(r'✅ (e[0-9a-f]{32})', draft)[1]
skills.command('11', '✅ ' + code)
skills.command('12', 'evidence: https://example.com/fixture Retrieval')
skills.distilled(source, 'fixture fact retrieval RAG security agents')
store.db.execute("UPDATE jobs SET status='done'")
store.db.execute("UPDATE deliveries SET state='sent'")
store.enqueue_ask('2', 'fixture')
# Persist an actual review snapshot, report and proposal before backup.
from brain.reflect import Reflect
from brain.llm import LLM
import json
from datetime import UTC
clock = datetime(2030, 9, 1, 12, tzinfo=UTC)
review = Reflect(store, LLM(store, ['fixture:free'], 'fixture'), skills, clock=lambda: clock)
review.tick()
run = store.db.execute("SELECT * FROM reflect_runs WHERE kind='monthly'").fetchone()
snapshot = json.loads(run['snapshot_json'])
confirmed = store.db.execute("SELECT id,skill_id FROM evidence WHERE status='confirmed'").fetchone()
skill = next(s for s in snapshot['skills'] if s['id'] == confirmed['skill_id'])
# Include confirmed evidence in this isolated snapshot's test period.
skill['evidence'] = [{'id': confirmed['id'], 'url': 'https://example.com/fixture', 'kind': 'design_doc'}]
result = {'focus': [{'skill_id': skill['id'], 'action': 'Practice architecture.'}],
          'levels': [{'skill_id': skill['id'], 'to_level': 3, 'evidence_ids': [confirmed['id']], 'justification': 'Confirmed design evidence.'}]}
with store.transaction() as db:
    report = review.render(run, snapshot, result, db)
    db.execute("UPDATE reflect_runs SET report=?,completed_at=? WHERE id=?", (report, clock.isoformat(), run['id']))
store.write('reviews/monthly-2030-08.md', report)
store.commit('Save review fixture')
store.db.execute("UPDATE jobs SET status='done' WHERE kind IN ('review_weekly','review_monthly')")
store.snapshot('2026-12-19')
store.close()
PY
bash ./deploy.sh hermes backup > backup.log
archive="$(find backups -name 'hermes-*.tar.gz' | head -1)"
[ "$(stat -c '%a' "$archive")" = 600 ] || fail "archive not private"
python3 - "$archive" <<'SECRET'
import sys, tarfile
from pathlib import Path
secret = Path('data/hermes/secrets/brain_mcp.env').read_text().strip().split('=', 1)[1]
assert secret not in Path('hermes-token.log').read_text()
with tarfile.open(sys.argv[1]) as archive:
    assert not any(n.startswith('data/hermes/secrets') for n in archive.getnames())
    for member in archive.getmembers():
        if member.isfile():
            assert secret.encode() not in archive.extractfile(member).read()
SECRET
mkdir restored
tar xzf "$archive" -C restored
PYTHONPATH=apps/brain python3 - <<'PY'
from pathlib import Path
from fsrs import Card
from unittest.mock import Mock
from brain.service import Service
from brain.store import Store
assert not Path("restored/data/hermes/secrets/brain_mcp.env").exists()
store = Store(Path('restored/data/brain'))
assert (store.root / 'secrets/mcp_token.sha256').read_text() == Path('data/brain/secrets/mcp_token.sha256').read_text()
from brain.mcp import Reader
assert Reader(store.root).call('brain_read_page', {'slug': 'fixture'})['untrusted_content'] is True
assert len(store.pages()) == 1
assert 'fixture fact' in store.path('wiki/fixture.md').read_text()
assert store.db.execute('SELECT count(*) FROM sources').fetchone()[0] == 1
assert store.db.execute('SELECT count(*) FROM jobs').fetchone()[0] == 4
assert store.db.execute("SELECT count(*) FROM skills WHERE status='active'").fetchone()[0] == 8
assert store.db.execute("SELECT count(*) FROM evidence WHERE status='confirmed'").fetchone()[0] == 1
assert store.db.execute("SELECT count(*) FROM evidence WHERE status='proposed'").fetchone()[0] == 3
assert store.db.execute('SELECT count(*) FROM skill_actions').fetchone()[0] == 4
assert store.path('skills/skill-map.md').is_file()
assert store.db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
item = store.db.execute("SELECT * FROM review_items WHERE id='restore-item'").fetchone()
assert item['reference_answer'] == 'fixture fact'
assert item['due_at'] == '2030-01-02T01:00:00+00:00'
assert Card.from_json(item['fsrs_json']).due.isoformat() == item['due_at']
assert store.db.execute('SELECT count(*) FROM practice_sessions').fetchone()[0] == 1
assert store.db.execute('SELECT count(*) FROM reflect_runs').fetchone()[0] == 2
assert store.db.execute('SELECT count(*) FROM reflect_actions').fetchone()[0] == 1
assert store.db.execute('SELECT status FROM level_changes').fetchone()[0] == 'proposed'
assert '✅ l' in store.path('reviews/monthly-2030-08.md').read_text()
# A restored nonce can still be decided by its owner, without generating another review.
from brain.reflect import Reflect
from brain.skills import Skills
from datetime import UTC, datetime
import re
review = Reflect(store, Mock(), Skills(store, '1111'), clock=lambda: datetime(2030, 9, 1, 13, tzinfo=UTC))
code = re.search(r'✅ (l[0-9a-f]{32})', store.path('reviews/monthly-2030-08.md').read_text())[1]
review.command('13', '✅ ' + code)
assert store.db.execute('SELECT status FROM level_changes').fetchone()[0] == 'confirmed'
store.db.execute("UPDATE deliveries SET state='sent'")
assert 'distill' in store.git('log', '--format=%s')
store.rebuild()
source = store.db.execute('SELECT id FROM sources').fetchone()[0]
llm = Mock()
llm.call.return_value = {'claims': [{'text': 'fixture fact', 'source_ids': [source]}]}
sent = []
Service(store, llm, '1111', sent.append).tick()
assert source in sent[0]
assert 'Trang: fixture' in sent[0]
assert llm.call.call_args.args[1] == 'ask'
assert store.db.execute("SELECT status FROM jobs WHERE kind='ask'").fetchone()[0] == 'done'
store.close()
PY

# The updater's failed canary must restore brain state as well as Hermes state.
printf 'original-brain-state\n' > data/brain/state.txt
printf 'sha256:old\n' > "$DOCKER_STATE/container_image"
printf 'sha256:old\n' > "$DOCKER_STATE/tag_id"
printf 'sha256:new\n' > "$DOCKER_STATE/pull_id"
printf 'restarting\n' > "$DOCKER_STATE/status"
touch "$DOCKER_STATE/corrupt_on_up"
update_rc=0
UPDATE_CANARY_WAIT=0 bash scripts/selfupdate.sh hermes > update.log 2>&1 || update_rc=$?
assert_eq 4 "$update_rc" '(brain update must roll back after failed canary)'
assert_eq original-brain-state "$(cat data/brain/state.txt)" '(rollback restores brain data)'
preupdate="$(find backups -name '*-preupdate.tar.gz' | head -1)"
[ "$(stat -c '%a' "$preupdate")" = 600 ] || fail 'pre-update archive not private'
tar tzf "$preupdate" > "$SANDBOX/preupdate.list"
! grep -q 'data/hermes/secrets' "$SANDBOX/preupdate.list" || fail 'pre-update archive contains Hermes secret'
grep -qx 'data/brain/brain.db' "$SANDBOX/preupdate.list" || fail 'pre-update archive omitted brain DB'

# Only MCP is published, on loopback; vault only appears in the sidecar service.
python3 - <<'PY'
import yaml
services = yaml.safe_load(open('docker-compose.hermes.yml'))['services']
assert services['brain']['ports'] == ['${GROWTH_BRAIN_MCP_BIND:-127.0.0.1}:${GROWTH_BRAIN_MCP_PORT:-8771}:8771']
assert services['brain']['profiles'] == ['brain']
assert services['brain']['environment']['GROWTH_BRAIN_INBOUND_PER_MINUTE'] == '${GROWTH_BRAIN_INBOUND_PER_MINUTE:-20}'
assert services['brain']['environment']['GROWTH_BRAIN_INBOUND_PER_DAY'] == '${GROWTH_BRAIN_INBOUND_PER_DAY:-300}'
assert services['brain']['environment']['GROWTH_BRAIN_MODEL_ASK'] == '${GROWTH_BRAIN_MODEL_ASK:-}'
assert not any('brain' in v for v in services['hermes']['volumes'])
PY
# Explicit external bind emits a warning and keeps auth generation separate.
printf '\nGROWTH_BRAIN_MCP_BIND=0.0.0.0\n' >> .env
bash ./deploy.sh hermes up > external-bind.log
grep -q 'Brain MCP bind is not loopback' external-bind.log || fail 'external bind missing warning'
echo '   Brain integration and backup/restore ok'
