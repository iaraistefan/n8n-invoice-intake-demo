#!/usr/bin/env bash
# Imports the workflow into a throwaway n8n, publishes it, starts n8n and the mock LLM, runs the tests.
# Used by CI and locally:  bash scripts/ci.sh
set -euo pipefail
cd "$(dirname "$0")/.."

N8N_VERSION="2.35.7"
N8N_BIN="${N8N_BIN:-npx --yes n8n@${N8N_VERSION}}"

export N8N_USER_FOLDER="${N8N_USER_FOLDER:-$(mktemp -d)}"
export N8N_DIAGNOSTICS_ENABLED=false
export N8N_VERSION_NOTIFICATIONS_ENABLED=false
export N8N_PERSONALIZATION_ENABLED=false
export N8N_PORT=5678
export N8N_LISTEN_ADDRESS="${N8N_LISTEN_ADDRESS:-127.0.0.1}"
export NO_PROXY="127.0.0.1,localhost"
export no_proxy="$NO_PROXY"

$N8N_BIN import:workflow --input=workflow/invoice-intake.json
$N8N_BIN publish:workflow --id=invoiceIntakeDemo1

python3 tests/mock_llm.py &
MOCK_PID=$!
$N8N_BIN start >"$N8N_USER_FOLDER/n8n.log" 2>&1 &
N8N_PID=$!
trap 'kill "$N8N_PID" "$MOCK_PID" 2>/dev/null || true' EXIT

# /healthz answers 200 as soon as the port is open, before database migrations. Readiness waits for them.
ready=0
for _ in $(seq 1 120); do
  if curl --noproxy '*' -fsS "http://127.0.0.1:${N8N_PORT}/healthz/readiness" >/dev/null 2>&1; then
    ready=1
    break
  fi
  if ! kill -0 "$N8N_PID" 2>/dev/null; then
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  echo "n8n did not become ready; last log lines:" >&2
  tail -n 20 "$N8N_USER_FOLDER/n8n.log" >&2 || true
  exit 1
fi

# The tests wait for the webhook itself before they start (see setUpModule), so there is no sleep here.
python3 -m unittest discover -s tests -p 'test_*.py'
