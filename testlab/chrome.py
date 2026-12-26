"""A real Chrome for tests, with its own empty folder. It stands for the person's own browser."""

import os
import subprocess
import sys
import time
from pathlib import Path

from testlab.server import LINUX

WINDOWS = sys.platform == "win32"
OTHER = "seats.test"


def program() -> str | None:
    places = [os.environ.get("DESKPILOT_CHROME", "")] + (
        [str(Path(os.environ.get(v, "C:/none")) / "Google/Chrome/Application/chrome.exe")
         for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")] if WINDOWS
        else ["/usr/bin/google-chrome"])
    return next((p for p in places if p and Path(p).exists()), None)


class Chrome:
    def __init__(self, folder: Path, page: str = "about:blank", hosts: tuple[str, ...] = (),
                 log: Path | None = None, shown: bool = False):
        """No real site can be reached, except `hosts`. ("*",) opens every site: only
        for a run on a real shop that a person approved. `log`: Chrome's own list of requests.
        `shown`: with a window on the screen, for a film."""
        self.user_data = str(folder)
        reachable = "".join(f" , EXCLUDE {h}" for h in ("127.0.0.1", *hosts))
        ready = Path(folder) / "DevToolsActivePort"
        self.proc = subprocess.Popen(
            [program(), *(["--window-size=1000,680", "--window-position=10,10",
                           "--test-type"] if shown else
                          ["--headless=new", "--window-size=1200,900"]),
             "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
             f"--user-data-dir={folder}",
             # No real site, ever. With a proxy the proxy would look the names up, so none is used.
             # The second name leads to the same test server, so its frames are of another site.
             *([] if hosts == ("*",) else [
                 f"--host-resolver-rules=MAP {OTHER} 127.0.0.1 , MAP * ~NOTFOUND{reachable}"]),
             "--no-proxy-server", *([f"--log-net-log={log}"] if log else []),
             "--disable-component-update", "--disable-background-networking",
             *(["--no-sandbox"] if not WINDOWS and os.geteuid() == 0 else []), page],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **LINUX)
        end = time.monotonic() + 30
        while not (ready.exists() and len(ready.read_text().split()) == 2):
            if time.monotonic() > end or self.proc.poll() is not None:
                raise RuntimeError("Chrome did not start")
            time.sleep(0.05)

    @property
    def browser(self) -> dict[str, str]:
        """What the settings hold under `browser` in tests."""
        return {"user_data": self.user_data}

    def alive(self) -> bool:
        return self.proc.poll() is None

    def close(self) -> None:
        self.proc.terminate()
        self.proc.wait(10)
