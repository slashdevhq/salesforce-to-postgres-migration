"""Run: python3 -m unittest discover -s tests"""
import contextlib, csv, io, os, re, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path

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
                               ("2026-03-01T04:30:00.000+0000", "2026-03-01T04:30:00Z"), ("2026-02-28T23:30:00-05:00", "2026-03-01T04:30:00Z")):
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
        # The example on Salesforce's field types page: these two 15-character IDs are different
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
        for obj in ("Account", "Opportunity", "OpportunityHistory"):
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


if __name__ == "__main__":
    unittest.main()
