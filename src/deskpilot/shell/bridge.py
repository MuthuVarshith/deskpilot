"""What the page may ask for, and nothing else. It shows what the core says and carries the person's
answers back. It has no driver, no provider key and no database.

The page is one fixed file of ours. `window` is what holds it (window.py), and is told three things:
`post` a message to the page, change its `shape`, and whether the page may use the `microphone`.
"""

import json
import os
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

from ..core.ipc import framing
from ..core.ipc.auth import Client, Role
from ..core.ipc.server import connect
from .outside import open_page

HOST = "deskpilot.example"                        # only in this window: our own folder, no network
PAGE = f"https://{HOST}/panel.html"
REFRESH = 0.4                                     # seconds between two looks at the core
ANSWER_LIMIT = 60.0
MODEL_LIMIT = 660.0         # a model on this computer may take minutes for its first words
LISTEN_LIMIT = 32.0         # the page itself stops after 30
AT_ONCE = ("start", "runSaved", "runNow", "goOn", "clearStop")      # then the old view is wrong
SHAPES = ("full", "panel", "bar")
MAX_MESSAGE = 1_500_000                           # one piece of sound is under 1 MB


class Window(Protocol):
    def post(self, message: dict[str, Any]) -> None: ...
    def shape(self, name: str) -> None: ...
    def size(self, width: int, height: int) -> None: ...
    def microphone(self, allowed: bool) -> None: ...


class Refused(Exception):
    pass


def leave(code: int) -> None:
    os._exit(code)                                # threads may still wait for the core


class Bridge:
    def __init__(self, config: dict[str, Any], window: Window,
                 leave: Callable[[int], None] = leave) -> None:
        self.config, self.window, self.leave = config, window, leave
        self.core = self.client(config["core"], Role.SHELL, config["key"], ANSWER_LIMIT)
        self.line = ThreadPoolExecutor(1)         # one question after the other, in their order
        self.aside = ThreadPoolExecutor(8)        # what must not wait for the core
        self.shown: str = config.get("view", "bar")
        self.quiet: threading.Timer | None = None
        core = {
            "start": lambda request, plan, film: self.ask(
                "task.start", request=request, plan=plan is True, film=film is True),
            "save": lambda task_id, name: self.ask("saved.save", task_id=task_id, name=name),
            "runSaved": lambda saved_id, values, film: self.ask(
                "saved.run", saved_id=saved_id, values=values, film=film is True),
            "forget": lambda saved_id: self.ask("saved.forget", saved_id=saved_id),
            "saveByItself": lambda on: self.ask("saved.by_itself", on=on is True),
            "goOn": lambda task_id, kind, yes: self.ask(
                "saved.go_on", task_id=task_id, kind=kind, yes=yes is True),
            "teach": lambda lesson, task_id: self.ask("lesson.add", lesson=lesson,
                                                      task_id=task_id),
            "unteach": lambda lesson_id: self.ask("lesson.forget", lesson_id=lesson_id),
            "tools": lambda: self.ask("tools.view"),
            "allowTool": lambda server, name, schema_hash: self.ask(
                "tools.allow", server=server, name=name, schema_hash=schema_hash),
            "blockTool": lambda server, name: self.ask("tools.block", server=server, name=name),
            "hear": lambda pcm, more: self.ask("voice.hear", pcm=pcm, more=more is True),
            "talkOn": lambda: self.ask("talk.on"),
            "talkOff": lambda: self.ask("talk.off"),
            "talkHeard": lambda pcm, more, same=None: self.ask(
                "talk.heard", pcm=pcm, more=more is True,
                **({"same": same} if isinstance(same, str) else {})),
            "talkPause": lambda pcm: self.ask("talk.pause", pcm=pcm),
            "talkNext": lambda: self.ask("talk.next"),
            "talkGo": lambda id: self.ask("talk.go", id=id),
            "speakLanguages": lambda codes: self.ask("speech.languages", codes=codes),
            "decide": lambda approval_id, fingerprint, approve: self.ask(
                "approval.decide", approval_id=approval_id, fingerprint=fingerprint,
                approve=approve is True),
            "giveCode": lambda approval_id, fingerprint, code: self.ask(
                "code.give", approval_id=approval_id, fingerprint=fingerprint, code=code),
            "planTask": lambda request, at, repeat: self.ask(
                "schedule.add", request=request, at=at, repeat=repeat),
            "unplan": lambda id: self.ask("schedule.forget", id=id),
            "runNow": lambda id: self.ask("schedule.run_now", id=id),
            "clearStop": lambda: self.ask("stop.clear"),
            "checkAgain": lambda op_id: self.ask("uncertain.reconcile", op_id=op_id),
            "quit": lambda: self.ask("app.quit"),
        }
        aside = {
            "stop": self.stop,                    # straight to the supervisor
            "listen": self.listen,
            "services": lambda: self.gateway("connect.services"),
            "models": lambda service, address, key: self.gateway(
                "connect.models", service=service, address=address, key=key),
            "useModel": self.use_model,
            "speechModels": lambda service, key: self.gateway(
                "speech.models", service=service, key=key),
            "useSpeech": self.use_speech,
            "noSpeech": self.no_speech,
            "hearOnline": lambda pcm, more: self.gateway(
                "speech.hear", pcm=pcm, more=more is True),
            "keyPage": self.key_page,
            "talkOnline": self.talk_online,
            "talkSay": lambda id: self.gateway("speech.say", id=id),
        }
        self.calls = {**{n: (self.line, f) for n, f in core.items()},
                      **{n: (self.aside, f) for n, f in aside.items()}}

    @staticmethod
    def client(address: str, role: Role, key: str, limit: float) -> Client:
        sock = connect(address)
        sock.settimeout(limit)
        return Client(sock, role, bytes.fromhex(key))

    # -- from the page ---------------------------------------------------------------------

    def hear(self, raw: str) -> None:
        """One message of the page. Whatever is not in the lists above is dropped."""
        try:
            if len(raw) > MAX_MESSAGE:
                return
            m = json.loads(raw)
            name, args = m["name"], m["args"]
            if not isinstance(name, str) or not isinstance(args, list):
                return
        except (ValueError, KeyError, TypeError):
            return
        if name == "ready":
            self.window.post({"event": "shape", "value": self.shown})
        elif name == "shape" and args and args[0] in SHAPES:
            self.show(args[0])
        elif name == "size" and len(args) == 2 and all(type(x) is int for x in args):
            self.window.size(*args)
        elif name in self.calls and type(m.get("id")) is int:
            where, f = self.calls[name]
            where.submit(self.answer, m["id"], f, args, name in AT_ONCE)

    def show(self, shape: str) -> None:
        self.shown = shape
        self.window.post({"event": "shape", "value": shape})
        self.window.shape(shape)

    def answer(self, id: int, f: Callable[..., Any], args: list[Any],
               look: bool = False) -> None:
        try:
            r = {"id": id, "result": f(*args)}
            if look:                              # or it says “Done” about the last task
                self.look()
        except (framing.Closed, OSError) as why:
            if f is not self.stop:
                self.lost(why)
            r = {"id": id, "error": "CLOSED"}
        except Exception as why:                  # its words could repeat what was typed
            r = {"id": id, "error": type(why).__name__}
        self.window.post(r)

    # -- to the core, the gateway and the supervisor ------------------------------------------

    def ask(self, method: str, **params: Any) -> Any:
        try:
            return self.core.call(method, **params)
        except (framing.Closed, OSError) as why:
            if isinstance(why, PermissionError):  # the core said no; the line is fine
                raise Refused from None
            self.lost(why)

    def lost(self, why: BaseException) -> None:
        """Without the core there is nothing to show. The supervisor decides what comes next."""
        print("the panel lost the core:", type(why).__name__, file=sys.stderr, flush=True)
        self.leave(0)

    def gateway(self, method: str, **params: Any) -> Any:
        """For connecting an AI model. A key goes there directly, not to the core."""
        try:
            c = self.client(self.config["gateway"], Role.SHELL_TO_GATEWAY,
                            self.config["gateway_key"], MODEL_LIMIT)
            try:
                return c.call(method, **params)
            finally:
                c.sock.close()
        except (framing.Closed, OSError):
            raise Refused from None               # the core is still there

    def use_model(self, service: Any, address: Any, key: Any, model: Any) -> Any:
        r = self.gateway("connect.use", service=service, address=address, key=key, model=model)
        if "refused" in r:
            return r
        kept = self.line.submit(self.ask, "model.use", service=r["service"], model=r["model"],
                                address=address).result()
        return {**r, **(kept or {})}

    def use_speech(self, service: Any, key: Any, model: Any) -> Any:
        r = self.gateway("speech.use", service=service, key=key, model=model)
        if "refused" in r:
            return r
        return {**r, **(self.line.submit(self.ask, "speech.online", **r).result() or {})}

    def key_page(self, service: Any) -> bool:
        """The page names a service, never an address, and only DeskPilot's own list has these."""
        return any(s["name"] == service and open_page(s["page"])
                   for s in self.gateway("connect.services"))

    def talk_online(self, pcm: Any, more: Any, pause: Any) -> Any:
        """A piece of the conversation: the sound to the gateway, and its words to the core."""
        r = self.gateway("speech.hear", pcm=pcm, more=more is True, live=True)
        if not isinstance(r.get("text"), str):
            return r
        return self.line.submit(self.ask, "talk.words", text=r["text"],
                                pause=pause is True).result()

    def no_speech(self) -> Any:
        """Both are told, whatever the first one says: each of them can refuse alone."""
        try:
            self.gateway("speech.off")
        finally:
            r = self.line.submit(self.ask, "speech.online").result()
        return r

    def stop(self) -> bool:
        """To connect to the supervisor's Stop address is to press Stop. Nothing is sent."""
        try:
            connect(self.config["stop"]).close()
            return True
        except Exception:
            return False

    def listen(self, on: Any) -> None:
        """The microphone is refused at all other times."""
        if self.quiet:
            self.quiet.cancel()
        self.window.microphone(on is True)
        if on is True:
            self.quiet = threading.Timer(LISTEN_LIMIT, self.window.microphone, (False,))
            self.quiet.daemon = True
            self.quiet.start()

    def look(self) -> None:
        v = self.ask("app.view")
        self.window.post({"event": "view", "value": {
            **v, "shortcut": self.config.get("shortcut")}})

    def refresh(self) -> None:
        """Runs until the core is gone."""
        while True:
            try:
                self.line.submit(self.look).result()
            except Exception as why:
                print("the panel could not be renewed:", type(why).__name__, file=sys.stderr,
                      flush=True)
            time.sleep(REFRESH)
