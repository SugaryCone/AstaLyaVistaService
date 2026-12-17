#!/usr/bin/env bash
set -euo pipefail

# Ignore connection settings inherited from the runner.
export DATABASE_URL= API_PORT= CLIENT_BOT_TOKEN= CLIENT_BOT_PROXY=
docker compose --project-name astalavista-ci up --detach --no-build database-api

# With Docker-in-Docker the runner's localhost is separate from the Docker host.
docker run --rm -i --network astalavista-ci_default \
  astalavista-tests:local python - http://database-api:8000 <<'PY'
import json
import sys
import time
from urllib.request import urlopen

deadline = time.monotonic() + 90
while True:
    try:
        with urlopen(f"{sys.argv[1]}/health", timeout=5) as response:
            health = json.load(response)
        break
    except OSError:
        if time.monotonic() >= deadline:
            raise
        time.sleep(2)

assert health == {"status": "ok", "storage": "postgresql"}, health
PY
