"""Starts one worker on Windows. Its private channel arrives on standard input."""

import json
import sys

from ..core.ipc import pipe_windows as pw
from ..core.ipc.auth import Client, Role
from .main import serve


def main() -> None:
    cfg = json.loads(sys.stdin.readline())
    sock = pw.connect(cfg["pipe"])
    Client(sock, Role.WORKER, bytes.fromhex(cfg["key"]))      # both sides prove themselves
    serve(sock, cfg["kind"], cfg["control"], cfg["test_drivers"])


if __name__ == "__main__":
    main()
