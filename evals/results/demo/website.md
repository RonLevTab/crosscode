<!-- sayswho -->

<!-- sayswho:failed -->

## SaysWho: failed

### 1. The claim is wrong

The page promises 15% off, but the loyalty code applies a 0.9 multiplier, which is 10% off.

Claim: `index.html` line 3, commit a5f91dee (2026-12-14)

```
<p>Regulars get 15% off from their tenth visit.</p>
```

Code: `beanline/loyalty.py` line 6, commit cb775051 (2026-12-14)

```
    if visits >= 10:
        return total * 0.9
```

Suggested fix in `index.html`:

```
<p>Regulars get 10% off from their tenth visit.</p>
```

<sub>1,437 tokens read in one request (0 cached), $0.002, 74s. Written by an AI (SubQ Savant): check it before acting.</sub>

