#!/usr/bin/env bash
set -euo pipefail

target=${1:?Missing target branch}
source=${2:?Missing source branch}
case "$target:$source" in
  main:release/?*|main:hotfix/?*) ;;
  develop:feature/?*|develop:release/?*|develop:hotfix/?*) ;;
  *)
    echo 'Use feature/*, release/* or hotfix/* for develop, and release/* or hotfix/* for main.' >&2
    exit 1
    ;;
esac
