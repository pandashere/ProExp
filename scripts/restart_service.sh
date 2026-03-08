#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"
APP_MODULE="${APP_MODULE:-app.main:app}"
LOG_FILE="${LOG_FILE:-/tmp/humanity_uvicorn.log}"
PID_FILE="${PID_FILE:-/tmp/humanity_uvicorn.pid}"
HEALTH_URL="${HEALTH_URL:-http://${HOST}:${PORT}/health}"

resolve_python_bin() {
  local candidates=()

  if [[ -n "${PYTHON_BIN:-}" ]]; then
    candidates+=("$PYTHON_BIN")
  fi
  if [[ -x "$REPO_DIR/.venv/bin/python" ]]; then
    candidates+=("$REPO_DIR/.venv/bin/python")
  fi
  candidates+=("python" "python3")

  local candidate
  for candidate in "${candidates[@]}"; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -m uvicorn --version >/dev/null 2>&1; then
      echo "$candidate"
      return 0
    fi
  done

  echo "Unable to find a Python interpreter with uvicorn installed" >&2
  return 1
}

PYTHON_BIN="$(resolve_python_bin)"

find_pids() {
  ps -ef | awk -v app="$APP_MODULE" -v host="$HOST" -v port="$PORT" '
    $0 ~ /python -m uvicorn/ && $0 ~ app && $0 ~ "--host " host && $0 ~ "--port " port && $0 !~ /awk/ {print $2}
  '
}

stop_existing() {
  local pids
  pids="$(find_pids)"

  if [[ -z "$pids" ]]; then
    echo "No running service found on ${HOST}:${PORT}"
    return 0
  fi

  echo "Stopping existing service PID(s): ${pids//$'\n'/, }"
  while IFS= read -r pid; do
    [[ -n "$pid" ]] && kill "$pid"
  done <<< "$pids"

  sleep 1

  local remaining
  remaining="$(find_pids)"
  if [[ -n "$remaining" ]]; then
    echo "Force killing PID(s): ${remaining//$'\n'/, }"
    while IFS= read -r pid; do
      [[ -n "$pid" ]] && kill -9 "$pid"
    done <<< "$remaining"
  fi
}

start_service() {
  mkdir -p "$(dirname "$LOG_FILE")"

  local command=("$PYTHON_BIN" -m uvicorn "$APP_MODULE" --host "$HOST" --port "$PORT")
  echo "Starting service with: ${command[*]}"

  local new_pid
  new_pid="$({
    cd "$REPO_DIR"
    setsid "${command[@]}" </dev/null >>"$LOG_FILE" 2>&1 &
    echo $!
  })"

  echo "$new_pid" > "$PID_FILE"
  echo "Started PID: $new_pid"
}

check_health() {
  local attempts=15

  for ((i=1; i<=attempts; i++)); do
    if health="$(curl -fsS "$HEALTH_URL" 2>/dev/null)"; then
      echo "Health check passed: $health"
      return 0
    fi
    sleep 1
  done

  echo "Health check failed: $HEALTH_URL"
  echo "Last log lines:"
  tail -n 20 "$LOG_FILE" || true
  return 1
}

main() {
  stop_existing
  start_service
  check_health
  echo "Log file: $LOG_FILE"
  echo "PID file: $PID_FILE"
}

main "$@"
