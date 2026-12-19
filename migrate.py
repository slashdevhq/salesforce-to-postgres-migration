#!/usr/bin/env python3
"""Move a folder of Salesforce CSV exports into plain CRM tables. Nothing is dropped in silence.

    python3 migrate.py                                  the made-up sample, into ./out
    python3 migrate.py --export my-export --out my-run  your own files

It reads the export and never changes it. It writes three files to the --out folder:
    crm.db              the new tables (SQLite), the Salesforce ID map and the "needs a person" list
    needs-a-person.csv  the same list, for a spreadsheet. A later run adds needs-a-person-2.csv
    load-postgres.sql   the same data for PostgreSQL. Load postgres/tables.sql first

Run it again with a newer export and the records in crm.db are updated, not added twice.
load-postgres.sql only fills empty tables. It never changes a record that's already there.
"""
import argparse, csv, json, os, re, sqlite3, sys, tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

csv.field_size_limit(2**31 - 1)
APP_ID = 0x53465047  # marks a crm.db made by this script, so we never touch someone else's file

# Salesforce file -> new table, and Salesforce column -> (new column, type).
# A "link" holds the ID of another record. Any column not named here, such as every __c custom
# field, is kept under its Salesforce name in salesforce_fields.
MADE = {"CreatedDate": ("created_at", "datetime"), "LastModifiedDate": ("updated_at", "datetime")}
MADE_BY = {"CreatedById": ("created_by", "link"), **MADE}
OWNED = {"OwnerId": ("owner_id", "link"), **MADE_BY}
MAPPING = {
    "User": ("users", {"Name": ("full_name", "text"), "Email": ("email", "text"),
                       "IsActive": ("is_active", "bool"), **MADE}),
    "OpportunityStage": ("stages", {
        "MasterLabel": ("name", "text"), "SortOrder": ("position", "number"), "IsActive": ("is_active", "bool"),
        "IsClosed": ("is_closed", "bool"), "IsWon": ("is_won", "bool")}),
    "Account": ("companies", {
        "Name": ("name", "text"), "Website": ("website", "text"), "Phone": ("phone", "text"),
        "Description": ("description", "text"), "ParentId": ("parent_id", "link"),
        "CurrencyIsoCode": ("currency", "currency"), **OWNED}),
    "Contact": ("people", {
        "FirstName": ("first_name", "text"), "LastName": ("last_name", "text"), "Email": ("email", "text"),
        "Phone": ("phone", "text"), "Title": ("job_title", "text"), "AccountId": ("company_id", "link"),
        "HasOptedOutOfEmail": ("opted_out_of_email", "bool"), "DoNotCall": ("do_not_call", "bool"), **OWNED}),
    "Opportunity": ("deals", {
        "Name": ("name", "text"), "AccountId": ("company_id", "link"), "StageName": ("stage", "text"),
        "IsClosed": ("is_closed", "bool"), "IsWon": ("is_won", "bool"), "Amount": ("amount", "number"),
        "CurrencyIsoCode": ("currency", "currency"), "CloseDate": ("close_on", "date"),
        "LeadSource": ("source", "text"), "Description": ("description", "text"), **OWNED}),
    "Lead": ("leads", {
        "FirstName": ("first_name", "text"), "LastName": ("last_name", "text"), "Company": ("company_name", "text"),
        "Email": ("email", "text"), "Phone": ("phone", "text"), "Status": ("status", "text"),
        "LeadSource": ("source", "text"), "HasOptedOutOfEmail": ("opted_out_of_email", "bool"),
        "IsConverted": ("is_converted", "bool"), "ConvertedDate": ("converted_on", "date"),
        "ConvertedAccountId": ("converted_company_id", "link"), "ConvertedContactId": ("converted_person_id", "link"),
        "ConvertedOpportunityId": ("converted_deal_id", "link"), **OWNED}),
    "OpportunityHistory": ("deal_history", {
        "OpportunityId": ("deal_id", "link"), "StageName": ("stage", "text"), "Amount": ("amount", "number"),
        "CurrencyIsoCode": ("currency", "currency"), "Probability": ("probability", "number"),
        "CloseDate": ("close_on", "date"), "CreatedById": ("changed_by", "link"),
        "CreatedDate": ("changed_at", "datetime")}),
    "Task": ("tasks", {
        "Subject": ("subject", "text"), "Description": ("description", "text"), "Status": ("status", "text"),
        "IsClosed": ("is_closed", "bool"), "ActivityDate": ("due_on", "date"), "WhoId": ("who", "link"),
        "WhatId": ("what", "link"), **OWNED}),
    "Event": ("events", {
        "Subject": ("subject", "text"), "Description": ("description", "text"), "Location": ("location", "text"),
        "IsAllDayEvent": ("is_all_day", "bool"), "ActivityDate": ("event_on", "date"),
        "StartDateTime": ("starts_at", "datetime"), "EndDateTime": ("ends_at", "datetime"),
        "WhoId": ("who", "link"), "WhatId": ("what", "link"), **OWNED}),
}
# Where each link may point. WhoId and WhatId can point at several kinds of record, so they get a column for each.
TARGET = {"OwnerId": "User", "CreatedById": "User", "ParentId": "Account", "AccountId": "Account",
          "OpportunityId": "Opportunity", "ConvertedAccountId": "Account", "ConvertedContactId": "Contact",
          "ConvertedOpportunityId": "Opportunity"}
SEVERAL = {"WhoId": {"Contact": "person_id", "Lead": "lead_id"}, "WhatId": {"Account": "company_id", "Opportunity": "deal_id"}}


def link_columns(sf, new):
    return SEVERAL.get(sf) or {TARGET[sf]: new}


TABLE_OF = {obj: table for obj, (table, _) in MAPPING.items()}
SQL_TYPE = {"text": "TEXT", "number": "TEXT", "currency": "TEXT", "date": "TEXT", "datetime": "TEXT", "bool": "INTEGER"}
REASONS = {  # code: (was the row moved?, what it means)
    "deleted": (0, "It was in the Recycle Bin in Salesforce"),
    "repeat": (0, "The same ID appears earlier in the file. The first one was moved"),
    "bad_id": (0, "The record ID is missing or damaged"),
    "bad_row": (0, "The row doesn't fit the columns"),
    "bad_value": (0, "A date, number or yes/no value can't be read for certain"),
    "no_currency": (0, "There is an amount but no currency"),
    "no_parent": (0, "Its deal was not moved, so it has nowhere to go"),
    "no_table": (0, "There is no table for this kind of record yet"),
    "link_missing": (1, "It points to a record that was not moved"),
    "no_company": (1, "The contact has no account"),
    "same_email": (1, "Another contact has the same email address"),
    "same_company": (1, "Another account has the same name or website"),
    "inactive_owner": (1, "Open work that belongs to someone who has left"),
    "swallowed": (1, "A line inside a value starts with a Salesforce ID. A misplaced quote may have swallowed rows"),
    "unknown_stage": (1, "The stage is not in the stage list"),
    "gone": (1, "It came from an earlier run and this run did not move it"),
}


class Stop(Exception):
    """A problem with the whole job. Nothing is saved."""


def id18(value):
    """Return the 18-character Salesforce ID, or None. The last 3 characters record the upper case letters."""
    if not re.fullmatch(r"[A-Za-z0-9]{15}([A-Z0-5]{3})?", value or "", re.ASCII):
        return None
    tail = ""
    for start in (0, 5, 10):
        bits = sum(1 << i for i, ch in enumerate(value[start:start + 5]) if "A" <= ch <= "Z")
        tail += "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"[bits]
    return value[:15] + tail if value[15:] in ("", tail) else None


def convert(value, kind):
    """Turn export text into a clean value. Raises ValueError instead of guessing."""
    if value == "":
        return None
    if kind == "text":
        return value
    if kind == "bool":
        return 1 if value.lower() in ("true", "1") else 0 if value.lower() in ("false", "0") else fail(value)
    if kind == "currency":
        return value if re.fullmatch(r"[A-Z]{3}", value) else fail(value)
    if kind == "number":
        if not re.fullmatch(r"-?\d+(\.\d+)?([eE][+-]?\d{1,2})?", value, re.ASCII):
            fail(value)
        return format(Decimal(value), "f")
    stamp = re.fullmatch(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d:\d\d)(?:\.(\d{1,6}))?(Z|[+-]\d\d:?\d\d)?)?", value, re.ASCII)
    if not stamp:
        fail(value)
    day, clock, fraction, zone = stamp.groups()
    if kind == "date":
        if clock not in (None, "00:00:00") or fraction and int(fraction) or zone and re.search(r"[1-9]", zone):
            fail(value)  # a plain date must not carry a real time
        datetime.strptime(day, "%Y-%m-%d")  # refuses 2026-02-30
        return day
    if clock is None:
        fail(value)
    moment = datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M:%S").replace(
        microsecond=int((fraction or "").ljust(6, "0")), tzinfo=timezone.utc)
    if zone and zone != "Z":
        digits = zone.replace(":", "")
        away = timedelta(hours=int(digits[1:3]), minutes=int(digits[3:]))
        if away > timedelta(hours=14):
            fail(value)
        moment += away if zone[0] == "-" else -away
    return moment.isoformat().replace("+00:00", "Z")


def fail(value):
    raise ValueError(value)


def read_csv(path):
    with open(path, "rb") as f:
        start = f.read(2)
    encoding = "utf-16" if start in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        with open(path, encoding=encoding, newline="") as f:
            rows = [r for r in csv.reader(f, strict=True) if r]
    except (UnicodeError, csv.Error) as e:
        raise Stop(f"{os.path.basename(path)} can't be read ({e}). Export it again with UTF-8 encoding.")
    if any("\0" in cell for row in rows for cell in row):
        raise Stop(f"{os.path.basename(path)} contains a NUL character, which PostgreSQL can't store. Remove it first.")
    if not rows:
        raise Stop(f"{os.path.basename(path)} is empty. Even a file with no records needs its header row.")
    header = rows[0]
    if len({h.lower() for h in header}) != len(header):
        raise Stop(f"{os.path.basename(path)} has the same column twice.")
    return header, rows[1:]


def csv_names(names):
    """File name per object, in small letters. Account.csv and account.csv together stop the job: which is right?"""
    found = {}
    for name in sorted(names):
        if name.lower().endswith(".csv"):
            other = found.setdefault(name[:-4].lower(), name)
            if other != name:
                raise Stop(f"{other} and {name} differ only in capitals. Keep one, or join them into one file.")
    return found


def unread_files(folder):
    """Everything in the folder that read_export doesn't open: subfolders, zip files, attachments."""
    def stop(error):
        raise error
    out = []
    for place, folders, files in os.walk(folder, onerror=stop):
        links = [d for d in folders if os.path.islink(os.path.join(place, d))]
        out += [os.path.relpath(os.path.join(place, n), folder) for n in files + links
                if n not in (".DS_Store", "Thumbs.db") and not (place == folder and n.lower().endswith(".csv"))]
    return sorted(out)


def holds_rows(text):
    """Does a later line of this value start with something like a Salesforce ID? Then it may be a whole row."""
    if "\n" not in text and "\r" not in text:
        return False
    for line in re.split(r"[\r\n]+", text)[1:]:
        start = re.match(r'[\s"]*([A-Za-z0-9]{15,18})(?![A-Za-z0-9])', line, re.ASCII)
        if start and re.search(r"\d", start[1]) and id18(start[1]):
            return True
    return False


def read_export(folder):
    """Read every CSV in the folder. A missing file stops the job, because it would look like zero records."""
    if not os.path.isdir(folder):
        raise Stop(f"There is no folder called {folder}")
    names = csv_names(os.listdir(folder))
    missing = [o for o in MAPPING if o.lower() not in names]
    if missing:
        raise Stop("These files are missing: " + ", ".join(f"{o}.csv" for o in missing)
                   + ". If you don't use one, add it with only a header row.")
    known = {o.lower(): o for o in MAPPING}
    export = {}
    for key in [o.lower() for o in MAPPING] + sorted(set(names) - set(known)):
        obj = known.get(key, names[key][:-4])
        header, rows = read_csv(os.path.join(folder, names[key]))
        if obj in MAPPING:  # Data Loader may write headings in capitals, so match them without case
            right = {c.lower(): c for c in ["Id", "IsDeleted", *MAPPING[obj][1]]}
            header = [right.get(h.lower(), h) for h in header]
            lost = [c for c in ["Id", *MAPPING[obj][1]] if c not in header and c != "CurrencyIsoCode"]
            if lost:
                raise Stop(f"{names[key]} has no column called {', '.join(lost)}. Export it again with all fields.")
        export[obj] = (header, rows)
    return export


def columns(obj):
    """The new table's columns, in order, as (name, SQL type, table it links to)."""
    out = []
    for sf, (new, kind) in MAPPING[obj][1].items():
        if kind == "link":
            out += [(col, "INTEGER", TABLE_OF[target]) for target, col in link_columns(sf, new).items()]
        else:
            out.append((new, SQL_TYPE[kind], None))
    return out + [("salesforce_fields", "TEXT", None)]


def create_tables(db):
    for obj, (table, _) in MAPPING.items():
        cols = ", ".join(f"{n} {t}" + (f" REFERENCES {ref}(id) DEFERRABLE INITIALLY DEFERRED" if ref else "")
                         for n, t, ref in columns(obj))
        db.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, {cols})")
    db.execute("""CREATE TABLE IF NOT EXISTS sf_id_map (object TEXT NOT NULL, sf_id TEXT NOT NULL,
        new_table TEXT NOT NULL, new_id INTEGER NOT NULL, source_row INTEGER,
        PRIMARY KEY (object, sf_id), UNIQUE (object, new_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS needs_person (id INTEGER PRIMARY KEY, moved INTEGER NOT NULL,
        code TEXT NOT NULL, object TEXT NOT NULL, source_row INTEGER, sf_id TEXT, field TEXT, reason TEXT NOT NULL,
        raw TEXT NOT NULL)""")


def load(db, export, currency=None):
    """Move everything inside one transaction. Returns a count per object."""
    for obj, (header, rows) in export.items():
        place = [h.lower() for h in header].index("currencyisocode") if "currencyisocode" in map(str.lower, header) else None
        other = {r[place] for r in rows if len(r) == len(header)} - {"", currency} if place is not None and currency else None
        if other:
            raise Stop(f"You gave --currency {currency}, but {obj}.csv also has {', '.join(sorted(other))[:60]}. "
                       "Export CurrencyIsoCode for every object and leave --currency out.")
    todo, ids, kept = [], {}, {}
    active = {}  # user ID -> still works here

    def note(code, obj, row_no, row, detail="", field=None):
        raw = json.dumps(row, ensure_ascii=False)
        sf_id = row.get("Id") if isinstance(row, dict) else None
        todo.append((REASONS[code][0], code, obj, row_no, sf_id, field, REASONS[code][1] + detail, raw))

    # Step 1. Decide for every row: can it be moved? Give it a new ID, or put it on the list.
    old_ids = {(o, s): n for o, s, n in db.execute("SELECT object, sf_id, new_id FROM sf_id_map")}
    next_id = Counter()
    for (obj, _), new in old_ids.items():
        next_id[obj] = max(next_id[obj], new)
    for obj, (header, rows) in export.items():
        fields = MAPPING.get(obj, (None, {}))[1]
        if any(kind == "currency" for _, kind in fields.values()) and "CurrencyIsoCode" not in header and not currency:
            raise Stop(f"{obj}.csv has no CurrencyIsoCode column. Add --currency USD (or yours) if you only use one.")
        for row_no, cells in enumerate(rows, 1):
            if len(cells) != len(header):
                note("bad_row", obj, row_no, cells, f": {len(cells)} values for {len(header)} columns")
                continue
            row = dict(zip(header, cells))
            if obj not in MAPPING:
                note("no_table", obj, row_no, row)
                continue
            sf_id = id18(row["Id"])
            if not sf_id:
                note("bad_id", obj, row_no, row, field="Id")
                continue
            if row.get("IsDeleted", "").lower() in ("true", "1"):
                note("deleted", obj, row_no, row)
                continue
            if (obj, sf_id) in kept:
                same = kept[obj, sf_id][1] == row
                note("repeat", obj, row_no, row, " and is identical" if same else ", but THEY ARE DIFFERENT")
                continue
            values, bad = {}, None
            for sf, (new, kind) in fields.items():
                if kind != "link":
                    try:
                        values[new] = convert(row.get(sf, currency if kind == "currency" else ""), kind)
                    except (ValueError, OverflowError, InvalidOperation):
                        bad = bad or sf
            if bad:
                note("bad_value", obj, row_no, row, f': {bad} is "{row[bad][:40]}"', bad)
                continue
            if values.get("amount") is not None and not values["currency"]:
                note("no_currency", obj, row_no, row, field="CurrencyIsoCode")
                continue
            if obj == "OpportunityHistory" and ("Opportunity", id18(row["OpportunityId"])) not in kept:
                note("no_parent", obj, row_no, row, field="OpportunityId")
                continue
            if (obj, sf_id) not in old_ids:
                next_id[obj] += 1
                old_ids[obj, sf_id] = next_id[obj]
            kept[obj, sf_id] = (row_no, row, values)
            ids[obj, sf_id] = old_ids[obj, sf_id]
            if obj == "User":
                active[sf_id] = values["is_active"]

    # Step 2. Every record now has a new ID, so links can be filled in and the rows saved.
    for (obj, sf_id), (row_no, row, values) in kept.items():
        table, fields = MAPPING[obj]
        extra = {c: v for c, v in row.items() if v != "" and c not in fields and c not in ("Id", "IsDeleted")}
        for sf, (new, kind) in fields.items():
            if kind != "link":
                continue
            targets = link_columns(sf, new)
            values.update({col: None for col in targets.values()})
            if row[sf]:
                hit = [(col, ids[t, id18(row[sf])]) for t, col in targets.items() if (t, id18(row[sf])) in ids]
                if hit:
                    values.update(hit)
                else:
                    extra[sf] = row[sf]  # keep the old ID, so the link can be repaired later
                    note("link_missing", obj, row_no, row, f": {sf} {row[sf]}", sf)
        values["salesforce_fields"] = json.dumps(extra, ensure_ascii=False, sort_keys=True)
        names = ["id", *values]
        db.execute(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))}) "
                   f"ON CONFLICT (id) DO UPDATE SET {', '.join(f'{n} = excluded.{n}' for n in names[1:])}",
                   [ids[obj, sf_id], *values.values()])
    db.execute("UPDATE sf_id_map SET source_row = NULL")
    db.executemany("INSERT INTO sf_id_map VALUES (?,?,?,?,?) ON CONFLICT (object, sf_id) "
                   "DO UPDATE SET source_row = excluded.source_row",
                   [(o, s, TABLE_OF[o], ids[o, s], r) for (o, s), (r, _, _) in kept.items()])

    # Step 3. Rows that were moved, but where a person should look.
    emails, companies = defaultdict(list), defaultdict(set)
    stages = {v["name"] for (o, _), (_, _, v) in kept.items() if o == "OpportunityStage"}
    for (obj, sf_id), (row_no, row, v) in kept.items():
        if obj == "Contact" and v["email"]:
            emails[v["email"].strip().lower()].append(sf_id)
        if obj == "Account":
            companies["name", re.sub(r"\W+", " ", (v["name"] or "").lower()).strip()].add(sf_id)
            companies["site", re.sub(r"^(https?://)?(www\.)?|/.*$", "", (v["website"] or "").lower().strip())].add(sf_id)
    for (obj, sf_id), (row_no, row, v) in kept.items():
        held = [c for c, text in row.items() if holds_rows(text)]
        if held:
            note("swallowed", obj, row_no, row, f": {', '.join(held)}", held[0])
        if obj == "Contact" and not row["AccountId"]:
            note("no_company", obj, row_no, row, field="AccountId")
        if obj == "Contact" and v["email"]:
            group = emails[v["email"].strip().lower()]
            if len(group) > 1:
                opted = any(kept[obj, s][2]["opted_out_of_email"] for s in group)
                note("same_email", obj, row_no, row, ": " + ", ".join(s for s in group if s != sf_id)
                     + (". ONE OF THEM OPTED OUT OF EMAIL" if opted else ""), "Email")
        if obj == "Account":
            twins = set().union(*(g for (_, key), g in companies.items() if key and sf_id in g)) - {sf_id}
            if twins:
                note("same_company", obj, row_no, row, ": " + ", ".join(sorted(twins)))
        if obj in ("Opportunity", "OpportunityHistory") and v["stage"] not in stages:
            note("unknown_stage", obj, row_no, row, f': "{v["stage"]}"', "StageName")
        is_open = obj in ("Opportunity", "Task") and not v["is_closed"] or obj == "Lead" and not v["is_converted"]
        if is_open and active.get(id18(row["OwnerId"])) == 0:
            note("inactive_owner", obj, row_no, row, field="OwnerId")
    for obj, sf_id in db.execute("SELECT object, sf_id FROM sf_id_map WHERE source_row IS NULL").fetchall():
        note("gone", obj, None, {"Id": sf_id})
    db.execute("DELETE FROM needs_person")  # the list is rebuilt on every run
    db.executemany("INSERT INTO needs_person (moved, code, object, source_row, sf_id, field, reason, raw) "
                   "VALUES (?,?,?,?,?,?,?,?)", sorted(todo, key=lambda t: t[0]))
    return {o: (len(rows), sum(1 for k in kept if k[0] == o)) for o, (_, rows) in export.items()}


def postgres_sql(db):
    """The same rows for PostgreSQL, in one transaction. It fills empty tables and never changes a filled one.

    The rows go into temporary tables first. If the real tables are empty they're copied over. If they hold exactly
    the same rows, there's nothing to do. Anything else stops the load, so nobody's work is overwritten.
    """
    def quote(v):
        return "NULL" if v is None else str(v) if isinstance(v, int) else "'" + v.replace("'", "''") + "'"
    tables = [*TABLE_OF.values(), "sf_id_map", "needs_person"]
    yield "\\set ON_ERROR_STOP on\nSET client_encoding = 'UTF8';\nSET standard_conforming_strings = on;\nBEGIN;\n"
    yield f"LOCK TABLE {', '.join(tables)} IN SHARE ROW EXCLUSIVE MODE;\n"  # nobody can add a record while we look
    for table in tables:
        names = [c[1] for c in db.execute(f"PRAGMA table_info({table})")]
        flags = {n for n in names if n.startswith("is_") or n in ("opted_out_of_email", "do_not_call", "moved")}
        yield f"CREATE TEMP TABLE load_{table} (LIKE {table}) ON COMMIT DROP;\n"
        for row in db.execute(f"SELECT * FROM {table} ORDER BY 1, 2"):
            cells = [("TRUE" if v else "FALSE") if n in flags and v is not None else quote(v) for n, v in zip(names, row)]
            yield f"INSERT INTO load_{table} ({', '.join(names)}) VALUES ({', '.join(cells)});\n"
    # setval tells each table where to go on counting, so the next record your app adds gets a free number
    yield f"""DO $load$
DECLARE
  t text;
  n bigint;
  filled boolean := false;
  other text := '';
BEGIN
  FOREACH t IN ARRAY ARRAY['{"', '".join(tables)}'] LOOP
    EXECUTE format('SELECT count(*) FROM (SELECT 1 FROM %I LIMIT 1) x', t) INTO n;
    filled := filled OR n > 0;
    EXECUTE format('SELECT count(*) FROM ((TABLE %1$I EXCEPT ALL TABLE %2$I) UNION ALL (TABLE %2$I EXCEPT ALL TABLE %1$I)) x',
                   t, 'load_' || t) INTO n;
    IF n > 0 THEN other := other || ' ' || t; END IF;
  END LOOP;
  IF filled AND other <> '' THEN
    RAISE EXCEPTION 'STOPPED. Nothing was changed. These tables are not empty and differ from this file:%', other
      USING HINT = 'To load this file, make a new, empty database and load postgres/tables.sql into it first. Keep this one if people have worked in it.';
  ELSIF filled THEN
    RAISE NOTICE 'These tables already hold exactly this load. Nothing to do.';
    RETURN;
  END IF;
  FOREACH t IN ARRAY ARRAY['{"', '".join(tables)}'] LOOP
    EXECUTE format('INSERT INTO %I SELECT * FROM %I', t, 'load_' || t);
    IF t NOT IN ('sf_id_map', 'needs_person') THEN
      EXECUTE format('SELECT setval(pg_get_serial_sequence(%1$L, %2$L), coalesce(max(id), 0) + 1, false) FROM %1$I', t, 'id');
    END IF;
  END LOOP;
END
$load$;
COMMIT;
"""


def write_beside(path, chunks):
    """Write a finished file next to the target and return its name. os.replace then swaps it in."""
    handle, temp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as f:
            for chunk in chunks:
                f.write(chunk)
    except BaseException:
        os.unlink(temp)
        raise
    return temp


def list_csv(db):
    class Lines(list):
        write = list.append
    lines = Lines()
    out = csv.writer(lines)
    out.writerow(["Moved?", "Object", "Row in file", "Salesforce ID", "Field", "Why", "Decision", "Decided by", "The row"])
    for moved, obj, row_no, sf_id, field, reason, raw in db.execute(
            "SELECT moved, object, source_row, sf_id, field, reason, raw FROM needs_person ORDER BY moved, id"):
        cells = ["yes, but check" if moved else "NO", obj, row_no, sf_id, field, reason, "", "", raw]
        # A cell that starts with = + - or @ could run as a formula in a spreadsheet
        out.writerow(["'" + c if isinstance(c, str) and c[:1] in "=+-@\t\r" and c else c for c in cells])
    return lines


def open_output(folder, export_folder):
    inside = os.path.commonpath([os.path.realpath(folder), os.path.realpath(export_folder)])
    if inside == os.path.realpath(export_folder):
        raise Stop("Choose an --out folder outside the export folder.")
    path = os.path.join(folder, "crm.db")
    if os.path.isdir(folder) and os.listdir(folder) and (os.path.islink(path) or not os.path.isfile(path)):
        raise Stop(f"{folder} already has other files in it. Choose a new folder with --out.")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    db = sqlite3.connect(path, timeout=2, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
            if db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                raise Stop(f"{path} was not made by this script. Choose a new folder with --out.")
            db.execute(f"PRAGMA application_id = {APP_ID}")
    except sqlite3.OperationalError:
        raise Stop("Another run is using this folder. Wait for it to finish.")
    except sqlite3.DatabaseError:
        raise Stop(f"{path} is not a database. Choose a new folder with --out.")
    return db


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="Move a Salesforce CSV export into plain CRM tables.")
    ap.add_argument("--export", default=os.path.join(here, "sample-export"), help="folder with the CSV files")
    ap.add_argument("--out", default="out", help="a new folder, or one made by an earlier run")
    ap.add_argument("--currency", help="three letters, only if your files have no CurrencyIsoCode column")
    args = ap.parse_args(argv)
    try:
        if args.currency and not re.fullmatch("[A-Z]{3}", args.currency):
            raise Stop("--currency needs three capital letters, such as USD")
        export = read_export(args.export)
        others = unread_files(args.export)
        db = open_output(args.out, args.export)
        try:
            create_tables(db)
            counts = load(db, export, args.currency)
            number = 1  # people write decisions in this file, so an older one is never replaced
            while os.path.lexists(todo := os.path.join(args.out, f"needs-a-person{f'-{number}' if number > 1 else ''}.csv")):
                number += 1
            # Write both files completely, then save the database, then put the files in place
            ready = []
            try:
                for path, chunks in ((todo, list_csv(db)), (os.path.join(args.out, "load-postgres.sql"), postgres_sql(db))):
                    ready.append((write_beside(path, chunks), path))
                db.execute("COMMIT")
            except BaseException:
                for temp, _ in ready:
                    os.unlink(temp)
                raise
            try:
                for temp, path in ready:
                    os.replace(temp, path)
            except OSError as e:
                print(f"NOT FINISHED. crm.db was saved, but {path} was not. Run migrate.py again. {e}", file=sys.stderr)
                return 2
            print(f"{'From Salesforce':<20}{'Rows':>7}{'Moved':>7}{'Not moved':>11}   New table")
            for obj, (total, moved) in counts.items():
                print(f"{obj:<20}{total:>7}{moved:>7}{total - moved:>11}   {TABLE_OF.get(obj, 'none')}")
            for moved, title in ((0, "NOT MOVED. A person has to decide:"), (1, "Moved, but a person should look:")):
                found = db.execute("SELECT code, count(*) FROM needs_person WHERE moved = ? GROUP BY code "
                                   "ORDER BY count(*) DESC, code", (moved,)).fetchall()
                print(f"\n{title}" + ("" if found else " none"))
                for code, n in found:
                    print(f"  {n:>5}  {REASONS[code][1]}")
        finally:
            db.close()
        if others:
            print(f"\nNOT READ: {len(others)} other files in the export folder: {', '.join(others[:5])}{' ...' * (len(others) > 5)}")
        print(f"\nThe full list is in {todo}. Now run check.py.")
        return 0
    except (Stop, OSError, sqlite3.Error) as e:
        print(f"STOPPED. Nothing was saved. {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
