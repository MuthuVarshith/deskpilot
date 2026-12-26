"""Which program an outside tool server is. Rules: docs/MCP_TRUST_MODEL.md, section 3."""

import hashlib
from pathlib import Path
from typing import Any

DATA = {".txt", ".md", ".csv", ".log", ".db", ".sqlite", ".sqlite3"}
RUNS_FILES = ("python", "pythonw", "py", "node", "deno", "bun", "ruby", "perl", "php", "java", "lua")
SHELLS = {"cmd", "powershell", "pwsh", "bash", "sh", "wsl", "wscript", "cscript", "mshta", "zsh"}


def file_hash(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def is_data(command: list[str], i: int) -> bool:
    """A file that the program only works with, such as its database, changes with each use. The
    file that a language runs is code whatever its name is."""
    name = Path(command[0]).stem.lower().rstrip("0123456789.")
    runs = name in RUNS_FILES and not {"-m", "-c"} & set(command[1:i]) \
        and not any(Path(c).is_file() for c in command[1:i])
    return i > 0 and Path(command[i]).suffix.lower() in DATA and not runs


def identity(command: list[str]) -> dict[str, Any]:
    """What the user approved: the program, its arguments, and the content of every file in them
    that can hold code."""
    exe = Path(command[0]) if command else Path()
    if not exe.is_absolute() or exe.stem.lower() in SHELLS or exe.suffix.lower() in (
            ".cmd", ".bat", ".ps1", ".vbs", ".com"):
        raise ValueError("NOT_A_PROGRAM")
    return {"command": list(command),
            "files": {c: file_hash(c) for i, c in enumerate(command) if Path(c).is_absolute()
                      and Path(c).is_file() and not is_data(command, i)}}
