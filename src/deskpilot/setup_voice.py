"""Get the speech model, once: `python -m deskpilot.setup_voice`. No account and no key.

It is a fixed version, and each file is checked against its fingerprint (SHA-256) before DeskPilot
may use it. A broken download continues where it stopped. docs/VOICE.md says why this model.
"""

import hashlib
import http.client
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

NAME = "SraVaani 1.5, by ARTPARK and the Indian Institute of Science, licence MIT"
PLACES = tuple(f"https://huggingface.co/{x}" for x in (     # the same files, by two people
    "SumanthBolle/SraVaani-1.5-sherpa-onnx-int8/resolve/871128932345eabad1e0510a98e61f3cc154f896",
))
FILES = {                                         # name: (bytes, SHA-256)
    "encoder.int8.onnx": (
        476457212, "84ab83dda5fc5ac999635ce9655df38df524b65bd30e594de03e34123943ff6f"),
    "decoder.int8.onnx": (
        13785942, "bef88379ff35cc7c886a71c412b10fe8308e86602711cf6c24381b6727015e3e"),
    "joiner.int8.onnx": (
        11630107, "9ca7d313aff1c9e6c35b441ee71e0ecd9d8ca5b204c7dc5f25cb959de111c63f"),
    "tokens.txt": (                               # the last one: without it nothing is heard
        294083, "c7ec5663275afc974ef21cc412c46e6210befdb42b2a5b54df9fd895451be1a6"),
}
TRIES, PIECE = 5, 1 << 20


class NotFetched(Exception):
    pass


def right(path: Path, size: int, sha256: str) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == sha256


def fetch(url: str, part: Path, size: int, say: Callable[[str], None]) -> None:
    """Continue `part` up to `size` bytes. It can stop early; the caller checks and tries again."""
    have = part.stat().st_size if part.exists() else 0
    if have >= size:                              # complete, or wrong: the fingerprint decides
        return
    ask = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(ask, timeout=60) as r, \
            part.open("ab" if r.status == 206 else "wb") as f:
        have = f.tell()
        told = have * 10 // size
        while have < size and (piece := r.read(min(PIECE, size - have))):
            f.write(piece)
            have += len(piece)
            if have * 10 // size > told:
                told = have * 10 // size
                say(f"  {told * 10}% of {size / 1e6:.0f} MB")


def get(folder: Path, say: Callable[[str], None] = print,
        places: tuple[str, ...] = PLACES, files: dict[str, tuple[int, str]] = FILES) -> bool:
    """True when the model was downloaded, False when it was already there and right."""
    wanted = {n: f for n, f in files.items() if not right(folder / n, *f)}
    if not wanted:
        say("The speech model is already here and right. Nothing to do.")
        return False
    folder.mkdir(parents=True, exist_ok=True)
    left = sum(size for size, _ in wanted.values())
    say(f"Speech model: {NAME}.\nTo download: {left / 1e6:.0f} MB, into {folder}")
    if shutil.disk_usage(folder).free < left * 1.2:
        raise NotFetched("There is not enough free space on this disk.")
    for name, (size, sha256) in wanted.items():
        part = folder / f"{name}.part"
        say(name)
        for i in range(TRIES):
            time.sleep(i)
            try:
                fetch(f"{places[i % len(places)]}/{name}", part, size, say)
            except (urllib.error.URLError, http.client.HTTPException, OSError) as why:
                say(f"  The download stopped ({type(why).__name__}). Trying again.")
                continue
            if right(part, size, sha256):
                os.replace(part, folder / name)
                break
            if part.stat().st_size >= size:       # never used, and never continued
                part.unlink()
                say("  The file is not the expected one. It was deleted. Trying again.")
        else:
            raise NotFetched(f"{name} could not be downloaded. Run this again later; it continues "
                             "where it stopped.")
    say("The speech model is ready.")
    return True


def main() -> int:
    from .__main__ import home
    try:
        get(home() / "speech")
    except NotFetched as why:
        print(why, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
