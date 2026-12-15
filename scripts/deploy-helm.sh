#!/usr/bin/env bash
set -euo pipefail

release=${1:?Pass database, database-api or client}
image_reference=${2:?Pass the image reference}
case "$release" in
  database|database-api|client) ;;
  *) echo "Unsupported release: $release" >&2; exit 1 ;;
esac

remote_script=$(cat <<'DEPLOY'
set -euo pipefail
bundle=$(mktemp -d)
trap 'rm -rf "$bundle"' EXIT
tar -xzf - -C "$bundle"
release=$1

# Database changes cannot be undone by Helm rollback.
case "$release" in
  database) helm_options=(--wait --timeout 6m) ;;
  database-api|client) helm_options=(--atomic --timeout 4m) ;;
  *) echo "Unsupported release: $release" >&2; exit 1 ;;
esac

values=(-f "$bundle/values/$release.yaml")
if [[ -f "$HOME/.config/astalavista/$release-values.yaml" ]]; then
  values+=(-f "$HOME/.config/astalavista/$release-values.yaml")
fi

helm upgrade --install "$release" "$bundle"/service-*.tgz \
  --kube-context astalavista --namespace astalavista \
  "${values[@]}" \
  --set-string "image.reference=$2" \
  --set-string "image.pullSecret=$3" \
  "${helm_options[@]}" --history-max 10
DEPLOY
)
printf -v remote_command 'bash -c %q -- %q %q %q' \
  "$remote_script" "$release" "$image_reference" "$IMAGE_PULL_SECRET"
ssh -T -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=15 \
  -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$RUNNER_TEMP/deploy-known-hosts" \
  -i "$RUNNER_TEMP/deploy-key" -p "$DEPLOY_PORT" -l "$DEPLOY_USER" \
  -- "$DEPLOY_HOST" "$remote_command" < "$RUNNER_TEMP/helm-bundle.tgz"
