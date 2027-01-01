#!/usr/bin/env bash
# Fast-forward the laptop checkout to origin/main and restart the API.
# On a dirty tree, a failed pull, or a failed health check, keep or restore
# the previous running version. Never prints environment values.
set -euo pipefail

REPO="${CENTI_REPO:-/home/joao/personal/centi-api}"
STATE_DIR="${CENTI_UPDATE_STATE:-${HOME}/.local/state/centi}"
LOG="${STATE_DIR}/update.log"
LOCK="${STATE_DIR}/update.lock"
HEALTH_URL="${CENTI_HEALTH_URL:-http://127.0.0.1:7777/health}"
SESSION="centi-api"
UV="${UV:-${HOME}/.local/bin/uv}"

mkdir -p "${STATE_DIR}"
exec 9>"${LOCK}"
if ! flock -n 9; then
  exit 0
fi

log() {
  printf '%s %s\n' "$(date -Iseconds)" "$*" >>"${LOG}"
}

health_ok() {
  local body
  body="$(curl -fsS -m 5 "${HEALTH_URL}" 2>/dev/null || true)"
  [[ "${body}" == *ok* ]]
}

wait_health() {
  local i
  for i in $(seq 1 30); do
    if health_ok; then
      return 0
    fi
    sleep 1
  done
  return 1
}

api_running() {
  curl -fsS -m 3 "${HEALTH_URL}" >/dev/null 2>&1
}

restart_api() {
  tmux kill-session -t "=${SESSION}" 2>/dev/null || true
  local i
  for i in $(seq 1 20); do
    if ! ss -ltn | grep -q ':7777 '; then
      break
    fi
    sleep 0.5
  done
  tmux new-session -d -s "${SESSION}" -c "${REPO}" -- bash -lc "uv run python -m app.server"
}

rollback() {
  local previous="$1"
  log "rolling back to ${previous}"
  git -C "${REPO}" reset --hard "${previous}" >>"${LOG}" 2>&1 || true
  (cd "${REPO}" && "${UV}" sync --frozen) >>"${LOG}" 2>&1 || true
  restart_api
  if wait_health; then
    log "rollback healthy at ${previous}"
  else
    log "rollback finished but health check failed"
    if ! api_running; then
      restart_api
      wait_health || true
    fi
  fi
}

if [[ ! -d "${REPO}/.git" ]]; then
  log "skip: repo missing"
  exit 0
fi

branch="$(git -C "${REPO}" rev-parse --abbrev-ref HEAD)"
if [[ "${branch}" != "main" ]]; then
  log "skip: checkout is ${branch}, not main"
  exit 0
fi

if [[ -n "$(git -C "${REPO}" status --porcelain)" ]]; then
  log "skip: working tree is dirty; leaving API running"
  exit 0
fi

if ! git -C "${REPO}" fetch origin main >>"${LOG}" 2>&1; then
  log "fail: fetch origin/main; leaving API running"
  exit 1
fi

previous="$(git -C "${REPO}" rev-parse HEAD)"
remote="$(git -C "${REPO}" rev-parse origin/main)"
if [[ "${previous}" == "${remote}" ]]; then
  exit 0
fi

if ! git -C "${REPO}" merge-base --is-ancestor "${previous}" "${remote}"; then
  log "fail: main cannot fast-forward from ${previous} to ${remote}; leaving API running"
  exit 1
fi

log "updating ${previous} -> ${remote}"
if ! git -C "${REPO}" merge --ff-only origin/main >>"${LOG}" 2>&1; then
  log "fail: fast-forward; leaving API running"
  exit 1
fi

if ! (cd "${REPO}" && "${UV}" sync --frozen) >>"${LOG}" 2>&1; then
  log "fail: uv sync"
  rollback "${previous}"
  exit 1
fi

restart_api
if wait_health; then
  log "updated and healthy at ${remote}"
  if [[ -f "${REPO}/scripts/centi-update.sh" ]]; then
    install -m 755 "${REPO}/scripts/centi-update.sh" "${HOME}/.local/bin/centi-update"
  fi
  exit 0
fi

log "fail: health check after update"
rollback "${previous}"
exit 1
