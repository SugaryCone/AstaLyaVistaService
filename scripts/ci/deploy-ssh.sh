#!/usr/bin/env bash
set -euo pipefail

exec ssh -T -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=15 \
  -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$RUNNER_TEMP/deploy-known-hosts" \
  -i "$RUNNER_TEMP/deploy-key" -p "${DEPLOY_PORT:-22}" -l "$DEPLOY_USER" \
  -- "$DEPLOY_HOST" "${1:?Pass a remote command}"
