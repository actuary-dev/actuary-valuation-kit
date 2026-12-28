# Database snapshots

A snapshot copies tables out of a database once, checks them, and writes Parquet files with a receipt.
The people who value the book then work from files that cannot change under them, and can show where they
came from.

- **It only reads.** One `SELECT` for each table, and nothing else is accepted.
- **It stops when something is not as agreed:** another column, another type, a missing value, a shared
  key, a row count or a total that differs. Then no folder is written.
- **The same request on the same rows gives the same bytes.**
- **Delivery is recorded once,** after every file was checked where it arrived.

Install the drivers with `pip install "actuary-valuation-kit[sql]"`.

## Try it with SQLite

This makes an invented book, puts it into a small database, and takes a snapshot of it.

```sh
avk demo generate book --product TERM --count 5 --seed 3
```

```python
import csv
import sqlite3

with open("book/policies.csv", encoding="utf-8", newline="") as stream:
    policies = list(csv.DictReader(stream))

database = sqlite3.connect("book/contracts.db")
database.execute(
    "CREATE TABLE contracts (number TEXT, start TEXT, term INTEGER, paying INTEGER, age INTEGER, "
    "cover REAL, premium REAL, frequency INTEGER, channel INTEGER, gender TEXT, smoker TEXT, "
    "status INTEGER, portfolio TEXT, currency TEXT, changed TEXT)"
)
marks = ",".join("?" * 15)
for policy in policies:
    database.execute(
        f"INSERT INTO contracts VALUES ({marks})", [*policy.values(), "2025-12-30 18:00:00"]
    )
# This contract was changed after the closing date: the snapshot leaves it out.
late = [*policies[0].values(), "2026-01-02 09:00:00"]
late[0] = "LATE1"
database.execute(f"INSERT INTO contracts VALUES ({marks})", late)
database.commit()
database.close()
```

Describe what you want in a request:

```json title="request.json"
{
  "schema": "avk.snapshot-request/1",
  "name": "Term contracts, December 2025",
  "connection": "CONTRACTS_DATABASE",
  "tables": [
    {
      "name": "policies_term",
      "select": "SELECT number AS \"Policy Number\", start AS \"Policy Start Date\", term AS \"Policy Term (Years)\", paying AS \"Premium Payment Term\", age AS \"Age at Policy Start\", cover AS \"Sum Assured\", premium AS \"Premium Amount\", frequency AS \"Premium Frequency\", channel AS \"Distribution Channel\", gender AS \"Gender\", smoker AS \"Smoking Status\", status AS \"Policy Status\", portfolio AS \"IFRS_Profitability\", currency AS \"Currency\", changed AS \"Changed\" FROM contracts",
      "key": ["Policy Number"],
      "columns": {
        "Policy Number": {"type": "text"},
        "Policy Start Date": {"type": "date"},
        "Policy Term (Years)": {"type": "integer"},
        "Premium Payment Term": {"type": "integer"},
        "Age at Policy Start": {"type": "integer"},
        "Sum Assured": {"type": "number"},
        "Premium Amount": {"type": "number"},
        "Premium Frequency": {"type": "integer"},
        "Distribution Channel": {"type": "integer"},
        "Gender": {"type": "text"},
        "Smoking Status": {"type": "text"},
        "Policy Status": {"type": "integer"},
        "IFRS_Profitability": {"type": "text"},
        "Currency": {"type": "text"},
        "Changed": {"type": "timestamp"}
      },
      "watermark": {"column": "Changed", "upto": "2025-12-31 23:59:59"},
      "expected_rows": 5,
      "totals": {"Sum Assured": "780000"}
    }
  ]
}
```

`connection` is the name of an environment variable. The address of the database stands only there, so
no password gets into a file, a message or a receipt. In PowerShell, write
`$env:CONTRACTS_DATABASE = "sqlite:///book/contracts.db"`.

```sh
export CONTRACTS_DATABASE=sqlite:///book/contracts.db
avk snapshot take request.json --out snapshot
```

Send the folder, and send the **receipt digest** it prints another way. At the destination:

```sh
avk snapshot verify snapshot
avk snapshot acknowledge snapshot --by "B. Lee"
```

To value the snapshot, name the file in the run file:

```python
import json
from pathlib import Path

run_file = Path("book/valuation.json")
settings = json.loads(run_file.read_text(encoding="utf-8"))
settings["Inputs"]["Replace"]["policies_term"] = {
    "Source": "parquet",
    "Path": str(Path("snapshot/policies_term.parquet").resolve()),
}
run_file.write_text(json.dumps(settings, indent=2), encoding="utf-8")
```

```sh
avk check book/valuation.json
```

If your columns have other names or units, leave them as they are and use the
[policy import](importing-policies.md) on the snapshot.

## The request

| Field | Meaning |
| --- | --- |
| `connection` | Environment variable with the address, for example `sqlite:///C:/data/book.db` |
| `table` or `select` | A table name, or one `SELECT`. Comments, backslashes and text in dollar signs (`$$`) are refused |
| `key` | Columns that name one row. The file is in key order |
| `columns` | Every column, with `type`, and `nullable` when it may be empty |
| `watermark` | Rows above `upto` stay out and are counted. For a date, a timestamp or an integer |
| `expected_rows`, `totals` | What the source system says. Left out, the receipt says "not given", never "agrees" |

| Type | Accepts |
| --- | --- |
| `text`, `integer`, `boolean`, `date`, `timestamp` | That type. SQLite may hold dates as text like `2025-12-31` |
| `decimal` with `scale` | Exact decimals. The total must agree exactly |
| `number` | Binary floating point. The total may differ by 1e-9 of its size plus 1e-5 |

A value of another type stops the snapshot. A floating-point value in a `decimal` column does too: it is
no longer the exact amount. Use `number` for amounts that the engine reads.

SQLite compares dates as text. Write the limit exactly as the database writes its values, for example with
a space and not a `T`. A snapshot with values written another way stops.

## The receipt

`receipt.json` holds the digest of the request, the rows, totals and watermark of every table, the
SHA-256 of every file, the version of AVK and the times in UTC. It also says what held while reading:

- `read_only`: whether the database itself refused to write, or only the rights of the account decide.
- `one_view`: whether all tables come from one state of the database.

`content_sha256` is the same for the same request and the same files. `receipt_sha256` also covers the
times, so it is different for every snapshot. Without the digest you received another way, `verify` shows
that the files belong to this receipt. It does not show that the receipt is the one that was sent.

`acknowledge` checks every file first and writes `acknowledgement.json` once. Call it again and it shows
the first record. A folder with a changed, missing or added file is refused, and nothing is written.

## What is not covered

- **Other databases.** Only SQLite is tested. For MySQL a read-only transaction with one view is requested.
  For SQL Server and others neither is claimed, and a `WITH` in front of the `SELECT` may not work.
- **Rights.** Use an account that may only read. The check of the statement does not know what a function
  in your database does.
- **The network.** Encryption and certificates belong to the address and the driver.
- **Keeping and deleting.** A snapshot holds policy data. Where it lies, who may open it and when it is
  deleted is yours to decide.
- **Who signed.** The name in an acknowledgement is shown as stated.
