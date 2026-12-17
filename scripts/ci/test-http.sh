#!/usr/bin/env bash
set -euo pipefail

docker run --rm --network astalavista-ci_default \
  --volume "$PWD/.test-results:/app/.test-results" \
  astalavista-tests:local python -m pytest tests/smoke \
  --smoke-url=http://database-api:8000 \
  --junitxml=.test-results/smoke.xml
