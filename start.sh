#!/usr/bin/env bash
# Starts the VitaGuard backend AND dashboard with one command (no Docker needed).
#
#   cd ~/Desktop/vitagaurd-main
#   bash start.sh
#
# First run: creates the Python environment and installs everything (a few minutes).
# Press Ctrl+C to stop both.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"

say()  { printf "\033[1;32m==>\033[0m %s\n" "$*"; }
fail() { printf "\033[1;31mERROR:\033[0m %s\n" "$*" >&2; exit 1; }

# ---------------------------------------------------------------- Python
find_python() {
  for p in python3.12 python3.11 python3.10 python3; do
    if command -v "$p" >/dev/null 2>&1 &&
       "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      command -v "$p"; return
    fi
  done
}

VENV=""
for v in backend/venv backend/.venv; do
  if [ -x "$v/bin/python" ] &&
     "$v/bin/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    VENV="$v"; break
  fi
done
if [ -z "$VENV" ]; then
  PY="$(find_python)"
  [ -n "$PY" ] || fail "Python 3.10+ not found. Install it with: brew install python@3.12"
  say "Creating Python environment (backend/venv) with $PY"
  "$PY" -m venv backend/venv
  VENV="backend/venv"
fi
PYTHON="$ROOT/$VENV/bin/python"     # used directly, so conda / (base) doesn't matter

# Install backend packages only when requirements.txt changed
REQ_HASH="$(cksum backend/requirements.txt | cut -d' ' -f1)"
if [ "$(cat "$VENV/.vitaguard-req" 2>/dev/null || true)" != "$REQ_HASH" ]; then
  say "Installing backend packages"
  "$PYTHON" -m pip install --quiet --upgrade pip
  "$PYTHON" -m pip install --quiet -r backend/requirements.txt
  echo "$REQ_HASH" > "$VENV/.vitaguard-req"
fi

# ---------------------------------------------------------------- Node
command -v npm >/dev/null 2>&1 || fail "Node.js not found. Install it with: brew install node"
[ -f frontend/.env ] || cp frontend/.env.example frontend/.env
[ -f backend/.env ] || { cp backend/.env.example backend/.env; say "Created backend/.env — add your Gmail settings there for email alerts"; }
if [ ! -d frontend/node_modules ] || [ frontend/package-lock.json -nt frontend/node_modules ]; then
  say "Installing dashboard packages"
  (cd frontend && npm install --silent)
fi

# ---------------------------------------------------------------- Ports
port_busy() { lsof -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
port_busy 8000 && fail "Port 8000 is already in use — is the backend already running in another window? Stop it first (Ctrl+C there)."
DASH_PORT=3000
while port_busy "$DASH_PORT"; do DASH_PORT=$((DASH_PORT + 1)); done

# ---------------------------------------------------------------- Run
PIDS=()
cleanup() {
  echo; say "Stopping VitaGuard"
  for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

say "Starting backend on http://localhost:8000"
(cd backend && exec "$PYTHON" -m uvicorn main:app --host 0.0.0.0 --port 8000) &
PIDS+=($!)

for _ in $(seq 1 60); do
  curl -fs http://localhost:8000/api/health >/dev/null 2>&1 && break
  sleep 0.5
done
curl -fs http://localhost:8000/api/health >/dev/null 2>&1 || fail "Backend did not start — see the error above."

say "Starting dashboard on http://localhost:$DASH_PORT"
(cd frontend && exec npx vite --host 0.0.0.0 --port "$DASH_PORT" --strictPort) &
PIDS+=($!)
sleep 3

IP="$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}' || true)"
echo
say "VitaGuard is running"
echo "    Dashboard : http://localhost:$DASH_PORT"
[ -n "$IP" ] && echo "    ESP32 URL : http://$IP:8000/api/hardware/ingest"
echo "    Stop      : press Ctrl+C"
echo
command -v open >/dev/null 2>&1 && open "http://localhost:$DASH_PORT" || true

wait
