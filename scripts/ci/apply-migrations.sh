#!/usr/bin/env bash
set -euo pipefail

timeout 300 bash "$(dirname "$0")/deploy-ssh.sh" \
  'minikube -p astalavista kubectl -- -n astalavista exec database-0 -c postgres -- bash /usr/local/bin/migrate-database'
