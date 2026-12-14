<!-- sayswho -->

<!-- sayswho:failed -->

## SaysWho: failed

### 1. The code breaks the rule

`httpx2` is imported but is not a declared runtime dependency: `pyproject.toml` lists only `openai`. `openai.APIError` already covers transport failures, so the retry does not need `httpx2.TransportError`.

Rule: `AGENTS.md` line 10, commit 8b969091 (2026-12-14)

```
- `openai` is the only declared runtime dependency.
```

Code: `src/sayswho/savant.py` line 13, commit 9ab339db (2026-12-13)

```
import httpx2
import openai
```

Suggested fix in `src/sayswho/savant.py`:

```
import openai
```

<sub>133,579 tokens read in one request (0 cached), $0.024, 266s. Written by an AI (SubQ Savant): check it before acting.</sub>

