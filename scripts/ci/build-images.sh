#!/usr/bin/env bash
set -euo pipefail

repository=${1:?Missing repository URL}
revision=${2:?Missing commit SHA}

labels=(
  --label "org.opencontainers.image.source=$repository"
  --label "org.opencontainers.image.revision=$revision"
)
docker build "${labels[@]}" --tag database-api:ci --tag astalavista-ci-database-api database-api
docker build "${labels[@]}" --tag database:ci --tag astalavista-database:local database
docker build "${labels[@]}" --tag client:ci client
