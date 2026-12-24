#!/usr/bin/env bash
# Doctor records statuses only: never container stderr, headers or tokens.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/hermes_mail.py boundary >/dev/null 2>&1 \
  || { echo 'ERROR|mail-main-boundary|remove-mailbroker-from-main-config'; exit 0; }
# R6: names only (including users whose primary group is docker).
python3 scripts/hermes_mail.py members | sed 's/^Docker trusted members: /OK|mail-trusted-docker-members: /; s/$/|host-trust-R6/'
mail_flag="$(sed -n 's/^MAIL_ENABLED=//p' .env 2>/dev/null | tr -d "\"'[:space:]" || true)"
[ "$mail_flag" = true ] || { echo 'SKIP|mail|MAIL_ENABLED=false'; exit 0; }
if ! python3 scripts/hermes_mail.py check >/dev/null 2>&1; then
  echo 'ERROR|mail-config|run-mail-setup-and-mail-token'; exit 0
fi
mdc() { docker compose -f docker-compose.yml -f docker-compose.hermes.yml --profile hermes --profile mail "$@"; }
health="$(mdc exec -T mailbroker python - 2>/dev/null <<'PY'
import json,urllib.request,urllib.error
try:
    urllib.request.urlopen('http://127.0.0.1:8772/health',timeout=25).close()
    print('OK')
except urllib.error.HTTPError as error:
    try:
        data=json.loads(error.read(16384))
        print('REAUTH' if data.get('error')=='rerun_mail_auth' else 'UNAVAILABLE')
    except (ValueError,OSError):
        print('UNAVAILABLE')
    finally:
        error.close()
except OSError:
    print('UNAVAILABLE')
PY
)" || health=UNAVAILABLE
case "$health" in
  OK) echo 'OK|mailbroker|scope-set-exact-and-refresh-works' ;;
  REAUTH) echo 'ERROR|mailbroker|invalid-grant-rerun-mail-auth' ;;
  *) echo 'ERROR|mailbroker|unavailable-check-network-and-config' ;;
esac
broker="$(mdc ps -q mailbroker 2>/dev/null)"
# Use JSON in Python rather than template extensions that vary across engines.
address="$(docker inspect "$broker" 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin)[0]; print(next(v["IPAddress"] for k,v in d["NetworkSettings"]["Networks"].items() if k.endswith("_mail_internal")))' 2>/dev/null || true)"
if [[ ! "$address" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo 'ERROR|mail-network|cannot-inspect-broker-network'; exit 0
fi
for service in hermes cohub brain; do
  [ -n "$(mdc ps -q "$service" 2>/dev/null)" ] || continue
  if mdc exec -T "$service" python - "$address" >/dev/null 2>&1 <<'PY'
import socket,sys
try:
    socket.getaddrinfo('mailbroker',8772)
except socket.gaierror:
    pass
else:
    raise SystemExit(1)
try:
    socket.create_connection((sys.argv[1],8772),timeout=2).close()
except OSError:
    pass
else:
    raise SystemExit(1)
PY
  then echo "OK|mail-network-$service|dns-and-tcp-blocked"
  else echo "ERROR|mail-network-$service|boundary-failed"; fi
done
