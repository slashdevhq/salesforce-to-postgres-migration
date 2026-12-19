#!/usr/bin/env python3
"""Prove that a Salesforce export arrived: every row, field, link, amount and date.

    python3 check.py                                          the sample in ./out
    python3 check.py --export my-export --new my-run/crm.db   your own run
    python3 check.py --export my-export --new folder-of-csv   tables copied out of PostgreSQL
    ... --counts record-counts.csv                            also compare with counts taken in Salesforce

It only reads. It shares no code with migrate.py on purpose: a mistake in one shouldn't hide in both.

Exit code: 0 pass, 1 fail, 2 could not check. A pass can still say NOT FINISHED (rows wait for a person) or
LOOK FIRST (something this script can't judge). So read the last lines, and don't rely on the exit code alone.
"""
import argparse, csv, json, os, re, sqlite3, sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, localcontext

csv.field_size_limit(2**31 - 1)
HERE = os.path.dirname(os.path.abspath(__file__))

# What we expect, written out a second time. Marks: = text, # number, ? yes or no, % date, @ date and time,
# > link (the ID must lead to the right record in the new table).
EXPECT = {
    "User": "users Name=full_name Email=email IsActive?is_active CreatedDate@created_at LastModifiedDate@updated_at",
    "OpportunityStage": "stages MasterLabel=name SortOrder#position IsActive?is_active IsClosed?is_closed IsWon?is_won",
    "Account": """companies Name=name Website=website Phone=phone Description=description ParentId>parent_id:Account
        CurrencyIsoCode=currency OwnerId>owner_id:User CreatedById>created_by:User CreatedDate@created_at
        LastModifiedDate@updated_at""",
    "Contact": """people FirstName=first_name LastName=last_name Email=email Phone=phone Title=job_title
        AccountId>company_id:Account HasOptedOutOfEmail?opted_out_of_email DoNotCall?do_not_call OwnerId>owner_id:User
        CreatedById>created_by:User CreatedDate@created_at LastModifiedDate@updated_at""",
    "Opportunity": """deals Name=name AccountId>company_id:Account StageName=stage IsClosed?is_closed IsWon?is_won
        Amount#amount CurrencyIsoCode=currency CloseDate%close_on LeadSource=source Description=description
        OwnerId>owner_id:User CreatedById>created_by:User CreatedDate@created_at LastModifiedDate@updated_at""",
    "Lead": """leads FirstName=first_name LastName=last_name Company=company_name Email=email Phone=phone Status=status
        LeadSource=source HasOptedOutOfEmail?opted_out_of_email IsConverted?is_converted ConvertedDate%converted_on
        ConvertedAccountId>converted_company_id:Account ConvertedContactId>converted_person_id:Contact
        ConvertedOpportunityId>converted_deal_id:Opportunity OwnerId>owner_id:User CreatedById>created_by:User
        CreatedDate@created_at LastModifiedDate@updated_at""",
    "OpportunityHistory": """deal_history OpportunityId>deal_id:Opportunity StageName=stage Amount#amount
        CurrencyIsoCode=currency Probability#probability CloseDate%close_on CreatedById>changed_by:User
        CreatedDate@changed_at""",
    "Task": """tasks Subject=subject Description=description Status=status IsClosed?is_closed ActivityDate%due_on
        WhoId>person_id:Contact,lead_id:Lead WhatId>company_id:Account,deal_id:Opportunity OwnerId>owner_id:User
        CreatedById>created_by:User CreatedDate@created_at LastModifiedDate@updated_at""",
    "Event": """events Subject=subject Description=description Location=location IsAllDayEvent?is_all_day
        ActivityDate%event_on StartDateTime@starts_at EndDateTime@ends_at WhoId>person_id:Contact,lead_id:Lead
        WhatId>company_id:Account,deal_id:Opportunity OwnerId>owner_id:User CreatedById>created_by:User
        CreatedDate@created_at LastModifiedDate@updated_at""",
}
PLAN = {}
for _obj, _text in EXPECT.items():
    _table, *_parts = _text.split()
    PLAN[_obj] = (_table, [re.fullmatch(r"(\w+)([=#?%@>])(.+)", p).groups() for p in _parts])


# Characters that normal text doesn't have. They show up when a file was saved or read with the wrong encoding.
# Tabs and line breaks are fine
STRANGE = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f\\ufffd]")


class CannotCheck(Exception):
    pass


def long_id(text):
    """15 or 18 characters in, 18 out. Anything else gives None."""
    if not re.fullmatch(r"[0-9A-Za-z]{15}|[0-9A-Za-z]{15}[A-Z0-5]{3}", text or "", re.ASCII):
        return None
    ends = "".join("ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"[int("".join("01"[c.isupper()] for c in reversed(text[i:i + 5])), 2)]
                   for i in (0, 5, 10))
    return text[:15] + ends if text[15:] in ("", ends) else None


def moment(text):
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d):(\d\d)(?:\.(\d+))?(Z|[+-]\d\d(?::?\d\d)?)?", text, re.ASCII)
    if not m:
        raise ValueError(text)
    offset = timedelta()
    if m[8] and m[8] != "Z":
        digits = m[8][1:].replace(":", "").ljust(4, "0")
        offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:])) * (-1 if m[8][0] == "-" else 1)
        if abs(offset) > timedelta(hours=14):
            raise ValueError(text)
    return datetime(*map(int, m.groups()[:6]), int((m[7] or "0")[:6].ljust(6, "0")), tzinfo=timezone.utc) - offset


def day(text):
    if len(text) > 10:
        when = moment(text)
        if when != datetime(when.year, when.month, when.day, tzinfo=timezone.utc) or text[:10] != str(when.date()):
            raise ValueError(text)
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", text[:10], re.ASCII):
        raise ValueError(text)
    return date(*map(int, text[:10].split("-")))


def number(text):
    if not re.fullmatch(r"-?\d+(\.\d+)?([eE][+-]?\d{1,2})?", text, re.ASCII):
        raise ValueError(text)
    return Decimal(text)


def yes_no(text):
    if text.lower() in ("true", "t", "1"):
        return True
    if text.lower() in ("false", "f", "0"):
        return False
    raise ValueError(text)


READ = {"=": str, "#": number, "?": yes_no, "%": day, "@": moment}


def meaning(text, mark):
    return None if text in ("", None) else READ[mark](str(text))


def csv_rows(path):
    with open(path, "rb") as f:
        utf16 = f.read(2) in (b"\xff\xfe", b"\xfe\xff")
    try:
        with open(path, encoding="utf-16" if utf16 else "utf-8-sig", newline="") as f:
            rows = [r for r in csv.reader(f, strict=True) if r]
    except (UnicodeError, csv.Error) as e:
        raise CannotCheck(f"{path} can't be read: {e}")
    if not rows:
        raise CannotCheck(f"{path} is empty")
    return rows[0], rows[1:]


def same_but_for_capitals(names):
    """Account.csv and account.csv would be read as one object, and one of them would be forgotten."""
    files = [n for n in names if n.lower().endswith(".csv")]
    count = Counter(n.lower() for n in files)
    return sorted(n for n in files if count[n.lower()] > 1)


def all_files(folder):
    found = []
    for item in sorted(os.scandir(folder), key=lambda i: i.name):
        if item.is_dir(follow_symlinks=False):
            found += [os.path.join(item.name, n) for n in all_files(item.path)]
        elif item.name not in (".DS_Store", "Thumbs.db"):
            found.append(item.name)
    return found


def not_read(folder):
    """Files in the export folder that this script doesn't open, so it can't say anything about them."""
    return [n for n in all_files(folder) if os.sep in n or not n.lower().endswith(".csv")]


def rows_inside(text):
    """Lines inside a value that begin like a record: an ID, then a comma, a quote or the end."""
    lines = text.replace("\r", "\n").split("\n")[1:]
    starts = [re.split(r'[^0-9A-Za-z]', line.strip().lstrip('"'), maxsplit=1)[0] for line in lines]
    return sum(1 for s in starts if long_id(s) and any(c.isdigit() for c in s))


def read_source(folder):
    if not os.path.isdir(folder):
        raise CannotCheck(f"There is no folder called {folder}")
    twins = same_but_for_capitals(os.listdir(folder))
    if twins:
        raise CannotCheck(f"These files differ only in capitals: {', '.join(twins)}. Keep one, or join them into one file.")
    proper = {o.lower(): o for o in PLAN}
    source = {}
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(".csv"):
            obj = proper.get(name[:-4].lower(), name[:-4])
            header, rows = csv_rows(os.path.join(folder, name))
            if obj in PLAN:
                fix = {c.lower(): c for c in ["Id", "IsDeleted", *(sf for sf, _, _ in PLAN[obj][1])]}
                header = [fix.get(h.lower(), h) for h in header]
            source[obj] = (header, rows)
    lost = [o for o in PLAN if o not in source]
    if lost:
        raise CannotCheck("These files are missing from the export: " + ", ".join(lost))
    return {o: source[o] for o in [*PLAN, *(x for x in source if x not in PLAN)]}


def read_new(path):
    names = [t for t, _ in PLAN.values()] + ["sf_id_map", "needs_person"]
    if os.path.isdir(path):
        tables = {}
        for t in names:
            if not os.path.isfile(os.path.join(path, t + ".csv")):
                raise CannotCheck(f"{path} has no {t}.csv")
            header, rows = csv_rows(os.path.join(path, t + ".csv"))
            tables[t] = [{h: (c if c != "" else None) for h, c in zip(header, r)} for r in rows]
        return tables
    if not os.path.isfile(path):
        raise CannotCheck(f"There is no {path}. Run migrate.py first.")
    db = sqlite3.connect("file:" + os.path.abspath(path).replace("%", "%25").replace("?", "%3f").replace("#", "%23") + "?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        return {t: [{k: None if r[k] is None else str(r[k]) for k in r.keys()} for r in db.execute(f"SELECT * FROM {t}")]
                for t in names}
    except sqlite3.DatabaseError as e:
        raise CannotCheck(f"{path} can't be read: {e}")
    finally:
        db.close()


def right_columns(new):
    """A missing column must be reported as a failed check, not as a crash or a silent pass."""
    for obj, (table, parts) in PLAN.items():
        want = {"id", "salesforce_fields"} | {p.split(":")[0] for _, _, c in parts for p in c.split(",")}
        if new[table] and want - set(new[table][0]):
            raise CannotCheck(f"The new table {table} has no column called {', '.join(sorted(want - set(new[table][0])))}")
    return new


def money(totals):
    return {k: f"{v:,.2f}" if v == round(v, 2) else f"{v:,f}" for k, v in totals.items()}


class Report:
    def __init__(self):
        self.failures, self.look = [], []

    def line(self, ok, text, examples=()):
        print(("  ok    " if ok else "  FAIL  ") + text)
        for e in list(examples)[:3]:
            print("          " + e)
        if not ok:
            self.failures.append(text)

    def look_at(self, text):
        """Something a person must judge. It doesn't fail the check, but it's repeated at the end."""
        print("  LOOK  " + text)
        self.look.append(text)


def one_currency(source, currency):
    """--currency says there is only one. Any file that shows another one proves that wrong."""
    for obj, (header, rows) in source.items():
        for spot, name in enumerate(header):
            if name.lower() == "currencyisocode":
                found = {r[spot] for r in rows if len(r) == len(header) and r[spot] not in ("", currency)}
                if found:
                    raise CannotCheck(f"--currency says {currency}, but {obj} also has {', '.join(sorted(found))[:60]}")


def check(source, new, counts=None, currency=None, others=()):
    report = Report()
    if currency:
        one_currency(source, currency)
    by_id = {t: {r["id"]: r for r in new[t]} for t, _ in PLAN.values()}
    mapped = {(m["object"], m["sf_id"]): m for m in new["sf_id_map"]}
    listed = defaultdict(list)
    for item in new["needs_person"]:
        listed[item["object"], item["source_row"]].append(item)

    # 1. Every source row was moved, or is on the list with a reason that is true
    print("\n1. Is every row accounted for?")
    print(f"  {'':<20}{'In file':>8}{'Moved':>8}{'Listed':>8}{'Lost':>6}")
    lost, both, false_reason, moved, waiting = [], [], [], {}, []
    for obj, (header, rows) in source.items():
        tally = Counter()
        for n, cells in enumerate(rows, 1):
            row = dict(zip(header, cells)) if len(cells) == len(header) else {}
            sf_id = long_id(row.get("Id"))
            where = f"{obj} row {n} {row.get('Id', '')}"
            entry = mapped.get((obj, sf_id))
            is_moved = bool(entry) and entry["source_row"] == str(n) and obj in PLAN \
                and entry["new_id"] in by_id[PLAN[obj][0]]
            held = [i for i in listed[obj, str(n)] if not yes_no(i["moved"])]
            if is_moved and held:
                both.append(where)
            elif is_moved:
                moved[obj, sf_id] = (row, by_id[PLAN[obj][0]][entry["new_id"]], n)
            elif held:
                if not reason_holds(held[0], obj, row, cells, header, sf_id, moved, currency):
                    false_reason.append(f"{where}: {held[0]['reason']}")
                waiting.append(where)
            else:
                lost.append(where)
            tally["moved" if is_moved else "listed" if held else "lost"] += 1
        print(f"  {obj:<20}{len(rows):>8}{tally['moved']:>8}{tally['listed']:>8}{tally['lost']:>6}")
    total = sum(len(rows) for _, rows in source.values())
    report.line(total > 0, f"{total} rows read from the export" if total else "The export has no rows at all, so nothing was proved")
    report.line(not lost, f"{len(lost)} rows are missing without a reason", lost)
    report.line(not both, f"{len(both)} rows are both moved and listed as not moved", both)
    report.line(not false_reason, f"{len(false_reason)} rows were left out for a reason that isn't true", false_reason)
    stray = [f"{t} id {i}" for obj, (t, _) in PLAN.items()
             for i in by_id[t].keys() - {m["new_id"] for (o, _), m in mapped.items() if o == obj and m["source_row"]}]
    stray += [f"{t}: the same id twice" for t in by_id if len(by_id[t]) != len(new[t])]
    report.line(not stray, f"{len(stray)} new records don't come from this export", stray)

    # 2. Every field of every moved row
    print("\n2. Did every field arrive unchanged?")
    short, changed, shifts, day_off, links, unlisted, extras, fields = [], [], Counter(), [], [], [], [], 0
    no_zone = 0
    for (obj, sf_id), (row, got, n) in moved.items():
        extra = {c: v for c, v in row.items() if v != "" and c not in ("Id", "IsDeleted") and c not in [p[0] for p in PLAN[obj][1]]}
        for sf, mark, col in PLAN[obj][1]:
            where = f"{obj} {sf_id} {sf}"
            fields += 1
            if mark == ">":
                want = {}
                for part in col.split(","):
                    column, target = part.split(":")
                    hit = moved.get((target, long_id(row[sf])))
                    want[column] = hit[1]["id"] if hit else None
                if any(got[c] != w for c, w in want.items()):
                    links.append(where)
                elif row[sf] and not any(want.values()):
                    extra[sf] = row[sf]
                    if not any(i["field"] == sf and i["code"] == "link_missing" for i in listed[obj, str(n)]):
                        unlisted.append(where)
                continue
            text = row.get(sf, (currency or "") if sf == "CurrencyIsoCode" else "")
            a, b = meaning(text, mark), safe_meaning(got[col], mark)
            no_zone += mark == "@" and a is not None and not re.search(r"(Z|[+-]\d\d:?\d\d)$", text[10:])
            if a == b:
                continue
            if mark == "=" and b and a and len(b) < len(a) and a.startswith(b.rstrip(".\u2026")):
                short.append(f"{where}: {len(a)} characters became {len(b)}")
            elif mark == "@" and isinstance(b, datetime) and a:
                shifts[b - a] += 1
            elif mark == "%" and isinstance(b, date) and a and abs(b - a) == timedelta(days=1):
                day_off.append(f"{where}: {a} became {b}")
            else:
                changed.append(f"{where}: {text[:30]!r} became {str(got[col])[:30]!r}")
        try:
            same = json.loads(got["salesforce_fields"] or "{}") == extra
        except ValueError:
            same = False
        if not same:
            extras.append(f"{obj} {sf_id}")
    report.line(not short, f"{len(short)} texts were cut short", short)
    report.line(not shifts, f"{sum(shifts.values())} times were shifted",
                [f"{n} are off by exactly {d.total_seconds() / 3600:+g} hours. That is how a time zone mistake looks"
                 for d, n in shifts.most_common(3)])
    report.line(not day_off, f"{len(day_off)} dates moved by one day, usually a time zone mistake", day_off)
    report.line(not changed, f"{len(changed)} other values changed ({fields} fields compared)", changed)
    report.line(not extras, f"{len(extras)} records lost or changed a custom or unmapped field", extras)

    print("\n3. Do the links lead to the right records?")
    report.line(not links, f"{len(links)} links are missing or lead to the wrong record", links)
    report.line(not unlisted, f"{len(unlisted)} broken links are not on the list", unlisted)
    ids = {t: set(rows) for t, rows in by_id.items()}
    orphans = [f"{PLAN[o][0]} {r['id']} {c}" for o in PLAN for r in by_id[PLAN[o][0]].values()
               for _, mark, col in PLAN[o][1] if mark == ">" for c, target in (p.split(":") for p in col.split(","))
               if r[c] is not None and r[c] not in ids[PLAN[target][0]]]
    report.line(not orphans, f"{len(orphans)} links lead to a record that doesn't exist", orphans)

    # 4. The totals people will ask about, added up separately on each side
    print("\n4. Do the deal totals match? Currencies are never added together")
    old, kept, held_back, unread = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal), 0
    stage_old, stage_new, seen = Counter(), Counter(), set()
    names = {i: r["full_name"] for i, r in by_id["users"].items()}
    header, rows = source["Opportunity"]
    for n, cells in enumerate(rows, 1):
        row = dict(zip(header, cells))
        sf_id = long_id(row.get("Id"))
        is_kept = ("Opportunity", sf_id) in moved and moved["Opportunity", sf_id][2] == n
        if not is_kept and (len(cells) != len(header) or row.get("IsDeleted", "").lower() in ("true", "1")
                            or ("Opportunity", sf_id) in moved or sf_id and sf_id in seen):
            continue  # unreadable, deleted, or a second copy of a deal that is counted already
        seen.add(sf_id)
        if is_kept:
            owner = moved.get(("User", long_id(row["OwnerId"])))
            stage_old[row["StageName"], owner[1]["id"] if owner else None] += 1
        try:
            kind = "open" if not yes_no(row["IsClosed"]) else "won" if yes_no(row["IsWon"]) else None
            if kind and row["Amount"]:
                key = (kind, row.get("CurrencyIsoCode", currency) or "no currency")
                old[key] += number(row["Amount"])
                held_back[key] += 0 if is_kept else number(row["Amount"])
        except ValueError:
            unread += 1
    for d in new["deals"]:
        stage_new[d["stage"], d["owner_id"]] += 1
        kind = "open" if safe_meaning(d["is_closed"], "?") is False else "won" if safe_meaning(d["is_won"], "?") is True else None
        if kind and d["amount"]:
            amount = safe_meaning(d["amount"], "#")
            kept[kind, d["currency"] or "no currency"] += amount if isinstance(amount, Decimal) else 0
    print(f"  {'':<16}{'Salesforce':>16}{'New CRM':>16}{'On the list':>16}")
    for key in sorted(old.keys() | kept.keys()):
        cells = money({0: old[key], 1: kept[key], 2: held_back[key]})
        print(f"  {' '.join(key):<16}{cells[0]:>16}{cells[1]:>16}{cells[2]:>16}")
    wrong = [" ".join(k) for k in old.keys() | kept.keys() if old[k] != kept[k] + held_back[k]]
    report.line(not wrong, "Salesforce = new CRM + on the list, for each currency", wrong)
    if unread:
        print(f"  note  {unread} deals on the list have an amount or status that can't be read, so they aren't in these totals")

    print("\n5. Deals per stage and per owner (moved deals)")
    for title, part in (("Stage", 0), ("Owner", 1)):
        print(f"  {title:<24}{'Salesforce':>12}{'New CRM':>10}")
        a, b = Counter(), Counter()
        for side, total_of in ((a, stage_old), (b, stage_new)):
            for key, n in total_of.items():
                side[key[part]] += n
        for key in sorted(a.keys() | b.keys(), key=lambda k: (k is None, str(names.get(k, k)) if part else str(k))):
            label = (names.get(key, "no owner in User.csv") if part else key) or "(empty)"
            print(f"  {label:<24}{a[key]:>12}{b[key]:>10}")
    report.line(stage_old == stage_new, "The same number of deals for every stage and owner together")

    print("\n6. Is the export itself complete?")
    print("  Count Task and Event WITH archived and WITHOUT deleted records. A normal count leaves the archived ones out,")
    print("  and so does a normal export. Then both numbers agree while years of activities are missing.")
    for obj in ("Task", "Event"):
        header, rows = source[obj]
        spot = [h.lower() for h in header].index("isarchived") if "isarchived" in [h.lower() for h in header] else None
        if spot is None:
            report.look_at(f"{obj}.csv has no IsArchived column, so nobody can tell if the archived records are in it")
            continue
        archived = sum(len(r) == len(header) and r[spot].lower() in ("true", "1") for r in rows)
        if archived:
            print(f"  note  {obj}: {archived} of {len(rows)} rows are archived ones. Only the count can prove that none are missing")
        else:
            report.look_at(f"{obj}.csv has no archived record. If you've used Salesforce for over a year, some are probably missing")
    if others:
        report.look_at(f"{len(others)} files in the export folder were NOT read: {', '.join(others[:5])}{' ...' * (len(others) > 5)}")
    swallowed = [f"{obj} row {n} {header[i] if i < len(header) else ''}".rstrip() for obj, (header, rows) in source.items()
                 for n, r in enumerate(rows, 1) for i, text in enumerate(r) if "\n" in text or "\r" in text if rows_inside(text)]
    if swallowed:
        report.look_at(f"{len(swallowed)} values have a line that starts with a Salesforce ID. A misplaced quote may have "
                       f"swallowed whole rows: {', '.join(swallowed[:3])}{' ...' * (len(swallowed) > 3)}")
    if counts is None:
        print("  NOT CHECKED. This script can't see Salesforce. Count the records there and use --counts.")
    else:
        for obj, want in counts.items():
            header, rows = source.get(obj, (["Id"], []))
            have = len({r[header.index("Id")] if "Id" in header and len(r) == len(header) else n for n, r in enumerate(rows)
                        if dict(zip(header, r)).get("IsDeleted", "").lower() not in ("true", "1")})
            if want != have:
                report.line(False, f"{obj}: Salesforce counted {want}, the export has {have}")
        uncounted = [o for o in source if o not in counts]
        report.line(not uncounted, "Every file has a count from Salesforce" if not uncounted
                    else f"No count from Salesforce for {', '.join(uncounted)}")

    print("\n7. Worth knowing")
    used = {d["stage"] for t in ("deals", "deal_history") for d in new[t]}
    unused = [s["name"] for s in new["stages"] if s["name"] not in used]
    print(f"  Stages no deal has used: {', '.join(unused) or 'none'}")
    limits = Counter(f"{obj}.{header[i]}" for obj, (header, rows) in source.items() for r in rows if len(r) == len(header)
                     for i, text in enumerate(r) if len(text) in (255, 1000, 32000))
    print(f"  Texts that are exactly 255, 1,000 or 32,000 characters long, in any column of any file: {sum(limits.values())}"
          + (". Open them. They may have been cut before the export" if limits else ""))
    for place, n in limits.most_common(5):
        print(f"    {n:>5}  {place}")
    if no_zone:
        report.look_at(f"Times without a time zone in the file: {no_zone}. They were read as UTC. Compare a few with Salesforce")
    else:
        print("  Times without a time zone in the file: 0")
    strange = Counter(f"{obj}.{header[i] if i < len(header) else 'extra value'}" for obj, (header, rows) in source.items()
                      for r in [header, *rows] for i, text in enumerate(r) if STRANGE.search(text))
    if strange:
        report.look_at(f"Texts with a control or replacement character: {sum(strange.values())}. The export may have the wrong encoding: "
                       + ", ".join(f"{place} ({n})" for place, n in strange.most_common(3)) + " ..." * (len(strange) > 3))
    else:
        print("  Texts with a control or replacement character: 0")

    review = sum(yes_no(i["moved"]) for i in new["needs_person"])
    print("\n" + "=" * 78)
    if report.failures:
        print(f"FAIL: {len(report.failures)} checks failed. Don't switch over.")
        return 1
    print("PASS: every row in the export was moved, or is on the list with a reason.")
    if waiting:
        print(f"NOT FINISHED: {len(waiting)} rows were NOT moved. A person has to decide about each one.")
    if review:
        print(f"Also: {review} notes about rows that were moved but need a look.")
    for text in report.look:
        print(f"LOOK FIRST: {text}")
    if counts is None:
        print("This does not prove the export was complete. See part 6.")
    return 0


def safe_meaning(text, mark):
    """Values in the new tables may be broken. Give back the raw text then, so it counts as a difference."""
    try:
        return meaning(text, mark)
    except (ValueError, OverflowError):
        return "unreadable: " + str(text)


def reason_holds(item, obj, row, cells, header, sf_id, moved, currency):
    """Don't trust the list. Look at the source row again and see if the reason is true."""
    try:
        raw = json.loads(item["raw"] or "")
    except ValueError:
        return False
    if raw != (row if isinstance(raw, dict) else cells):
        return False
    code = item["code"]
    if code == "bad_row":
        return len(cells) != len(header)
    if code == "no_table":
        return obj not in PLAN
    if code == "bad_id":
        return sf_id is None
    if code == "deleted":
        return row.get("IsDeleted", "").lower() in ("true", "1")
    if code == "repeat":
        return (obj, sf_id) in moved
    if code == "no_parent":
        return obj == "OpportunityHistory" and ("Opportunity", long_id(row.get("OpportunityId"))) not in moved
    if code == "no_currency":
        return bool(row.get("Amount")) and not row.get("CurrencyIsoCode", currency)
    if code == "bad_value" and obj in PLAN and row:
        for sf, mark, _ in PLAN[obj][1]:
            text = row.get(sf, "")
            try:
                if mark != ">":
                    meaning(text, mark)
                if sf == "CurrencyIsoCode" and text and not re.fullmatch("[A-Z]{3}", text):
                    return True
            except (ValueError, OverflowError):
                return True
    return False


def read_counts(path):
    header, rows = csv_rows(path)
    if [h.lower() for h in header[:2]] != ["object", "records"]:
        raise CannotCheck(f"{path} needs two columns: Object,Records")
    try:
        return {r[0]: int(r[1].replace(",", "")) for r in rows}
    except (ValueError, IndexError):
        raise CannotCheck(f"{path} has a count that isn't a whole number")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a Salesforce export against the new tables.")
    ap.add_argument("--export", default=os.path.join(HERE, "sample-export"))
    ap.add_argument("--new", default=os.path.join("out", "crm.db"), help="crm.db, or a folder with one CSV per table")
    ap.add_argument("--counts", help="CSV with the columns Object,Records, counted in Salesforce")
    ap.add_argument("--currency", help="the same value you gave migrate.py")
    args = ap.parse_args(argv)
    try:
        print(f"Comparing {args.export} with {args.new}")
        with localcontext() as exact:
            exact.prec = 100_000  # the normal 28 digits would round a very long amount, or crash on it
            return check(read_source(args.export), right_columns(read_new(args.new)),
                         read_counts(args.counts) if args.counts else None, args.currency, not_read(args.export))
    except (CannotCheck, OSError) as e:
        print(f"COULD NOT CHECK. This is not a pass. {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
