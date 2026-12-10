#!/usr/bin/env bash
set -euo pipefail
network="luxe-smoke-$$"
database="luxe-db-$$"
application="luxe-app-$$"
image="luxe-smoke:local"
cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    docker logs "$application" || true
    docker logs "$database" || true
  fi
  docker rm -f "$application" "$database" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  exit "$status"
}
trap cleanup EXIT
docker build -t "$image" .
docker run --rm --entrypoint sh "$image" -c \
  'test "$(id -u)" = 10001 && test ! -e /app/.git && test ! -e /app/tests && test -z "$(find /app -name ".env*")"'
docker network create "$network" >/dev/null
docker run -d --name "$database" --network "$network" mongo:7 >/dev/null
ready=false
for attempt in {1..30}; do
  if docker exec "$database" mongosh --quiet --eval 'db.adminCommand({ping:1})' >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done
[ "$ready" = true ]
docker run -d --name "$application" --network "$network" -p 127.0.0.1::8000 \
  -e MONGO_URI="mongodb://$database:27017" -e MONGO_DATABASE=luxe_container_smoke \
  -e GROQ_API_KEY=offline-test-placeholder -e LOGFIRE_IGNORE_NO_CONFIG=1 "$image" >/dev/null
port=$(docker port "$application" 8000/tcp | sed 's/.*://')
python3 scripts/smoke_http.py "http://127.0.0.1:$port"
# Readiness must fail without the database while process liveness stays healthy.
docker stop "$database" >/dev/null
python3 - "$port" <<'PY'
import json
import sys
from urllib.error import HTTPError
from urllib.request import urlopen
base = 'http://127.0.0.1:' + sys.argv[1]
try:
    urlopen(base + '/readyz', timeout=10)
except HTTPError as response:
    assert response.code == 503
    assert json.load(response) == {'status': 'unavailable'}
else:
    raise AssertionError('Database outage must fail readiness')
with urlopen(base + '/healthz', timeout=3) as response:
    assert response.status == 200
print('Database outage readiness and independent liveness passed')
PY
