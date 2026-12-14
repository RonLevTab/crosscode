"""One streamed Savant request, tried again when SubQ is busy or the stream goes quiet."""

from __future__ import annotations

import os
import random
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx2
import openai

from sayswho.models import Usage

BASE_URL = "https://api.subq.ai/v1"
MODEL = "subq-savant-1.4"
ATTEMPTS = 8  # about seven minutes of waiting: a busy account frees up
QUIET_S = 300  # the longest silence on the wire before the request is tried again
TOTAL_S = 900  # and the longest a request may take at all: keep-alives can hold a dead stream open
CHARS_PER_EXTRA_S = 6_000  # a big repository is read for longer: about 11 more minutes per million tokens
RETRY_STATUS = {408, 409, 425, 429}


class SavantError(RuntimeError):
    pass


class CutShort(SavantError):
    """The stream ended without saying why: worth another try."""


def load_env(path: str | Path) -> None:
    """Take the ``SUBQ_*`` lines of an env file, and nothing else, leaving variables already set alone."""
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.startswith("SUBQ_"):
            os.environ.setdefault(key, value.strip().strip("\"'"))


def _retryable(error: Exception) -> bool:
    if isinstance(error, openai.APIStatusError):
        return error.status_code in RETRY_STATUS or error.status_code >= 500
    return True


def _read(stream: Any, started: float, extra: float = 0) -> tuple[str, Usage]:
    parts: list[str] = []
    finish, usage = None, Usage()
    late = threading.Event()

    def give_up() -> None:
        late.set()
        stream.close()

    limit = TOTAL_S + extra
    watchdog = threading.Timer(limit, give_up)
    watchdog.daemon = True
    watchdog.start()
    try:
        with stream:
            for chunk in stream:
                if chunk.usage:
                    details = chunk.usage.prompt_tokens_details
                    usage = Usage(
                        prompt=chunk.usage.prompt_tokens,
                        cached=(details.cached_tokens or 0) if details else 0,
                        output=chunk.usage.completion_tokens,
                        seconds=round(time.monotonic() - started, 1),
                    )
                for choice in chunk.choices:
                    parts.append(choice.delta.content or "")
                    finish = choice.finish_reason or finish
    except Exception as error:
        if late.is_set():  # closing the stream under the reader raises whatever it raises
            raise CutShort(f"no answer within {limit:.0f}s") from error
        raise
    finally:
        watchdog.cancel()
    if finish is None:
        raise CutShort(f"no answer within {limit:.0f}s" if late.is_set() else "the answer was cut off")
    if finish != "stop":
        raise SavantError(f"the answer ended early (finish_reason={finish})")
    return "".join(parts), usage


def complete(
    messages: list[dict[str, str]], schema: dict[str, Any], *, cache_key: str, effort: str = "high"
) -> tuple[str, Usage]:
    """The answer's text, held to ``schema``, and what it used."""
    if not os.environ.get("SUBQ_API_KEY"):
        raise SavantError("SUBQ_API_KEY is not set")
    client = openai.OpenAI(
        api_key=os.environ["SUBQ_API_KEY"],
        base_url=os.environ.get("SUBQ_BASE_URL") or BASE_URL,
        timeout=openai.Timeout(QUIET_S, connect=30),
        max_retries=0,
    )
    request: dict[str, Any] = {
        "model": os.environ.get("SUBQ_MODEL") or MODEL,
        "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
        "stream": True,
        "stream_options": {"include_usage": True},
        "extra_body": {"reasoning_effort": effort, "prompt_cache_key": cache_key},
    }
    extra = sum(len(message["content"]) for message in messages) / CHARS_PER_EXTRA_S
    started = time.monotonic()
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return _read(client.chat.completions.create(**request), started, extra)
        except (openai.APIError, httpx2.TransportError, CutShort) as error:
            if attempt == ATTEMPTS or not _retryable(error):
                raise SavantError(f"{type(error).__name__}: {str(error)[:300]}") from error
            wait = min(90, 5 * 2**attempt) * random.uniform(0.7, 1.0)  # a 429 carries no Retry-After
            print(f"sayswho: {type(error).__name__}, trying again in {wait:.0f}s", file=sys.stderr, flush=True)
            time.sleep(wait)
    raise AssertionError("unreachable")
