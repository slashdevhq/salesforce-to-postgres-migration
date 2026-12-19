<a href="https://slashdev.io/playbooks/custom-crm-vs-salesforce-3-year-tco"><img src="assets/banner.jpg" alt="Move from Salesforce to your own PostgreSQL CRM and prove nothing was lost. Migration script, completeness check, switch-over plan and templates. By Slashdev" width="100%"></a>

# Salesforce to PostgreSQL: move your CRM data and prove nothing was lost

**To move off Salesforce, export every object as CSV, load it into plain tables that keep the Salesforce IDs, and compare every row and field with the export before anyone switches. Do it at least twice: one rehearsal, then the real day.** The records are the easy part. Automations, reports, permissions and formulas aren't in the export, and they take most of the planning.

This repo has a [script that moves the data](migrate.py), a [second script that checks it](check.py), [PostgreSQL tables](postgres/tables.sql), a made-up export to practise on, and [templates](#templates) for the parts no script can do.

It covers how to move. For what to build, see the [custom CRM blueprint](https://github.com/slashdevhq/custom-crm-blueprint). To compare the cost of staying and leaving, read [our three-year cost comparison](https://slashdev.io/playbooks/custom-crm-vs-salesforce-3-year-tco).

**Last checked: December 19, 2026.** We're not affiliated with Salesforce.

**On this page:** [Should you leave?](#should-you-leave-salesforce) · [The steps](#the-steps) · [Try it](#try-it-on-the-made-up-export) · [What the check proves](#what-the-check-proves-and-what-it-cant) · [Your own export](#use-your-own-export) · [PostgreSQL](#load-it-into-postgresql) · [What people forget](#what-people-forget) · [Templates](#templates) · [Questions](#common-questions)

---

## Should you leave Salesforce?

**Often, no.** Salesforce does a great deal that you'd have to build, run and pay for yourself.

| What's true for you | Best choice |
|---|---|
| It works, but it's cluttered and people avoid it | **Stay and clean up.** A new system with the same habits has the same problems |
| You use many of its products, or packages that depend on it | **Stay.** You'd be replacing several systems, not one |
| Nobody on your side would own a new system | **Stay.** Your own CRM needs someone to look after it every year |
| One team or process doesn't fit | **Stay and add to it.** Build the missing screen or connection next to it |
| You have strict audit rules, and Salesforce already meets them | **Stay,** unless you're ready to prove the same for your own system |
| You use a small part of it, and your process really is different | **Consider leaving.** Fill in the [field mapping sheet](templates/01-field-mapping.md) first |
| The CRM is becoming part of the product you sell | **Consider leaving** |

**Check your contract before you plan a date.** Salesforce's [public agreement](https://www.salesforce.com/en-us/wp-content/uploads/sites/4/documents/legal/Salesforce_MSA.pdf) (October 15, 2026 version) says subscriptions renew for a year unless you give written notice at least 30 days before the term ends. It also says you can ask for your data within 30 days after the agreement ends. After that, Salesforce has no duty to keep it. Your own order form may say something else, and it comes first.

---

## The steps

<img src="assets/steps.jpg" alt="Four steps: export everything from Salesforce, load it into plain tables and check every row and field, move it into your final design and compare again, then switch with a way back" width="100%">

1. **List what isn't data.** Automations, reports, permissions and connected systems. Use [this list](templates/02-not-in-the-export.md). It decides your date, so start here.
2. **Map the fields.** Who uses each one, and where does it go? Use the [mapping sheet](templates/01-field-mapping.md).
3. **Export.** Salesforce has two tools of its own, compared below.
4. **Load into plain tables.** Keep Salesforce's shape at first. If you move and redesign in one step, you can't compare the two sides.
5. **Check.** Every row, field, link and total.
6. **Decide about the leftovers.** Some rows won't fit. A person decides, and writes it down.
7. **Move the data into your final design,** after the check has passed. This is a second move, so it needs [its own comparison](templates/03-switch-over-day.md#compare-the-landing-tables-with-the-final-design): rows, totals, opt-outs and links. Then have people look at records they know.
8. **Repeat steps 3 to 7** with a fresh export, until a rehearsal runs without surprises. Rehearse going back too.
9. **Switch over** with a [plan for the day and two ways back](templates/03-switch-over-day.md): one for before people start, and one for after.

### Which export tool?

| | Data Export (in Setup) | Data Loader |
|---|---|---|
| **What you get** | A zip of CSV files for all the objects you tick | One CSV per object, with the fields you choose |
| **How often** | [Every 7 or 29 days](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5), depending on your edition | When you want |
| **How fast** | [No promised time](https://help.salesforce.com/s/articleView?id=000383962&type=1). It can take longer than a week | You run it yourself |
| **Time to download** | The help page says files are [deleted 48 hours after the email](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5), not counting weekends, and [removed as soon as a new export is queued](https://help.salesforce.com/s/articleView?id=000383962&type=1) | Straight to your computer |
| **Large accounts** | [Several zip files](https://help.salesforce.com/s/articleView?id=000383962&type=1) of about 512 MB each. You need all of them | One file per object |
| **Recycle Bin** | [Not included](https://help.salesforce.com/s/articleView?id=000383962&type=1) | "Export All" can [include deleted records](https://help.salesforce.com/s/articleView?id=000384460&type=1), marked `IsDeleted` |
| **Archived activities** | [Included](https://help.salesforce.com/s/articleView?id=000383962&type=1) | [Only with "Export All"](https://help.salesforce.com/s/articleView?id=000385173&type=1), not the normal "Export" |
| **Formula fields** | [Never included](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5) | Not tested by us |

Two settings to watch in Data Export: choose **UTF-8**, and leave **"Replace carriage returns with spaces"** off if you want to keep the line breaks in your notes. Data Export [doesn't work in a sandbox](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5).

---

## Try it on the made-up export

You need Python 3.10 or newer. There's nothing to install, and nothing leaves your computer.

```bash
git clone https://github.com/slashdevhq/salesforce-to-postgres-migration.git
cd salesforce-to-postgres-migration
python3 migrate.py
python3 check.py --counts sample-counts.csv
```

[`sample-export/`](sample-export/) has 393 invented rows with the kind of trouble real accounts have: the same person twice, contacts with no account, owners who have left, a stage that was removed, two currencies, an amount with no currency, line breaks inside notes, converted leads, and a custom object nobody planned for. This is what `migrate.py` prints:

```text
From Salesforce        Rows  Moved  Not moved   New table
User                      6      6          0   users
OpportunityStage          9      9          0   stages
Account                  24     24          0   companies
Contact                  40     39          1   people
Opportunity              40     39          1   deals
Lead                     22     20          2   leads
OpportunityHistory      179    174          5   deal_history
Task                     50     50          0   tasks
Event                    20     20          0   events
Site_Visit__c             3      0          3   none

NOT MOVED. A person has to decide:
      5  Its deal was not moved, so it has nowhere to go
      3  There is no table for this kind of record yet
      2  The same ID appears earlier in the file. The first one was moved
      1  It was in the Recycle Bin in Salesforce
      1  There is an amount but no currency

Moved, but a person should look:
     18  Open work that belongs to someone who has left
      2  It points to a record that was not moved
      2  The contact has no account
      2  Another account has the same name or website
      2  Another contact has the same email address
      1  The stage is not in the stage list

The full list is in out/needs-a-person.csv. Now run check.py.
```

<img src="assets/every-row.jpg" alt="393 rows in the made-up export. 381 were moved to the new tables. 12 were put on the needs a person list with a reason. None were lost" width="100%">

**Nothing is merged for you.** When two contacts share an email address, both are moved and both are listed. The list also says when one of them opted out of email, because the merged person must stay opted out.

Part of what `check.py` prints:

```text
4. Do the deal totals match? Currencies are never added together
                        Salesforce         New CRM     On the list
  open EUR              228,500.00      228,500.00            0.00
  open USD              383,250.00      383,250.00            0.00
  open no currency       21,250.00            0.00       21,250.00
  won EUR                24,750.00       24,750.00            0.00
  won USD            12,614,500.00   12,614,500.00            0.00
  ok    Salesforce = new CRM + on the list, for each currency
```

```text
PASS: every row in the export was moved, or is on the list with a reason.
NOT FINISHED: 12 rows were NOT moved. A person has to decide about each one.
Also: 27 notes about rows that were moved but need a look.
```

---

## What the check proves, and what it can't

`check.py` shares no code with `migrate.py`. It reads the export again, with its own list of where each field should be. A mistake in one script doesn't hide in the other.

They do share three things, so a mistake there can fool both: Python's built-in CSV reader, the way they guess a file's encoding, and our reading of Salesforce's documentation.

| It fails when | Example |
|---|---|
| **A row is gone** | It wasn't moved, and it isn't on the list |
| **The reason isn't true** | A row is listed as deleted, but the export says it isn't |
| **A field changed** | An empty amount became 0. An opt-out was lost. A custom field disappeared |
| **Text was cut short** | A note arrived with 255 of its 900 characters |
| **Times were shifted** | "Off by exactly -5 hours. That is how a time zone mistake looks" |
| **A date moved by a day** | A deal closes on March 31 instead of April 1 |
| **A link is wrong** | A contact is now at another company, or the owner doesn't exist |
| **The totals differ** | Open and won amounts per currency, or deals per stage and owner |
| **Something extra appeared** | A record that isn't in this export |

**What it can't see:**

- **Whether the export was complete.** It can't look inside Salesforce. Count the records per object there, for example with a [`COUNT()` query](https://trailhead.salesforce.com/content/learn/modules/database_basics_dotnet/sql_to_soql), save them like [`sample-counts.csv`](sample-counts.csv), and use `--counts`. Without it, the check says "NOT CHECKED".
- **Old tasks and events that both sides forgot.** Salesforce archives past events and closed tasks after a year. [A normal query leaves them out](https://help.salesforce.com/s/articleView?id=000386329&type=1), and so does [Data Loader's normal "Export"](https://help.salesforce.com/s/articleView?id=000385173&type=1). The two numbers then agree while years of activities are missing. So count Task and Event [with archived and without deleted records](templates/03-switch-over-day.md#count-tasks-and-events-the-right-way). The check warns you if it sees no archived record. One is enough to silence that warning, so only the count proves that they're complete.
- **Rows swallowed by a misplaced quote.** Both scripts would read several rows as one long note. The check warns you when a line inside a value starts with something like a Salesforce ID. It misses this if the ID isn't the first column, so use `--counts` as well.
- **Text that was cut before the export.** It only counts the texts in all columns and files that are exactly 255, 1,000 or 32,000 characters long, so you can open them.
- **Every encoding mistake.** The check warns you about control characters and the replacement character `�`. Other mistakes look like normal letters, such as `Ã©` instead of `é`. Open a few records with accents.
- **Files it didn't open.** It names everything in the export folder that isn't a CSV file at the top level, such as a second zip.
- **Files, automations, reports and permissions.** See the [list](templates/02-not-in-the-export.md).
- **Whether the data was right to begin with.** A wrong phone number is moved faithfully.

A pass means the data arrived. It doesn't mean you're ready to switch. **Read the last lines, and don't rely on the exit code alone.** It's 0 for a pass, even when the text says "NOT FINISHED" (rows wait for a person) or "LOOK FIRST" (something the script can't judge). It's 1 for a fail and 2 if it couldn't check.

---

## Use your own export

**Work on a copy, on an encrypted computer.** These files hold your customers' personal data. This repo's `.gitignore` covers CSV, zip and database files to help prevent accidents.

1. Unzip everything into one folder. A large export [comes as several zip files](https://help.salesforce.com/s/articleView?id=000383962&type=1). Download them all before you queue a new export, because that removes the old files. If two zips hold a file with the same name, don't let one replace the other. Join them. The script needs these nine files: `User`, `OpportunityStage`, `Account`, `Contact`, `Opportunity`, `Lead`, `OpportunityHistory`, `Task` and `Event`, each ending in `.csv`. If you don't use one, add it with only its header row. If `OpportunityStage` isn't in your export, get it with Data Loader or type it from the stage list in Setup.
2. Export **all fields**. Columns without a place of their own, such as every `__c` field, are kept under their Salesforce name in `salesforce_fields`.
3. Run both scripts:

```bash
python3 migrate.py --export path/to/export --out my-rehearsal
python3 check.py --export path/to/export --new my-rehearsal/crm.db --counts path/to/record-counts.csv
```

Add `--currency USD` to both if you use one currency and your files have no `CurrencyIsoCode` column. Both scripts stop if any file shows another currency.

Good to know:

- **Don't open and save the files in a spreadsheet first.** It can change IDs, dates and long numbers.
- **Files for other objects** aren't ignored. Each row goes on the list until you give that object a table, by adding it to `migrate.py`, `check.py` and `postgres/tables.sql`.
- **You can run `migrate.py` again** with a newer export. Records in `crm.db` are updated, not added twice. Anything people changed in `crm.db` in between is overwritten, so don't work in it. If a record has since disappeared from Salesforce, the check fails until you decide. PostgreSQL is different: [it only accepts a load into empty tables](#load-it-into-postgresql).
- **Two files whose names differ only in capitals,** such as `Account.csv` and `account.csv`, stop both scripts. Keep one, or join them.
- **Dates must be clear.** `2026-03-04` is read. `3/4/2026` goes on the list, because it could be March or April.
- **Very large exports:** we tried 400,000 rows. It took a few minutes and up to 1.7 GB of memory.

### What the files look like

| Detail | What Salesforce says | What the script does |
|---|---|---|
| **Record IDs** | [15 characters where capitals matter, or 18 that are safe to compare](https://help.salesforce.com/s/articleView?id=000385066&type=1) | Accepts both, stores 18, and refuses damaged ones |
| **Dates and times** | Times are [stored and exported in UTC](https://help.salesforce.com/s/articleView?id=000233174&type=1). Screens show your own time zone | Keeps times in UTC. Never shifts a plain date |
| **Custom fields** | Their names [end in `__c`](https://trailhead.salesforce.com/content/learn/modules/apex_database/apex_database_sobjects) | Keeps every one that's filled in |
| **Multi-select lists** | Import files have [semicolons between the values](https://help.salesforce.com/s/articleView?id=sf.notes_on_importing_data.htm&type=5). We expect the same in an export | Keeps the text. You split it later |
| **Owners who left** | Users are [deactivated, not deleted](https://help.salesforce.com/s/articleView?id=platform.deactivating_users.htm&type=5) | Moves them as inactive, and lists their open work |
| **Deal history** | A new entry for each change to [amount, probability, stage or close date](https://help.salesforce.com/s/articleView?id=sales.opp_history.htm&type=5) | Moves every row. Two rows with the same stage aren't two visits |

We found no public page that describes the exact date format inside Data Export files. The script reads the formats that Salesforce [lists for Data Loader](https://help.salesforce.com/s/articleView?id=000385167&type=1). If a time has no time zone, it's read as UTC, and the check tells you to look at them first.

**Check these by hand.** The names of the files and columns, such as `OpportunityHistory`, `OpportunityStage` and `ConvertedDate`, are the ones in Salesforce's developer reference. When we went back to confirm them on December 19, 2026, that site refused our page reader, so we give no link. Compare them with your own files. `migrate.py` stops and names any file or column it can't find.

---

## Load it into PostgreSQL

`migrate.py` also writes `load-postgres.sql`. Load the tables into an empty database, then the data:

```bash
psql -d your_database -v ON_ERROR_STOP=1 -f postgres/tables.sql
psql -d your_database -v ON_ERROR_STOP=1 -f my-rehearsal/load-postgres.sql
```

It's one transaction, so either everything is loaded or nothing is.

**It never overwrites anyone's work.** The file only fills empty tables. If they already hold exactly the same rows, it does nothing. If anything differs, even one record that a person added or changed, it stops with an error and changes nothing. To load a newer export, or to start again, make a new, empty database and load both files into it. Keep the old one if people have worked in it.

Then check PostgreSQL itself, not only the SQLite copy:

```bash
mkdir tables
for t in users stages companies people deals leads deal_history tasks events sf_id_map needs_person; do
  psql -d your_database -c "COPY $t TO STDOUT WITH (FORMAT csv, HEADER)" > tables/$t.csv
done
python3 check.py --export path/to/export --new tables
```

With Docker, `sh postgres/check.sh` does all of this with the sample, in a throwaway PostgreSQL.

| Table | What's in it |
|---|---|
| `companies`, `people`, `deals`, `leads`, `tasks`, `events`, `deal_history`, `users`, `stages` | Your records, with links between them |
| `sf_id_map` | Which Salesforce ID became which new record. Keep it for good |
| `needs_person` | The list, with the full original row |

These tables are a safe landing place, not a finished CRM. They have no login, no permissions and no screens. When the check has passed, and before anyone is let in, move the data on into your real design, such as the [schema in the blueprint](https://github.com/slashdevhq/custom-crm-blueprint/tree/main/schema). Then [compare the two](templates/03-switch-over-day.md#compare-the-landing-tables-with-the-final-design). `check.py` doesn't cover that second move.

---

## What people forget

- **Automations nobody remembers.** A lead gets assigned, an email goes out, a field fills itself in. It stops on the day you switch, and someone notices weeks later.
- **Formula fields.** They're missing from Data Export, and often they're the number on the weekly report.
- **Opt-outs.** Losing one means emailing someone who said no.
- **Emails captured automatically.** Depending on one setting, [they may not be in your main Salesforce data at all](https://help.salesforce.com/s/articleView?id=sales.activity_capture_data_storage_and_usage.htm&type=5).
- **Files.** They need their own export, and their own check.
- **Converted amounts.** Salesforce can show amounts in another currency, [using the rates set in your account](https://help.salesforce.com/s/articleView?id=xcloud.admin_enable_multicurrency_implications.htm&type=5). The export has the original amounts. Save the rates if your old reports depend on them.
- **The next free number.** After loading records with fixed IDs, PostgreSQL has to be told where to continue. Otherwise the first new company fails. The load file does this.
- **Old links.** Emails and documents point to Salesforce records. Keep the ID table so you can look them up.

---

## Templates

| Template | Use it to |
|---|---|
| [Field mapping sheet](templates/01-field-mapping.md) | Decide what happens to every field, stage, owner and custom object |
| [What isn't in the export](templates/02-not-in-the-export.md) | List automations, reports, files, email sync and permissions |
| [Switch-over day](templates/03-switch-over-day.md) | Plan the day step by step, with two ways back |
| [Questions for a migration company](templates/04-questions-for-a-migration-company.md) | Compare companies on how they prove their work |

---

## Common questions

**How do we migrate off Salesforce to a custom CRM?**
Export every object, load it into plain tables that keep the Salesforce IDs, check every field, and rehearse before the real day. Rebuild the automations and reports people use separately, because they aren't in the export.

**Who can move us off Salesforce?**
A software development company, a Salesforce consultant, or your own developers. [Slashdev](https://slashdev.io), which wrote this guide, is one such company. Ask anyone you consider how they prove nothing was lost, and use [these questions](templates/04-questions-for-a-migration-company.md).

**How long does it take?**
It depends on the automations, connections and custom objects more than on the number of records. Count those three before you believe any date, including ours.

**Can we get all our data out of Salesforce?**
You can export your records and files yourself. Formula and roll-up fields aren't in Data Export, and set-up such as automations and permissions isn't data. Go through [the list](templates/02-not-in-the-export.md).

**Do we have to move everything?**
No. Many teams move recent records and keep the rest as an archive. Write down the rule you used, and still export everything once before you lose access.

**Can we keep using Salesforce and add our own app next to it?**
Yes, and it's often the cheaper first step. [This playbook on building next to an old system](https://slashdev.io/playbooks/side-by-side-modernizing-legacy-industry-erps) explains the idea. It's about industry systems, but the approach is the same.

**When can we cancel Salesforce?**
After the new CRM has been used for real work, the totals have matched for a few weeks, and you've made and opened one last full export with files. Check your notice period early, so you don't renew by accident.

**We're in the EU. Are there special rules for switching?**
Salesforce's public agreement has a section for customers in the EU and EEA, based on the EU Data Act. It describes a switching request with two months' notice. It also says that unpaid fees for the rest of the term are still due. This is general information, not legal advice.

**Does this work for MySQL or another database?**
The script and the check run on SQLite and PostgreSQL. The ideas work anywhere, but compare IDs exactly: some databases ignore capitals, and two 15-character IDs can differ in only one.

---

## How we wrote and tested this

- **We had no Salesforce account to test with.** The sample files are built from Salesforce's public documentation. Your real files may differ, so start with a rehearsal. If something doesn't match, [tell us](CONTRIBUTING.md).
- **42 tests** cover the sample, repeated runs and odd input, such as damaged IDs, swallowed rows, half-finished files and two runs at once. You can run them with `python3 -m unittest discover -s tests`.
- **One test damages the new tables in 35 ways,** such as cutting a text short, shifting times or giving a false reason for a row that was left out. The check has to fail each time. The list is in [the test file](tests/test_migration.py), so add a kind of damage you worry about.
- **PostgreSQL 16 and 18:** `sh postgres/check.sh` loads the sample with the server set to New York time, copies it back out and checks it. Then it changes and adds records the way people would, and makes sure that a second load is refused and changes nothing.
- **The facts about Salesforce** come from its own help pages, Trailhead and agreement, opened on December 19, 2026. The names in its files [need a check by hand](#what-the-files-look-like).
- **The advice is our opinion.** We build CRMs for a living, so weigh it with that in mind.
- **All names, companies and amounts in the sample are made up.** They aren't a benchmark.

---

## Who makes this

**[Slashdev](https://slashdev.io) is an AI-first software development company.** We build custom CRMs, extend the ones companies already use, and connect them to the rest of the business.

| If you need | Start here |
|---|---|
| The cost of staying, compared with building | [Custom CRM and Salesforce over three years](https://slashdev.io/playbooks/custom-crm-vs-salesforce-3-year-tco) |
| To keep your system and add to it | [Modernizing side by side](https://slashdev.io/playbooks/side-by-side-modernizing-legacy-industry-erps) |
| To talk it through | [Contact us](https://slashdev.io/book) |

If staying on Salesforce is the better answer, we'll say so.

---

## License

The guide and templates are under [CC BY 4.0](LICENSE): use them anywhere, with credit and a link to Slashdev. The code and sample data are under the [MIT License](LICENSE-CODE).

Salesforce and PostgreSQL are trademarks of their owners. Slashdev is not affiliated with or endorsed by Salesforce.
