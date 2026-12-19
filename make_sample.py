#!/usr/bin/env python3
"""Writes the made-up files in sample-export/. Every name, company and number here is invented."""
import csv, os, random
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "sample-export")
rnd = random.Random(7)
START = datetime(2025, 1, 6, 14, 0, 0)
ARCHIVED_BEFORE = "2025-12-19"  # the sample was exported on December 19, 2026. Older activities are archived


def sf_id(prefix, n, tail="DemoA"):
    """An 18-character ID. The last three characters store which letters are capitals."""
    base = f"{prefix}{'0' * (12 - len(tail) - 4)}{tail}{n:04d}"
    ends = "".join("ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"[sum(1 << i for i, c in enumerate(base[s:s + 5]) if c.isupper())]
                   for s in (0, 5, 10))
    return base + ends


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def made(t, user, later=3):
    return {"CreatedDate": stamp(t), "CreatedById": user, "LastModifiedDate": stamp(t + timedelta(days=later, hours=2)),
            "LastModifiedById": user}


def write(name, rows):
    with open(os.path.join(OUT, name + ".csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys(), quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    os.makedirs(OUT, exist_ok=True)
    admin = sf_id("005", 1)
    users = [{"Id": sf_id("005", i), "Username": f"user{i}@demo.example.com", "Name": f"Demo Seller {i}",
              "Email": f"user{i}@example.com", "IsActive": "false" if i in (4, 5) else "true", **made(START, admin)}
             for i in range(1, 7)]
    seller = [u["Id"] for u in users]

    labels = [("New", 10, 0, 0, 1), ("Qualified", 25, 0, 0, 1), ("Demo", 40, 0, 0, 1), ("Proposal", 60, 0, 0, 1),
              ("Negotiation", 80, 0, 0, 1), ("Closed Won", 100, 1, 1, 1), ("Closed Lost", 0, 1, 0, 1),
              ("Pilot (old)", 50, 0, 0, 0), ("Perception Analysis", 70, 0, 0, 1)]
    yes = {0: "false", 1: "true"}
    stages = [{"Id": sf_id("01J", i), "MasterLabel": n, "ApiName": n, "IsActive": yes[a], "SortOrder": i,
               "IsClosed": yes[c], "IsWon": yes[w], "DefaultProbability": f"{p}.0"}
              for i, (n, p, c, w, a) in enumerate(labels, 1)]
    chance = {n: p for n, p, *_ in labels}

    accounts = []
    for i in range(1, 25):
        t = START + timedelta(days=7 * i, hours=i)
        # Accounts 23 and 24 have IDs that differ only in one capital letter. Excel and case-blind databases mix them up
        key = sf_id("001", 23, "DemoA") if i == 23 else sf_id("001", 23, "Demoa") if i == 24 else sf_id("001", i)
        accounts.append({"Id": key, "IsDeleted": "false", "Name": f"Demo Company {i:03d}", "ParentId": "",
                         "Website": f"https://www.company{i:03d}.example.com", "Phone": f"(212) 555-01{i:02d}",
                         "Description": "", "CurrencyIsoCode": "EUR" if i % 4 == 0 else "USD", "OwnerId": seller[i % 5],
                         **made(t, seller[i % 5]), "Region__c": ["North", "South", "Northern Europe"][i % 3],
                         "Contract_Renewal__c": f"2027-{i % 12 + 1:02d}-01"})
    accounts[4]["ParentId"] = accounts[9]["Id"]  # the parent comes later in the file
    accounts[6].update(Name="DEMO COMPANY 003", Website="company003.example.com/about")
    accounts[10]["Description"] = 'Two sites.\nCall the front desk first, then ask for "Sam".\r\nInvoice by post; café entrance.'
    accounts[12]["Description"] = ("This note was pasted from an old system and stops in the middle " * 5)[:255]

    contacts = []
    for i in range(1, 41):
        t = START + timedelta(days=5 * i, hours=3)
        contacts.append({"Id": sf_id("003", i), "IsDeleted": "false", "AccountId": accounts[i % 24]["Id"],
                         "FirstName": "Demo", "LastName": f"Person {i:03d}", "Email": f"person{i:03d}@example.com",
                         "Phone": f"(212) 555-01{i:02d}", "Title": ["Owner", "Office manager", ""][i % 3],
                         "HasOptedOutOfEmail": "true" if i in (8, 21) else "false", "DoNotCall": "true" if i == 12 else "false",
                         "CurrencyIsoCode": "USD", "OwnerId": seller[i % 5], **made(t, seller[i % 5]),
                         "Interests__c": ["Pricing;Support", "", "Training"][i % 3]})
    contacts[6]["AccountId"] = contacts[17]["AccountId"] = ""
    contacts[20]["Email"] = "person005@example.com"
    contacts[4]["Email"] = "Person005@Example.com "
    contacts[29]["IsDeleted"] = "true"

    deals, history = [], []
    path = ["New", "Qualified", "Demo", "Proposal", "Negotiation"]

    def add_history(deal, stage, amount, t, who):
        history.append({"Id": sf_id("008", len(history) + 1), "IsDeleted": "false", "OpportunityId": deal["Id"],
                        "StageName": stage, "Amount": amount, "CurrencyIsoCode": deal["CurrencyIsoCode"],
                        "Probability": f"{chance[stage]}.0", "CloseDate": deal["CloseDate"], "CreatedById": who,
                        "CreatedDate": stamp(t)})

    for i in range(1, 41):
        t = START + timedelta(days=12 * i, hours=rnd.randint(0, 11))
        account, who = accounts[i % 24], seller[i % 5]
        steps = path[:rnd.randint(1, 5)]
        end = rnd.choice(["Closed Won", "Closed Lost", None]) if i < 30 else None
        amount = "" if i % 11 == 0 else f"{rnd.randint(8, 240) * 250}.0"
        deal = {"Id": sf_id("006", i), "IsDeleted": "false", "AccountId": account["Id"], "Name": f"Demo deal {i:03d}",
                "Description": "", "StageName": end or steps[-1], "Amount": amount,
                "Probability": f"{chance[end or steps[-1]]}.0", "CloseDate": (t + timedelta(days=60)).strftime("%Y-%m-%d"),
                "LeadSource": rnd.choice(["Web", "Referral", "Event", ""]), "IsClosed": yes[bool(end)],
                "IsWon": yes[end == "Closed Won"], "CurrencyIsoCode": account["CurrencyIsoCode"], "OwnerId": who,
                **made(t, who, 40), "Units__c": f"{rnd.randint(1, 50)}.0"}
        deals.append(deal)
        for stage in steps + [end] * bool(end):
            add_history(deal, stage, amount, t, who)
            if rnd.random() < 0.3 and amount:  # only the amount changed: same stage, one more history row
                t += timedelta(days=1)
                add_history(deal, stage, amount, t, who)
            t += timedelta(days=rnd.randint(3, 15), hours=rnd.randint(0, 12))
    deals[33].update(StageName="Verbal yes")          # a stage that was removed from the list
    deals[35]["OwnerId"] = sf_id("00G", 1)            # owned by something that isn't in User.csv
    deals[37]["CurrencyIsoCode"] = ""                 # an amount in an unknown currency
    next(d for d in deals if d["IsWon"] == "true")["Amount"] = "1.25E7"  # very large amounts can be written like this
    history.append({**history[0], "Id": sf_id("008", 900), "OpportunityId": sf_id("006", 99)})  # its deal is gone

    leads = []
    for i in range(1, 21):
        t = START + timedelta(days=9 * i)
        done = i <= 6
        leads.append({"Id": sf_id("00Q", i), "IsDeleted": "false", "FirstName": "Demo", "LastName": f"Lead {i:03d}",
                      "Company": f"Demo Prospect {i:03d}", "Email": f"lead{i:03d}@example.com", "Phone": f"(212) 555-01{i + 40}",
                      "Status": "Qualified" if done else rnd.choice(["Open", "Working"]), "LeadSource": "Web",
                      "HasOptedOutOfEmail": "true" if i == 15 else "false", "IsConverted": yes[done],
                      "ConvertedDate": (t + timedelta(days=10)).strftime("%Y-%m-%d") if done else "",
                      "ConvertedAccountId": accounts[i]["Id"] if done else "",
                      "ConvertedContactId": contacts[i - 1]["Id"] if done else "",
                      "ConvertedOpportunityId": deals[i - 1]["Id"] if done and i != 4 else "",
                      "CurrencyIsoCode": "USD", "OwnerId": seller[i % 5], **made(t, seller[i % 5]), "Budget__c": ""})
    leads.append(dict(leads[9]))                      # the same row twice
    leads.append({**leads[11], "Status": "Working - new number", "Phone": "(212) 555-0199"})  # same ID, other values

    tasks = []
    for i in range(1, 51):
        t = START + timedelta(days=10 * i, hours=6)
        open_ = i > 38
        tasks.append({"Id": sf_id("00T", i), "IsDeleted": "false", "WhoId": contacts[i % 28]["Id"] if i % 7 else leads[i % 20]["Id"],
                      "WhatId": deals[i % 30]["Id"] if i % 3 else accounts[i % 24]["Id"], "Subject": ["Call", "Email: next steps", "Send quote"][i % 3],
                      "ActivityDate": (t + timedelta(days=2)).strftime("%Y-%m-%d") if i % 8 else "",
                      "Status": "Not Started" if open_ else "Completed", "IsClosed": yes[not open_],
                      "Description": "Talked about price.\nThey will call back." if i % 5 == 0 else "",
                      "IsArchived": yes[not open_ and (t + timedelta(days=2 if i % 8 else 0)).strftime("%Y-%m-%d") < ARCHIVED_BEFORE],
                      "OwnerId": seller[i % 4], **made(t, seller[i % 4], 1)})
    tasks[21]["WhatId"] = sf_id("a01", 2)             # linked to a custom object

    events = []
    for i in range(1, 21):
        # Half of these are in the evening in New York, so the UTC date is already the next day
        t = datetime(2026, 1, 12, 2 if i % 2 else 15, 30) + timedelta(days=11 * i - 400 * (i > 15))
        all_day = i % 6 == 0
        if all_day:
            t = t.replace(hour=0, minute=0)
        events.append({"Id": sf_id("00U", i), "IsDeleted": "false", "WhoId": contacts[i]["Id"], "WhatId": deals[i]["Id"],
                       "Subject": "Demo call", "Location": "", "IsAllDayEvent": yes[all_day],
                       "ActivityDate": (t if all_day else t - timedelta(hours=5)).strftime("%Y-%m-%d"), "StartDateTime": stamp(t),
                       "EndDateTime": stamp(t if all_day else t + timedelta(minutes=45)), "Description": "", "OwnerId": seller[i % 3],
                       "IsArchived": yes[t.strftime("%Y-%m-%d") < ARCHIVED_BEFORE],
                       **made(t - timedelta(days=4), seller[i % 3], 1)})

    visits = [{"Id": sf_id("a01", i), "Name": f"Visit {i}", "Account__c": accounts[i]["Id"], "Visited_On__c": f"2026-05-0{i}",
               "Result__c": "Measured the space"} for i in range(1, 4)]  # a custom object nobody planned for

    tables = {"User": users, "OpportunityStage": stages, "Account": accounts, "Contact": contacts, "Lead": leads,
              "Opportunity": deals, "OpportunityHistory": history, "Task": tasks, "Event": events, "Site_Visit__c": visits}
    for name, rows in tables.items():
        write(name, rows)
    with open(os.path.join(HERE, "sample-counts.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["Object", "Records"])
        for name, rows in tables.items():
            w.writerow([name, len({r["Id"] for r in rows if r.get("IsDeleted") != "true"})])


if __name__ == "__main__":
    main()
