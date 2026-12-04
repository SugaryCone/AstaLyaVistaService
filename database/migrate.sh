#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

check_names=false
if [[ ${1:-} == --check-names ]]; then
  check_names=true
  shift
fi

cd -- "${1:-/opt/database/migrations}"
shopt -s nullglob nocaseglob dotglob
files=(*.sql)
if (( ${#files[@]} == 0 )); then
  echo 'No SQL migrations found.' >&2
  exit 1
fi
mapfile -t files < <(printf '%s\n' "${files[@]}" | sort -n)

declare -A names_by_version=()
for file in "${files[@]}"; do
  if [[ ! "$file" =~ ^([0-9]+)(_[a-z0-9_]+)?\.sql$ ]]; then
    echo "Invalid migration name: $file (expected 01.sql or 02_description.sql)." >&2
    exit 1
  fi
  version=${BASH_REMATCH[1]}
  version=${version#"${version%%[!0]*}"}
  version=${version:-0}
  if (( ${#version} > 10 )) || { (( ${#version} == 10 )) && [[ $version > 2147483647 ]]; }; then
    echo "Migration version is outside the PostgreSQL INTEGER range: $file." >&2
    exit 1
  fi
  if [[ -n ${names_by_version[$version]:-} ]]; then
    echo "Duplicate migration version $version: ${names_by_version[$version]} and $file." >&2
    exit 1
  fi
  names_by_version[$version]=$file
done

if [[ $check_names == true ]]; then
  printf 'Validated %s migration names.\n' "${#files[@]}"
  exit 0
fi

# Use the existing PostgreSQL credentials; PGHOST defaults to the local DB Pod.
export PGHOST=${PGHOST:-127.0.0.1}
export PGUSER=${PGUSER:-${POSTGRES_USER:?Set POSTGRES_USER}}
export PGDATABASE=${PGDATABASE:-${POSTGRES_DB:?Set POSTGRES_DB}}
export PGPASSWORD=${PGPASSWORD:-${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD}}
export PGCONNECT_TIMEOUT=${PGCONNECT_TIMEOUT:-10}

plan=$(mktemp)
trap 'rm -f "$plan"' EXIT
cat > "$plan" <<'SQL'
SET search_path = public;
-- One session owns the lock across all migration transactions.
SELECT pg_advisory_lock(174923, 1);
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
SQL

for file in "${files[@]}"; do
  version=${file%%[._]*}
  version=${version#"${version%%[!0]*}"}
  version=${version:-0}
  # Git checkouts on Windows and Linux must produce the same checksum.
  checksum=$(sed 's/\r$//' "$file" | sha256sum)
  checksum=${checksum%% *}
  cat >> "$plan" <<SQL
BEGIN;
SELECT EXISTS (SELECT 1 FROM public.schema_migrations WHERE version = $version) AS applied \gset
\if :applied
  SELECT name = '$file' AND checksum = '$checksum' AS unchanged
  FROM public.schema_migrations WHERE version = $version \gset
  \if :unchanged
    \echo Already applied: $file
  \else
    DO \$\$ BEGIN RAISE EXCEPTION 'Applied migration was changed: $file'; END \$\$;
  \endif
\else
  DO \$\$ BEGIN
    IF EXISTS (SELECT 1 FROM public.schema_migrations WHERE version >= $version) THEN
      RAISE EXCEPTION 'Migration is out of order: $file';
    END IF;
  END \$\$;
  \echo Applying: $file
  \i $file
  INSERT INTO public.schema_migrations (version, name, checksum)
  VALUES ($version, '$file', '$checksum');
\endif
COMMIT;
SQL
done

# SQL changes and their journal entry commit together. Errors close the session,
# rolling back the active migration and releasing the advisory lock.
psql --no-psqlrc --no-password --set=ON_ERROR_STOP=1 --file="$plan"
