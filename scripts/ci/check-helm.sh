#!/usr/bin/env bash
set -euo pipefail

bash -n scripts/ci/deploy-helm.sh
bash -n database/migrate.sh

for component in database database-api client; do
  values="deploy/helm/values/$component.yaml"
  helm lint --strict deploy/helm/service -f "$values"
  helm template "$component" deploy/helm/service -f "$values" > /dev/null
done
