#!/usr/bin/env bash
set -euo pipefail

docker run --rm -i --network astalavista-ci_default \
  -e CLIENT_API_URL=http://database-api:8000 client:ci python - <<'PY'
import asyncio
import main

async def check():
    try:
        await main.api.get_stages()
    finally:
        await main.api.close_api_session()

asyncio.run(check())
PY
