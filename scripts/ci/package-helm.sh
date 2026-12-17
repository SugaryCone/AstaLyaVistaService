#!/usr/bin/env bash
set -euo pipefail

mkdir -p "$RUNNER_TEMP/helm-bundle/values"
helm package deploy/helm/service --destination "$RUNNER_TEMP/helm-bundle"
cp deploy/helm/values/*.yaml "$RUNNER_TEMP/helm-bundle/values/"
tar -czf "$RUNNER_TEMP/helm-bundle.tgz" -C "$RUNNER_TEMP/helm-bundle" .
