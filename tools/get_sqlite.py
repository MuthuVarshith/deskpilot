"""Download the official SQLite library for Windows and check it against a fixed hash."""

import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://www.sqlite.org/2026/sqlite-dll-win-x64-3550000.zip"
SHA3_256 = "5f7a30b2c16df8173222e9f2d32713ee894c0b8bc71e378d5880043ed3820a14"
TARGET = Path(__file__).parents[1] / "src/deskpilot/core/db/bin/sqlite3.dll"

with urllib.request.urlopen(URL, timeout=60) as r:          # noqa: S310  fixed https address
    data = r.read(20_000_000)
found = hashlib.sha3_256(data).hexdigest()
if found != SHA3_256:
    sys.exit(f"The download does not match the expected hash: {found}")
TARGET.parent.mkdir(exist_ok=True)
TARGET.write_bytes(zipfile.ZipFile(io.BytesIO(data)).read("sqlite3.dll"))
print("saved", TARGET)
