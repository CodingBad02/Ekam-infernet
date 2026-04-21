#!/usr/bin/env bash
# Boot 2 workers + 1 API on localhost, with mDNS, to prove M3 routing.
# Uses two different small MLX models so we can verify model-based routing.
#
# Usage:
#   ./scripts/local_two_workers.sh up
#   ./scripts/local_two_workers.sh down
#   ./scripts/local_two_workers.sh logs

set -euo pipefail

MODEL_A="${MODEL_A:-mlx-community/Llama-3.2-1B-Instruct-4bit}"
MODEL_B="${MODEL_B:-mlx-community/Qwen2.5-0.5B-Instruct-4bit}"
WORKER_A_PORT="${WORKER_A_PORT:-50051}"
WORKER_B_PORT="${WORKER_B_PORT:-50052}"
API_PORT="${API_PORT:-8080}"
RUN_DIR="${RUN_DIR:-.run}"

mkdir -p "${RUN_DIR}"

cmd="${1:-up}"

case "$cmd" in
  up)
    echo "starting worker A (${MODEL_A}) on :${WORKER_A_PORT}..."
    uv run python -m infernet.node \
      --model "${MODEL_A}" --port "${WORKER_A_PORT}" \
      --node-id "worker-a" \
      > "${RUN_DIR}/worker-a.log" 2>&1 &
    echo $! > "${RUN_DIR}/worker-a.pid"

    echo "starting worker B (${MODEL_B}) on :${WORKER_B_PORT}..."
    uv run python -m infernet.node \
      --model "${MODEL_B}" --port "${WORKER_B_PORT}" \
      --node-id "worker-b" \
      > "${RUN_DIR}/worker-b.log" 2>&1 &
    echo $! > "${RUN_DIR}/worker-b.pid"

    echo "starting api on :${API_PORT} (mDNS discovery)..."
    uv run python -m infernet.api --port "${API_PORT}" \
      > "${RUN_DIR}/api.log" 2>&1 &
    echo $! > "${RUN_DIR}/api.pid"

    echo "worker-a pid: $(cat "${RUN_DIR}/worker-a.pid")"
    echo "worker-b pid: $(cat "${RUN_DIR}/worker-b.pid")"
    echo "api      pid: $(cat "${RUN_DIR}/api.pid")"
    echo "logs: ${RUN_DIR}/worker-a.log, ${RUN_DIR}/worker-b.log, ${RUN_DIR}/api.log"
    ;;

  down)
    for name in api worker-a worker-b; do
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
    tail -F "${RUN_DIR}/worker-a.log" "${RUN_DIR}/worker-b.log" "${RUN_DIR}/api.log"
    ;;

  *)
    echo "usage: $0 {up|down|logs}"
    exit 2
    ;;
esac
