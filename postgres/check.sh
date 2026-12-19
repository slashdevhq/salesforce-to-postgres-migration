#!/bin/sh
# Loads the sample into a throwaway PostgreSQL, copies every table back out and runs check.py on that copy.
# Nothing is mounted, no port is opened, and the container is removed at the end.
#   sh postgres/check.sh                 uses postgres:16-alpine
#   sh postgres/check.sh postgres:18     any image from version 15 up
set -eu
cd "$(dirname "$0")/.."
image="${1:-postgres:16-alpine}"
work=$(mktemp -d)
box=$(docker run --rm -d --network none -e POSTGRES_HOST_AUTH_METHOD=trust "$image")
trap 'docker stop "$box" >/dev/null; rm -rf "$work"' EXIT

# -h 127.0.0.1 waits for the real server, not the temporary one used for setup
tries=0
until docker exec "$box" pg_isready -q -h 127.0.0.1 -U postgres; do
  tries=$((tries + 1))
  [ "$tries" -lt 60 ] || { echo "PostgreSQL did not start"; exit 1; }
  sleep 1
done
# New York time on purpose: the result must not depend on the server's time zone
sql() { docker exec -i -e PGTZ=America/New_York "$box" psql -h 127.0.0.1 -U postgres -v ON_ERROR_STOP=1 -qAt "$@"; }
sql -c "SELECT 'PostgreSQL ' || current_setting('server_version') || ', time zone ' || current_setting('TimeZone')"

python3 migrate.py --out "$work/run" >/dev/null
sql < postgres/tables.sql
load() { sql < "$1" >"$work/said" 2>&1; }
contents() { for t in $tables; do sql -c "SELECT '$t', md5(string_agg(c::text, '' ORDER BY c::text)) FROM $t c"; done; }
# Try to load a file that must be refused, and prove that every table is the same as before
refused() {
  contents > "$work/before"
  if load "$2"; then echo "FAIL: $1 was not refused"; exit 1; fi
  grep -q 'STOPPED. Nothing was changed' "$work/said" || { cat "$work/said"; exit 1; }
  contents > "$work/after"
  cmp -s "$work/before" "$work/after" || { echo "FAIL: $1 was refused, but something changed"; exit 1; }
  echo "Refused, and nothing changed: $1"
}
tables="users stages companies people deals leads deal_history tasks events sf_id_map needs_person"

load "$work/run/load-postgres.sql" || { cat "$work/said"; exit 1; }
contents > "$work/first"
load "$work/run/load-postgres.sql" || { cat "$work/said"; exit 1; }
grep -q 'Nothing to do' "$work/said" || { echo "FAIL: the second load did something"; exit 1; }
contents > "$work/second"
cmp -s "$work/first" "$work/second" || { echo "FAIL: the second load changed something"; exit 1; }
echo "Loaded, and a second load changed nothing"

mkdir "$work/tables"
for table in $tables; do
  sql -c "COPY $table TO STDOUT WITH (FORMAT csv, HEADER)" > "$work/tables/$table.csv"
done
python3 check.py --new "$work/tables" --counts sample-counts.csv

echo
# The next record must get a free id in every table. A rolled back insert still uses up an id, so look at that first
for table in $tables; do
  case $table in sf_id_map|needs_person) continue ;; esac
  free=$(sql -c "SELECT nextval(pg_get_serial_sequence('$table', 'id')) = max(id) + 1 FROM $table")
  [ "$free" = t ] || { echo "FAIL: a new record in $table would not get the next free id"; exit 1; }
done
echo "The next free id is right in every table"

# What people do in the new CRM must survive every later load
sql -c "UPDATE companies SET phone = 'changed by a person' WHERE id = 1"
refused "the same file, after a person changed a record" "$work/run/load-postgres.sql"
sql -c "UPDATE companies SET phone = '(212) 555-0101' WHERE id = 1"
load "$work/run/load-postgres.sql" || { echo "FAIL: the record is as it was, so this should be fine"; cat "$work/said"; exit 1; }
sql -c "INSERT INTO companies (name) VALUES ('Added by a person')"
refused "the same file, after a person added a record" "$work/run/load-postgres.sql"
sql -c "DELETE FROM companies WHERE name = 'Added by a person'"
sql -c "DELETE FROM needs_person WHERE id = 1"
refused "the same file, after a person finished an item on the list" "$work/run/load-postgres.sql"

# A newer export, and a run that gave other ids to the same records, belong in a new database
cp -R sample-export "$work/reversed"
python3 - "$work/reversed/Account.csv" <<'PY'
import csv, sys
rows = list(csv.reader(open(sys.argv[1], encoding="utf-8", newline="")))
csv.writer(open(sys.argv[1], "w", encoding="utf-8", newline="")).writerows(rows[:1] + rows[:0:-1])
PY
python3 migrate.py --export "$work/reversed" --out "$work/other" >/dev/null
refused "a file from a different run" "$work/other/load-postgres.sql"

# Only one filled table is enough to stop it
sql -c "CREATE DATABASE nearly_empty"
other() { docker exec -i "$box" psql -h 127.0.0.1 -U postgres -d nearly_empty -v ON_ERROR_STOP=1 -qAt "$@"; }
other < postgres/tables.sql
# An id that no imported record uses, so only the check for empty tables can stop this load
other -c "INSERT INTO companies (id, name) VALUES (5000, 'Added by a person')"
if other < "$work/run/load-postgres.sql" >"$work/said" 2>&1; then echo "FAIL: it loaded into a table that was not empty"; exit 1; fi
grep -q 'STOPPED. Nothing was changed' "$work/said" || { cat "$work/said"; exit 1; }
[ "$(other -c "SELECT (SELECT count(*) FROM companies) || ' ' || (SELECT count(*) FROM people)")" = "1 0" ] || { echo "FAIL: something changed"; exit 1; }
echo "Refused, and nothing changed: a database with one record in it"
cat "$work/said"
