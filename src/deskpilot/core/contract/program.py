"""Which program an outside tool server is. Rules: docs/MCP_TRUST_MODEL.md, section 3."""

import hashlib
from pathlib import Path
from typing import Any

SHELLS = {"cmd", "powershell", "pwsh", "bash", "sh", "wsl", "wscript", "cscript", "mshta", "zsh"}


def file_hash(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def identity(command: list[str]) -> dict[str, Any]:
    """What the user approved: the program, its arguments, and the content of every file in them."""
    exe = Path(command[0]) if command else Path()
    if not exe.is_absolute() or exe.stem.lower() in SHELLS or exe.suffix.lower() in (
            ".cmd", ".bat", ".ps1", ".vbs", ".com"):
        raise ValueError("NOT_A_PROGRAM")
    return {"command": list(command),
            "files": {c: file_hash(c) for c in command if Path(c).is_absolute()
                      and Path(c).is_file()}}
