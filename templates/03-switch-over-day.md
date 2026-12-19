# Switch-over day, with two ways back

Rehearse all of this first, with a fresh export, and time every step. That includes the move into your final design, and going back.

## Before the day

- [ ] The rehearsal passed: `check.py` said PASS, with counts taken in Salesforce, and every "LOOK FIRST" line was explained
- [ ] The move into the final design was rehearsed, and [its own comparison](#compare-the-landing-tables-with-the-final-design) had no differences
- [ ] Every row on the "needs a person" list has a decision and a name next to it
- [ ] Three people from sales each checked ten records they know well, on the new screens
- [ ] Everything in [what isn't in the export](02-not-in-the-export.md) is done, or someone accepted that it isn't
- [ ] Website forms and incoming email can go to a queue or a shared inbox, outside both systems. You tested it with one message. This guide calls it the queue
- [ ] For every other system that sends new leads or changes, such as phone or marketing, you know where its messages wait while it's paused, and whether it sends them by itself once you turn it back on. If it does, don't enter them by hand as well
- [ ] The new CRM keeps a record of what was added, changed, deleted and merged, and when. It includes what forms, email, other systems and automations did. Both ways back need it
- [ ] You tried way back B in the rehearsal, in a Salesforce sandbox, with a few records of each kind
- [ ] You tested that one named person can still edit while Salesforce is read-only for everyone else. Both ways back need that
- [ ] You read your own contract: the end date, the notice period, and how long you can still get data out
- [ ] Nobody has cancelled Salesforce yet
- [ ] The next export is allowed. Salesforce's Data Export can run [once every 7 or 29 days](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5), depending on your edition, and has no promised finish time. If the timing doesn't fit, use Data Loader
- [ ] You agreed who decides to go back, and by when

## The day

| Step | Who | Planned | Done at | Go on only if |
|---|---|---|---|---|
| 1. Tell everyone to stop working in Salesforce | | | | They confirmed |
| 2. Send website forms and incoming email to the queue. Don't switch them off, or you lose leads | | | | A test message is in the queue |
| 3. Make Salesforce read-only for users. Pause automations and other systems that write to it. Write down each thing you paused, and where its messages wait | | | | A normal user's edit is refused, and your named person's edit works |
| 4. Count the records per object in Salesforce. Leave deleted ones out. For Task and Event, [include the archived ones](#count-tasks-and-events-the-right-way) | | | | `record-counts.csv` is saved |
| 5. Export everything. With Data Loader, use "Export All" for Task and Event | | | | Every file is there. Every zip, if there are several |
| 6. Store one untouched copy of the export somewhere safe | | | | You opened a file from the copy |
| 7. Load it into a **new, empty** database | | | | The load finished without an error |
| 8. Run `check.py` on that database, with the counts | | | | It says PASS, and every "LOOK FIRST" line is explained |
| 9. Compare the list with the rehearsal. New items only | | | | Each has a decision |
| 10. Move the data from the landing tables into your final design | | | | The script finished |
| 11. [Compare the landing tables with the final design](#compare-the-landing-tables-with-the-final-design) | | | | No differences, or each one is a decision you wrote down |
| 12. Back up the new database, and restore that backup once | | | | The restore works |
| 13. Three people open records they know, on the new screens | | | | They agree |
| 14. Write down the time. Enter any opt-outs that are waiting. Then point forms, email and other systems at the new CRM, and turn on its automations | | | | One test lead arrived |
| 15. Enter what's waiting in the queue and in the paused systems, once each | | | | Nothing is waiting, and each message is ticked off |
| 16. Let people in | | | | |

### Count tasks and events the right way

A normal count leaves out archived tasks and events, and [so does the normal "Export" in Data Loader](https://help.salesforce.com/s/articleView?id=000385173&type=1). Both are then short by the same number, and everything seems to match.

Salesforce describes [two ways to include them](https://help.salesforce.com/s/articleView?id=000386329&type=1): `queryAll`, for example with Workbench and its option to include deleted and archived records, or `ALL ROWS` in Apex. Both also bring back deleted records, so leave those out:

```apex
System.debug([SELECT COUNT() FROM Task WHERE IsDeleted = false ALL ROWS]);
System.debug([SELECT COUNT() FROM Event WHERE IsDeleted = false ALL ROWS]);
```

We had no Salesforce account to run these two lines in. Try them in the rehearsal, and compare the result with a normal count. If you've used Salesforce for more than a year, the first number should usually be higher.

`check.py` warns you when it sees no archived record at all. One is enough to silence that warning, so only this count proves that the archived records are complete.

### Compare the landing tables with the final design

`check.py` only proves that the landing tables are right. Moving on from there is a second move, and it can lose things too. Keep the Salesforce ID on every record in the final design, so you can compare.

| Compare | It's right when |
|---|---|
| **Rows** per table | Landing = final + merged + left out on purpose. Have a list for the last two |
| **Totals** | Open and won amounts per currency, and deals per stage and owner, are the same |
| **Opt-outs** | Everyone who opted out still is. After a merge, the one that's left is opted out too |
| **Links** | Each contact has the same company, and each deal the same company and owner |
| **History** | The same number of tasks, events and stage changes per deal |

For opt-outs and links, compare record by record. Equal totals can hide two mistakes. This example has the landing tables in `public` and the final design in a schema called `crm`. Change the names to yours. Both queries must return nothing:

```sql
-- Opted out in Salesforce, but not in the new CRM, or missing there
SELECT m.sf_id
FROM public.people p
JOIN public.sf_id_map m ON m.object = 'Contact' AND m.new_id = p.id
LEFT JOIN crm.people n ON n.salesforce_id = m.sf_id
WHERE p.opted_out_of_email AND n.opted_out_of_email IS NOT TRUE;

-- Contacts whose company isn't the same one, or who are missing
SELECT m.sf_id
FROM public.people p
JOIN public.sf_id_map m ON m.object = 'Contact' AND m.new_id = p.id
LEFT JOIN public.sf_id_map c ON c.object = 'Account' AND c.new_id = p.company_id
LEFT JOIN crm.people n ON n.salesforce_id = m.sf_id
LEFT JOIN crm.companies nc ON nc.id = n.company_id
WHERE n.id IS NULL OR nc.salesforce_id IS DISTINCT FROM c.sf_id;
```

Merged records show up here too, because their old ID is gone. Check those against your list of merges. Write the same kind of query for leads, deals, tasks and events, then break one record on purpose and see that the query finds it.

## The two ways back

Agree on this before step 1, and write the answers here.

- **Go back if:** (for example: the check fails and nobody can explain why within two hours)
- **Who decides:**
- **The last moment for way back A:** just before step 16
- **After this date we don't go back:**

### Way back A: before people start

People haven't worked in the new CRM yet. But from step 14 of the day, forms, email, other systems and automations have. What they brought in has to go back too.

If step 14 hadn't started, everything new is still in the queue. Skip steps 2, 4 and 5 here.

1. The person who decides says so. Write down the time.
2. Send website forms and incoming email to the queue again, and pause the other systems, as in steps 2 and 3 of the day. Send a test message and see it arrive in the queue. Do this first, so nothing new reaches the new CRM while you work.
3. Keep the new CRM closed to people, and turn off its automations and emails.
4. List everything that reached the new CRM since step 14: new leads and emails, changes such as an unsubscribe, the messages you entered in step 15, and what its automations did. Leave out your own tests. For each lead, note if it already got an email, so you don't send it twice.
5. Copy everything on that list into Salesforce, once each, and tick it off. Do the opt-outs first. Keep Salesforce's automations paused, and let only the person doing this edit. Give each lead an owner by hand, because the automation that does it is still off.
6. Count the records in Salesforce again, the same way as before. It should be `record-counts.csv` plus the new records on your list. If it isn't, find out why before you go on. If you stopped before the count in step 4 of the day, there's nothing to compare with, so skip this.
7. Enter any opt-outs that are waiting. Then turn on everything you paused in Salesforce in step 3 of the day, using your list. Check each one.
8. Point website forms, email and other systems back at Salesforce. Send one test lead through each, and see it arrive.
9. Enter what's waiting in the queue and in the paused systems into Salesforce, once each.
10. Look in the new CRM and the queue once more, and again the next morning. Copy anything that arrived after you made the list or emptied the queue. Some messages are late.
11. Undo the read-only setting. Check it with one test edit by a normal user. Then tell everyone to work in Salesforce again.
12. Write down why you went back. Next time, start with a new export and a new, empty database.

### Way back B: after people started

New work now exists only in the new CRM. It has to go back to Salesforce before people do. The table `sf_id_map` tells you which Salesforce record belongs to which landing record. Your final design needs the same Salesforce ID on each record.

1. The person who decides says so. Write down the time.
2. Send website forms and incoming email to the queue again, and pause the other systems. Send a test message and see it arrive in the queue. Do this before you close the new CRM, or it refuses new leads.
3. Stop work in the new CRM and make it read-only. Turn off its automations and emails.
4. Back up the new CRM.
5. Keep Salesforce's automations paused while you load, so customers don't get old emails. Let only the person doing the import edit.
6. List everything that happened since step 14 of the day, not only since people started. Use four groups: changed, new, deleted and merged. Include what came from forms, email, other systems, the queue and automations.
7. Check that nobody changed the same records in Salesforce in the meantime. If someone did, a person decides which value is right.
8. **Changed records:** look up the Salesforce ID, and update only the fields that changed. Do the opt-outs first.
9. **New records** have no Salesforce ID yet. Add them in this order: companies, people, leads, deals, then tasks and events. Each needs the IDs of the ones before it. Save the new Salesforce ID next to your record right away, so a second try doesn't add it twice.
10. **Merged records:** do the same merge in Salesforce, and keep the same one. Check that its opt-out is still there.
11. **Deleted records:** do these last. A person confirms the list before anything is deleted.
12. Compare. Per object: the count from step 4 of the day, plus new, minus deleted, minus merged. Then opt-outs one by one, links, and open and won amounts per currency.
13. Enter any opt-outs that are waiting. Then turn on everything you paused in Salesforce. Point forms, email and other systems back, and send one test lead through each.
14. Enter what's waiting in the queue and in the paused systems into Salesforce, once each.
15. Look in the new CRM and the queue once more, and again the next morning. Copy anything that arrived after you made the list or emptied the queue.
16. Undo the read-only setting and tell everyone to work in Salesforce again.
17. Keep the new CRM, read-only, until someone has checked that nothing is missing.

Some things may not go back exactly:

- Original dates, stage history and who made a change.
- **Leads converted in the new CRM.** Salesforce says that the date of conversion and the IDs of the account, contact and deal [can't be updated](https://help.salesforce.com/s/articleView?id=000385824&type=1) on a converted lead. So you can't just fill them in. Try converting one lead again in the rehearsal, and see which links and dates you get.

Find out in the rehearsal, and write down what would be lost. It helps to decide how long way back B stays open.

## The weeks after

- [ ] Salesforce stays readable, and nobody edits it
- [ ] Save a daily list of what was added, changed, deleted and merged since step 14, until the date when you no longer go back
- [ ] Compare the open pipeline with the old numbers each Monday, and explain every difference
- [ ] Before you lose access: one last full export, with files. Open it and check it
- [ ] Delete the working copies. They're full of personal data. Keep one archive, encrypted, with a named owner and a date to delete it
