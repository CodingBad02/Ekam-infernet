#!/usr/bin/env bash
# Launch infernet worker + API as background processes for dev.
#
# Usage:
#   ./scripts/dev_launch.sh up      # start both
#   ./scripts/dev_launch.sh down    # stop both
#   ./scripts/dev_launch.sh logs    # tail both log files
#
# Model defaults to mlx-community/Llama-3.2-1B-Instruct-4bit. Override with MODEL=...

set -euo pipefail

MODEL="${MODEL:-mlx-community/Llama-3.2-1B-Instruct-4bit}"
WORKER_PORT="${WORKER_PORT:-50051}"
API_PORT="${API_PORT:-8080}"
RUN_DIR="${RUN_DIR:-.run}"

mkdir -p "${RUN_DIR}"

cmd="${1:-up}"

case "$cmd" in
  up)
    if [[ -f "${RUN_DIR}/worker.pid" ]] && kill -0 "$(cat "${RUN_DIR}/worker.pid")" 2>/dev/null; then
      echo "worker already running (pid $(cat "${RUN_DIR}/worker.pid")). run 'down' first."
      exit 1
    fi
    echo "starting worker on :${WORKER_PORT} (model=${MODEL})..."
    uv run python -m infernet.node --model "${MODEL}" --port "${WORKER_PORT}" \
      > "${RUN_DIR}/worker.log" 2>&1 &
    echo $! > "${RUN_DIR}/worker.pid"

    echo "starting api on :${API_PORT} (worker=127.0.0.1:${WORKER_PORT})..."
    uv run python -m infernet.api --port "${API_PORT}" \
      --worker-addr "127.0.0.1:${WORKER_PORT}" \
      > "${RUN_DIR}/api.log" 2>&1 &
    echo $! > "${RUN_DIR}/api.pid"

    echo "worker pid: $(cat "${RUN_DIR}/worker.pid")"
    echo "api    pid: $(cat "${RUN_DIR}/api.pid")"
    echo "logs: ${RUN_DIR}/worker.log, ${RUN_DIR}/api.log"
    ;;

  down)
    for name in api worker; do
      pidfile="${RUN_DIR}/${name}.pid"
      if [[ -f "$pidfile" ]]; then
        pid=$(cat "$pidfile")
        if kill -0 "$pid" 2>/dev/null; then
          echo "stopping ${name} (pid ${pid})"
          kill "$pid" || true
        fi
        rm -f "$pidfile"
      fi
    done
    ;;

  logs)
    tail -F "${RUN_DIR}/worker.log" "${RUN_DIR}/api.log"
    ;;

  *)
    echo "usage: $0 {up|down|logs}"
    exit 2
    ;;
esac
