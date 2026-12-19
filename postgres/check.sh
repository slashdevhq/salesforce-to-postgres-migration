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
sql < "$work/run/load-postgres.sql" >/dev/null
sql < "$work/run/load-postgres.sql" >/dev/null && echo "Loaded twice"

mkdir "$work/tables"
for table in users stages companies people deals leads deal_history tasks events sf_id_map needs_person; do
  sql -c "COPY $table TO STDOUT WITH (FORMAT csv, HEADER)" > "$work/tables/$table.csv"
done
python3 check.py --new "$work/tables" --counts sample-counts.csv

echo
sql -c "INSERT INTO companies (name) VALUES ('Added after the move') RETURNING 'A new company gets a free id: ' || id"
# A load file made from another crm.db has other ids for the same records. It must be refused, not mixed in
cp -R sample-export "$work/reversed"
python3 - "$work/reversed/Account.csv" <<'PY'
import csv, sys
rows = list(csv.reader(open(sys.argv[1], encoding="utf-8", newline="")))
csv.writer(open(sys.argv[1], "w", encoding="utf-8", newline="")).writerows(rows[:1] + rows[:0:-1])
PY
python3 migrate.py --export "$work/reversed" --out "$work/other" >/dev/null
before=$(sql -c "SELECT md5(string_agg(c::text, '' ORDER BY id)) FROM companies c")
if sql < "$work/other/load-postgres.sql" >/dev/null 2>"$work/error"; then echo "FAIL: ids from a different run were mixed in"; exit 1; fi
grep -q 'sf_id_map' "$work/error" || { cat "$work/error"; exit 1; }
after=$(sql -c "SELECT md5(string_agg(c::text, '' ORDER BY id)) FROM companies c")
[ "$before" = "$after" ] || { echo "FAIL: a refused load changed something"; exit 1; }
echo "A load file from a different run is refused, and nothing changed"
