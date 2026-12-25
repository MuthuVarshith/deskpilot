"""Logging filter: nothing sensitive reaches a log file, whatever the caller wrote."""

import logging

from .detectors import Unclassifiable, normalise, scan


def redact(text: str) -> str:
    t = normalise(text)
    try:
        for h in reversed(scan(t)):
            t = t[:h.start] + f"[{h.kind}]" + t[h.end:]
    except Unclassifiable:
        return "[UNCHECKED TEXT REMOVED]"
    return t


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))
