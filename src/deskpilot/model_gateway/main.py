"""Gateway process. Reads its keys from standard input, never from arguments or environment."""

import json
import sys
from pathlib import Path

from ..core.ipc.auth import Client, Role
from ..core.ipc.server import Server, connect
from . import keys
from .addresses import BUILT_IN
from .connecting import Connecting
from .fake import FakeProvider
from .gateway import Gateway
from .providers import make


def main() -> None:
    cfg = json.loads(sys.stdin.readline())
    services = cfg.get("services", {})
    core = Client(connect(cfg["core"]), Role.GATEWAY, bytes.fromhex(cfg["core_key"]))
    if "sink" in cfg:                          # tests: nothing leaves this computer
        providers, allowed = \
            {"fake": FakeProvider(Path(cfg["sink"]), cfg.get("script"))}, {"fake"}
    else:
        allowed = {n for n in cfg["allowed"] if n in BUILT_IN or n in services} - {"fake"}
        providers = {n: make(n, keys.read, services) for n in allowed}   # the user's choice only
    gw = Gateway(providers, allowed,
                 lambda row: core.call("audit.reserve", row=row),
                 lambda rid, o: core.call("audit.outcome", request_id=rid, outcome=o),
                 local_only=cfg.get("local_only", False), chosen=cfg.get("model"))
    connecting = Connecting(gw, services).calls()
    Server(cfg["listen"], {Role.AGENT_TO_GATEWAY: bytes.fromhex(cfg["agent_key"]),
                           Role.SHELL_TO_GATEWAY: bytes.fromhex(cfg["shell_key"])},
           {Role.AGENT_TO_GATEWAY: {"model.ask": lambda request: gw.ask(request)},
            Role.SHELL_TO_GATEWAY: connecting},
           free=frozenset(connecting)).serve_forever()      # a slow service holds up no task


if __name__ == "__main__":
    main()
