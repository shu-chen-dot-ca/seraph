#!/usr/bin/env bash
# Runs the code in this folder as you edit it, on this computer's data (~/seraph/data) and VMs: the backend restarts on
# every save, and Vite updates the page (http://localhost:5173) as you edit. Ctrl+C stops it. Since this code isn't a
# release, your data is copied to ~/seraph/backups first. DATA_DIR and BACKEND_PORT in the environment run it on other
# data or another port (Fix all runs it on a copy with DATA_DIR=data).
cd "$(dirname "$0")"
set -m

DATA="${DATA_DIR:-$HOME/seraph/data}"
if [[ -d "$DATA" && "$DATA" == /* ]]; then
    BACKUPS="$(dirname "$DATA")/backups"
    mkdir -p "$BACKUPS"
    cp -a "$DATA" "$BACKUPS/$(date +%Y-%m-%d-%H%M%S)-run"
    # The last 10 copies stay.
    ls -1d "$BACKUPS"/*-run | head -n -10 | xargs -r rm -rf
fi

# Close the last run if it is still on the backend port or vite's 5173, so this run can take them.
# Only processes started from this folder: anything else on those ports is left alone.
PORT="${BACKEND_PORT:-8001}"
LAST=""
for PID in $(lsof -t -iTCP:"$PORT" -iTCP:5173 -sTCP:LISTEN); do
    if [[ "$(readlink /proc/"$PID"/cwd)" == "$PWD"* ]]; then
        LAST="$LAST $PID"
    fi
done
if [[ -n "$LAST" ]]; then
    echo "Closing the last run, still on its ports:$LAST"
    kill $LAST 2>/dev/null
    sleep 2
    kill -9 $LAST 2>/dev/null
fi

(cd frontend && npm install --no-audit --no-fund)

uv run serve &
BACKEND=$!
(cd frontend && npm run dev) &
FRONTEND=$!

trap 'kill -- -$BACKEND -$FRONTEND 2>/dev/null' EXIT
trap 'exit' INT TERM

wait -n
