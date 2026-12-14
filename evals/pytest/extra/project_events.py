"""Events this project reports to its dashboard."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

EVENTS = {
    "session.opened",
    "session.closed",
    "collection.started",
    "collection.finished",
    "case.requeued",
}


def emit(name: str, **fields: object) -> None:
    log.debug("event %s %s", name, fields)
