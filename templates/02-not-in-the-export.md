# What isn't in the CSV files

Go through this before you agree on a date. Each line needs an owner and a decision: rebuild, replace, archive or drop.

| What | Why it's missing | What to do | Owner | Done |
|---|---|---|---|---|
| **Formula and roll-up summary fields** | Salesforce [always leaves them out](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5) | Write down each formula. Rebuild only the ones people use | | |
| **Files and attachments** | Left out unless you tick the two boxes for them | Tick them, or export files separately. Check that each file still knows its record | | |
| **Records in the Recycle Bin** | [Not included](https://help.salesforce.com/s/articleView?id=000383962&type=1) | Decide if you need any of them before they're gone | | |
| **Long Chatter posts** | Posts and comments are [exported up to 1,000 characters](https://help.salesforce.com/s/articleView?id=xcloud.admin_exportdata.htm&type=5) | Look for posts that are exactly that long | | |
| **Emails captured automatically** | If Einstein Activity Capture runs without "Sync Email as Salesforce Activity", the emails are [kept outside your main Salesforce data](https://help.salesforce.com/s/articleView?id=sales.activity_capture_data_storage_and_usage.htm&type=5) | Find out which setting you have. Your mail system has the originals | | |
| **Objects created after you set up the export** | A repeating export only covers what you ticked on that day | Tick "Include all data" again | | |
| **Automations**: flows, triggers, validation rules, approvals, assignment rules | They're set-up, not records | List each one: what starts it, what it does, who'd notice if it stopped | | |
| **Reports and dashboards** | Set-up, not records | List the ones opened in the last three months. Save a copy of the numbers for comparison | | |
| **Permissions**: profiles, roles, sharing rules | Set-up, not records | Write down who may see and change what, in plain words | | |
| **Page layouts and email templates** | Set-up, not records | Copy the email templates people use. Redraw the screens | | |
| **Email and calendar sync** | A connection, not a record | Plan the new one, and who has to sign in again | | |
| **Other connected systems**: website forms, phone, invoicing, marketing, e-signature | Each has its own login and settings | List everything that reads from or writes to Salesforce | | |
| **Installed packages** | Their data may be in custom objects. Their features aren't | Decide for each: replace or drop | | |
| **Old links** | Links to Salesforce records in emails and documents will stop working | Keep the ID table, so an old ID can still be looked up | | |

Set-up is what Salesforce calls [metadata](https://trailhead.salesforce.com/content/learn/modules/package-xml/package-xml-api). An admin can retrieve much of it with other tools. That gives you a record of how things worked. It doesn't run in another CRM.

## Two things the files do contain, but reports may not show

- **Older activities.** Salesforce [archives three kinds](https://help.salesforce.com/s/articleView?id=sales.activities_archived.htm&type=5): events that ended more than 365 days ago, closed tasks that were due more than 365 days ago, and closed tasks with no due date that were created more than 365 days ago. Archived activities aren't in reports. They are in the Data Export files. In Data Loader you need "Export All". A normal count leaves them out too, so [count them the right way](03-switch-over-day.md#count-tasks-and-events-the-right-way).
- **Converted leads.** Leads that became a contact and a deal [are kept in Salesforce](https://help.salesforce.com/s/articleView?id=000385192&type=1). They have [fields with the IDs](https://help.salesforce.com/s/articleView?id=000385824&type=1) of what they became. Check that your `Lead.csv` has rows where `IsConverted` is true.
