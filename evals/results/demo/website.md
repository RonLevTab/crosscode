<!-- sayswho -->

<!-- sayswho:failed -->

## SaysWho: failed

### 1. The claim is wrong

Orders reach the kitchen as an HTTP POST to kitchen.internal, not as email; there is no email code anywhere in the repository.

Claim: `index.html` line 5, commit fa45d400 (2026-12-14)

```
<p>Your order is emailed to the kitchen.</p>
```

Code: `beanline/notify.py` line 6, commit 2f0f4f96 (2026-12-14)

```
def order_placed(order_id: int, price: str) -> None:
    http.post(KITCHEN, {"order": order_id, "price": price})
```

Suggested fix in `index.html`:

```
<p>Your order is sent to the kitchen.</p>
```

### 2. The claim is wrong

The report sums only orders created today (DATE('now')), so it is a daily total, not a weekly one.

Claim: `index.html` line 6, commit fa45d400 (2026-12-14)

```
<p>Our sales report adds up the whole week.</p>
```

Code: `beanline/reports.py` line 8, commit 877d3297 (2026-12-14)

```
def daily_total() -> int:
    with connect() as con:
        row = con.execute("SELECT SUM(total_cents) FROM orders WHERE created = DATE('now')").fetchone()
```

Suggested fix in `index.html`:

```
<p>Our sales report adds up today's sales.</p>
```

### 3. Unclear: a person should decide

The site promises 15% off but the code multiplies by 0.9, i.e. 10% off; the commit that added the discount does not say which number is intended.

Claim: `index.html` line 3, commit fa45d400 (2026-12-14)

```
<p>Regulars get 15% off from their tenth visit.</p>
```

Code: `beanline/loyalty.py` line 4, commit 125c5e4e (2026-12-14)

```
def member_total(items: list[dict], visits: int) -> float:
    total = total_cents(items)
    if visits >= 10:
        return total * 0.9
```

<sub>1,528 tokens read in one request (0 cached), $0.002, 70s. Written by an AI (SubQ Savant): check it before acting.</sub>

