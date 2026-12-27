"""The desktop shell: DeskPilot's window. Started by the supervisor, with one line on standard
input. It is never an argument or in the environment, because it holds the keys for the core."""

import json
import sys
import threading

from .bridge import Bridge


def main(arguments: str = "", pictures: bool = False, shape: str = "") -> None:
    """The product passes nothing. Only the test lab opens a debugging port, pretends to have a
    microphone, lets the window be seen in pictures or chooses its first shape
    (testlab/panel_window.py)."""
    if sys.platform != "win32":
        raise SystemExit("DeskPilot's window is for Windows. Tests use testlab/panel_window.py")
    from .window import Window
    config = json.loads(sys.stdin.readline())
    config["view"] = shape or config["view"]
    window = Window(config["data"], arguments, pictures)
    bridge = Bridge(config, window)
    window.open(bridge.hear, bridge.show, bridge.shown)
    threading.Thread(target=bridge.refresh, daemon=True).start()
    window.run()


if __name__ == "__main__":
    main()
