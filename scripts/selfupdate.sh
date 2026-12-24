#!/usr/bin/env bash
# Lona transactional self-update — an all-or-nothing image update.
#
#   scripts/selfupdate.sh <openclaw|hermes> [--notify] [--quiet]
#   scripts/selfupdate.sh <openclaw|hermes> install|uninstall
#
# Normally invoked via: ./deploy.sh <platform> update [flags]
# Flow: snapshot (image id + data backup) → pull → recreate → canary → on
# failure, roll back to the previous image and data. Exit codes: 0 updated or
# already-current · 4 rolled back after a failed canary · 5 rollback itself
# failed (needs a human) · 64 usage error.
set -euo pipefail

cd "$(dirname "$0")/.."

usage() {
  sed -n '4,9p' "$0" | sed 's/^# \{0,1\}//'
  exit 64
}

PLATFORM="${1:-}"
[ $# -ge 1 ] && shift
case "$PLATFORM" in
  openclaw|hermes) ;;
  *) usage ;;
esac

ACTION=update NOTIFY=0 QUIET=0
for arg in "$@"; do
  case "$arg" in
    --notify)  NOTIFY=1 ;;
    --quiet)   QUIET=1 ;;
    install)   ACTION=install ;;
    uninstall) ACTION=uninstall ;;
    *) usage ;;
  esac
done

# Progress/diagnostics go to stderr so command-substitution helpers
# (make_backup, *_id) keep stdout clean for the value they return.
say()  { printf '\033[1;36m==>\033[0m %s\n' "$*" >&2; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

env_val() {
  local value
  value="$(grep -E "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2- || true)"
  case "$1" in
    GROWTH_BRAIN_ENABLED|MAIL_ENABLED|MAIL_TELEGRAM_OWNER_ID|MAILBROKER_UID|HERMES_UID|HERMES_GID|CHIEF_BRIEFING_TIME|CHIEF_TIMEZONE|HERMES_IMAGE)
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

short() { local s="${1#sha256:}"; printf '%s' "${s:0:12}"; }

dc() {
  if [ "$PLATFORM" = hermes ]; then
    local brain_profile=() mail_profile=()
    [ "$(env_val GROWTH_BRAIN_ENABLED)" != true ] || brain_profile=(--profile brain)
    [ "$(env_val MAIL_ENABLED)" != true ] || mail_profile=(--profile mail)
    docker compose -f docker-compose.yml -f docker-compose.hermes.yml --profile "$PLATFORM" "${brain_profile[@]}" "${mail_profile[@]}" "$@"
  else docker compose --profile "$PLATFORM" "$@"; fi
}

source scripts/hermes_mail.sh

# Resolve the image reference exactly as compose does: shell env → .env →
# the compose default. Rollback retags the saved old image id onto this ref.
image_ref() {
  local v key def
  case "$PLATFORM" in
    openclaw) key=OPENCLAW_IMAGE def="ghcr.io/openclaw/openclaw:latest" ;;
    hermes)   key=HERMES_IMAGE   def="nousresearch/hermes-agent:v1.1.0" ;;
  esac
  v="$(printf '%s' "${!key:-}")"
  [ -n "$v" ] || v="$(env_val "$key")"
  [ -n "$v" ] || v="$def"
  printf '%s' "$v"
}

container_image_id() { docker inspect --format '{{.Image}}' "$1" 2>/dev/null || true; }
image_tag_id()       { docker image inspect --format '{{.Id}}' "$1" 2>/dev/null || true; }
container_status()   { docker inspect --format '{{.State.Status}}' "$1" 2>/dev/null || true; }
container_health()   { docker inspect --format '{{.State.Health.Status}}' "$1" 2>/dev/null || true; }

# Snapshot data/<platform> before recreating, so a failed canary can restore
# the exact pre-update state (a bad image may migrate on-disk state, so the
# old image needs old-schema data). On success prints the archive path and
# returns 0; when there is no data yet (first deploy) prints nothing and
# returns 0 (nothing to protect); on a real archiving failure returns non-zero
# so the caller can abort before touching the container — an update we can't
# snapshot is an update we can't safely roll back. tar exit 1 = "file changed
# while read" (SQLite WAL churn on a live gateway) — expected, archive usable.
make_backup() {
  [ -d "data/$PLATFORM" ] || return 0
  mkdir -p backups || { warn "Cannot create backups/ — no snapshot taken."; return 1; }
  chmod 700 backups || return 1
  local f="backups/${PLATFORM}-$(date +%Y%m%d-%H%M%S)-preupdate.tar.gz" rc=0
  local paths=("data/$PLATFORM")
  [ "$PLATFORM" = hermes ] && [ -d data/hermes-mail ] && paths+=("data/hermes-mail")
  if [ "$PLATFORM" = hermes ] && [ -d data/brain ]; then
    paths+=("data/brain")
    if [ "$(env_val GROWTH_BRAIN_ENABLED)" = true ]; then
      dc exec -T brain brain snapshot >/dev/null || return 1
    fi
  fi
  (umask 077; tar czf "$f" --warning=no-file-changed --exclude='data/hermes/secrets' --exclude='data/hermes-mail/secrets' --exclude='data/hermes-mail/.env' --exclude='data/mailbroker/secrets' "${paths[@]}" 2>/dev/null) || rc=$?
  [ ! -f "$f" ] || chmod 600 "$f"
  if [ "$rc" -le 1 ]; then
    if [ "$PLATFORM" = hermes ]; then mail_export_backup "$f" || return 1; fi
    printf '%s' "$f"
    return 0
  fi
  warn "Pre-update backup failed (tar exit $rc)."
  return 1
}

# Restore data/<platform> from a pre-update archive. Extract to a scratch dir
# and swap in only after a verified-good extraction, so live data is never
# destroyed by a corrupt/partial archive. Returns non-zero if a backup was
# named but could not be restored — the caller escalates that to a failed
# rollback (needs a human). An empty archive arg (no data existed at snapshot)
# is benign: nothing to restore, success.
restore_backup() { # archive
  local b="${1:-}"
  if [ -z "$b" ]; then
    warn "No pre-update backup was taken — data left as-is."
    return 0
  fi
  [ -f "$b" ] || { warn "Backup $b missing — live data left untouched."; return 1; }
  local tmp="data/.$PLATFORM.restore.$$"
  rm -rf "$tmp"; mkdir -p "$tmp"
  # Archive stores paths as data/<platform>/… (created from the repo root).
  if ! tar xzf "$b" -C "$tmp" 2>/dev/null || [ ! -d "$tmp/data/$PLATFORM" ]; then
    warn "Data restore from $b failed — live data left untouched."
    rm -rf "$tmp"
    return 1
  fi
  # The gateway is stopped before restore. Keep the current OAuth state,
  # including refreshed credentials or an intentional logout during canary.
  # Never resurrect credentials from the pre-update snapshot.
  if [ "$PLATFORM" = hermes ]; then
    rm -f "$tmp/data/hermes/auth.json"
    if [ -e data/hermes/auth.json ] || [ -L data/hermes/auth.json ]; then
      if [ -L data/hermes/auth.json ] || [ ! -f data/hermes/auth.json ] \
        || ! cp -p data/hermes/auth.json "$tmp/data/hermes/auth.json"; then
        warn "Cannot preserve live OAuth state — data left untouched."
        rm -rf "$tmp"
        return 1
      fi
    fi
    # Archives deliberately omit plaintext secrets. Preserve the live directory
    # across automatic rollback, including changes made during the failed update.
    rm -rf "$tmp/data/hermes/secrets"
    if [ -e data/hermes/secrets ] || [ -L data/hermes/secrets ]; then
      local secret_links
      if [ -L data/hermes/secrets ] || [ ! -d data/hermes/secrets ] \
        || ! secret_links="$(find data/hermes/secrets -type l -print -quit)" \
        || [ -n "$secret_links" ] \
        || ! cp -a data/hermes/secrets "$tmp/data/hermes/secrets"; then
        warn "Cannot preserve live Hermes secrets — data left untouched."
        rm -rf "$tmp"
        return 1
      fi
    else
      warn "No live Hermes secrets to preserve; re-provision Brain recall with ./deploy.sh hermes brain-token --client hermes after restore."
    fi
  fi
  if [ "$PLATFORM" = hermes ] && [ -d "$tmp/data/hermes-mail" ]; then
    python3 scripts/hermes_mail.py stage-restore --staging "$tmp" || return 1
  fi
  rm -rf "data/$PLATFORM"
  mv "$tmp/data/$PLATFORM" "data/$PLATFORM"
  if [ "$PLATFORM" = hermes ] && [ -d "$tmp/data/brain" ]; then
    rm -rf data/brain
    mv "$tmp/data/brain" data/brain
  fi
  if [ "$PLATFORM" = hermes ] && [ -d "$tmp/data/hermes-mail" ]; then
    rm -rf data/hermes-mail
    mv "$tmp/data/hermes-mail" data/hermes-mail
  fi
  # data/mailbroker (including live tokens and idempotency state) is untouched.
  rm -rf "$tmp"
}

# Canary: the new container must prove itself healthy. Success is `running`
# and (healthy, if the service defines a healthcheck; OpenClaw does, Hermes
# does not) sustained until UPDATE_CANARY_WAIT. A restarting/exited/dead
# state or an `unhealthy` verdict fails fast. This is the "can't brick the
# bot" guarantee.
canary_ok() { # container-name
  local cname="$1" status health waited=0
  local wait="${UPDATE_CANARY_WAIT:-120}" interval="${UPDATE_CANARY_INTERVAL:-5}"
  while :; do
    status="$(container_status "$cname")"
    case "$status" in
      running)
        health="$(container_health "$cname")"
        case "$health" in
          # up & (healthy | no healthcheck). A service without a healthcheck
          # yields empty/`<no value>` (older Docker) or a suppressed template
          # error → empty (newer Docker: "map has no entry for key Health").
          healthy|''|'<no value>'|none) return 0 ;;
          unhealthy) return 1 ;;
          *) ;;  # starting / other transient — keep waiting
        esac ;;
      restarting|exited|dead) return 1 ;;  # crash-looping / crashed
      *) ;;  # created / paused / unknown / empty — keep waiting
    esac
    [ "$waited" -lt "$wait" ] || return 1
    sleep "$interval"; waited=$((waited + interval))
  done
}

# Post-update parity with the plain `up` flow: warn-only chain check + the
# OpenClaw security audit. Never fatal.
post_update_hooks() {
  scripts/doctor.sh "$PLATFORM" --quick >/dev/null 2>&1 \
    || warn "Model chain degraded — run: ./deploy.sh $PLATFORM doctor"
  if [ "$PLATFORM" = openclaw ]; then
    say "Running OpenClaw security audit"
    dc run --rm --no-deps --entrypoint node openclaw dist/index.js security audit --fix \
      || warn "Security audit reported findings — review the output above."
  fi
}

# ---- Telegram notification -------------------------------------------------
# DM the owner on a state-changing outcome only (updated / rolled back);
# no-ops and first-deploy updates stay silent, so scheduled runs never spam.
TELEGRAM_API_BASE="${TELEGRAM_API_BASE:-https://api.telegram.org}"

notify() { # outcome old_id new_id
  local outcome="$1" old_id="$2" new_id="$3" token chat_id msg code
  token="$(env_val TELEGRAM_BOT_TOKEN)"
  chat_id="$(env_val TELEGRAM_ALLOWED_USERS | tr -d ' ' | cut -d, -f1)"
  if [ -z "$token" ] || [ -z "$chat_id" ]; then
    warn "Telegram not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_ALLOWED_USERS) — cannot notify."
    return 0
  fi
  case "$outcome" in
    updated)      msg="✅ Lona update ($PLATFORM): updated $(short "$old_id") → $(short "$new_id") — canary passed." ;;
    rolledback)   msg="⚠️ Lona update ($PLATFORM): new image failed its health check — rolled back to $(short "$old_id"). Check: ./deploy.sh $PLATFORM logs" ;;
    rollbackfail) msg="🚨 Lona update ($PLATFORM): update failed AND rollback failed — manual intervention needed. Check: ./deploy.sh $PLATFORM logs" ;;
    *) return 0 ;;
  esac
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time "${UPDATE_HTTP_TIMEOUT:-15}" \
    -X POST "$TELEGRAM_API_BASE/bot$token/sendMessage" \
    --data-urlencode "chat_id=$chat_id" --data-urlencode "text=$msg" \
    || echo 000)"
  [ "$code" = 200 ] || warn "Telegram notify failed (HTTP $code)."
}

rollback() { # ref old_id backup
  local ref="$1" old_id="$2" backup="$3"
  dc stop >/dev/null 2>&1 || { warn "Cannot stop gateway — rollback aborted."; return 1; }
  restore_backup "$backup" || return 1
  docker tag "$old_id" "$ref" || return 1
  if [ -n "${mail_old_id:-}" ]; then docker tag "$mail_old_id" lona/hermes-mail:local || return 1; fi
  dc up -d || return 1
  return 0
}

run_update() {
  local ref cname old_id new_id backup="" mail_old_id="" mail_new_id=""
  if [ "$PLATFORM" = hermes ] && mail_enabled; then
    python3 scripts/hermes_mail.py check || die 'Mail config gate failed.'
    mail_old_id="$(container_image_id "$(mail_dc ps -q hermes-mail)")"
    [ -n "$mail_old_id" ] || mail_old_id="$(image_tag_id lona/hermes-mail:local)"
  fi
  ref="$(image_ref)"
  cname="lona-$PLATFORM"
  old_id="$(container_image_id "$cname")"   # empty on a first-ever deploy

  say "Pulling configured image for $PLATFORM"
  dc pull --ignore-buildable >/dev/null || die "Image pull failed for $PLATFORM — nothing changed."
  new_id="$(image_tag_id "$ref")"
  if [ "$PLATFORM" = hermes ] && mail_enabled; then
    mail_dc build hermes-mail || die 'Mail patch hash gate failed; nothing recreated.'
    mail_new_id="$(image_tag_id lona/hermes-mail:local)"
  fi

  # No-op: the running container already runs the freshly-pulled image.
  if [ -n "$old_id" ] && [ -n "$new_id" ] && [ "$old_id" = "$new_id" ] && [ "$mail_old_id" = "$mail_new_id" ]; then
    [ "$QUIET" = 1 ] || say "$PLATFORM already up to date ($(short "$old_id"))."
    return 0
  fi

  # No rollback baseline (nothing was running) → plain update, no canary.
  if [ -z "$old_id" ]; then
    say "Recreating $PLATFORM"
    if [ "$PLATFORM" = hermes ]; then mail_gate || die 'Mail capability gate failed.'; fi
    dc up -d || die "Recreate failed for $PLATFORM (no previous image to roll back to)."
    say "$PLATFORM updated (no previous image to canary against)."
    post_update_hooks
    return 0
  fi

  # Snapshot before touching the container. If it can't be taken, abort now
  # (nothing changed) rather than start a transaction we couldn't roll back.
  if ! backup="$(make_backup)"; then
    die "Pre-update backup failed — aborting before recreate (rollback not guaranteed)."
  fi
  if [ "$PLATFORM" = hermes ] && [ -f data/hermes/config.yaml ]; then
    python3 scripts/hermes_baseline.py --check >/dev/null \
      || die "Hermes config validation failed — nothing changed. Requires valid YAML, Python 3 + PyYAML."
  fi
  say "Recreating $PLATFORM"
  # A failed recreate must not fall through to the canary (the old container
  # could still be up and pass it) — treat it like a failed canary.
  if { [ "$PLATFORM" != hermes ] || [ ! -f data/hermes/config.yaml ] || python3 scripts/hermes_baseline.py; } \
      && { [ "$PLATFORM" != hermes ] || mail_gate; } \
      && dc up -d && canary_ok "$cname" \
      && { [ "$PLATFORM" != hermes ] || mail_canary; }; then
    say "$PLATFORM updated: $(short "$old_id") → $(short "$new_id") (canary passed)."
    post_update_hooks
    [ "$NOTIFY" = 1 ] && notify updated "$old_id" "$new_id"
    return 0
  fi

  warn "$PLATFORM update did not come up healthy — rolling back to $(short "$old_id")."
  if rollback "$ref" "$old_id" "$backup"; then
    warn "$PLATFORM rolled back to the previous image."
    [ "$NOTIFY" = 1 ] && notify rolledback "$old_id" "$new_id"
    return 4
  fi
  warn "$PLATFORM rollback FAILED — manual intervention needed."
  [ "$NOTIFY" = 1 ] && notify rollbackfail "$old_id" "$new_id"
  return 5
}

# ---- Scheduled runs via host cron ------------------------------------------
CRONTAB_CMD="${CRONTAB_CMD:-crontab}"

cron_schedule() {
  local s="${UPDATE_CRON_SCHEDULE:-}"
  [ -n "$s" ] || s="$(env_val UPDATE_CRON_SCHEDULE)"
  [ -n "$s" ] || s="0 4 * * *"
  printf '%s' "$s"
}

cron_install() {
  local marker="# lona-update-$PLATFORM" entry current qpwd
  # Single-quote the repo path so spaces survive sh parsing, escaping any
  # embedded single quote via the '\'' idiom.
  qpwd="'$(printf '%s' "$PWD" | sed "s/'/'\\\\''/g")'"
  entry="$(cron_schedule) cd $qpwd && ./deploy.sh $PLATFORM update --notify --quiet $marker"
  current="$("$CRONTAB_CMD" -l 2>/dev/null | grep -vF "$marker" || true)"
  printf '%s\n%s\n' "$current" "$entry" | sed '/^$/d' | "$CRONTAB_CMD" -
  say "Installed cron entry: $entry"
}

cron_uninstall() {
  local marker="# lona-update-$PLATFORM" current
  current="$("$CRONTAB_CMD" -l 2>/dev/null | grep -vF "$marker" || true)"
  printf '%s\n' "$current" | sed '/^$/d' | "$CRONTAB_CMD" -
  say "Removed cron entry for $PLATFORM update (if present)."
}

case "$ACTION" in
  install)   cron_install ;;
  uninstall) cron_uninstall ;;
  update)    rc=0; run_update || rc=$?; exit "$rc" ;;
esac
