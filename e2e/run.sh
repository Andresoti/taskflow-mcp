#!/usr/bin/env bash
# Start an isolated TaskFlow stack, run e2e/smoke.py against it, then remove
# everything the test created. taskflow-api itself is only read, never changed.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
TASKFLOW_API_DIR="${TASKFLOW_API_DIR:-$REPO/../taskflow-api}"
PROJECT=taskflow-mcp-test
IMAGE=taskflow-mcp-test-api:local

# Test-only values, kept in this shell. --env-file /dev/null stops compose from
# reading taskflow-api/.env, so nothing comes from the personal setup.
export POSTGRES_USER=mcp_test POSTGRES_DB=mcp_test
export POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
export JWT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export API_PORT=8001 POSTGRES_PORT=5433

compose() {
  docker compose -p "$PROJECT" --env-file /dev/null \
    -f "$TASKFLOW_API_DIR/docker-compose.yml" -f "$REPO/e2e/compose.override.yml" "$@"
}

cleanup() {
  echo "== Cleanup: removing only the $PROJECT stack, its volume and $IMAGE"
  compose down -v --remove-orphans
  docker image rm "$IMAGE" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== Starting $PROJECT (API on 127.0.0.1:$API_PORT, Postgres on 127.0.0.1:$POSTGRES_PORT)"
compose up -d --build --wait api
curl -fsS "http://127.0.0.1:$API_PORT/health"; echo

echo "== Running the MCP server against the live API"
E2E_API_URL="http://127.0.0.1:$API_PORT" uv --directory "$REPO" run python e2e/smoke.py

trap - EXIT
cleanup

echo "== API stopped: checking the unreachable-API error"
E2E_API_URL="http://127.0.0.1:$API_PORT" uv --directory "$REPO" run python e2e/smoke.py --api-down
