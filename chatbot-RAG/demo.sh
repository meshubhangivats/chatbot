#!/usr/bin/env bash
# Start two copies of the app for the demo. Ctrl+C stops both.
#   http://localhost:8502  protected
#   http://localhost:8503  unprotected (DEFENSES=off)
# Both work on temporary copies, so demo uploads never touch documents/.
set -euo pipefail
cd "$(dirname "$0")"

for port in 8000 8001 8502 8503; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
        echo "Port $port is already in use. Stop that program first." >&2
        exit 1
    fi
done

tmp=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null || true; wait || true; rm -rf "$tmp"' EXIT
trap 'exit 0' INT TERM

start() {  # name, DEFENSES, API port, web page port
    cp -r documents "$tmp/$1"
    DEFENSES=$2 DOCUMENTS_DIR="$tmp/$1" CHROMA_DIR="$tmp/$1-chroma" \
        .venv/bin/python -m uvicorn backend.main:app --port "$3" --log-level warning &
    BACKEND_URL="http://localhost:$3" \
        .venv/bin/python -m streamlit run frontend/app.py --server.port "$4" --server.headless true \
        > /dev/null &
}
start protected on 8000 8502
start unprotected off 8001 8503

for port in 8000 8001 8502 8503; do
    until (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do
        [ "$(jobs -pr | wc -l)" -eq 4 ] || { echo "Something failed to start." >&2; exit 1; }
        sleep 0.5
    done
done
echo "Ready. Protected: http://localhost:8502   Unprotected: http://localhost:8503"
wait
