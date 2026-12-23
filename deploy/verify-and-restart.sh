#!/usr/bin/env bash
set -euo pipefail

cd /opt/gree-ac-control

CHECK_ONLY=0
if [[ "${1:-}" == "--check-only" ]]; then
  CHECK_ONLY=1
fi

TMP_DATA_DIR="$(mktemp -d /tmp/gree-verify-data.XXXXXX)"
trap 'rm -rf "$TMP_DATA_DIR"' EXIT

echo "[1/4] Python syntax check..."
.venv/bin/python -B -c '
import pathlib, sys
for root in ("app", "tests"):
    for path in sorted(pathlib.Path(root).rglob("*.py")):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
'

echo "[2/4] JavaScript syntax check..."
for js in app/static/*.js; do
  node --check "$js"
done

echo "[3/4] Python unit tests (isolated GREE_DATA_DIR)..."
GREE_DATA_DIR="$TMP_DATA_DIR" .venv/bin/python -m unittest discover -s tests -t . -p 'test_*.py'

echo "[4/4] Node UI/safety tests..."
for test_file in tests/*.cjs; do
  echo "  -> $test_file"
  node "$test_file"
done

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  echo "ALL_CHECKS_PASSED (check-only mode, service not restarted)"
  exit 0
fi

echo "[5/5] Restarting gree-ac-control and verifying /health..."
systemctl restart gree-ac-control

for i in $(seq 1 15); do
  if systemctl is-active --quiet gree-ac-control && curl --fail --silent --show-error http://127.0.0.1:8765/health; then
    echo ""
    echo "SERVICE_HEALTHY"
    exit 0
  fi
  sleep 1
done

echo "ERROR: gree-ac-control failed health check after restart" >&2
systemctl status gree-ac-control --no-pager >&2 || true
exit 1
