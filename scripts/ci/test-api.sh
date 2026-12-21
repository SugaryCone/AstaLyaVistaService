#!/usr/bin/env bash
set -euo pipefail

docker compose --file compose.test.yaml --project-name astalavista-ci-tests \
  up --build --abort-on-container-exit --exit-code-from tests tests
