<!-- referee -->

<!-- referee:failed -->

## Referee: failed

### 1. The doc is out of date

ADR 0002 replaces `requests` with `httpx`, and `beanline/http.py` already uses `httpx` consistently.

Rule: `CLAUDE.md` line 7, commit 5391bc33 (2026-12-14)

```
- Call other services with `requests`, through `beanline/http.py`.
```

Code: `beanline/http.py` line 5, commit ecfce0b8 (2026-12-14)

```
    httpx.post(url, json=body, timeout=10).raise_for_status()
```

Suggested fix in `CLAUDE.md`:

```
- Call other services with `httpx`, through `beanline/http.py`.
```

### 2. The code breaks the rule

The member total is money, but the discount path returns a float. Keep the amount in integer cents.

Rule: `CLAUDE.md` line 5, commit 5391bc33 (2026-12-14)

```
- Money is an integer number of cents. Never use a float for an amount.
```

Code: `beanline/loyalty.py` line 4, commit 3355fd59 (2026-12-14)

```
def member_total(items: list[dict], visits: int) -> float:
    total = total_cents(items)
    if visits >= 10:
        return total * 0.9
    return total
```

Suggested fix in `beanline/loyalty.py`:

```
def member_total(items: list[dict], visits: int) -> int:
    total = total_cents(items)
    if visits >= 10:
        return total * 9 // 10
    return total
```

### 3. The code breaks the rule

The daily report runs its own SELECT instead of leaving SQL in `beanline/db.py`. Add a `fetch_daily_total` helper there and call it from the report.

Rule: `CLAUDE.md` line 6, commit 5391bc33 (2026-12-14)

```
- Only `beanline/db.py` runs SQL.
```

Code: `beanline/reports.py` line 8, commit ee06ebe6 (2026-12-14)

```
def daily_total() -> int:
    with connect() as con:
        row = con.execute("SELECT SUM(total_cents) FROM orders WHERE created = DATE('now')").fetchone()
    log.info("daily total %s", row[0])
    return row[0] or 0
```

Suggested fix in `beanline/reports.py`:

```
def daily_total() -> int:
    with connect() as con:
        total = fetch_daily_total(con)
    log.info("daily total %s", total)
    return total
```

<sub>1,388 tokens read in one request (0 cached), $0.005, 60s.</sub>
