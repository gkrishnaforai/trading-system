#!/usr/bin/env bash
# Migration-dir sync guard — every numbered migration NNN_*.sql at or
# above the sync floor must exist, byte-identical, in ALL THREE dirs:
#   db/migrations_postgres/   (canonical set)
#   supabase/migrations/      (run_migrations() reads this FIRST in prod)
#   python-worker/migrations/
# A file missing from supabase/ is silently never applied on deploy —
# this check exists because 284 shipped that way and the table stayed
# absent until the file was duplicated.
#
# Floor: historical drift below 264 is documented (AGENTS.md —
# python-worker/migrations lacks 260-263, db/ lacks the legacy supabase
# set). Below the floor: warnings only, exit stays 0.
# Override: MIGRATION_SYNC_FLOOR=NNN ./scripts/check_migrations_sync.sh
set -u
cd "$(dirname "$0")/.."

FLOOR="${MIGRATION_SYNC_FLOOR:-264}"
DIRS="db/migrations_postgres supabase/migrations python-worker/migrations"

files=$(for d in $DIRS; do
          ls "$d" 2>/dev/null | grep -E '^[0-9]{3}_.*\.sql$'
        done | sort -u)

fail=0
for base in $files; do
  num=${base%%_*}
  if [ "$num" -lt "$FLOOR" ]; then continue; fi
  src=""
  for d in $DIRS; do
    [ -f "$d/$base" ] && { src="$d/$base"; break; }
  done
  for d in $DIRS; do
    if [ ! -f "$d/$base" ]; then
      echo "MISSING  $d/$base  (present in $src)"
      fail=1
    elif ! cmp -s "$src" "$d/$base"; then
      echo "DIFFERS  $d/$base  vs $src — copies must be identical"
      fail=1
    fi
  done
done

if [ "$fail" -eq 0 ]; then
  echo "migration dirs in sync for files >= $FLOOR"
else
  echo
  echo "Fix: copy the migration into every dir above (identical bytes),"
  echo "or lower the floor only if the drift is intentional legacy."
  exit 1
fi
