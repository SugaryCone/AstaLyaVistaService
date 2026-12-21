#!/usr/bin/env bash
set -euo pipefail

: "${RUNNER_TEMP:?Set RUNNER_TEMP}" "${DEPLOY_SSH_KEY:?Set DEPLOY_SSH_KEY}" "${DEPLOY_KNOWN_HOSTS:?Set DEPLOY_KNOWN_HOSTS}"
umask 077

# GitLab provides file paths for File variables. GitHub provides the contents.
write_secret() {
  if [[ -f "$1" ]]; then
    cat "$1" > "$2"
  else
    printf '%s\n' "$1" > "$2"
  fi
}

write_secret "$DEPLOY_SSH_KEY" "$RUNNER_TEMP/deploy-key"
write_secret "$DEPLOY_KNOWN_HOSTS" "$RUNNER_TEMP/deploy-known-hosts"
