#!/usr/bin/env bash
# Runs the tests.  bash ops/run_tests.sh [py|worker|ui]   (default: py and ui)
#   py      cctv.py with fake cameras and a fake Drive (needs ffmpeg)
#   worker  person detection; PY=<python that has numpy and opencv> (default: /opt/phonenvr/venv/bin/python)
#   ui      web interface on mock/server.py (needs: npm ci && npx playwright install chromium); port: MOCK_PORT
set -u
cd "$(dirname "$0")/.."
WHAT=${1:-all}
export MOCK_PORT=${MOCK_PORT:-8765}
fail=0

report() { # name, exit code, output
  local p f; p=$(grep -c '^PASS' <<<"$3"); f=$(grep -c '^FAIL' <<<"$3")
  echo "$1: $p PASS, $f FAIL (exit $2)"
  if [ "$f" -gt 0 ] || [ "$p" -eq 0 ] || [ "$2" -ne 0 ]; then
    fail=1
    local why; why=$(grep -E '^FAIL|^Traceback|^[A-Za-z.]*Error|waiting for locator' <<<"$3" | head -8)
    echo "${why:=$(tail -n 5 <<<"$3")}"
    # on GitHub: show the reason on the pull request
    if [ -n "${GITHUB_ACTIONS:-}" ]; then echo "::error title=$1 ($p PASS, $f FAIL, exit $2)::$(sed 's/%/%25/g' <<<"$why" | awk '{printf "%s%%0A", $0}')"; fi
  fi
}

if [ "$WHAT" = all ] || [ "$WHAT" = py ]; then
  for t in tests/test_*.py; do
    case "$t" in *worker*|*livedet*) continue ;; esac
    r=$(timeout 240 python3 "$t" src/cctv.py 2>&1); report "$t" $? "$r"
  done
fi

if [ "$WHAT" = worker ]; then
  PY=${PY:-/opt/phonenvr/venv/bin/python}
  for t in tests/test_worker*.py; do r=$(timeout 240 "$PY" "$t" src/worker.py 2>&1); report "$t" $? "$r"; done
  r=$(timeout 240 "$PY" tests/test_livedet.py src/livedet.py 2>&1); report tests/test_livedet.py $? "$r"
fi

if [ "$WHAT" = all ] || [ "$WHAT" = ui ]; then
  [ -d node_modules/playwright ] || { echo "Playwright is missing: npm ci && npx playwright install --with-deps chromium"; exit 1; }
  OUT=$(mktemp -d)
  python3 mock/server.py src/index.html >"$OUT/mock.log" 2>&1 &
  MOCK=$!
  trap 'kill $MOCK 2>/dev/null' EXIT
  for _ in $(seq 20); do curl -s -o /dev/null "http://127.0.0.1:$MOCK_PORT/" && break; sleep 0.5; done
  for t in mock/ui_test4.js tests/ui_*.js; do
    curl -s "http://127.0.0.1:$MOCK_PORT/_clear" >/dev/null
    r=$(timeout 400 node "$t" "$OUT/shots" 2>&1); report "$t" $? "$r"
  done
  echo "Screenshots: $OUT/shots"
fi

[ $fail = 0 ] && echo "ALL PASSED" || { echo "SOME TESTS FAILED"; exit 1; }
