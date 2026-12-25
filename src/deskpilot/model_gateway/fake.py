"""A provider that only writes down what it received. Used for the whole of Phase 1."""

from pathlib import Path
from typing import Any

from .gateway import ProviderError


class FakeProvider:
    hosted = True

    def __init__(self, sink: Path, script: list[Any] | None = None):
        self.sink, self.script = sink, list(script or [])

    def probe(self, model: str) -> dict[str, Any]:
        return {"text": True, "images": False, "tools": True, "structured": True}

    def complete(self, body: bytes, timeout: float) -> dict[str, Any]:
        with open(self.sink, "ab") as f:
            f.write(body + b"\n")
        step = self.script.pop(0) if self.script else {"text": "ok"}
        if isinstance(step, str):
            raise ProviderError(step)
        return step

    def count_tokens(self, body: bytes) -> int:
        return len(body) // 4

    def cancel(self) -> None:
        pass
