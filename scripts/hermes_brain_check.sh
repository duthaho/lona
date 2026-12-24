#!/usr/bin/env bash
# Availability is warning-only; cron and Telegram exposure affect doctor notify/rc.
set -euo pipefail
cd "$(dirname "$0")/.."
env_val() {
  local value
  value="$(grep -E "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2- || true)"
  case "$1" in
    GROWTH_BRAIN_ENABLED|HERMES_IMAGE)
      value="${value#"${value%%[![:space:]]*}"}"
      value="${value%"${value##*[![:space:]]}"}"
      case "$value" in
        \"*\") value="${value#\"}"; value="${value%\"}" ;;
        \'*\') value="${value#\'}"; value="${value%\'}" ;;
      esac
      ;;
  esac
  printf '%s\n' "$value"
}
access_result="$(python3 scripts/hermes_brain.py doctor)" || access_result='BRAINEXPOSE|telegram|access'
if [ -n "$access_result" ]; then
  if [ "${1:-}" = --warn ]; then
    echo 'WARN Brain Telegram access exposure or unreadable access state; run ./deploy.sh hermes doctor' >&2
  else
    # Only this static record can leave the access check; never echo its input.
    echo 'BRAINEXPOSE|telegram|access'
  fi
fi
[ "$(env_val GROWTH_BRAIN_ENABLED)" = true ] || exit 0
if ! "${CRONTAB_CMD:-crontab}" -l 2>/dev/null | grep -Fq '# lona-doctor-hermes'; then
  echo 'WARN Brain recall enabled without scheduled doctor; run ./deploy.sh hermes doctor install' >&2
fi
image="${HERMES_IMAGE:-$(env_val HERMES_IMAGE)}"
image="${image:-nousresearch/hermes-agent:v1.1.0}"
result=""
if [ -d data/hermes ] && result="$(docker run --rm --init --pull never --network none \
  --user "$(id -u):$(id -g)" --log-driver none \
  -e HERMES_HOME=/tmp/brain-cron-audit --entrypoint python \
  -v "$PWD/data/hermes:/fixture:ro" -v "$PWD/scripts/hermes_brain_cron.py:/checker.py:ro" \
  "$image" /checker.py 2>/dev/null)"; then
  # Treat missing or unexpected resolver output as a failed audit, never echo it.
  if [ -n "$result" ] && ! printf '%s\n' "$result" | grep -Evq '^(BRAINCRON\|[A-Za-z0-9_-]{1,128}\|cron|OK\|brain-cron\|cron)$'; then
    if [ "${1:-}" = --warn ]; then
      while IFS='|' read -r status job_id _tier; do
        [ "$status" != BRAINCRON ] || printf 'WARN Brain cron exposure or unreadable job: %s\n' "$job_id" >&2
      done <<< "$result"
    else
      printf '%s\n' "$result"
    fi
    exit 0
  fi
fi
if [ "${1:-}" = --warn ]; then
  echo 'WARN Brain cron audit unavailable; run ./deploy.sh hermes doctor' >&2
else
  echo 'BRAINCRON|unavailable|cron'
fi
