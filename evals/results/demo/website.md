<!-- sayswho -->

<!-- sayswho:failed -->

## SaysWho: failed

### 1. Unclear: a person should decide

The page promises 15% off, but the loyalty code applies a 10% discount (total * 0.9) from the tenth visit. Nothing in the history says which number the team meant, and the same code also returns a float for money, against the integer-cents rule in AGENTS.md.

Claim: `index.html` line 3, commit a5f91dee (2026-12-14)

```
Regulars get 15% off from their tenth visit.
```

Code: `beanline/loyalty.py` line 6, commit cb775051 (2026-12-14)

```
    if visits >= 10:
        return total * 0.9
```

<sub>1,473 tokens read in one request (0 cached), $0.001, 14s. Written by an AI (SubQ Savant): check it before acting.</sub>

