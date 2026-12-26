"""A film of the test machine's screen, and its way out of that machine. Invented data only.

    python -m evals.film LOG FOLDER

takes the films out of a downloaded log again. The log is the only way out, and it is not a clean
one: GitHub's own time stamps can end up in front of a line. So each piece has a number and a
checksum, and a film with a missing piece is not written at all.
"""

import base64
import re
import sys
import threading
import time
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

FPS = 8
PIECE = 30_000                                    # characters of base64 in one line
LINE = re.compile(r"FILM (\S+) (\d+)/(\d+) ([0-9a-f]{8}) ([A-Za-z0-9+/=]+)")
# The file is a row of short complete parts. It can be played up to the last one, even if the
# program ends in the middle. An ordinary mp4 gets its table of contents only at its very end.
IN_PARTS = ["-g", str(2 * FPS), "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
            "-flush_packets", "1"]


def whole_screen() -> Any:
    from PIL import ImageGrab
    return ImageGrab.grab()


class Film(threading.Thread):
    """Small pictures of the screen, to show the user what happened."""

    def __init__(self, path: Path, grab: Callable[[], Any] = whole_screen):
        super().__init__(daemon=True)
        self.path, self.grab, self.stop = path, grab, threading.Event()
        self.frames = self.missed = 0
        self.problem = ""

    def run(self) -> None:
        try:
            import imageio.v2 as imageio
            import numpy
            with imageio.get_writer(self.path, fps=FPS, codec="libx264", quality=6,
                                    ffmpeg_params=IN_PARTS) as w:
                due = time.monotonic()
                while not self.stop.is_set():
                    try:
                        picture = numpy.asarray(self.grab().convert("RGB"))
                    except OSError:               # Windows has no picture for a moment
                        self.missed += 1
                    else:
                        w.append_data(picture)    # waits for the encoder
                        self.frames += 1
                    due = max(due + 1 / FPS, time.monotonic())        # never hurries to catch up
                    self.stop.wait(due - time.monotonic())
        except Exception as why:
            self.problem = f"{type(why).__name__}: {str(why)[:200]}"

    def end(self, limit: float) -> str:
        """Closes the film, and says what was written."""
        self.stop.set()
        self.join(limit)
        size = self.path.stat().st_size if self.path.exists() else 0
        return (f"{self.path.name}: {self.frames} frames, {self.missed} missed, {size} bytes, "
                + ("NOT CLOSED" if self.is_alive() else self.problem or "closed"))


def send(path: Path) -> None:
    text, name = base64.b64encode(path.read_bytes()).decode(), path.name.replace(" ", "_")
    pieces = [text[i:i + PIECE] for i in range(0, len(text), PIECE)]
    for i, piece in enumerate(pieces, 1):
        print(f"FILM {name} {i}/{len(pieces)} {zlib.crc32(piece.encode()):08x} {piece}",
              flush=True)


def receive(log: str) -> tuple[dict[str, bytes], dict[str, list[int]]]:
    """The films in a log, and for each broken one the numbers of its missing pieces."""
    found: dict[str, dict[int, str]] = {}
    count: dict[str, int] = {}
    for name, i, n, check, piece in LINE.findall(log):
        count[name] = int(n)
        good = found.setdefault(name, {})
        if f"{zlib.crc32(piece.encode()):08x}" == check:
            good[int(i)] = piece
    broken = {name: gone for name, n in count.items()
              if (gone := [i for i in range(1, n + 1) if i not in found[name]])}
    return {name: base64.b64decode("".join(p[i] for i in sorted(p)))
            for name, p in found.items() if name not in broken}, broken


def main() -> int:
    log, folder = map(Path, sys.argv[1:3])
    films, broken = receive(log.read_text("utf-8", "replace"))
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in films.items():
        (folder / Path(name.replace("\\", "/")).name).write_bytes(data)
        print(name, len(data), "bytes")
    for name, gone in broken.items():
        print(name, "NOT WRITTEN, these pieces are missing or damaged:", gone)
    return bool(broken) or not films


if __name__ == "__main__":
    sys.exit(main())
