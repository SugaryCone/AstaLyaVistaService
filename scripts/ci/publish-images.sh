#!/usr/bin/env bash
set -euo pipefail

repository=${1:?Missing registry repository}
revision=${2:?Missing commit SHA}
outputs=${3:?Missing output file}
push_log=$(mktemp)
trap 'rm -f "$push_log"' EXIT

for component in database-api database client; do
  image="${repository,,}/$component"
  tag="$image:sha-$revision"
  docker image tag "$component:ci" "$tag"
  docker image push "$tag" | tee "$push_log"
  digest=$(awk '$2 == "digest:" { print $3 }' "$push_log")
  if [[ ! "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo "Missing or invalid digest for $tag" >&2
    exit 1
  fi
  key=${component//-/_}
  printf '%s_IMAGE=%s@%s\n' "${key^^}" "$image" "$digest" >> "$outputs"
  if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then
    printf 'Published `%s@%s`\n' "$image" "$digest" >> "$GITHUB_STEP_SUMMARY"
  fi
done
