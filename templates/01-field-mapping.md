# Field mapping sheet

One row per Salesforce field. Fill it in with someone who uses the field, not only with the admin.

**How full:** count the rows where the field isn't empty. **Last used:** ask, don't guess.

| Salesforce object | Field (API name) | Type in Salesforce | How full | Who uses it | Decision | New table and column | Change on the way |
|---|---|---|---|---|---|---|---|
| Opportunity | `StageName` | Picklist | 100% | Sales, weekly report | Keep | `deals.stage` | Use the stage map below |
| Opportunity | `Amount` | Currency | 91% | Sales, finance | Keep | `deals.amount` and `currency` | Empty stays empty, never 0 |
| Opportunity | `Units__c` | Number | 100% | Nobody could say | Leave in `salesforce_fields` | | |
| Contact | `HasOptedOutOfEmail` | Checkbox | 100% | Marketing | Keep | `people.opted_out_of_email` | Must never be lost |
| Contact | `Interests__c` | Multi-select picklist | 66% | Marketing | Keep | | Split at the semicolons |
| Account | (a formula field) | Formula | | Finance | Rebuild | | Not in the export. Write the formula down |
| | | | | | | | |

**Decisions to choose from:** keep, rebuild (formulas and roll-ups), merge with another field, leave in `salesforce_fields`, or don't use any more.

## Stage map

| Stage in Salesforce | Active? | How many deals | Open, won or lost | New stage |
|---|---|---|---|---|
| Proposal | yes | | open | Proposal |
| Verbal yes | removed | | open | Negotiation |
| Closed Lost | yes | | lost | The last open stage in the deal's history |
| Pilot (old) | no | 0 | | Don't create it |
| | | | | |

## People map

| Salesforce user | Still here? | Open deals | Open tasks | Who takes over |
|---|---|---|---|---|
| Demo Seller 4 | no | | | |
| | | | | |

Old, closed work can keep the name of the person who did it. Only open work needs a new owner.

## Objects with no home yet

Every custom object, such as `Site_Visit__c`, needs a decision.

| Object | Records | What it's for | New table, or archive only | Who decided |
|---|---|---|---|---|
| | | | | |
