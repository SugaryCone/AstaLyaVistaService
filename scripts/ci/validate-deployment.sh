#!/usr/bin/env bash
set -euo pipefail

repository=${1:?Missing registry repository}
: "${DEPLOY_HOST:?Set DEPLOY_HOST}" "${DEPLOY_USER:?Set DEPLOY_USER}"

check_image() {
  local component=$1 reference=$2
  if [[ "${reference%@*}" != "${repository,,}/$component" || ! "${reference##*@}" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo "Invalid image reference for $component" >&2
    exit 1
  fi
}

check_image database "$DATABASE_IMAGE"
check_image database-api "$DATABASE_API_IMAGE"
check_image client "$CLIENT_IMAGE"
if [[ -n ${DEPLOY_IMAGE_PULL_SECRET:-} && ! "$DEPLOY_IMAGE_PULL_SECRET" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ ]]; then
  echo 'DEPLOY_IMAGE_PULL_SECRET must be a Kubernetes Secret name.' >&2
  exit 1
fi
