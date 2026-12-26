"""Gateway process. Reads its keys from standard input, never from arguments or environment."""

import json
import sys
from functools import partial
from pathlib import Path

from ..core.ipc.auth import Client, Role
from ..core.ipc.server import Server, connect
from .fake import FakeProvider
from .gateway import Gateway
from .providers import PROVIDERS, Local


def main() -> None:
    cfg = json.loads(sys.stdin.readline())
    core = Client(connect(cfg["core"]), Role.GATEWAY, bytes.fromhex(cfg["core_key"]))
    if "sink" in cfg:                          # tests: nothing leaves this computer
        providers, allowed = \
            {"fake": FakeProvider(Path(cfg["sink"]), cfg.get("script"))}, {"fake"}
    else:
        from . import keys
        providers = {n: P(partial(keys.read, n)) for n, P in PROVIDERS.items()}
        providers["local"] = Local()
        allowed = set(cfg["allowed"])          # chosen by the user, never by the agent
    gw = Gateway(providers, allowed,
                 lambda row: core.call("audit.reserve", row=row),
                 lambda rid, o: core.call("audit.outcome", request_id=rid, outcome=o),
                 local_only=cfg.get("local_only", False))
    Server(cfg["listen"], {Role.AGENT_TO_GATEWAY: bytes.fromhex(cfg["agent_key"])},
           {Role.AGENT_TO_GATEWAY: {"model.ask": lambda request: gw.ask(request)}}
           ).serve_forever()


if __name__ == "__main__":
    main()
