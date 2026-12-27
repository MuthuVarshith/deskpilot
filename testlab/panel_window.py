"""The panel for tests, with a debugging port that the product never has.

    python -m testlab.panel_window [--pictures] [--shape=bar] [browser switches]

On Windows this is DeskPilot's real window. Linux has none, so there the same page and the same
bridge run in a Chromium without a screen: what the page does is tested, not the window itself.
"""

import functools
import json
import queue
import subprocess
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from deskpilot.shell import main as shell
from deskpilot.shell.bridge import PAGE

PORT = "--remote-debugging-port=0"
DIST = Path(__file__).parents[1] / "desktop" / "dist"
FULL = (1120, 760)
IN_THE_PAGE = """(() => { const ears = [];
  window.chrome = window.chrome || {};
  window.chrome.webview = { postMessage: (m) => window.toDeskPilot(m),
    addEventListener: (_, f) => ears.push(f) };
  window.fromDeskPilot = (m) => ears.forEach((f) => f({data: m}));
  const media = navigator.mediaDevices, real = media.getUserMedia.bind(media);
  media.getUserMedia = (x) => window.mayListen ? real(x)
    : Promise.reject(new DOMException("Not now", "NotAllowedError")); })()"""


def browser():
    """This machine's own, or the one of Playwright. Not the small one without any window: it has no
    microphone."""
    found = sorted(Path("/opt/pw-browsers").glob("chromium-*/*/chrome"))
    return str(found[-1]) if found else None


class Page:
    """In place of deskpilot/shell/window.py."""

    def __init__(self):
        self.todo = queue.SimpleQueue()
        self.form, self.small = "", (300, 52)

    def post(self, message):
        self.todo.put(lambda: self.page.evaluate("(m) => window.fromDeskPilot(m)", message))

    def shape(self, name):
        self.todo.put(lambda: self._shape(name))

    def size(self, width, height):
        def f():
            self.small = (min(max(width, 60), 440), min(max(height, 40), 620))
            self._shape(self.form)
        self.todo.put(f)

    def microphone(self, allowed):
        """The window asks each time and lets a running microphone go on. This browser would end it,
        so its own permission stays on and the page is held back."""
        self.todo.put(lambda: self.page.evaluate("(on) => { window.mayListen = on; }", allowed))

    def _shape(self, name):
        self.form = name
        w, h = FULL if name == "full" else self.small
        self.page.set_viewport_size({"width": w, "height": h})

    @staticmethod
    def serve():
        """The window on Windows has its own name for our folder. Here it is a local server."""
        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=DIST))
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{s.server_port}/"

    def run(self, config, switches):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            self.context = p.chromium.launch_persistent_context(
                config["data"], executable_path=browser(),
                headless=False, args=["--headless=new", *switches], chromium_sandbox=False,
                viewport={"width": 340, "height": 52})
            self.context.grant_permissions(["microphone"])
            self.page = self.context.pages[0]
            bridge = shell.Bridge(config, self)
            self.context.expose_binding("toDeskPilot", lambda _, m: bridge.hear(m))
            self.context.add_init_script(IN_THE_PAGE)
            ours = self.serve()
            here = ours + PAGE.rsplit("/", 1)[1]
            self.context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(ours) and (
                r.request.url == here or not r.request.is_navigation_request())
                else r.abort("aborted"))
            self.context.on("page", lambda new: new.close())
            self.page.goto(here)
            self._shape(bridge.shown)
            threading.Thread(target=bridge.refresh, daemon=True).start()
            while True:
                while not self.todo.empty():
                    self.todo.get()()
                self.page.wait_for_timeout(15)


def main():
    pictures = "--pictures" in sys.argv
    shape = next((x.split("=")[1] for x in sys.argv if x.startswith("--shape=")), "")
    switches = [PORT, *(x for x in sys.argv[1:] if not x.startswith(("--pictures", "--shape=")))]
    if sys.platform == "win32":
        shell.main(subprocess.list2cmdline(switches), pictures, shape)
    else:
        config = json.loads(sys.stdin.readline())
        Page().run({**config, "view": shape or config["view"]}, switches)


if __name__ == "__main__":
    main()
