#!/usr/bin/env bash
set -euo pipefail

archive=${1:?Missing archive path}
# The smoke job needs the Compose tags as well as the tags used for publishing.
docker image save database-api:ci astalavista-ci-database-api:latest \
  database:ci astalavista-database:local client:ci | gzip -1 > "$archive"
