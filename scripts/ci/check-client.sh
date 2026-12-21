#!/usr/bin/env bash
set -euo pipefail

docker run --rm -i --network astalavista-ci_default \
  -e CLIENT_API_URL=http://database-api:8000 client:ci python - < tests/client/check_bot.py
