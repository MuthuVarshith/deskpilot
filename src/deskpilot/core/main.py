"""The core as a running program: one user, one shell, one task at a time."""

import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any

from sqlalchemy import text as sql

from .. import languages
from ..config import save, settings, with_model
from .broker import desktop, web
from .broker.engine import Config, Core
from .broker.pool import WorkerPool, supervisor_channel
from .contract.models import Risk, Route
from .events.state import TaskState
from .ipc import api
from .ipc.auth import Role, role_key
from .learning.quick import steps as quick_steps
from .learning.saved import NotSaved, points_back
from .mcp_trust.trust import NotAllowed, Trust
from .schedule import NotPlanned
from .talk import Talk

SHELL_RESTARTS = 3
SHELL_START = 45.0                                # seconds for the panel to connect
NO_PANEL = 3                                      # exit code: the panel does not stay open
AGENT_START = 30.0
RECENT = 30                                       # finished tasks in the list
# Why an agent stopped, as far as the panel has a sentence for it.
STOPPED = ("STEP_NOT_PROVEN", "FIELD_IS_NOT_EMPTY", "ELEMENT_NOT_FOUND", "ANOTHER_WINDOW",
           "SCREEN_NOT_READ", "GIVE_UP", "REPEATS_ITSELF", "TOO_MANY_STEPS",
           "MODEL_NOT_REACHED")
LOOK_EVERY = 5.0                                  # seconds between looks at the planned tasks
WITHOUT_LOCK = frozenset({"voice.hear", "talk.heard", "talk.pause", "talk.words",
                          "talk.next"})           # speech takes seconds
AT_ONCE = frozenset({"command.start", "command.site", "command.scroll", "command.window",
                     "command.tab", "desktop.open"})     # spoken, these need no read-back
HEAR_LIMIT = 45.0                                 # the first time, the speech model is loaded too


class Program:
    online: dict[str, str] | None = None          # speech through a service: off
    browser: str | dict[str, Any] = "chrome"      # the one for website tasks
    first_view = "full"
    spoken = languages.USUAL                      # the person's languages

    def __init__(self, sup, data: Path, config: dict[str, Any],
                 agent: dict[str, Any] | None = None, gateway: dict[str, Any] | None = None):
        """`agent` and `gateway` replace the model settings. Only the test lab passes them."""
        self.data, self.config = data, config
        self.core = Core(Config(data, list(config.get("folders", []))),
                         WorkerPool(sup, data / "control.bin"))
        for app_id, a in config.get("apps", {}).items():
            self.core.registry.register(app_id, a["identity"], a["version"], {
                Route(r): v for r, v in a["routes"].items()})
        if sys.platform == "win32" or "desktop_apps" in config:
            desktop.register(self.core.registry, config.get("desktop_apps"))
        if sys.platform == "win32" or "web" in config:
            web.register(self.core.registry, config.get("web"))
        self.browser = web.chosen(config.get("web"))["browser"]
        self.core.schedule.register(self.core.registry)
        self.look_every = LOOK_EVERY
        self.trust = Trust(self.core)
        self.servers = {n: self.trust.approve_program(n, c["command"])
                        for n, c in config.get("tool_servers", {}).items()}
        self.agent_config = agent or {k: config[k] for k in ("provider", "model") if k in config}
        self.gateway_config = gateway or {"allowed": config.get("allowed_providers", []),
                                          "local_only": config.get("local_only", False),
                                          "services": config.get("services", {}),
                                          "model": config.get("model"),
                                          "speech": config.get("online_speech")}
        self.online = config.get("online_speech")
        self.spoken = languages.chosen(config.get("languages")) or languages.USUAL
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.current: str | None = None
        self.question: dict[str, Any] | None = None        # what the agent waits for
        self.leaning: set[str] = set()            # tasks after some talk, which may explain them
        self.films: dict[str, str] = {}           # task: where its film is
        self.reasons: dict[str, str] = {}         # task: why its agent stopped, one of STOPPED
        self.earlier: dict[str, dict[str, Any]] = {}       # finished tasks, for the list
        self.restarts = self.shells = 0
        self.failed = False
        self.talk = Talk(self)

    # -- processes ---------------------------------------------------------------

    def run(self) -> None:
        core = self.core
        core.recover()
        table = api.methods(core, None)
        self.server, secret = api.serve(
            self.data, "core", {Role.SHELL: {**table[Role.SHELL], **self.shell_calls()},
                                Role.GATEWAY: {**table[Role.GATEWAY],
                                               "audit.sound": self.sound_leaves,
                                               "audit.spoken": self.words_leave}},
            lock=self.lock, gone=self.left, free=WITHOUT_LOCK)
        self.shell_key = role_key(secret, Role.SHELL).hex()
        self.gateway_address = api.new_address(self.data, "gateway")
        self.gateway_key, self.connect_key = secrets.token_hex(32), secrets.token_hex(32)
        with self.lock:
            core.pool.start_process("deskpilot.model_gateway.main", {
                "core": str(self.server.path), "core_key": role_key(secret, Role.GATEWAY).hex(),
                "listen": self.gateway_address, "agent_key": self.gateway_key,
                "shell_key": self.connect_key,
                **self.gateway_config})
            self.start_shell()
            self.carry_on()
        threading.Thread(target=self.watch_clock, daemon=True).start()
        self.quit.wait()

    def watch_clock(self) -> None:
        while not self.quit.wait(self.look_every):
            with self.lock:
                try:
                    self.start_due()
                except OSError as exc:            # such as a full disk; nothing was started
                    print("planned tasks:", type(exc).__name__, file=sys.stderr, flush=True)

    def start_due(self) -> None:
        """A due task starts as if the person had typed it now. Every approval is still asked."""
        due = self.core.schedule.take(free=not self.core.pool.control.stopped and not self.busy())
        if due and "refused" not in self.start_task(due[1].request):
            self.core.schedule.started(*due)

    def busy(self) -> bool:
        return bool(self.current) and self.core.log.tasks[self.current].status == "RUNNING"

    def plan_task(self, request: str, at: str, repeat: str = "ONCE") -> dict[str, Any]:
        try:
            return {"id": self.core.schedule.add(request, at, repeat)}
        except NotPlanned as why:
            return {"refused": str(why)}

    def run_missed(self, id: str) -> dict[str, Any]:
        try:
            p = self.core.schedule.missed(id)
        except NotPlanned as why:
            return {"refused": str(why)}
        r = self.start_task(p.request)
        if "refused" not in r:
            self.core.schedule.started(id, p)
        return r

    def forget_planned(self, id: str) -> dict[str, Any]:
        try:
            self.core.schedule.forget(id)
        except NotPlanned as why:
            return {"refused": str(why)}
        return {}

    def carry_on(self) -> None:
        """After a restart. The rest of a saved task's steps is lost, and a model takes over only
        if the person says so."""
        for t in self.core.log.tasks.values():
            if t.status == "RUNNING":
                self.current = t.task_id
                if self.core.one_command(t.task_id) or not (self.agent_config or t.saved_id):
                    self.finished(t.task_id, True)           # nobody can or may go on
                elif not self.core.pool.control.stopped:
                    self.start_agent(t.task_id, [{"model": True}] if t.saved_id else None)
                break

    def start_shell(self) -> None:
        pid = self.core.pool.start_shell({"core": str(self.server.path), "key": self.shell_key,
                                          "data": str(self.data / "shell"),
                                          # large when the person starts DeskPilot, and small when
                                          # it only comes back in the middle of something
                                          "view": "bar" if self.shells else self.first_view,
                                          "gateway": self.gateway_address,
                                          "gateway_key": self.connect_key,
                                          **self.core.pool.stop_door()})
        if pid is None:                           # this supervisor was given no panel: a test
            return
        self.shells += 1
        threading.Thread(target=self.watch_shell, daemon=True, args=(
            self.shells, self.server.proven[Role.SHELL])).start()

    def watch_shell(self, number: int, before: int) -> None:
        """`left` only hears of a panel that had connected. One that ends or hangs before that must
        come back too, or DeskPilot would run without its button."""
        limit = time.monotonic() + SHELL_START
        while not self.quit.wait(0.5):
            with self.lock:
                if self.shells != number or self.server.proven[Role.SHELL] > before:
                    return
                if self.core.pool.shell_alive() and time.monotonic() < limit:
                    continue
            print("the panel did not connect", file=sys.stderr, flush=True)
            return self.left(Role.SHELL)

    def start_agent(self, task_id: str, steps: list[dict[str, Any]] | None = None,
                    plan: bool = False, quick: list[dict[str, Any]] | None = None) -> None:
        """Each task gets its own channel and key, so an old agent cannot touch a new task."""
        core = self.core
        server, secret = api.serve(
            self.data, "agent", {Role.AGENT: {
                **api.methods(core, task_id)[Role.AGENT],
                "task.ask": lambda kind, lines: self.ask_person(task_id, kind, lines),
                "task.context": lambda: {**core.context(task_id), **self.talk.about(task_id)},
                "task.finish": lambda gave_up=False, says="", why="": self.finished(
                    task_id, gave_up, says, why)}},
            lock=self.lock, connections=2,       # the second for a new connection after a long wait
            gone=lambda role: self.agent_left(task_id, server))
        core.pool.start_process("deskpilot.agent_host.main", {
            "core": str(server.path), "core_key": role_key(secret, Role.AGENT).hex(),
            "gateway": self.gateway_address, "gateway_key": self.gateway_key,
            "task": task_id, "steps": steps or [], "quick": quick or [],
            "plan_first": plan, **self.agent_config})

        def never_came() -> None:
            if not server.proven:
                self.agent_left(task_id, server)
        t = threading.Timer(AGENT_START, never_came)
        t.daemon = True
        t.start()

    def left(self, role: Role) -> None:
        if role is not Role.SHELL or self.quit.is_set():
            return
        self.restarts += 1                        # the panel crashed; Stop must stay reachable
        if self.restarts > SHELL_RESTARTS:
            self.failed = True
            self.quit.set()
            return
        with self.lock:
            self.start_shell()

    def agent_left(self, task_id: str, server) -> None:
        """An agent that ends without finishing never leaves a task looking busy or done."""
        server.close()
        with self.lock:
            t = self.core.log.tasks[task_id]
            if t.status != "RUNNING" or self.quit.is_set():
                return
            self.core.handle_stops()
            for o in list(t.operations.values()):
                if o.state.value == "AWAITING_APPROVAL":
                    v = self.core.approval_view(o.operation_id)
                    self.core.decide(v["approval_id"], v["fingerprint"], False)
            self.finished(task_id, gave_up=True)

    # -- what the shell may ask ----------------------------------------------------

    def shell_calls(self) -> dict[str, Any]:
        return {"task.start": lambda request, plan=False, film=False: self.start_task(
                    request, plan, film), "app.view": self.view, "app.quit": self.quit.set,
                "model.use": self.use_model,
                "speech.languages": self.speak_languages,
                "speech.online": self.listen_online, "voice.hear": self.hear, "talk.on": self.talk.switch_on,
                "talk.off": self.talk.switch_off, "talk.heard": self.talk.heard,
                "talk.pause": self.talk.pause, "talk.words": self.talk.words,
                "talk.next": self.talk.next, "talk.go": self.talk.go, "saved.save": self.save, "saved.run": self.run_saved,
                "saved.forget": self.core.learning.forget, "saved.go_on": self.go_on,
                "saved.by_itself": self.save_by_itself,
                "schedule.add": self.plan_task, "schedule.forget": self.forget_planned,
                "schedule.run_now": self.run_missed,
                "tools.view": self.view_tools, "tools.allow": self.allow_tool,
                "tools.block": self.trust.block, "lesson.add": self.teach,
                "lesson.forget": self.core.learning.unteach}

    def use_model(self, service: str, model: str, address: str | None = None) -> dict[str, Any]:
        """After the gateway has tried this model for the panel. Kept in config.json, and used
        from the next task on. No key ever comes here."""
        folder = self.data.parent
        try:
            save(folder, with_model(settings(folder), service, model, address))
        except (OSError, SystemExit):
            return {"refused": "NOT_SAVED"}
        self.agent_config = {"provider": service, "model": model}
        return {}

    def speak_languages(self, codes: list[str]) -> dict[str, Any]:
        """What the person speaks. Kept in config.json."""
        if not (found := languages.chosen(codes)):
            return {"refused": "NO_LANGUAGE"}
        folder = self.data.parent
        try:
            save(folder, settings(folder) | {"languages": list(found)})
        except (OSError, SystemExit):
            return {"refused": "NOT_SAVED"}
        self.spoken = found
        return {}

    def speech_online(self) -> dict[str, str] | None:
        """The service for speech, or None: then nothing of it leaves this computer."""
        return self.online if self.online and not self.config.get("local_only") else None

    def listen_online(self, service: str | None = None, model: str | None = None,
                      voice: str | None = None) -> dict[str, Any]:
        """After the gateway has tried this service for the panel, or without one: switched off.
        Off counts at once, also if it cannot be kept. A conversation ends with either, so that it
        never moves between this computer and a service while someone speaks."""
        on = {"service": service, "model": model} if service else None
        if on and voice:
            on["voice"] = voice
        folder = self.data.parent
        self.talk.switch_off()
        if on is None:
            self.online = None
        try:
            kept = {k: v for k, v in settings(folder).items() if k != "online_speech"}
            save(folder, kept | ({"online_speech": on} if on else {}))
        except (OSError, SystemExit):
            return {"refused": "NOT_SAVED"}
        self.online = on
        return {}

    def sound_leaves(self, row: dict[str, Any]) -> bool:
        """The gateway may send the person's voice only after this row is saved, and only to what
        they chose. The row never holds the sound or the words. While a website waits for the
        person, for a sign-in code for example, nothing they say leaves at all."""
        on = self.speech_online()
        if on is None or (on["service"], on["model"]) != (row["provider"], row["model"]) \
                or self.talk.private_now():
            return False
        self._speech_row(row, "SOUND", int(row["bytes_out"]))
        return True

    def words_leave(self, row: dict[str, Any]) -> dict[str, Any] | None:
        """One sentence of the conversation, for the voice of the service they chose. Only what
        the talk has just given out, once, and masked like all that leaves."""
        on = self.speech_online()
        if on is None or not on.get("voice") \
                or (on["service"], on["voice"]) != (row["provider"], row["model"]):
            return None
        if ready := self.talk.give_out(str(row["id"])):
            self._speech_row(row, "SPOKEN", len(ready["text"].encode()))
        return ready

    def _speech_row(self, row: dict[str, Any], label: str, size: int) -> None:
        api.write_audit(self.core, {
            "request_id": str(row["request_id"]), "task_id": "", "provider": row["provider"],
            "model": row["model"], "decision": "SEND", "labels": [label], "placeholders": {},
            "bytes_out": size, "masked_body": None, "content_hmac": ""})

    def ask_person(self, task_id: str, kind: str, lines: list[str]) -> str:
        """The agent waits here: may the model go on, or is this plan right? A yes to either
        starts work. It approves no action: those are asked about one by one, as always.

        Someone who pressed Run on a saved task chose one without a model, so they are asked. If
        DeskPilot found the saved steps itself, the person asked only for the task."""
        self.core.handle_stops()
        if self.core.pool.control.stopped or kind not in ("PLAN", "STUCK") \
                or kind == "STUCK" and "model" not in self.agent_config:
            return "NO"
        if kind == "STUCK" and task_id in self.core.learning.found:
            self.hand_over(task_id)
            return "YES"
        q = self.question
        if q is None or (q["task_id"], q["kind"]) != (task_id, kind):
            mask = self.core.vault(task_id).mask
            q = self.question = {"task_id": task_id, "kind": kind, "answer": "WAIT", "lines": [
                mask(str(x))[:200] for x in lines[:10]]}
        return q["answer"]

    def hand_over(self, task_id: str) -> None:
        """The saved steps end here and the model goes on. It gets everything that was done."""
        learning = self.core.learning
        learning.found.discard(task_id)
        learning.handed[task_id] = len(self.core.log.tasks[task_id].operations)

    def save_by_itself(self, on: bool) -> None:
        self.core.learning.by_itself = on is True

    def view_tools(self) -> list[dict[str, Any]]:
        return [self.trust.shown(n) if state != "PROGRAM_NOT_FOUND" else
                {"server": n, "problem": state, "tools": []}
                for n, state in self.servers.items()]

    def allow_tool(self, server: str, name: str, schema_hash: str) -> dict[str, Any]:
        """One exact definition. Each use is still asked about, with all its values."""
        try:
            self.trust.review(server, name, schema_hash, kind="SEND", risk=Risk.HIGH)
        except NotAllowed as why:
            return {"refused": str(why)}
        return {}

    def go_on(self, task_id: str, kind: str, yes: bool) -> None:
        q = self.question
        if q and (q["task_id"], q["kind"], q["answer"]) == (task_id, kind, "WAIT"):
            q["answer"] = "YES" if yes is True else "NO"
            if yes is True and kind == "STUCK":
                self.hand_over(task_id)

    def save(self, task_id: str, name: str) -> dict[str, Any]:
        try:
            return self.core.learning.save(task_id, name)
        except NotSaved as why:
            return {"refused": str(why)}

    def teach(self, lesson: str, task_id: str | None = None) -> dict[str, Any]:
        s = self.core.learning.of(task_id) if task_id else None
        try:
            self.core.learning.teach(lesson, s["saved_id"] if s else None)
        except NotSaved as why:
            return {"refused": str(why)}
        return {}

    def finished(self, task_id: str, gave_up: bool = False, says: str = "", why: str = "") -> str:
        outcome = self.core.complete(task_id, gave_up)
        if why in STOPPED:                         # the agent's word, so only a known one
            self.reasons[task_id] = why
            print("a task ended:", why, file=sys.stderr, flush=True)
        try:
            if task_id not in self.leaning:
                self.core.learning.keep(task_id)
        except Exception as why:                   # the task is done, whatever happens here
            print("saving a task:", type(why).__name__, file=sys.stderr, flush=True)
        if task_id in self.core.filming and self.core.log.tasks[task_id].status != "RUNNING":
            self.films[task_id] = ""
            if self.core.filming.pop(task_id):
                r = self.core.pool.call("read-film", {
                    "driver": "film_save", "folder": str(self.data.parent / "recordings")}, 60.0)
                if r["outcome"] == "RESPONDED":
                    self.films[task_id] = r["body"]["path"]
        self.talk.ended(task_id, outcome, gave_up is not False, says)
        return outcome

    def run_saved(self, saved_id: str, values: list[str], film: bool = False) -> dict[str, Any]:
        try:
            s = self.core.learning.prepare(saved_id, values)
        except NotSaved as why:
            return {"refused": str(why)}
        return self.start_task(s["request"], film=film, saved_id=saved_id, steps=s["steps"])

    def hear(self, pcm: str, more: bool, live: bool = False) -> dict[str, Any]:
        """The person's own voice from the panel, as text for the panel. It starts nothing, and
        neither the sound nor the text is logged. `live`: sound without speech is expected."""
        if not isinstance(pcm, str) or not isinstance(more, bool):
            return {"refused": "BAD_SOUND"}
        r = self.core.pool.call("read-voice", {
            "driver": "hear", "pcm": pcm, "more": more, **({"live": True} if live else {}),
            "languages": self.spoken, "folder": str(self.data.parent / "speech")}, HEAR_LIMIT)
        if r["outcome"] != "RESPONDED":
            return {"refused": r["detail_code"]}
        return {"text": r["body"]["text"],
                "doubtful": r["body"].get("doubtful") is True} if r["body"] else {}

    def simple(self, text: str) -> bool:
        """A whole command that needs no model and only opens, looks or scrolls."""
        steps = quick_steps(text, self.core.desktop_apps())
        return bool(steps) and all(s["action"] in AT_ONCE for s in steps)

    def start_task(self, request: str, plan: bool = False, film: bool = False,
                   saved_id: str | None = None,
                   steps: list[dict[str, Any]] | None = None,
                   earlier: list[dict[str, str]] | None = None) -> dict[str, Any]:
        if not isinstance(request, str) or not request.strip() or len(request) > 10_000:
            return {"refused": "EMPTY_OR_TOO_LONG"}
        if self.core.pool.control.stopped:
            return {"refused": "STOPPED"}
        if self.busy():
            return {"refused": "BUSY"}
        found, quick = False, None
        # Typed, spoken or planned: a plain command, or done before?
        if saved_id is None and steps is None:
            quick = quick_steps(request, self.core.desktop_apps())
            if quick and quick[0]["action"].startswith("command."):
                pass                               # "this window" is the one in front
            elif earlier and points_back(request):
                quick = None
            else:
                saved_id, steps = self.core.learning.look_up(request)
                found = bool(steps)
                if saved_id or self.core.learning.lessons():               # for the model
                    quick = None
        if not self.agent_config and not steps and not quick:
            return {"refused": "NO_MODEL"}
        self.current = self.core.create_task(request.strip(), saved_id=saved_id)
        if found:
            self.core.learning.found.add(self.current)
        if earlier:
            self.leaning.add(self.current)
        hide = self.core.vault(self.current).mask_all            # as in every other proposal
        if earlier is not None:
            self.talk.knows[self.current] = earlier
        if film is True:
            self.core.filming[self.current] = True
        self.start_agent(self.current, hide(steps) if steps else None, plan is True,
                         **({"quick": hide(quick)} if quick else {}))
        return {"task_id": self.current}

    def about(self, t: TaskState) -> dict[str, Any]:
        """A finished task, read once. `why`: what the AI service said to the last question, if it
        gave no answer. `reasons`: otherwise, why the work stopped, best first. All are DeskPilot's own
        codes, never the words of the service or the model."""
        if self.earlier.get(t.task_id, {}).get("seen") != t.last_seq:
            with self.core.db.connect() as c:
                at = c.execute(sql("SELECT occurred_at FROM events WHERE task_id = :t AND "
                                    "seq = 1"), {"t": t.task_id}).scalar()
                last = c.execute(sql(
                    "SELECT decision, outcome FROM outbound_audit WHERE task_id = :t "
                    "ORDER BY created_at DESC, rowid DESC LIMIT 1"), {"t": t.task_id}).first()
            why = None
            if last and t.status != "COMPLETE":
                why = "HELD_BACK" if last.decision == "BLOCK" \
                    else None if last.outcome in (None, "OK") else last.outcome.split()[0]
            reasons = []
            if t.status != "COMPLETE" and why is None:           # the step says more than the end
                step = next((o.detail for o in reversed(t.operations.values())
                             if o.state.value != "VERIFIED" and o.detail), "")
                reasons = [x for x in (step.removeprefix("CHANGED:"),
                                       self.reasons.get(t.task_id)) if x]
            self.earlier[t.task_id] = {
                "seen": t.last_seq, "task_id": t.task_id, "status": t.status, "at": at, "why": why,
                "reasons": reasons,
                "request": json.loads(self.core.log.value(t.request_ref) or '""')[:300],
                "steps": len(t.operations), "proven": sum(
                    o.state.value == "VERIFIED" for o in t.operations.values())}
        return self.earlier[t.task_id]

    def view(self) -> dict[str, Any]:
        """Everything the panel shows. Secrets are already placeholders here."""
        core = self.core
        core.handle_stops()
        out: dict[str, Any] = {"stopped": core.pool.control.stopped, "task": None,
                               "model": self.agent_config.get("model"), "waiting": [],
                               "browser": self.browser,
                               "planned": core.schedule.all(),
                               "question": None, "languages": [
                                   {"code": k, "name": x.name, "own": x.own, "voice": x.voice,
                                    "on": k in self.spoken} for k, x in languages.ALL.items()],
                               "online_speech": self.speech_online(),
                               "laptop_speech": not self.talk.missing(),
                               "tool_servers": len(self.servers), "saved": [
            {**{k: s[k] for k in ("saved_id", "name", "request", "inputs")},
             "by_itself": bool(s["by_itself"]),
             "steps": len(s["steps"]), "needs_model": not s["steps"] or any(
                 x["model"] == "ALWAYS" for x in s["steps"])}
            for s in core.learning.all()], "lessons": core.learning.lessons(),
            "saves_by_itself": core.learning.by_itself}
        if self.current:
            t = core.log.tasks[self.current]
            kept = next((s for s in out["saved"] if s["steps"]
                         and s["saved_id"] == core.learning.kept.get(t.task_id)), None)
            out["task"] = {
                "repeats": t.task_id in core.learning.found, "kept": kept,
                "task_id": t.task_id, "status": t.status, "saved_id": t.saved_id,
                "film": self.films.get(t.task_id),
                **{k: None if t.status == "RUNNING" else self.about(t)[k] for k in ("why", "reasons")},
                "your_turn": None if t.status == "RUNNING" else core.your_turn(t.task_id),
                "declined": bool(self.question and self.question["task_id"] == t.task_id
                                 and self.question["answer"] == "NO"),
                "request": json.loads(core.log.value(t.request_ref) or '""'),
                "steps": [{"operation_id": o.operation_id, "tool": o.tool, "state": o.state.value,
                           "grade": o.grade, "detail": o.detail}
                          for o in t.operations.values()]}
            q = self.question
            if q and (q["task_id"], q["answer"]) == (t.task_id, "WAIT") and t.status == "RUNNING":
                out["question"] = {k: q[k] for k in ("task_id", "kind", "lines")}
            out["waiting"] = api.methods(core, None)[Role.SHELL]["approval.waiting"]()
        ended = [t for t in reversed(core.log.tasks.values()) if t.status not in ("RUNNING", "LOCKED")]
        out["recent"] = [{k: v for k, v in self.about(t).items() if k not in ("why", "reasons", "seen")}
                         for t in ended[:RECENT]]
        self.talk.look(out["waiting"], out["question"])
        out["talk"] = self.talk.view()
        return out


def main() -> None:
    """Windows: started by the supervisor. Linux forks and calls Program directly."""
    cfg = json.loads(sys.stdin.readline())
    p = Program(supervisor_channel(cfg), Path(cfg["data"]), cfg["config"])
    p.run()
    os._exit(NO_PANEL if p.failed else 0)         # do not wait for server threads


if __name__ == "__main__":
    main()
