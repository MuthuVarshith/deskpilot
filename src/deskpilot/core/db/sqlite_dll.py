"""Windows only: use our own SQLite, because Python for Windows can ship one that is too old.

This must be imported before `sqlite3`. Windows then reuses the library already in memory.
Get the file with `python tools/get_sqlite.py`. Without it the version check refuses to start.
"""

import sys
from pathlib import Path

DLL = Path(__file__).parent / "bin" / "sqlite3.dll"

if sys.platform == "win32" and DLL.exists() and "_sqlite3" not in sys.modules:
    import ctypes
    ctypes.WinDLL(str(DLL))
