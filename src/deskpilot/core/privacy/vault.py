"""Placeholders for secret values. Real values stay in memory and are never saved."""

import re
from collections import Counter
from typing import Any

from ..contract.models import Sensitivity
from .detectors import SENSITIVE_HEADER, Unclassifiable, normalise, scan

PLACEHOLDER = re.compile(r"\[[A-Z_]+_\d+\]")


class Vault:
    def __init__(self) -> None:
        self._values: dict[str, str] = {}
        self._names: dict[str, str] = {}
        self._counts: Counter[str] = Counter()

    @property
    def known(self) -> frozenset[str]:
        return frozenset(self._names)

    def has(self, name: str) -> bool:
        return name in self._values

    def placeholder(self, kind: str, value: str) -> str:
        if value in self._names:
            return self._names[value]
        self._counts[kind] += 1
        name = f"[{kind}_{self._counts[kind]}]"
        self._values[name], self._names[value] = value, name
        return name

    def mask(self, text: str) -> str:
        """Replace secrets. Text that cannot be checked is replaced whole."""
        t = normalise(text)
        try:
            hits = scan(t, self.known)
        except Unclassifiable:
            return self.placeholder("UNCHECKED", t)
        hits = [h for h in hits if h.sensitivity is Sensitivity.SECRET]
        if not hits:                               # Telugu and others need their joiners
            return text
        for h in reversed(hits):
            t = t[:h.start] + self.placeholder(h.kind, t[h.start:h.end]) + t[h.end:]
        return t

    def mask_all(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.mask(value)
        if isinstance(value, dict):
            return {self.mask(str(k)): self.mask_all(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.mask_all(v) for v in value]
        if isinstance(value, int) and not isinstance(value, bool) and abs(value) > 10**9:
            masked = self.mask(str(value))
            return value if masked == str(value) else masked
        return value

    def mask_table(self, rows: list[list[Any]]) -> list[list[Any]]:
        """A bare number means nothing alone, so the column heading decides too."""
        if not rows:
            return []
        hidden = {i for i, h in enumerate(rows[0]) if SENSITIVE_HEADER.search(normalise(str(h)))}
        out = [self.mask_all(rows[0])]
        for r in rows[1:]:
            out.append([self.placeholder("COLUMN", normalise(str(v))) if i in hidden and v != ""
                        else self.mask_all(v) for i, v in enumerate(r)])
        return out

    def fill(self, text: str) -> str:
        def one(m):
            return self._values[m[0]]       # KeyError when it cannot be restored
        return PLACEHOLDER.sub(one, text)
