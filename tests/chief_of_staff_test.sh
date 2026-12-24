#!/usr/bin/env bash
# Bundle installation/configuration in an isolated home; no real Docker or sends.
source "$(dirname "$0")/helpers.sh"
sandbox_setup
trap sandbox_teardown EXIT
cd "$SANDBOX" || exit 1
mkdir -p "$(dirname "$SANDBOX")/bin" data/hermes
cat > "$(dirname "$SANDBOX")/bin/docker" <<'SH'
#!/usr/bin/env bash
if [ "$1" = inspect ]; then echo true; exit 0; fi
exit 0
SH
chmod +x "$(dirname "$SANDBOX")/bin/docker"
PATH="$(dirname "$SANDBOX")/bin:$PATH"
export PATH
cp config/hermes/config.yaml data/hermes/config.yaml
./deploy.sh hermes skills install chief-of-staff >/dev/null
./deploy.sh hermes skills install chief-of-staff >/dev/null
args=(--home data/hermes --chat 123 --work 11 --learning 12 --blog 13 --ops 14 --brain-review-url http://brain/reviews/)
cp data/hermes/config.yaml data/hermes/before.yaml
python3 scripts/hermes_chief.py "${args[@]}" > plan.txt
cmp data/hermes/config.yaml data/hermes/before.yaml
python3 scripts/hermes_chief.py "${args[@]}" --apply > plan.txt
python3 - <<'PY'
import pathlib, yaml
root = pathlib.Path('data/hermes')
config = yaml.safe_load((root/'config.yaml').read_text())
topics = config['platforms']['telegram']['extra']['dm_topics'][0]['topics']
assert len(topics) == 4
for topic in topics:
    assert (root/'skills'/topic['skill']/'SKILL.md').is_file()
assert config['stt']['provider'] == 'local'
assert config['approvals']['tools']['terminal'] == 'ask'
assert (root/'scripts/chief-releases.py').is_file()
assert (root/'scripts/chief-dev.py').is_file()
assert len([line for line in pathlib.Path('plan.txt').read_text().splitlines() if line.startswith('./deploy.sh')]) == 5
PY
# Operator edits must never be silently overwritten by reinstall.
printf '\nOperator custom instructions\n' >> data/hermes/skills/chief-blog/SKILL.md
rc=0
./deploy.sh hermes skills install chief-of-staff >/dev/null 2>&1 || rc=$?
assert_eq 1 "$rc" '(edited skill refuses overwrite)'
python3 -m unittest discover -s "$REPO_ROOT/tests" -p test_hermes_chief.py -v
echo '   chief-of-staff install, plan, configure and behavior OK'
