"""Run: python3 -m unittest discover -s tests"""
import contextlib, csv, io, os, re, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import check
import migrate


def run(program, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = program.main(list(args))
    return code, out.getvalue() + err.getvalue()


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.export = os.path.join(self.dir, "export")
        self.out = os.path.join(self.dir, "out")
        self.db = os.path.join(self.out, "crm.db")
        shutil.copytree(os.path.join(ROOT, "sample-export"), self.export)

    def migrate(self, *more):
        return run(migrate, "--export", self.export, "--out", self.out, *more)

    def check(self, *more):
        return run(check, "--export", self.export, "--new", self.db, *more)

    def edit(self, obj, change):
        """Change the rows of one export file. `change` gets a list of dicts and may return a new list."""
        path = os.path.join(self.export, obj + ".csv")
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        names = list(rows[0])
        rows = change(rows) or rows
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0] if rows else names, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    def sql(self, text, *values):
        db = sqlite3.connect(self.db)
        with db:
            found = db.execute(text, values).fetchall()
        db.close()
        return found

    def codes(self, obj=None):
        return [c for o, c in self.sql("SELECT object, code FROM needs_person") if obj in (None, o)]


class Sample(Case):
    def test_passes_and_says_what_is_left(self):
        self.assertEqual(self.migrate()[0], 0)
        code, text = self.check("--counts", os.path.join(ROOT, "sample-counts.csv"))
        self.assertEqual(code, 0, text)
        self.assertIn("PASS", text)
        self.assertIn("NOT FINISHED: 12 rows were NOT moved", text)

    def test_the_planted_trouble_is_found(self):
        self.migrate()
        found = {c: self.codes().count(c) for c in self.codes()}
        self.assertEqual(found, {"deleted": 1, "no_currency": 1, "repeat": 2, "no_parent": 5, "no_table": 3, "no_company": 2,
                                 "same_email": 2, "same_company": 2, "unknown_stage": 1, "link_missing": 2, "inactive_owner": 18})
        reasons = [r for r, in self.sql("SELECT reason FROM needs_person WHERE code IN ('same_email', 'repeat')")]
        self.assertEqual(sum("OPTED OUT" in r for r in reasons), 2)
        self.assertEqual(sum("DIFFERENT" in r for r in reasons), 1)

    def test_values_worked_out_by_hand(self):
        self.migrate()
        # Two IDs that differ in one capital letter are two companies
        self.assertEqual(self.sql("SELECT name FROM companies WHERE id IN (23, 24) ORDER BY id"), [("Demo Company 023",), ("Demo Company 024",)])
        ids = [i for i, in self.sql("SELECT sf_id FROM sf_id_map WHERE object = 'Account' AND new_id IN (23, 24)")]
        self.assertEqual(len({i.lower()[:15] for i in ids}), 1)
        # Line breaks, quotes and accents survive
        self.assertEqual(self.sql("SELECT description FROM companies WHERE id = 11")[0][0],
                         'Two sites.\nCall the front desk first, then ask for "Sam".\r\nInvoice by post; café entrance.')
        # The parent company comes later in the file
        self.assertEqual(self.sql("SELECT parent_id FROM companies WHERE id = 5"), [(10,)])
        # 1.25E7 is 12.5 million
        self.assertEqual(len(self.sql("SELECT 1 FROM deals WHERE amount = '12500000'")), 1)
        # An evening call in New York keeps its UTC time and its local date
        self.assertEqual(self.sql("SELECT starts_at, event_on FROM events WHERE id = 1"), [("2026-01-23T02:30:00Z", "2026-01-22")])
        # A converted lead still leads to its contact and deal
        self.assertEqual(self.sql("SELECT converted_company_id, converted_person_id, converted_deal_id FROM leads WHERE id = 3"), [(4, 3, 3)])
        self.assertEqual(self.sql("SELECT opted_out_of_email FROM people WHERE id = 8"), [(1,)])

    def test_export_is_never_changed(self):
        def content():
            return {n: Path(os.path.join(self.export, n)).read_bytes() for n in os.listdir(self.export)}
        before = content()
        self.migrate(), self.check()
        self.assertEqual(content(), before)


class Rerun(Case):
    def test_nothing_is_added_twice(self):
        tables = [*migrate.TABLE_OF.values(), "sf_id_map", "needs_person"]
        self.migrate()
        before = {t: self.sql(f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables}
        self.migrate()
        self.assertEqual({t: self.sql(f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables}, before)

    def test_newer_export_in_another_order_updates_the_same_records(self):
        self.migrate()
        ids = dict(self.sql("SELECT sf_id, new_id FROM sf_id_map WHERE object = 'Account'"))
        def change(rows):
            rows[0]["Name"] = "Renamed"
            return [{**rows[0], "Id": "001000DemoA0099"}] + rows[::-1]
        self.edit("Account", change)
        self.migrate()
        after = dict(self.sql("SELECT sf_id, new_id FROM sf_id_map WHERE object = 'Account'"))
        self.assertEqual({k: after[k] for k in ids}, ids)
        self.assertEqual(len(after), 25)
        self.assertEqual(self.sql("SELECT name FROM companies WHERE id = 1"), [("Renamed",)])
        self.assertEqual(self.check()[0], 0)

    def test_record_that_disappeared_fails_the_check(self):
        self.migrate()
        self.edit("Event", lambda rows: rows[:-1])
        self.migrate()
        self.assertEqual(self.codes("Event").count("gone"), 1)
        code, text = self.check()
        self.assertEqual(code, 1)
        self.assertIn("1 new records don't come from this export", text)

    def test_your_decisions_are_not_overwritten(self):
        self.migrate()
        first = os.path.join(self.out, "needs-a-person.csv")
        with open(first, "a") as f:
            f.write("my notes")
        self.migrate()
        self.assertTrue(Path(first).read_text().endswith("my notes"))
        self.assertTrue(os.path.exists(os.path.join(self.out, "needs-a-person-2.csv")))


class DamageIsNoticed(Case):
    """Break the new tables after a good migration. check.py must fail, and say what is wrong."""
    DAMAGE = {
        "a deal is missing": ("DELETE FROM deals WHERE id = 5", "missing without a reason"),
        "its map entry is missing too": ("DELETE FROM sf_id_map WHERE object = 'Task' AND new_id = 5", "missing without a reason"),
        "a listed row is forgotten": ("DELETE FROM needs_person WHERE code = 'deleted'", "missing without a reason"),
        "a false excuse": ("UPDATE needs_person SET code = 'deleted' WHERE code = 'no_currency'", "isn't true"),
        "false: it's a repeat": ("UPDATE needs_person SET code = 'repeat' WHERE code = 'no_currency'", "isn't true"),
        "false: no table for it": ("UPDATE needs_person SET code = 'no_table' WHERE code = 'no_currency'", "isn't true"),
        "false: the ID is bad": ("UPDATE needs_person SET code = 'bad_id' WHERE code = 'no_currency'", "isn't true"),
        "false: the row is bad": ("UPDATE needs_person SET code = 'bad_row' WHERE code = 'no_currency'", "isn't true"),
        "false: a value is bad": ("UPDATE needs_person SET code = 'bad_value' WHERE code = 'no_currency'", "isn't true"),
        "false: no currency": ("UPDATE needs_person SET code = 'no_currency' WHERE code = 'repeat'", "isn't true"),
        "false: its deal is gone": ("UPDATE needs_person SET code = 'no_parent' WHERE code = 'repeat'", "isn't true"),
        "a reason nobody knows": ("UPDATE needs_person SET code = 'because' WHERE code = 'deleted'", "isn't true"),
        "the listed row can't be read": ("UPDATE needs_person SET raw = '{' WHERE code = 'deleted'", "isn't true"),
        "custom fields can't be read": ("UPDATE people SET salesforce_fields = '{' WHERE id = 3", "1 records lost or changed a custom"),
        "custom fields are gone": ("UPDATE people SET salesforce_fields = '' WHERE id = 3", "1 records lost or changed a custom"),
        "a listed row lost its data": ("UPDATE needs_person SET raw = '{}' WHERE code = 'no_currency'", "isn't true"),
        "moved and on the list": ("UPDATE needs_person SET moved = 0 WHERE code = 'no_company'", "both moved and listed"),
        "a record from nowhere": ("INSERT INTO companies (name, salesforce_fields) VALUES ('Ghost', '{}')", "don't come from this export"),
        "text cut short": ("UPDATE companies SET description = substr(description, 1, 30) WHERE id = 11", "1 texts were cut short"),
        "line breaks replaced": ("UPDATE companies SET description = replace(description, char(13, 10), ' ')", "other values changed"),
        "all times 5 hours off": ("UPDATE events SET starts_at = strftime('%Y-%m-%dT%H:%M:%SZ', starts_at, '-5 hours')", "off by exactly -5 hours"),
        "one day early": ("UPDATE deals SET close_on = date(close_on, '-1 day') WHERE id = 7", "1 dates moved by one day"),
        "amount changed": ("UPDATE deals SET amount = amount + 1 WHERE id = 3", "other values changed"),
        "empty amount became 0": ("UPDATE deals SET amount = '0' WHERE amount IS NULL", "other values changed"),
        "currency changed": ("UPDATE deals SET currency = 'USD' WHERE currency = 'EUR'", "for each currency"),
        "opt-out lost": ("UPDATE people SET opted_out_of_email = 0", "other values changed"),
        "custom field lost": ("UPDATE people SET salesforce_fields = json_remove(salesforce_fields, '$.Interests__c')", "custom or unmapped"),
        "contact at the wrong company": ("UPDATE people SET company_id = 1 WHERE id = 3", "lead to the wrong record"),
        "link dropped": ("UPDATE tasks SET deal_id = NULL WHERE id = 4", "lead to the wrong record"),
        "link to nobody": ("UPDATE deals SET owner_id = 999 WHERE id = 4", "doesn't exist"),
        "broken link not listed": ("DELETE FROM needs_person WHERE code = 'link_missing'", "not on the list"),
        "wrong stage": ("UPDATE deals SET stage = 'New' WHERE id = 4", "stage and owner"),
        "wrong owner": ("UPDATE deals SET owner_id = 6", "stage and owner"),
        "two names swapped": ("UPDATE leads SET last_name = CASE id WHEN 1 THEN 'Lead 002' ELSE 'Lead 001' END WHERE id IN (1, 2)", "2 other values changed"),
        "a date that isn't one": ("UPDATE deals SET close_on = 'soon' WHERE id = 4", "other values changed"),
    }

    def test_every_kind_of_damage(self):
        self.migrate()
        good = Path(self.db).read_bytes()
        for name, (damage, message) in self.DAMAGE.items():
            with self.subTest(name):
                with open(self.db, "wb") as f:
                    f.write(good)
                self.sql(damage)
                code, text = self.check()
                self.assertEqual(code, 1, name)
                self.assertTrue(any(message in line for line in text.splitlines() if "ok " not in line[:6]), text)
                self.assertNotIn("PASS", text)

    def test_a_false_no_currency_about_a_deal_that_has_one(self):
        self.migrate()
        self.edit("Opportunity", lambda rows: rows[37].update(CurrencyIsoCode="USD"))
        raw = [r for r, in self.sql("SELECT raw FROM needs_person WHERE code = 'no_currency'")][0]
        self.sql("UPDATE needs_person SET raw = ? WHERE code = 'no_currency'", raw.replace('"CurrencyIsoCode": ""', '"CurrencyIsoCode": "USD"'))
        code, text = self.check()
        self.assertEqual(code, 1)
        self.assertIn("1 rows were left out for a reason that isn't true", text)

    def test_counts_from_salesforce(self):
        self.migrate()
        path = os.path.join(self.dir, "counts.csv")
        for text, message in (("Object,Records\nContact,41\n", "Salesforce counted 41, the export has 39"),
                              ("Object,Records\nContact,39\nCase,12\n", "Case: Salesforce counted 12, the export has 0"),
                              ("Object,Records\nContact,39\n", "No count from Salesforce for")):
            with open(path, "w") as f:
                f.write(text)
            code, out = self.check("--counts", path)
            self.assertEqual(code, 1)
            self.assertIn(message, out)


class OddInput(Case):
    def moved_or_listed(self):
        self.assertEqual(self.migrate()[0], 0)
        code, text = self.check()
        self.assertEqual(code, 0, text)

    def test_date_formats(self):
        for text, expected in (("2026-03-01T04:30:00.000Z", "2026-03-01T04:30:00Z"), ("2026-03-01 04:30:00", "2026-03-01T04:30:00Z"),
                               ("2026-03-01T04:30:00.000+0000", "2026-03-01T04:30:00Z"), ("2026-02-28T23:30:00-05:00", "2026-03-01T04:30:00Z"),
                               ("2026-03-01T10:00:00+05:30", "2026-03-01T04:30:00Z"), ("2026-03-01T18:30:00.000+1400", "2026-03-01T04:30:00Z")):
            self.assertEqual(migrate.convert(text, "datetime"), expected)
            self.assertEqual(check.moment(text).isoformat(), "2026-03-01T04:30:00+00:00")
        for text in ("2026-03-01", "2026-03-01T00:00:00.000Z", "2026-03-01 00:00:00"):
            self.assertEqual(migrate.convert(text, "date"), "2026-03-01")
            self.assertEqual(str(check.day(text)), "2026-03-01")
        for text in ("3/4/2026", "2026-02-30", "2026-03-01T04:30:00Z", "2026-03-01x", "46082"):
            for reader in (lambda t: migrate.convert(t, "date"), check.day):
                with self.assertRaises(ValueError, msg=text):
                    reader(text)

    def test_ids(self):
        # These two differ only in capitals, so they are two records. Salesforce's help article 000385066 has the rule
        for program in (migrate.id18, check.long_id):
            self.assertNotEqual(program("000000000000Abc"), program("000000000000aBC"))
            self.assertEqual(program("000000000000Abc"), "000000000000AbcAAE")
            for bad in ("", "000000000000AbcAAA", "000000000000abcAAE", "0000000000", "000000000000Ab\n", "0000000000000é1"):
                self.assertIsNone(program(bad), bad)

    def test_short_ids_find_their_records(self):
        def shorten(rows):
            for r in rows:
                r["Id"], r["AccountId"] = r["Id"][:15], r["AccountId"][:15]
        self.edit("Contact", shorten)
        self.moved_or_listed()
        self.assertEqual(self.sql("SELECT company_id FROM people WHERE id = 1"), [(2,)])

    def test_bad_rows_are_listed_not_lost(self):
        def change(rows):
            rows[0]["CloseDate"] = "3/4/2026"
            rows[1]["Amount"] = "$12,000"
            rows[2]["IsClosed"] = "maybe"
            rows[3]["Id"] = rows[3]["Id"].lower()
            rows[4]["Amount"] = "NaN"
        self.edit("Opportunity", change)
        with open(os.path.join(self.export, "Task.csv"), "a", encoding="utf-8") as f:
            f.write('too,short\n' + ',' * 40 + '\n')
        self.moved_or_listed()
        self.assertEqual(sorted(c for c in self.codes("Opportunity") if c.startswith("bad")), ["bad_id"] + ["bad_value"] * 4)
        self.assertEqual(self.codes("Task").count("bad_row"), 2)
        self.assertIn("no_parent", self.codes("OpportunityHistory"))

    def test_first_copy_unreadable_second_copy_good(self):
        self.edit("Opportunity", lambda rows: [{**rows[5], "CloseDate": "soon"}] + rows)
        self.moved_or_listed()

    def test_capital_headings_utf16_and_shuffled_columns(self):
        path = os.path.join(self.export, "Account.csv")
        with open(path, encoding="utf-8", newline="") as f:
            rows = [r[::-1] for r in csv.reader(f)]
        with open(path, "w", encoding="utf-16", newline="") as f:
            csv.writer(f).writerows([[h.upper() for h in rows[0]]] + rows[1:])
        self.migrate()
        self.assertEqual(self.sql("SELECT name, parent_id FROM companies WHERE id = 5"), [("Demo Company 005", 10)])
        self.assertEqual(self.check()[0], 0)

    def test_one_currency(self):
        for obj in ("Account", "Contact", "Lead", "Opportunity", "OpportunityHistory"):
            self.edit(obj, lambda rows: [{k: v for k, v in r.items() if k != "CurrencyIsoCode"} for r in rows])
        code, text = self.migrate()
        self.assertEqual(code, 2)
        self.assertIn("--currency", text)
        self.assertEqual(self.migrate("--currency", "GBP")[0], 0)
        self.assertEqual(self.sql("SELECT DISTINCT currency FROM deals"), [("GBP",)])
        self.assertEqual(self.check("--currency", "GBP")[0], 0)
        self.assertEqual(self.check("--currency", "USD")[0], 1)

    def test_very_long_and_nasty_text(self):
        nasty = "'; DROP TABLE deals; -- \\copy :x $$ \U0001f600 \u202e" + "x" * 200_000
        self.edit("Account", lambda rows: rows[0].update(Name="=1+1", Description=nasty))
        self.edit("Contact", lambda rows: rows[0].update(Email="@SUM(1)", AccountId=""))
        self.moved_or_listed()
        self.assertEqual(self.sql("SELECT description FROM companies WHERE id = 1")[0][0], nasty)
        script = Path(os.path.join(self.out, "load-postgres.sql")).read_text("utf-8")
        self.assertIn("'''; DROP TABLE deals; --", script)

    def test_list_is_safe_to_open_in_a_spreadsheet(self):
        self.edit("Account", lambda rows: rows[0].update(Id="=cmd()"))
        self.migrate()
        with open(os.path.join(self.out, "needs-a-person.csv"), encoding="utf-8", newline="") as f:
            cells = [c for row in csv.reader(f) for c in row]
        self.assertIn("'=cmd()", cells)
        self.assertFalse([c for c in cells if c[:1] in tuple("=+-@")])


class LookFirst(Case):
    """Things the check can't judge. It must say so in the last lines, also when everything else passes."""
    def looks(self, *more):
        self.assertEqual(self.migrate()[0], 0)
        code, text = self.check(*more)
        self.assertEqual(code, 0, text)
        return [line for line in text.split("=" * 78)[1].splitlines() if line.startswith("LOOK FIRST")], text

    def test_sample_has_nothing_to_look_at_first(self):
        self.assertEqual(self.looks()[0], [])

    def test_archived_activities_left_out_of_export_and_count(self):
        # A normal export and a normal count both leave them out, so the two numbers agree
        self.edit("Task", lambda rows: [r for r in rows if r["IsArchived"] == "false"])
        path = os.path.join(self.dir, "counts.csv")
        Path(path).write_text(Path(ROOT, "sample-counts.csv").read_text().replace("Task,50", "Task,16"))
        found, text = self.looks("--counts", path)
        self.assertIn("Every file has a count from Salesforce", text)
        self.assertEqual(len(found), 1)
        self.assertIn("Task.csv has no archived record", found[0])
        self.assertIn("WITH archived and WITHOUT deleted", text)

    def test_no_isarchived_column(self):
        self.edit("Event", lambda rows: [{k: v for k, v in r.items() if k != "IsArchived"} for r in rows])
        found, _ = self.looks()
        self.assertEqual(len(found), 1)
        self.assertIn("Event.csv has no IsArchived column", found[0])

    def test_swallowed_rows(self):
        # One quote too many at the start of a note, and one at its end three rows later. Both readers accept this
        path = Path(self.export, "Site_Visit__c.csv")
        ids = [r.split(",")[0].strip('"') for r in path.read_text().splitlines()[1:]]
        path.write_text(f'Id,Name,Result__c\n{ids[0]},One,"fine\n{ids[1]},Two,fine\n{ids[2]},Three,fine"\n')
        self.edit("Account", lambda rows: rows[0].update(Description=f'Note\n"{ids[0][:15]}","x"'))
        found, _ = self.looks()
        self.assertEqual(len(found), 1)
        self.assertIn("2 values have a line that starts with a Salesforce ID", found[0])
        self.assertIn("Site_Visit__c row 1 Result__c", found[0])
        self.assertEqual(self.codes("Account").count("swallowed"), 1)

    def test_normal_line_breaks_are_not_swallowed_rows(self):
        self.edit("Account", lambda rows: rows[0].update(Description="Note\nrecommendations, and more\n2026-01-01, call\nA1"))
        self.assertEqual(self.looks()[0], [])
        self.assertNotIn("swallowed", self.codes())

    def test_unread_files_are_named(self):
        os.makedirs(os.path.join(self.export, "part 2"))
        shutil.copy(os.path.join(self.export, "Task.csv"), os.path.join(self.export, "part 2"))
        for name in ("export-2.zip", ".DS_Store"):
            Path(self.export, name).write_bytes(b"x")
        code, text = self.migrate()
        self.assertIn("NOT READ: 2 other files in the export folder: export-2.zip, " + os.path.join("part 2", "Task.csv"), text)
        found, _ = self.looks()
        self.assertEqual(len(found), 1)
        self.assertIn("2 files in the export folder were NOT read: export-2.zip, " + os.path.join("part 2", "Task.csv"), found[0])

    def test_texts_that_may_have_been_cut(self):
        def total():
            return re.search(r"any column of any file: (\d+)", self.looks()[1])[1]
        self.assertEqual(total(), "1")  # the planted one
        self.edit("Account", lambda rows: rows[0].update(Region__c="x" * 255))
        self.edit("Site_Visit__c", lambda rows: rows[0].update(Result__c="x" * 1000))
        self.edit("Contact", lambda rows: rows[29].update(Title="x" * 32000))  # deleted, so it isn't moved
        self.edit("Lead", lambda rows: rows[0].update(Company="x" * 254))
        self.assertEqual(total(), "4")
        self.assertIn("1  Site_Visit__c.Result__c", self.check()[1])

    def test_times_without_a_zone(self):
        def total():
            return re.search(r"Times without a time zone in the file: (\d+)", self.looks()[1])[1]
        self.assertEqual(total(), "0")
        self.edit("Event", lambda rows: rows[0].update(StartDateTime="2026-01-23 02:30:00", EndDateTime="2026-01-23T03:15:00.000+0000"))
        self.assertEqual(total(), "1")
        self.assertEqual(len(self.looks()[0]), 1)
        self.assertIn("Times without a time zone in the file: 1", self.looks()[0][0])

    def test_signs_of_a_wrong_encoding(self):
        for bad in ("caf\ufffd", "it\x92s", "a\x01b", "a\x7fb"):
            with self.subTest(repr(bad)):
                self.edit("Account", lambda rows: rows[0].update(Name=bad))
                found, _ = self.looks()
                self.assertEqual(len(found), 1)
                self.assertIn("Account.Name (1)", found[0])
        self.edit("Account", lambda rows: rows[0].update(Name="Caf\u00e9 \u65e5\u672c \U0001f600\ttab\r\nline\u00a0end"))
        self.assertEqual(self.looks()[0], [])
        self.edit("Site_Visit__c", lambda rows: rows[0].update(Result__c="\ufffd"))  # a file without a table
        self.edit("Contact", lambda rows: rows[29].update(Title="\x85"))             # a deleted row
        found, _ = self.looks()
        self.assertIn("Texts with a control or replacement character: 2", found[0])

    def test_one_archived_row_still_points_to_the_count(self):
        self.edit("Task", lambda rows: [r for r in rows if r["IsArchived"] == "false"] + [r for r in rows if r["IsArchived"] == "true"][:1])
        found, text = self.looks()
        self.assertEqual(found, [])
        self.assertIn("Task: 1 of 17 rows are archived ones. Only the count can prove that none are missing", text)

    def test_very_long_amounts(self):
        for amount in ("1234567890123456789012345678.25", "9" * 400, "1E99"):
            self.edit("Opportunity", lambda rows: rows[0].update(Amount=amount, IsClosed="false"))
            self.looks()
        self.sql("UPDATE deals SET amount = amount || '.01' WHERE id = 1")
        self.assertEqual(self.check()[0], 1)


class Refusals(Case):
    def refused(self, message, *more):
        code, text = self.migrate(*more)
        self.assertEqual(code, 2, text)
        self.assertIn(message, text)

    def test_missing_file_column_or_header(self):
        os.remove(os.path.join(self.export, "Task.csv"))
        self.refused("Task.csv")
        self.assertEqual(self.check()[0], 2)
        Path(self.export, "Task.csv").write_bytes(b"")
        self.refused("empty")
        self.edit("Event", lambda rows: [{k: v for k, v in r.items() if k != "WhoId"} for r in rows])
        os.remove(os.path.join(self.export, "Task.csv"))
        shutil.copy(os.path.join(ROOT, "sample-export", "Task.csv"), self.export)
        self.refused("no column called WhoId")

    def test_names_that_differ_only_in_capitals(self):
        names = os.listdir(self.export)
        self.assertEqual(len(migrate.csv_names(names)), 10)
        self.assertEqual(check.same_but_for_capitals(names), [])
        # A Mac disk can't hold both files, so pretend that the folder lists them
        self.migrate()
        real = os.listdir
        for extra in ("account.csv", "Account.CSV", "SITE_VISIT__C.csv"):
            with mock.patch("os.listdir", lambda p: real(p) + [extra] * (p == self.export)):
                self.refused("differ only in capitals")
                code, text = self.check()
                self.assertEqual(code, 2)
                self.assertIn("differ only in capitals", text)
                self.assertIn(extra, text)

    def test_currency_that_the_files_deny(self):
        self.migrate()
        self.edit("Opportunity", lambda rows: [{k: v for k, v in r.items() if k != "CurrencyIsoCode"} for r in rows])
        self.refused("Account.csv also has EUR", "--currency", "USD")
        code, text = self.check("--currency", "USD")
        self.assertEqual(code, 2)
        self.assertIn("--currency says USD", text)
        shutil.rmtree(self.out)
        # Also in a file without a table, and when the heading is written in capitals
        for obj in ("Account", "Contact", "Lead", "OpportunityHistory"):
            self.edit(obj, lambda rows: [r.update(CurrencyIsoCode="USD") for r in rows] and None)
        self.assertEqual(self.migrate("--currency", "USD")[0], 0)
        self.assertEqual(self.check("--currency", "USD")[0], 0)
        self.edit("Site_Visit__c", lambda rows: [{**r, "CURRENCYISOCODE": "GBP"} for r in rows])
        self.refused("Site_Visit__c.csv also has GBP", "--currency", "USD")
        self.assertEqual(self.check("--currency", "USD")[0], 2)

    def test_broken_quotes_and_encoding(self):
        path = os.path.join(self.export, "Task.csv")
        with open(path, "ab") as f:
            f.write(b'"never closed')
        self.refused("can't be read")
        with open(path, "wb") as f:
            f.write(b'Id,Subject\n1,a\0b\n')
        self.refused("NUL")
        with open(path, "wb") as f:
            f.write("Id,Näme\n".encode("latin-1"))
        self.refused("UTF-8")

    def test_other_peoples_files_are_left_alone(self):
        os.mkdir(self.out)
        mine = os.path.join(self.out, "crm.db")
        db = sqlite3.connect(mine)
        db.execute("CREATE TABLE deals (precious)")
        db.commit(), db.close()
        before = Path(mine).read_bytes()
        self.refused("was not made by this script")
        self.assertEqual(Path(mine).read_bytes(), before)
        os.rename(mine, os.path.join(self.out, "notes.txt"))
        self.refused("already has other files")
        self.out = os.path.join(self.export, "out")
        self.refused("outside the export folder")

    def test_two_runs_at_once(self):
        self.migrate()
        other = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")
        self.refused("Another run is using this folder")

    def test_a_crash_saves_nothing(self):
        self.migrate()
        self.edit("Account", lambda rows: rows[0].update(Name="Half done"))
        real = migrate.postgres_sql
        def broken(db):
            yield "x"
            raise OSError("disk full")
        migrate.postgres_sql = broken
        self.addCleanup(setattr, migrate, "postgres_sql", real)
        self.refused("disk full")
        self.assertEqual(self.sql("SELECT name FROM companies WHERE id = 1"), [("Demo Company 001",)])
        self.assertEqual(sorted(os.listdir(self.out)), ["crm.db", "load-postgres.sql", "needs-a-person.csv"])

    def test_files_that_cant_be_put_in_place(self):
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            code, text = self.migrate()
        self.assertEqual(code, 2)
        self.assertIn("crm.db was saved", text)
        self.assertNotIn("Nothing was saved", text)
        self.assertEqual(self.migrate()[0], 0)
        self.assertEqual(self.check()[0], 0)

    def test_nothing_to_check_is_not_a_pass(self):
        for name in os.listdir(self.export):
            path = os.path.join(self.export, name)
            with open(path, encoding="utf-8") as f:
                head = f.readline()
            with open(path, "w", encoding="utf-8") as f:
                f.write(head)
        self.assertEqual(self.migrate()[0], 0)
        code, text = self.check()
        self.assertEqual(code, 1)
        self.assertIn("nothing was proved", text)


class Postgres(unittest.TestCase):
    def test_same_columns_as_sqlite(self):
        text = Path(os.path.join(ROOT, "postgres", "tables.sql")).read_text("utf-8")
        written = {t: re.findall(r"^  ([a-z_]+) ", body, re.M) for t, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\);", text, re.S)}
        for obj, table in migrate.TABLE_OF.items():
            self.assertEqual(written[table], ["id"] + [c[0] for c in migrate.columns(obj)])

    def test_load_file_never_writes_over_a_filled_table(self):
        """postgres/check.sh tries this for real. This test only guards the text, for people without Docker."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        run(migrate, "--out", os.path.join(folder, "out"))
        text = Path(folder, "out", "load-postgres.sql").read_text("utf-8")
        for line in text.splitlines():
            if line.startswith("INSERT INTO"):
                self.assertTrue(line.startswith("INSERT INTO load_"), line[:80])
        self.assertNotRegex(text, r"(?m)^\s*(DELETE|UPDATE|TRUNCATE|DROP)\b|ON CONFLICT")
        self.assertIn("IF filled AND other <> ''", text)
        self.assertIn("setval(pg_get_serial_sequence(%1$L, %2$L), coalesce(max(id), 0) + 1, false)", text)
        every = "ARRAY['" + "', '".join([*migrate.TABLE_OF.values(), "sf_id_map", "needs_person"]) + "']"
        self.assertEqual(text.count(every), 2)  # once to compare, once to fill


if __name__ == "__main__":
    unittest.main()
