# Switch-over day, with a way back

Do a full rehearsal first, with a fresh export, and time every step.

## Before the day

- [ ] The rehearsal passed: `check.py` said PASS, with counts taken in Salesforce
- [ ] Every row on the "needs a person" list has a decision and a name next to it
- [ ] Three people from sales each checked ten records they know well
- [ ] Everything in [what isn't in the export](02-not-in-the-export.md) is done, or someone accepted that it isn't
- [ ] You read your own contract: the end date, the notice period, and how long you can still get data out
- [ ] Nobody has cancelled Salesforce yet
- [ ] The next export is allowed. Salesforce's Data Export can run [once every 7 or 29 days](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5), depending on your edition, and has no promised finish time. If the timing doesn't fit, use Data Loader
- [ ] You agreed who decides to go back, and by when

## The day

| Step | Who | Planned | Done at | Go on only if |
|---|---|---|---|---|
| 1. Tell everyone to stop working in Salesforce | | | | They confirmed |
| 2. Make Salesforce read-only for users, and pause website forms and automations that write to it | | | | A test edit is refused |
| 3. Count the records per object in Salesforce | | | | `record-counts.csv` is saved |
| 4. Export everything | | | | Every file is there |
| 5. Store one untouched copy of the export somewhere safe | | | | You opened a file from the copy |
| 6. Load it into an **empty** database | | | | The script finished |
| 7. Run the check with the counts | | | | It says PASS |
| 8. Compare the list with the rehearsal. New items only | | | | Each has a decision |
| 9. Back up the new database, and restore that backup once | | | | The restore works |
| 10. Point forms, email and other systems at the new CRM | | | | One test lead arrived |
| 11. Let people in | | | | |

## The way back

Agree on this before step 1, and write the answers here.

- **Go back if:** (for example: the check fails and nobody can explain why within two hours)
- **Who decides:**
- **Last moment it's easy:** before step 10. Nothing new has been entered, so you open Salesforce again and try another day.
- **After step 10:** new work exists only in the new CRM. Keep a daily export of records created or changed since the switch, so they can be typed or imported into Salesforce if you must return.
- **After this date we don't go back:**

## The weeks after

- [ ] Salesforce stays readable, and nobody edits it
- [ ] Compare the open pipeline with the old numbers each Monday, and explain every difference
- [ ] Before you lose access: one last full export, with files. Open it and check it
- [ ] Delete the working copies. They're full of personal data. Keep one archive, encrypted, with a named owner and a date to delete it
