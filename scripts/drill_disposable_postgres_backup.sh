#!/usr/bin/env bash
# CI-ONLY synthetic PostgreSQL 16 backup/restore exercise.
# Never accepts external connection strings, container names, or backup paths.
set -Eeuo pipefail
umask 077

if [[ "${GITHUB_ACTIONS:-}" != "true" ||
      "${EVIDENCEOS_DRILL_CONFIRM:-}" != "isolated-synthetic-only" ]]; then
  echo "Refusing: disposable PostgreSQL drill is restricted to explicitly opted-in CI." >&2
  exit 2
fi
if [[ -n "${EVIDENCEOS_DATABASE_URL:-}" || -n "${DATABASE_URL:-}" ||
      -n "${PGHOST:-}" || -n "${PGDATABASE:-}" ]]; then
  echo "Refusing: an external PostgreSQL connection setting is present." >&2
  exit 2
fi
for binary in docker openssl gpg python3; do
  command -v "$binary" >/dev/null || { echo "Missing drill dependency." >&2; exit 2; }
done
drill_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/backup_drill"
fixtures_sql="$drill_dir/synthetic_fixtures.sql"
manifest_sql="$drill_dir/integrity_manifest.sql"
[[ -f "$fixtures_sql" && -f "$manifest_sql" ]] || {
  echo "Drill fixture or manifest SQL is missing." >&2; exit 2;
}
docker image inspect evidenceos-api:ci >/dev/null 2>&1 || {
  echo "Build the CI-only EvidenceOS API image before the drill." >&2
  exit 2
}

suffix="$(openssl rand -hex 8)"
network="evidenceos-recovery-${suffix}"
source="evidenceos-recovery-source-${suffix}"
target="evidenceos-recovery-target-${suffix}"
database="evidenceos_drill"
dbuser="evidenceosdrill"
dbpass="$(openssl rand -hex 32)"
encryption_passphrase="$(openssl rand -hex 32)"
scratch="$(mktemp -d /tmp/evidenceos-pg-drill.XXXXXXXX)"
chmod 700 "$scratch"
mkdir -m 700 "$scratch/gnupg"
export GNUPGHOME="$scratch/gnupg"

cleanup() {
  docker rm -f "$source" "$target" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  # Only remove the newly created, tightly scoped CI temporary directory.
  case "$scratch" in
    /tmp/evidenceos-pg-drill.*) rm -rf -- "$scratch" ;;
  esac
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

docker network create --internal --label evidenceos.recovery.drill=true "$network" >/dev/null
docker image inspect postgres:16-alpine@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d >/dev/null 2>&1 ||
  docker pull postgres:16-alpine@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d >/dev/null

for container in "$source" "$target"; do
  docker run --rm -d --name "$container" --network "$network" \
    --label evidenceos.recovery.drill=true \
    -e "POSTGRES_DB=$database" -e "POSTGRES_USER=$dbuser" \
    -e "POSTGRES_PASSWORD=$dbpass" \
    postgres:16-alpine@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d >/dev/null
done

ready() {
  local container="$1"
  for _attempt in {1..30}; do
    if docker exec "$container" pg_isready -U "$dbuser" -d "$database" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "Disposable PostgreSQL instance did not become ready." >&2
  return 1
}
ready "$source"
ready "$target"

# The API image uses real, repository-managed Alembic migrations.
docker run --rm --network "$network" \
  -e "EVIDENCEOS_DATABASE_URL=postgresql+asyncpg://$dbuser:$dbpass@$source:5432/$database" \
  evidenceos-api:ci /app/.venv/bin/alembic upgrade head >/dev/null

# All records are synthetic fixed fixtures, never sampled from customer data.
# Every application table receives rows (see the fixture file's contract test).
docker exec -i "$source" psql -X -q -U "$dbuser" -d "$database" \
  -v ON_ERROR_STOP=1 >/dev/null < "$fixtures_sql"

# Always query solely the two randomly named, isolated Docker containers.
query() {
  docker exec "$1" psql -X -A -t -U "$dbuser" -d "$database" -v ON_ERROR_STOP=1 -c "$2"
}
# Schema-wide manifest: per-table row count and content md5, plus constraint
# and index fingerprints. It only prints hashes and counts, never row data.
manifest() {
  docker exec -i "$1" psql -X -A -t -q -U "$dbuser" -d "$database" \
    -v ON_ERROR_STOP=1 < "$manifest_sql"
}
table_line() {
  awk -F'|' -v name="$2" '$1 == "table" && $2 == name' <<<"$1"
}
source_manifest="$(manifest "$source")"
source_migration="$(query "$source" "SELECT version_num FROM alembic_version")"
table_count="$(awk -F'|' '$1 == "table"' <<<"$source_manifest" | wc -l)"
row_count="$(awk -F'|' '$1 == "table" { total += $3 } END { print total + 0 }' <<<"$source_manifest")"
empty_tables="$(awk -F'|' '$1 == "table" && $3 == "0" { print $2 }' <<<"$source_manifest")"
# Coverage gate: a table without fixture rows would be "verified" vacuously.
[[ -n "$source_migration" && "$table_count" -ge 2 && -z "$empty_tables" ]] &&
  grep -qx 'unvalidated_constraints|0' <<<"$source_manifest" || {
  echo "Synthetic source integrity preflight failed (empty or unvalidated tables)." >&2
  exit 1
}

# Export a custom-format dump directly into an encrypted, authenticated
# OpenPGP archive. No unencrypted archive is persisted for backup storage.
docker exec "$source" pg_dump -U "$dbuser" -d "$database" \
  --format=custom --no-owner --no-acl --schema=public |
  gpg --batch --yes --quiet --pinentry-mode loopback \
    --passphrase-fd 3 --symmetric --cipher-algo AES256 \
    --output "$scratch/synthetic-backup.gpg" 3<<<"$encryption_passphrase"
[[ -s "$scratch/synthetic-backup.gpg" ]] || {
  echo "Encrypted backup missing." >&2; exit 1;
}
snapshot_at="$(date +%s)"

# Negative test: a modified encrypted archive must fail authentication.
python3 - "$scratch/synthetic-backup.gpg" "$scratch/tampered.gpg" <<'PY'
from pathlib import Path
import sys
data = bytearray(Path(sys.argv[1]).read_bytes())
if len(data) < 32:
    raise SystemExit("Encrypted archive is unexpectedly short")
data[-1] ^= 1
Path(sys.argv[2]).write_bytes(data)
PY
if gpg --batch --quiet --pinentry-mode loopback --passphrase-fd 3 \
  --decrypt "$scratch/tampered.gpg" >/dev/null 2>&1 3<<<"$encryption_passphrase"; then
  echo "Failed closed-check: modified encrypted archive was accepted." >&2
  exit 1
fi

# This plaintext is temporary synthetic test data, created only in isolated
# CI and deleted by the EXIT trap. Do NOT adapt this workflow for real data.
restore_start="$(date +%s)"
gpg --batch --quiet --pinentry-mode loopback --passphrase-fd 3 \
  --decrypt "$scratch/synthetic-backup.gpg" \
  > "$scratch/verified-synthetic.dump" 3<<<"$encryption_passphrase"
# A fresh PostgreSQL 16 database already owns an empty "public" schema.
# The custom-format archive also includes CREATE SCHEMA public. Drop ONLY
# this known-empty schema inside our uniquely named disposable target.
# Never perform a schema drop on the source or an externally supplied DB.
target_public_tables="$(query "$target" "SELECT count(*) FROM pg_tables WHERE schemaname='public'")"
[[ "$target_public_tables" == "0" ]] || {
  echo "Refusing restore: disposable target schema is not empty." >&2
  exit 1
}
docker exec "$target" psql -X -q -U "$dbuser" -d "$database" \
  -v ON_ERROR_STOP=1 -c "DROP SCHEMA public" >/dev/null
docker exec -i "$target" pg_restore --exit-on-error --no-owner --no-acl \
  -U "$dbuser" -d "$database" < "$scratch/verified-synthetic.dump" >/dev/null

target_manifest="$(manifest "$target")"
target_migration="$(query "$target" "SELECT version_num FROM alembic_version")"
if [[ "$target_manifest" != "$source_manifest" ||
      "$target_migration" != "$source_migration" ]]; then
  # Name only the differing manifest keys; values are hashes and counts.
  comm -3 <(sort <<<"$source_manifest") <(sort <<<"$target_manifest") |
    sed 's/^[[:space:]]*//' | cut -d'|' -f1,2 | sort -u | sed 's/^/mismatch: /' >&2
  [[ "$target_migration" == "$source_migration" ]] || echo "mismatch: alembic_version" >&2
  echo "Restored synthetic database failed integrity verification." >&2
  exit 1
fi
[[ "$(manifest "$source")" == "$source_manifest" ]] || {
  echo "Original disposable source changed during restore." >&2
  exit 1
}
restore_seconds="$(( $(date +%s) - restore_start ))"
snapshot_age_seconds="$(( $(date +%s) - snapshot_at ))"

# Negative tests on the disposable target only: the manifest must detect a
# changed value with unchanged row counts, and a missing row.
before="$(table_line "$target_manifest" literature_review_revisions)"
query "$target" "UPDATE literature_review_revisions SET note = note || '.'
  WHERE id = '00000000-0000-4000-8000-000000000402'" >/dev/null
after="$(table_line "$(manifest "$target")" literature_review_revisions)"
[[ -n "$before" && "$after" != "$before" &&
   "$(cut -d'|' -f3 <<<"$after")" == "$(cut -d'|' -f3 <<<"$before")" ]] || {
  echo "Failed closed-check: a modified restored value was not detected." >&2
  exit 1
}
# Restored constraints must still be enforced, not merely present.
rejects() {
  ! docker exec "$target" psql -X -q -U "$dbuser" -d "$database" \
      -v ON_ERROR_STOP=1 -c "$1" >/dev/null 2>&1
}
rejects "INSERT INTO research_projects (id, title, domain, created_at)
  VALUES ('00000000-0000-4000-8000-0000000009a1', 'x', 'invalid', now())" &&
rejects "INSERT INTO project_memberships (project_id, principal_key, role, created_at)
  VALUES ('00000000-0000-4000-8000-0000000009a2', repeat('e', 64), 'owner', now())" &&
rejects "INSERT INTO project_memberships (project_id, principal_key, role, created_at)
  VALUES ('00000000-0000-4000-8000-000000000101', repeat('a', 64), 'viewer', now())" || {
  echo "Failed closed-check: restored CHECK, FOREIGN KEY or PRIMARY KEY not enforced." >&2
  exit 1
}
query "$target" "DELETE FROM saved_citation_revisions" >/dev/null
[[ "$(table_line "$(manifest "$target")" saved_citation_revisions)" != \
   "$(table_line "$target_manifest" saved_citation_revisions)" ]] || {
  echo "Failed closed-check: a missing restored row was not detected." >&2
  exit 1
}

echo "DISPOSABLE_RECOVERY_DRILL_PASS tables=$table_count rows=$row_count migration_matched=true"
echo "Encrypted_archive=OpenPGP_AES256 tamper_rejected=true source_unchanged=true"
echo "Integrity_manifest=row_counts+content_md5+constraints+indexes modified_value_detected=true missing_row_detected=true constraints_enforced=true"
echo "Sample_restore_seconds=$restore_seconds sample_snapshot_age_seconds=$snapshot_age_seconds"
echo "These are CI-only synthetic sample times, NOT production RTO/RPO guarantees."
