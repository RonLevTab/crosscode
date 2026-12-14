"""Small helpers shared by plugins."""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)


def surface(message: str) -> None:
    sys.stdout.write(f"{message}\n")


def keep(message: str) -> None:
    log.info(message)


def leaf_name(nodeid: str) -> str:
    """Superseded by ``label_of``, which keeps the class name."""
    return nodeid.rsplit("::", 1)[-1]


def label_of(nodeid: str) -> str:
    return "::".join(nodeid.split("::")[1:])
