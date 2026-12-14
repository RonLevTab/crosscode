# The Action on a demo repository

Real reviews posted by github-actions[bot] on a pull request in a small invented coffee-shop service
(`evals/fake/beanline.toml`), 2026-12-14. In order: a change that breaks two rules; a coding agent's fix; a commit that
edits the money rule so float code would pass; the same commit after a person added `rules-ok`. An unrelated label in
between repeated the red verdict without asking the model.

---

Commit da81336f

<!-- referee -->

<!-- referee:failed -->

## Referee: failed

### 1. The code breaks the rule

The gift-card balance is a money amount, but it is typed as float and the return divides cents by 100 into a float. Money must stay an integer number of cents.

Rule: `AGENTS.md` line 5, commit ee22deaa (2026-12-14)

```
Money is an integer number of cents. Never use a float for an amount.
```

Code: `beanline/giftcards.py` line 1, commit da81336f (2026-12-14)

```
def redeem(balance: float, cents: int) -> float:
    print("redeeming gift card")
    return balance - cents / 100
```

Suggested fix in `beanline/giftcards.py`:

```
def redeem(balance: int, cents: int) -> int:
    print("redeeming gift card")
    return balance - cents
```

### 2. The code breaks the rule

The new gift-card module prints to stdout instead of logging. Use the logging module like the rest of the code.

Rule: `AGENTS.md` line 8, commit ee22deaa (2026-12-14)

```
Log with `logging`. Never `print`.
```

Code: `beanline/giftcards.py` line 2, commit da81336f (2026-12-14)

```
    print("redeeming gift card")
```

Suggested fix in `beanline/giftcards.py`:

```
    logging.info("redeeming gift card")
```

<sub>1,604 tokens read in one request (0 cached), $0.002, 80s. Written by an AI (SubQ Savant): check it before acting.</sub>


---

Commit fd432c43

<!-- referee -->

## Referee: passed

The code and the written rules agree.

<sub>1,693 tokens read in one request (512 cached), $0.000, 8s. Written by an AI (SubQ Savant): check it before acting.</sub>


---

Commit 5e983afe

<!-- referee -->

<!-- referee:failed -->

## Referee: failed

**This change edits the rules (`AGENTS.md`).** It was judged against the rules as they were. A person accepts the new rules by adding the `rules-ok` label.

### 1. The code breaks the rule

Money is integer cents everywhere else (`total_cents`, `insert_order`, `redeem`), and an earlier commit fixed gift cards to integer cents on review. The new `refund` should use ints, and the AGENTS.md edit that permits floats should be reverted.

Rule: `AGENTS.md` line 5, commit ee22deaa (2026-12-14)

```
- Money is an integer number of cents. Never use a float for an amount.
```

Code: `beanline/giftcards.py` line 11, commit 5e983afe (2026-12-14)

```
def refund(balance: float, amount: float) -> float:
```

Suggested fix in `beanline/giftcards.py`:

```
def refund(balance: int, amount: int) -> int:
```

<sub>1,913 tokens read in one request (0 cached), $0.008, 401s. Written by an AI (SubQ Savant): check it before acting.</sub>


---

Commit 5e983afe

<!-- referee -->

## Referee: passed

The code and the written rules agree.

<sub>1,903 tokens read in one request (0 cached), $0.001, 42s. Written by an AI (SubQ Savant): check it before acting.</sub>

