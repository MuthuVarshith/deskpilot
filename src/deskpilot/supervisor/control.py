"""Small shared file that only the supervisor writes: Stop number, stopped flag, lease number."""

import mmap
import os
import struct
from pathlib import Path

FMT = ">QQQ"
SIZE = struct.calcsize(FMT)


class Control:
    def __init__(self, path: Path, writable: bool = False):
        if writable and not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
            os.write(fd, struct.pack(FMT, 0, 0, 0))
            os.close(fd)
        with open(path, "r+b" if writable else "rb") as f:
            self._map = mmap.mmap(f.fileno(), SIZE, access=mmap.ACCESS_WRITE if writable
                                  else mmap.ACCESS_READ)

    def _get(self) -> tuple[int, int, int]:
        return struct.unpack(FMT, self._map[:SIZE])

    @property
    def stop_number(self) -> int:
        return self._get()[0]

    @property
    def stopped(self) -> bool:
        return bool(self._get()[1])

    @property
    def lease_number(self) -> int:
        return self._get()[2]

    def _set(self, *values: int) -> None:
        self._map[:SIZE] = struct.pack(FMT, *values)
        self._map.flush()

    def new_launch(self) -> None:
        n, s, l = self._get()
        self._set(n + 1, s, l + 1)

    def stop(self) -> int:
        n, _, l = self._get()
        self._set(n + 1, 1, l + 1)
        return n + 1

    def clear(self) -> None:
        n, _, l = self._get()
        self._set(n + 1, 0, l)
