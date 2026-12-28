"""The action gateway. The only path from a proposal to an application."""

import json
import logging
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from ..contract import fingerprint as fp
from ..contract.models import ActionProposal, Origin, Route, Sensitivity, State
from ..contract.transitions import FINAL, InvalidTransition
from ..db.engine import migrate, open_engine, quick_check
from ..events import types as T
from ..events.log import EventLog, now
from ..events.state import Operation, TaskState
from ..events.types import E
from ..policy import approval_view, rules
from ..privacy.detectors import has_secret
from ..learning import quick
from ..learning.place import place, spot
from ..learning.saved import Learning
from ..privacy.vault import PLACEHOLDER, Vault
from ..schedule import Schedule
from ..verify.grade import Finding, Verdict, grade
from . import desktop, front, web
from .pool import WorkerPool
from .registry import CapabilityRegistry
from .tools import Context, Tool, ToolRegistry, phase1_tools

log = logging.getLogger("deskpilot.core")
UNTRUSTED = {Origin.WEB, Origin.EMAIL, Origin.FILE, Origin.APP, Origin.MCP, Origin.MODEL}


@dataclass
class Config:
    data_dir: Path
    folders: list[str] = field(default_factory=list)
    approval_seconds: int = 120
    ask_all_writes: bool = False
    max_operations: int = 500
    poll_ms: int = 20


@dataclass(frozen=True)
class Reply:
    """What the agent is told. It never contains a real secret."""
    operation_id: str | None
    state: str
    detail: str = ""
    grade: str | None = None
    effect: str | None = None
    object_id: str | None = None
    observation: Any = None
    approval_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def install_key(data_dir: Path) -> bytes:
    path = data_dir / "install.key"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(os.urandom(32))
    except FileExistsError:
        pass
    return path.read_bytes()


class Core:
    def __init__(self, cfg: Config, pool: WorkerPool,
                 on_commit: Callable | None = None, clock: Callable[[], datetime] = now):
        self.cfg, self.pool, self.clock = cfg, pool, clock
        self.launch_id = str(uuid.uuid4())
        self.key = install_key(cfg.data_dir)
        self.db = open_engine(cfg.data_dir / "deskpilot.db")
        migrate(self.db)
        if not quick_check(self.db):
            raise RuntimeError("the database is damaged")
        self.log = EventLog(self.db, self.launch_id, on_commit)
        self.registry = CapabilityRegistry(self.db)
        self.tools = ToolRegistry()
        for t in (*phase1_tools(), *desktop.desktop_tools(), *front.front_tools(), *web.web_tools()):
            self.tools.add(t)
        self.schedule = Schedule(cfg.data_dir / "schedule", lambda: self.clock())
        self.tools.add(self.schedule.tool())
        self.vaults: dict[str, Vault] = {}
        self.origins: dict[str, dict[str, str]] = {}
        self.read: dict[str, int] = {}        # task: how many added words its agent has
        self.identified: set[str] = set()
        self.screens: dict[str, desktop.Screens] = {}
        self.webs: dict[str, web.Web] = {}
        self.touched: dict[str, dict[str, Any]] = {}      # operation: the place it used
        self.filming: dict[str, bool] = {}    # tasks the person wants a film of: does it work?
        self.last_read: list[Any] = []        # only while one action is being proven
        self.learning = Learning(self)
        self.mcp = None                       # set by mcp_trust.Trust.attach
        self.ready = False

    # ---------------------------------------------------------------- tasks

    def create_task(self, request: str, task_id: str | None = None,
                    saved_id: str | None = None) -> str:
        task_id = task_id or str(uuid.uuid4())
        if task_id in self.log.tasks:
            return task_id
        ref, value = self._ref(self.vault(task_id).mask(request))
        self.log.append(task_id, (E.TASK_CREATED, None, T.TaskCreated(
            request_ref=ref["$ref"], limits={"operations": self.cfg.max_operations},
            saved_id=saved_id)),
            values=[value])
        self._from_user(task_id, request)
        return task_id

    def _from_user(self, task_id: str, words: str) -> None:
        for word in re.findall(r"[^\s,;]+", words):
            self.origins.setdefault(task_id, {})[word] = Origin.USER.value

    def add_words(self, task_id: str, words: str) -> bool:
        """What the person says while the task runs. It counts as their request does, and like the
        request it is saved without its secrets."""
        t = self.log.tasks[task_id]
        if t.status != "RUNNING" or self.one_command(task_id):
            return False                           # one command takes a moment, and no model hears
        ref, value = self._ref(self.vault(task_id).mask(words))
        self.log.append(task_id, (E.WORDS_ADDED, None, T.WordsAdded(words_ref=ref["$ref"])),
                        values=[value])
        self._from_user(task_id, words)
        if task_id in self.webs:
            self.webs[task_id].request = self.asked(task_id)
            self.webs[task_id].later = tuple(self.added(task_id))
        return True

    def one_command(self, task_id: str) -> bool:
        """Is the whole task one command about what is in front, such as "scroll down"?"""
        made = quick.steps(self.asked(task_id), list(quick.DESKTOP))
        return bool(made) and made[0]["action"].startswith("command.")

    def added(self, task_id: str) -> list[str]:
        refs = self.log.tasks[task_id].words
        return [json.loads(v) for r in refs if (v := self.log.value(r))]

    def asked(self, task_id: str) -> str:
        """Everything the person asked for in this task: the request, then the later words."""
        return "\n".join([json.loads(self.log.value(self.log.tasks[task_id].request_ref) or '""'),
                          *self.added(task_id)])

    def unread(self, task_id: str) -> bool:
        return len(self.log.tasks[task_id].words) > self.read.get(task_id, 0)

    def new_words(self, task_id: str) -> list[str]:
        """Each only once. After a restart the agent gets all of them again."""
        start = self.read.get(task_id, 0)
        self.read[task_id] = len(self.log.tasks[task_id].words)
        return self.added(task_id)[start:]

    def vault(self, task_id: str) -> Vault:
        return self.vaults.setdefault(task_id, Vault())

    def _ref(self, value: Any) -> tuple[dict[str, str], tuple[str, str, str]]:
        ref = str(uuid.uuid4())
        return ({"$ref": ref, "digest": fp.digest(self.key, value)},
                (ref, "PERSONAL", json.dumps(value, ensure_ascii=False)))

    def _load(self, stored: Any) -> Any:
        if isinstance(stored, dict) and "$ref" in stored:
            raw = self.log.value(stored["$ref"])
            if raw is None:
                raise KeyError("value was deleted")
            value = json.loads(raw)
            if fp.digest(self.key, value) != stored["digest"]:
                raise ValueError("stored value does not match its digest")
            return value
        return stored

    def proposal(self, op: Operation) -> ActionProposal:
        p = dict(op.proposal)
        body = self._load(p.pop("private"))
        return ActionProposal.model_validate_json(json.dumps({**p, **body}))

    # -------------------------------------------------------------- propose

    def propose(self, raw: dict[str, Any], channel_task: str | None = None) -> Reply:
        """Entry point for every proposal, whatever its source."""
        if not self.ready:
            raise RuntimeError("recovery has not finished")
        try:
            p = ActionProposal.model_validate_json(json.dumps(raw))
        except (ValidationError, TypeError, ValueError):
            return self._refuse(raw, "SCHEMA", detail="INVALID_PROPOSAL")
        task_id, op_id = str(p.task_id), str(p.operation_id)
        if channel_task is not None and channel_task != task_id:
            return Reply(None, "REFUSED", "WRONG_TASK")
        t = self.log.tasks.get(task_id)
        if t is None or t.status != "RUNNING":
            return Reply(None, "REFUSED", "NO_RUNNING_TASK")
        if any(op_id in x.operations for x in self.log.tasks.values()):
            return self._refuse(raw, "DUPLICATE_OPERATION_ID", existing=op_id)
        if len(t.operations) >= t.limits.get("operations", self.cfg.max_operations):
            return self._refuse(raw, "LIMIT")
        if self.pool.control.stopped:
            return self._refuse(raw, "STOPPED")
        # IDs and the deadline have a strict format, and random IDs can look like card numbers.
        free = {k: v for k, v in raw.items() if k not in ("task_id", "operation_id", "deadline")}
        if has_secret(json.dumps(free, ensure_ascii=False), self.vault(task_id).known):
            self._violation(task_id, None, "RAW_SECRET_IN_PROPOSAL")
            return self._refuse(raw, "SCHEMA", detail="RAW_SECRET")

        tool, args, bad = self._validate(p)
        kind = tool.kind if tool else p.expected_effect.kind
        if tool and args is not None:
            identity = tool.identity(args) if tool.kind != "READ" else {"op": op_id}
            key = fp.effect_key(self.key, tool.app_id, tool.kind, tool.object_type, identity,
                                task_id if tool.scope == "TASK" else None)
        else:
            key = "invalid:" + op_id
        generation = 1
        earlier = self.log.find_live_effect(key)
        live = [o for o in earlier if o.state not in (State.DENIED, State.CANCELLED, State.FAILED)]
        if live:
            last = live[-1]
            if not (last.state is State.VERIFIED and tool.kind == "CREATE"
                    and self._gone(tool, args, last)):
                return self._refuse(raw, "DUPLICATE_EFFECT", existing=last.operation_id)
            generation = last.effect_generation + 1
        elif earlier:
            generation = max(o.effect_generation for o in earlier)

        dumped = p.model_dump(mode="json")
        private = {k: dumped.pop(k) for k in
                   ("arguments", "expected_effect", "preconditions", "reason", "target_app",
                    "data_labels")}
        ref, value = self._ref(private)
        try:
            self.log.append(task_id, (E.ACTION_PROPOSED, op_id, T.ActionProposed(
                proposal={**dumped, "private": ref}, effect_kind=kind, effect_key=key,
                effect_generation=generation,
                tool_schema_version=tool.version if tool else "0")), values=[value])
        except IntegrityError:                # the database rule, for example a locked task
            return self._refuse(raw, "DUPLICATE_EFFECT")
        self.log.append(task_id, (E.ACTION_VALIDATED, op_id, T.ActionValidated(
            ok=not bad, failed_checks=tuple(bad))))
        return self.advance(task_id, op_id, self._right_names(tool, p.arguments))

    def _refuse(self, raw: Any, reason: str, existing: str | None = None,
                detail: str = "") -> Reply:
        task_id = raw.get("task_id") if isinstance(raw, dict) else None
        t = self.log.tasks.get(task_id) if isinstance(task_id, str) else None
        if t and t.status == "RUNNING":
            name = raw.get("tool")
            known = isinstance(name, str) and self.tools.get(name) is not None
            self.log.append(task_id, (E.PROPOSAL_REFUSED, None, T.ProposalRefused(
                reason=reason, existing_operation_id=existing, detail=detail,
                tool=name if known else "unknown")))
        old = self._find(existing) if existing else None
        return Reply(existing, "REFUSED", reason + (":" + detail if detail else ""),
                     grade=old.grade if old else None, effect=old.state.value if old else None,
                     object_id=old.object_id if old else None,
                     approval_id=old.approval_id if old else None)

    def _find(self, op_id: str) -> Operation | None:
        for t in self.log.tasks.values():
            if op_id in t.operations:
                return t.operations[op_id]
        return None

    def _violation(self, task_id: str, op_id: str | None, rule: str) -> None:
        self.log.append(task_id, (E.SECURITY_VIOLATION, op_id, T.Note(detail={"rule": rule})))

    def _validate(self, p: ActionProposal) -> tuple[Tool | None, Any, list[str]]:
        tool = self.tools.get(p.tool)
        if tool is None:
            return None, None, ["UNKNOWN_TOOL"]
        try:
            args = tool.args.model_validate_json(json.dumps(p.arguments))
        except ValidationError:
            return tool, None, ["ARGUMENTS"]
        bad = []
        if p.target_app.app_id != tool.app_id or p.target_app.object_type != tool.object_type:
            bad.append("TARGET_APP")
        if p.target_app.object_id != tool.object_id(args):
            bad.append("TARGET_OBJECT")
        if self.registry.identity(tool.app_id) is None:
            bad.append("UNKNOWN_APPLICATION")
        wanted = tool.effect(args)
        if p.expected_effect.kind != tool.kind or any(
                wanted.get(k, object()) != v for k, v in p.expected_effect.values.items()):
            bad.append("EXPECTED_EFFECT")
        if any(c.check not in self.checks for c in p.preconditions):
            bad.append("UNKNOWN_PRECONDITION")
        if p.deadline <= self.clock():
            bad.append("DEADLINE")
        for label in p.data_labels:
            if label.sensitivity in (Sensitivity.SECRET, Sensitivity.UNKNOWN):
                bad.append("SECRET_LABEL")
        for name, value in args.model_dump(mode="json").items():
            for m in PLACEHOLDER.findall(json.dumps(value)):
                if not self.vault(str(p.task_id)).has(m):
                    continue                  # ordinary text that looks like a placeholder
                if name not in tool.secret_fields:
                    bad.append("PLACEHOLDER_NOT_ALLOWED")
        for path in tool.paths(args):
            q = Path(path)
            if not q.is_absolute() or ".." in q.parts or not any(
                    q.resolve().is_relative_to(Path(f).resolve()) for f in self.cfg.folders):
                bad.append("PATH")
        if self.mcp and (why := self.mcp.blocked(p.tool)):
            bad.append(why)
        if not bad and (why := tool.refuse(args, self._screen_context(str(p.task_id)))):
            bad.append(why)
        if not bad and not self._identified(tool):
            bad.append("APPLICATION_IDENTITY")
        return tool, args, bad

    def _identified(self, tool: Tool) -> bool:
        """The live application must be the one that was registered."""
        if tool.app_id in self.identified or tool.worker in ("files", "desktop", "mcp", "web"):
            return True
        want = self.registry.identity(tool.app_id)
        choice = self.registry.choose(tool.app_id, False)
        if choice.route is None:
            return True                       # policy refuses it with a clearer reason
        ask = {"base_url": choice.detail["base_url"], "timeout": 2.0, "path": "/about",
               "driver": "http", "method": "GET"}
        if choice.route is Route.BROWSER_DOM:
            ask = {**ask, "driver": "browser_about", "path": choice.detail["home"],
                   "timeout": 15.0}               # the first one also starts the browser
        r = self._reader(tool)(ask)
        if r["outcome"] != "RESPONDED":
            return False
        if r.get("body") != want:
            return False
        self.identified.add(tool.app_id)
        return True

    # ----------------------------------------------------- state machine driver

    def advance(self, task_id: str, op_id: str, observation: Any = None) -> Reply:
        """Move an operation as far as it can go without a person."""
        while True:
            op = self.log.tasks[task_id].operations[op_id]
            match op.state:
                case State.VALIDATED:
                    self._policy(op)
                case State.APPROVED:
                    observation = self._execute(op)
                case State.DRIVER_RETURNED | State.VERIFICATION_PENDING:
                    self._verify(op, "RECONCILE", None)
                case _:
                    return Reply(op_id, op.state.value, op.detail, op.grade, op.effect,
                                 op.object_id, observation,
                                 op.approval_id if op.state is State.AWAITING_APPROVAL else None)

    def _tool_args(self, op: Operation) -> tuple[Tool, Any, ActionProposal]:
        p = self.proposal(op)
        tool = self.tools.get(op.tool)
        if tool is None or tool.version != op.tool_schema_version:
            raise LookupError("the tool changed")
        return tool, tool.args.model_validate_json(json.dumps(p.arguments)), p

    def _policy(self, op: Operation) -> None:
        tool, args, p = self._tool_args(op)
        choice = self.registry.choose(tool.app_id, tool.kind != "READ")
        usable = choice.route is not None and tool.works_on(choice.route, choice.detail)
        earlier = [o for o in self.log.find_live_effect(op.effect_key)
                   if o.operation_id != op.operation_id and o.state is State.FAILED]
        origins = self.origins.get(op.task_id, {})
        d = rules.evaluate(rules.Facts(
            base_risk=tool.base_risk, kind=tool.kind,
            untrusted_destination=any(origins.get(x) != Origin.USER.value
                                      for x in tool.destinations(args)),
            weak_route=choice.weak, no_route=not usable,
            search_unreliable=not choice.detail.get("search_reliable", tool.worker == "files"),
            earlier_failures=len(earlier),
            earlier_sent=any(o.driver is None or o.driver["outcome"] != "NOT_SENT"
                             for o in earlier),
            target_accepts_keys=bool(choice.detail.get("idempotency")),
            recreate=op.effect_generation > 1, ask_all_writes=self.cfg.ask_all_writes,
            cautions=tool.cautions(args, self._screen_context(op.task_id))))
        mark = self._fingerprint(p, tool, choice.route) if usable else None
        items = [(E.POLICY_EVALUATED, op.operation_id, T.PolicyEvaluated(
            decision=d.decision, risk=d.risk, route=choice.route,
            policy_version=rules.POLICY_VERSION, fingerprint=mark, reasons=d.reasons))]
        if d.decision == "ASK":
            items.append(self._ask(op.operation_id, mark, tool.answer_seconds))
        self.log.append(op.task_id, *items)

    def _fingerprint(self, p: ActionProposal, tool: Tool, route: Route) -> str:
        return fp.action_fingerprint(self.key, p, route, tool.version, rules.POLICY_VERSION)

    def _ask(self, op_id: str, mark: str, seconds: int | None = None):
        ttl = timedelta(seconds=min(seconds or self.cfg.approval_seconds, 600))
        return (E.APPROVAL_REQUESTED, op_id, T.ApprovalRequested(
            approval_id=str(uuid.uuid4()), fingerprint=mark,
            expires_at=(self.clock() + ttl).isoformat()))

    # ------------------------------------------------------------ approvals

    def approval_view(self, op_id: str) -> dict[str, Any]:
        op = self._find(op_id)
        tool, args, p = self._tool_args(op)
        t = self.log.tasks[op.task_id]
        reasons = ()
        for r in self.log.rows(op.task_id):
            if r["operation_id"] == op_id and r["event_type"] == E.POLICY_EVALUATED:
                reasons = tuple(json.loads(r["payload"])["reasons"])
        before = None
        if tool.kind == "UPDATE" and tool.worker == "app":
            f = tool.read_back(args, self._context(tool, op), None, self._reader(tool), None)
            before = f.records[0] if f.records else None
        shown = tool.show(self._tool_args(op)[1], self._context(tool, op)) if tool.show \
            else p.arguments
        view = approval_view.build(tool, shown, tool.app_id, p.target_app.object_id,
                                   op.fingerprint, reasons, self.origins.get(op.task_id, {}),
                                   before)
        a = t.approvals[op.approval_id]
        return {**view, "approval_id": a.approval_id, "expires_at": a.expires_at}

    def decide(self, approval_id: str, fingerprint: str, approve: bool) -> Reply:
        """Only the desktop shell's channel reaches this method."""
        for t in self.log.tasks.values():
            a = t.approvals.get(approval_id)
            if a is None:
                continue
            op = t.operations[a.operation_id]
            if op.state is not State.AWAITING_APPROVAL or a.status != "PENDING" \
                    or op.approval_id != approval_id:
                self._violation(t.task_id, op.operation_id, "APPROVAL_REPLAY")
                return Reply(op.operation_id, "REFUSED", "APPROVAL_NOT_OPEN")
            if a.launch_id != self.launch_id or fingerprint != a.fingerprint:
                self._violation(t.task_id, op.operation_id, "APPROVAL_MISMATCH")
                return Reply(op.operation_id, "REFUSED", "APPROVAL_MISMATCH")
            if datetime.fromisoformat(a.expires_at) <= self.clock():
                self._ask_again(op)
                op = self._find(op.operation_id)
                return Reply(op.operation_id, op.state.value, "APPROVAL_EXPIRED",
                             approval_id=op.approval_id)
            ref = T.ApprovalRef(approval_id=approval_id, fingerprint=fingerprint)
            self.log.append(t.task_id, (
                E.APPROVAL_GRANTED if approve else E.APPROVAL_REJECTED, op.operation_id, ref))
            return self.advance(t.task_id, op.operation_id)
        return Reply(None, "REFUSED", "UNKNOWN_APPROVAL")

    def _ask_again(self, op: Operation) -> None:
        tool = self.tools.get(op.tool)
        self.log.append(op.task_id,
                        (E.APPROVAL_EXPIRED, op.operation_id,
                         T.ApprovalRef(approval_id=op.approval_id)),
                        self._ask(op.operation_id, op.fingerprint, tool and tool.answer_seconds))

    def ask_expired_again(self) -> None:
        """A question that nobody answered in time is asked again, with a new number. Otherwise it
        would disappear, and the task would wait for ever."""
        for t in self.log.tasks.values():
            for op in list(t.operations.values()):
                if op.state is State.AWAITING_APPROVAL and t.status == "RUNNING" and \
                        datetime.fromisoformat(
                            t.approvals[op.approval_id].expires_at) <= self.clock():
                    self._ask_again(op)

    def give_code(self, approval_id: str, fingerprint: str, code: Any) -> Reply:
        """A sign-in code from the person. It stays in memory, for the page and for hiding it."""
        op = next((t.operations[t.approvals[approval_id].operation_id]
                   for t in self.log.tasks.values() if approval_id in t.approvals), None)
        if op is None or op.tool != "web.your_turn" or op.approval_id != approval_id \
                or op.state is not State.AWAITING_APPROVAL or op.fingerprint != fingerprint \
                or self._tool_args(op)[1].what != "CODE":
            return Reply(None, "REFUSED", "NO_CODE_WANTED")
        if (code := web.tidy_code(code)) is None:
            return Reply(op.operation_id, "REFUSED", "BAD_CODE")
        state = self._web(op.task_id)
        state.give(op.operation_id, code)
        try:
            return self.decide(approval_id, fingerprint, True)
        finally:
            state.waiting.pop(op.operation_id, None)

    def _approval_ok(self, op: Operation) -> bool:
        if not op.needs_person:
            return True
        a = self.log.tasks[op.task_id].approvals[op.approval_id]
        return (a.status == "GRANTED" and a.launch_id == self.launch_id
                and a.fingerprint == op.fingerprint
                and datetime.fromisoformat(a.expires_at) > self.clock())

    # ------------------------------------------------------------ execution

    def _context(self, tool: Tool, op: Operation) -> Context:
        detail = self.registry.routes(tool.app_id).get(Route(op.route), {}).get("detail", {})
        return Context(detail, self.cfg.folders,
                       fp.idempotency_key(self.key, op.effect_key, op.effect_generation),
                       Route(op.route), self._screens(op.task_id), self._web(op.task_id),
                       op.operation_id)

    def _screens(self, task_id: str) -> desktop.Screens:
        return self.screens.setdefault(task_id, desktop.Screens())

    def _screen_context(self, task_id: str) -> Context:
        return Context({}, [], screens=self._screens(task_id), web=self._web(task_id))

    def _web(self, task_id: str) -> web.Web:
        if task_id not in self.webs:
            route = self.registry.routes("web").get(Route.BROWSER_DOM, {})
            self.webs[task_id] = web.Web(
                self.asked(task_id),
                tuple(route.get("detail", {}).get("local_sites", ())), self.vault(task_id),
                tuple(self.added(task_id)), lambda: self._entered_elsewhere(task_id))
        return self.webs[task_id]

    def _entered_elsewhere(self, task_id: str) -> list[str]:
        """Texts and numbers that other tools were proven to enter in this task."""
        out = []
        for o in self.log.tasks[task_id].operations.values():
            if o.state is State.VERIFIED and o.effect_kind != "READ" \
                    and not o.tool.startswith("web."):
                try:
                    out.append(json.dumps(self.proposal(o).arguments, ensure_ascii=False))
                except Exception:                 # the proposal can no longer be read
                    pass
        return out

    def your_turn(self, task_id: str) -> str | None:
        """A finished task can leave the person one thing: to look at the page and pay."""
        w = self.webs.get(task_id)
        return "PAYMENT" if w and w.last and web.needs(w.last) == "PAYMENT" else None

    def _reader(self, tool: Tool) -> Callable[[dict], dict]:
        def read(req):
            worker = "browser" if req["driver"].startswith("browser_") else tool.worker
            return self.pool.call(f"read-{worker}", req, req.get("timeout", 5.0) + 1.0)
        return read

    def _cancel(self, op: Operation, reason: str, detail: str = "") -> None:
        self.log.append(op.task_id, (E.ACTION_CANCELLED, op.operation_id,
                                     T.Cancelled(reason=reason, detail=detail)))

    def _changed(self, op: Operation) -> tuple[str, str] | None:
        """Everything that must still hold, checked immediately before sending."""
        try:
            tool, args, p = self._tool_args(op)
        except Exception:
            return "CHANGED", "TOOL_OR_DATA"
        if p.deadline <= self.clock():
            return "DEADLINE", ""
        choice = self.registry.choose(tool.app_id, tool.kind != "READ")
        if choice.route is None or choice.route.value != op.route:
            return "CHANGED", "ROUTE"
        if self._fingerprint(p, tool, choice.route) != op.fingerprint \
                or op.policy_version != rules.POLICY_VERSION:
            return "CHANGED", "FINGERPRINT"
        if not self._approval_ok(op):
            return "CHANGED", "APPROVAL"
        if self.mcp and (why := self.mcp.blocked(op.tool, live=self._reader(tool))):
            return "CHANGED", why
        for c in p.preconditions:
            if not self.checks[c.check](self, c.expected):
                return "CHANGED", "PRECONDITION"
        if why := tool.precheck(args, self._context(tool, op), self._reader(tool)):
            return "CHANGED", why
        return None

    def _execute(self, op: Operation) -> Any:
        task_id, op_id = op.task_id, op.operation_id
        stop_number = self.pool.control.stop_number
        if self.pool.control.stopped:
            return self._cancel(op, "STOP")
        if not self._approval_ok(op):
            return self._ask_again(op)
        self.log.append(task_id, (E.ACTION_INTENT_COMMITTED, op_id, T.IntentCommitted(
            effect_key=op.effect_key,
            idempotency_key=fp.digest(self.key, [op.effect_key, op.effect_generation]))))
        if bad := self._changed(op):
            self._cancel(op, *bad)
            tool = self.tools.get(op.tool)
            if tool and tool.after:
                return self._after(op, tool)
            return self._show_screen(op, tool) if tool and tool.worker == "desktop" else None
        tool, args, _ = self._tool_args(op)
        try:
            req = tool.request(args, self._context(tool, op))
            req = self._fill(task_id, tool, req)
        except KeyError:
            return self._cancel(op, "CHANGED", "SECRET_UNAVAILABLE")
        if self.pool.control.stopped or self.pool.control.stop_number != stop_number:
            return self._cancel(op, "STOP")
        if tool.worker == "desktop" and hasattr(args, "screen"):
            self.touched[op_id] = place(self._screens(task_id).shown[args.app],
                                        getattr(args, "element", None))
        if tool.worker == "web" and hasattr(args, "screen"):
            seen = self._web(task_id).shown
            if seen.get("screen") == args.screen:
                self.touched[op_id] = spot(seen, getattr(args, "element", None))
        self.log.append(task_id, (E.DISPATCH_STARTED, op_id, T.DispatchStarted(
            worker=f"act-{tool.worker_for(op.route)}", stop_number=stop_number,
            approval_id=op.approval_id if op.needs_person else None)))
        r = self.pool.call(f"act-{tool.worker_for(op.route)}", {**req, "stop_number": stop_number},
                           req.get("timeout", 5.0) + 1.0)
        return self.finish(self._find(op_id), tool, r)

    def _fill(self, task_id: str, tool: Tool, req: dict[str, Any]) -> dict[str, Any]:
        body = req.get("body")
        if tool.secret_fields and isinstance(body, dict):
            req = {**req, "body": {k: self.vault(task_id).fill(v)
                                   if k in tool.secret_fields and isinstance(v, str) else v
                                   for k, v in body.items()}}
        return req

    def finish(self, op: Operation, tool: Tool, r: dict[str, Any]) -> Any:
        self._note_workers(op)
        outcome = r["outcome"]
        ok = None
        if outcome == "RESPONDED":
            ok = r.get("status", 200) < 300
        body = r.get("body")
        oid = str(body["id"]) if ok and isinstance(body, dict) and "id" in body else None
        if oid and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", oid):
            oid = None
        if r["detail_code"] in ("WORKER_DIED", "WORKER_TIMEOUT"):
            self._verify(op, "INITIAL", None, r["detail_code"])
            return None
        self.log.append(op.task_id, (E.DRIVER_RETURNED, op.operation_id, T.DriverReturned(
            driver=tool.worker_for(op.route), outcome=outcome, reported_success=ok,
            detail_code=r["detail_code"], object_id=oid)))
        op = self._find(op.operation_id)
        reader = self._reader_after(tool, self._verify(op, "INITIAL", body if ok else None))
        op = self._find(op.operation_id)
        if tool.after:
            return self._after(op, tool, reader)
        if tool.worker == "desktop":
            return self._show_screen(op, tool, reader)
        if (tool.kind == "READ" or tool.worker == "mcp") and body is not None and op.state in (
                State.VERIFIED, State.UNCERTAIN):
            return self._observe(op.task_id, tool, body, tool.worker_for(op.route))
        return None

    def _reader_after(self, tool: Tool, proof: list[Any]) -> Callable[[dict], dict]:
        """What the agent is shown after `look` and `check`: the read that has just proved them,
        instead of the same read once more. After an action that touches something the window is
        always read again, because more of it may have changed by then."""
        read = self._reader(tool)
        if tool.kind != "READ" or not proof or proof[1]["detail_code"] != "OK":
            return read
        return lambda req: proof[1] if req == proof[0] else read(req)

    def _after(self, op: Operation, tool: Tool, reader: Callable | None = None) -> Any:
        try:
            args = self._tool_args(op)[1]
        except Exception:                         # the data was deleted
            return None
        seen = self._observe(op.task_id, tool, tool.after(
            args, self._context(tool, op), reader or self._reader(tool)), "browser")
        if tool.worker == "web" and "screen" in seen:
            self._web(op.task_id).shown = seen
        return seen

    def _show_screen(self, op: Operation, tool: Tool, reader: Callable | None = None) -> Any:
        """After every desktop action the agent sees the window again, masked."""
        args = self._tool_args(op)[1]
        app, before = args.app, self._screens(op.task_id).last.get(args.app)
        now = desktop.read_screen(self._context(tool, op), reader or self._reader(tool), app)
        if now is None:
            return self._right_names(tool, {"app": app}) or {
                "app": app, "window": "It is closed, or it cannot be read."}
        if self.filming.get(op.task_id):
            used = desktop.element(before, args.element) if before and hasattr(
                args, "element") else None
            self._picture(op, tool, app, now, used and used["rect"])
        screens = self._screens(op.task_id)
        screens.shown[app] = self._observe(op.task_id, tool, desktop.for_model(
            screens.add(app, now), self.vault(op.task_id)), "app")
        return screens.shown[app]

    def desktop_apps(self) -> list[str]:
        return [a for r in self.registry.routes("desktop").values() for a in r["detail"]["apps"]]

    def _right_names(self, tool: Tool | None, args: dict[str, Any]) -> dict[str, Any] | None:
        """For an application that is not registered: the names that are. The model may then choose
        one of them. Code never does, however close the names are."""
        if tool is None or tool.worker != "desktop" or args.get("app") in self.desktop_apps():
            return None
        return {"no_such_app": True, "apps_you_may_open": self.desktop_apps()}

    def _picture(self, op: Operation, tool: Tool, app: str, now: dict[str, Any],
                 mark: list[int] | None) -> None:
        """One picture for the film. The work never depends on it, and nothing here is evidence."""
        ctx, known = self._context(tool, op), self.vault(op.task_id).known
        hide = desktop.to_cover(now, known)
        if hide is None:
            return
        r = self.pool.call("read-film", {
            "driver": "film_shot", **ctx.screens.windows[app], "hide": hide, "mark": mark,
            "caption": f"{tool.name.split('.')[-1].capitalize()} in {app}"}, 10.0)
        if r["outcome"] == "RESPONDED":
            again = desktop.read_screen(ctx, self._reader(tool), app)
            same = again is not None and desktop.look_of(again) == desktop.look_of(now) and \
                desktop.to_cover(again, known) == hide
            r = self.pool.call("read-film", {"driver": "film_keep", "keep": same}, 5.0)
        if r["detail_code"] in ("WORKER_DIED", "WORKER_TIMEOUT", "NO_WORKER"):
            self.filming[op.task_id] = False       # its pictures are gone, so do not wait again
        self.pool.terminated[:] = [w for w in self.pool.terminated if w["kind"] != "read-film"]

    def _note_workers(self, op: Operation) -> None:
        for w in self.pool.terminated:
            self.log.append(op.task_id, (E.WORKER_TERMINATED, op.operation_id, T.Note(detail=w)))
        self.pool.terminated.clear()

    def _observe(self, task_id: str, tool: Tool, body: Any, worker: str) -> Any:
        """Mask secrets and remember where each value came from."""
        origin = {"files": Origin.FILE, "app": Origin.APP, "browser": Origin.WEB,
                  "mcp": Origin.MCP}[worker].value
        if tool.name.startswith("mcp."):
            origin = Origin.MCP.value
        seen = self.origins.setdefault(task_id, {})

        def walk(v):
            if isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
            elif isinstance(v, str) and v:
                seen.setdefault(v, origin)
        if tool.name == "files.read_table":
            masked = {**body, "rows": self.vault(task_id).mask_table(body["rows"])}
        else:
            masked = self.vault(task_id).mask_all(body)
        walk(masked)
        return masked

    # --------------------------------------------------------- verification

    def _verify(self, op: Operation, mode: str, body: Any, reason: str = "") -> list[Any]:
        """Returns the read that proved it, as [request, answer], or nothing."""
        if op.state is not State.VERIFICATION_PENDING:
            self.log.append(op.task_id, (E.VERIFICATION_STARTED, op.operation_id,
                            T.VerificationStarted(mode=mode, read_route=Route(op.route),
                                                  reason=reason)))
        v, observed, sources = self._judge(op, body)
        proof, self.last_read = self.last_read, []
        event = {"VERIFIED": E.ACTION_VERIFIED, "FAILED": E.ACTION_FAILED,
                 "UNCERTAIN": E.ACTION_UNCERTAIN}[v.state]
        self._note_workers(op)
        self.log.append(op.task_id, (event, op.operation_id, T.Outcome(
            grade=v.grade, verifier=f"{op.tool}/1", observed=observed, mismatches=v.mismatches,
            effect=v.effect, detail=v.detail, object_id=v.object_id, secret_sources=sources)))
        return proof if v.state == "VERIFIED" else []

    def _judge(self, op: Operation, body: Any) -> tuple[Verdict, dict, dict]:
        try:
            tool, args, p = self._tool_args(op)
        except Exception:
            return grade({}, Finding(False, detail="TOOL_OR_DATA_CHANGED"), False), {}, {}
        ctx = self._context(tool, op)
        settle = ctx.profile.get("settle_ms", 0 if tool.worker == "files" else None)
        expected = tool.effect(args)
        try:
            for name in tool.secret_fields:
                if isinstance(expected.get(name), str):
                    expected[name] = self.vault(op.task_id).fill(expected[name])
        except KeyError:
            return grade({}, Finding(False, detail="SECRET_UNAVAILABLE"), False), {}, {}
        limit = self.clock() + timedelta(milliseconds=settle or 0)
        delay = self.cfg.poll_ms / 1000
        read = self._reader(tool)

        def reader(req):
            self.last_read = [req, read(req)]
            return self.last_read[1]
        while True:
            f = tool.read_back(args, ctx, op.object_id, reader, body)
            v = grade(expected, f, settle is not None)
            if v.settled or f.detail == "RESULT_LOST" or self.clock() >= limit:
                break
            time.sleep(delay)
            delay = min(delay * 1.5, 0.25)
        if f.detail == "RESULT_LOST" and op.driver and op.driver["outcome"] == "NOT_SENT":
            v = replace(v, detail=op.driver["detail_code"])        # such as FileNotFoundError
        if tool.worker in ("desktop", "web") and v.state == "UNCERTAIN" \
                and f.detail in ("NOTHING_CHANGED", "NO_PAGE") \
                and op.driver and op.driver["outcome"] == "NOT_SENT":
            # Two signs agree: nothing was pressed, and the application looks as before.
            v = Verdict("FAILED", v.grade, "ABSENT", detail=op.driver["detail_code"])
        elif v.state == "VERIFIED" and expected == {"changed": True} \
                and op.driver and op.driver["outcome"] == "NOT_SENT":
            # It looks different, but not through this step: another window or the person did it.
            v = Verdict("UNCERTAIN", v.grade, "UNKNOWN", detail=op.driver["detail_code"])
        order = "DCBA"
        if v.state == "VERIFIED" and order.index(v.grade.value) > order.index(tool.max_grade):
            g = type(v.grade)(tool.max_grade)
            v = Verdict("VERIFIED" if g.value in "AB" else "UNCERTAIN", g, v.effect if g.value
                        in "AB" else "UNKNOWN", detail="GRADE_LIMIT", object_id=v.object_id)
        observed = {}
        if f.records:
            observed = {k: fp.digest(self.key, f.records[0].get(k)) for k in expected}
        sources = {}
        if tool.name == "files.read_table" and v.settled and body:
            sources = {body["sha256"]: self.log.tasks[op.task_id].operations[
                op.operation_id].proposal["private"]}
        return v, observed, sources

    def reconcile(self, op_id: str) -> Reply:
        """Read again for an UNCERTAIN operation. Never sends anything."""
        op = self._find(op_id)
        if op is None or op.state is not State.UNCERTAIN:
            return Reply(op_id, "REFUSED", "NOT_UNCERTAIN")
        self._verify(op, "RECONCILE", None)
        return self.advance(op.task_id, op_id)

    def acknowledge(self, op_id: str, says: str) -> Reply:
        op = self._find(op_id)
        if op is None or op.state is not State.UNCERTAIN:
            return Reply(op_id, "REFUSED", "NOT_UNCERTAIN")
        said = says if says in ("PRESENT", "ABSENT", "UNKNOWN") else "UNKNOWN"
        self.log.append(op.task_id, (E.UNCERTAIN_ACKNOWLEDGED, op_id,
                                     T.Note(detail={"person_says": said})))
        return Reply(op_id, op.state.value, "ACKNOWLEDGED")

    def _gone(self, tool: Tool, args: Any, op: Operation) -> bool:
        """Was a record we created and verified removed since? Needs an authoritative read."""
        f = tool.read_back(args, self._context(tool, op), op.object_id, self._reader(tool), None)
        return f.available and f.authoritative and f.complete and not f.records

    # ---------------------------------------------------------------- checks

    def _customer_absent(self, email: Any) -> bool:
        from .tools import list_all
        tool = self.tools.get("crm.create_customer")
        choice = self.registry.choose("mock_crm", True)
        f = list_all(Context(choice.detail, []), self._reader(tool), "customers",
                     {"email": str(email)})
        return f.available and not f.records

    checks: dict[str, Callable] = {"crm.customer_absent": _customer_absent}

    # ------------------------------------------------------ stop and recovery

    def handle_stops(self) -> int:
        stops = self.pool.poll_stops()
        for s in stops:
            for t in list(self.log.tasks.values()):
                if t.status == "RUNNING":
                    self.log.append(
                        t.task_id,
                        (E.STOP_REQUESTED, None, T.Note(detail={"number": s["number"]})),
                        (E.STOP_ACKNOWLEDGED, None, T.Note(detail={"workers": s["workers"]})))
                    for op in list(t.operations.values()):
                        if op.state in (State.PROPOSED, State.VALIDATED, State.APPROVED,
                                        State.AWAITING_APPROVAL, State.INTENT_COMMITTED):
                            self._cancel(op, "STOP")
        if stops:                             # the supervisor ended every worker
            self.pool.forget_workers()
        return len(stops)

    def clear_stop(self) -> None:
        self.pool.clear_stop()
        for t in list(self.log.tasks.values()):
            if t.status == "RUNNING":
                self.log.append(t.task_id, (E.STOP_CLEARED, None, T.Note()))

    def recover(self) -> dict[str, Any]:
        """Replay, then settle every action that may have been sent. Runs before new work."""
        locked = self.log.load_all()
        for t in list(self.log.tasks.values()):
            if t.status != "RUNNING":
                continue
            open_ops = [o for o in t.operations.values()
                        if o.state not in FINAL]
            if t.last_seq:
                self.log.append(t.task_id, (E.RECOVERY_STARTED, None, T.Note(
                    detail={"open": len(open_ops)})))
            self._restore_secrets(t)
            for op in open_ops:
                self._recover(op)
            self.log.append(t.task_id, (E.RECOVERY_COMPLETED, None, T.Note(detail={
                s.value: n for s in State if (n := sum(
                    1 for o in self.log.tasks[t.task_id].operations.values()
                    if o.state is s))})))
        self.ready = True
        return {"locked": locked}

    def _recover(self, op: Operation) -> None:
        match op.state:
            case State.PROPOSED:
                self._cancel(op, "RESTART")
            case State.VALIDATED:
                self._policy(op)
                self.advance(op.task_id, op.operation_id)
            case State.AWAITING_APPROVAL:
                self._ask_again(op)
            case State.APPROVED if op.needs_person:
                self._ask_again(op)
            case State.APPROVED:
                self.advance(op.task_id, op.operation_id)
            case State.INTENT_COMMITTED:
                self._cancel(op, "RESTART")
            case State.DISPATCH_STARTED | State.DRIVER_RETURNED | State.UNCERTAIN:
                self._verify(op, "RECONCILE", None, "RESTART")
            case State.VERIFICATION_PENDING:
                self._verify(op, "RECONCILE", None, "RESTART")

    def _restore_secrets(self, t: TaskState) -> None:
        """Read secrets again from the unchanged source file; they were never saved."""
        for digest, ref in t.secret_sources.items():
            try:
                path = self._load(ref)["arguments"]["path"]
            except Exception:
                continue
            r = self.pool.call("read-files", {"driver": "read_table", "path": path,
                                              "folders": self.cfg.folders}, 6.0)
            if r["outcome"] == "RESPONDED" and r["body"]["sha256"] == digest:
                self._observe(t.task_id, self.tools.get("files.read_table"), r["body"], "files")

    def history(self, task_id: str) -> list[dict[str, Any]]:
        """What the agent may know about its own task, for example after a restart."""
        out = []
        for op in self.log.tasks[task_id].operations.values():
            try:
                args = self.proposal(op).arguments
            except Exception:
                args = {}
            out.append({"operation_id": op.operation_id, "tool": op.tool, "arguments": args,
                        "state": op.state.value, "effect": op.effect, "detail": op.detail,
                        "object_id": op.object_id, "approval_id": op.approval_id})
        return out

    def status(self, task_id: str, op_id: str) -> Reply:
        op = self.log.tasks[task_id].operations[op_id]
        return Reply(op_id, op.state.value, op.detail, op.grade, op.effect, op.object_id,
                     approval_id=op.approval_id if op.state is State.AWAITING_APPROVAL else None)

    # -------------------------------------------------------------- complete

    def context(self, task_id: str) -> dict[str, Any]:
        """The task and the tools, for a planner. Secrets in the request are already hidden."""
        t = self.log.tasks[task_id]
        own = {x["action"] for x in quick.steps(self._web(task_id).request, self.desktop_apps())
               or ()}
        return {"request": json.loads(self.log.value(t.request_ref) or '""'),
                "taught": self.learning.for_task(task_id),
                "now": self.clock().astimezone().strftime("%A %Y-%m-%d %H:%M, UTC%:z"),
                "folders": list(self.cfg.folders),
                "open_only": self._open_only(t),
                "desktop_apps": self.desktop_apps(),
                "tools": [x.describe() for x in self.tools.tools.values()
                          if (x.name in own or not x.name.startswith("command."))
                          and not (x.name.startswith("mcp.")       # not before the user allows it
                                  and (self.mcp is None or self.mcp.blocked(x.name)))
                          and self.registry.identity(x.app_id) is not None]}

    @staticmethod
    def _settle_screens(ops: list[Operation], group: str) -> tuple[list[Operation], bool]:
        """`group` is desktop or web. A click proves little about the result. So such work counts
        only when a proven check, such as `desktop.check`, comes after the last action. That check
        also settles earlier attempts that never reached the application. It never settles an
        uncertain one.
        """
        desk = [o for o in ops if o.tool.startswith(group + ".")]
        acted = [o for o in desk if o.effect_kind != "READ"]
        if not acted:
            return ops, False
        checked = desk[-1].tool == group + ".check" and desk[-1].state is State.VERIFIED
        if not checked:
            return ops, True
        return [o for o in ops if o not in desk[:-1]
                or o.state in (State.VERIFIED, State.UNCERTAIN) and o.effect_kind != "READ"
                or o.state is State.DENIED and o.needs_person], False       # the person said no

    def _open_only(self, t: TaskState) -> str | None:
        """The application, if the person asked for nothing but opening it."""
        return None if t.words else quick.opens(
            json.loads(self.log.value(t.request_ref) or '""'), self.desktop_apps())

    def _opened(self, t: TaskState) -> bool:
        """Then the proven window is the whole result, and there is no text to check. The person's
        own sentence decides this, never the agent."""
        app = self._open_only(t)
        desk = [o for o in t.operations.values() if o.tool.startswith("desktop.")]
        try:
            return app is not None and desk[-1].tool == "desktop.open" \
                and desk[-1].state is State.VERIFIED \
                and self.proposal(desk[-1]).arguments["app"] == app
        except Exception:                         # the proposal can no longer be read
            return False

    def _done_later(self, op: Operation, t: TaskState) -> bool:
        """An update that was stopped because of an old version number, and never sent. Did a later
        update prove exactly the same changes to the same object?"""
        if op.detail != "CHANGED:VERSION_CHANGED":
            return False

        def change(o: Operation) -> Any:
            a = self.proposal(o).arguments
            return {k: v for k, v in a.items() if k != "version"}
        ops = list(t.operations.values())
        try:
            return any(o.tool == op.tool and o.state is State.VERIFIED and change(o) == change(op)
                       for o in ops[ops.index(op) + 1:])
        except Exception:                         # the proposal can no longer be read
            return False

    def complete(self, task_id: str, gave_up: bool = False) -> str:
        """The agent may ask to finish. The evidence decides what that means.

        `gave_up` can only make the result worse, so the agent cannot use it to claim anything.
        """
        t = self.log.tasks[task_id]
        if gave_up is False and self.unread(task_id):
            return "NEW_WORDS"                    # the person said something just now
        for op in t.operations.values():
            if op.state not in FINAL and op.state is not State.UNCERTAIN:
                return "NOT_FINISHED"
        latest: dict[str, Operation] = {}
        steps, unchecked = self._settle_screens(list(t.operations.values()), "desktop")
        steps, web_unchecked = self._settle_screens(steps, "web")
        unchecked = unchecked and not self._opened(t) or web_unchecked
        for op in steps:
            key = op.effect_key
            if op.effect_kind == "READ":          # a later read of the same thing replaces it
                try:
                    key = fp.digest(self.key, [op.tool, self.proposal(op).arguments])
                except Exception:
                    pass
            old = latest.get(key)
            if old is None or not (old.state is State.VERIFIED and op.state is State.CANCELLED):
                latest[key] = op
        states = [o.state for o in latest.values()
                  if not (o.state is State.CANCELLED and (o.detail == "CHANGED:ALREADY_EXISTS"
                                                          or self._done_later(o, t)))]
        n = {s: states.count(s) for s in State}
        if n[State.UNCERTAIN]:
            outcome = "UNCERTAIN"
        elif n[State.FAILED] or n[State.CANCELLED]:
            outcome = "PARTIAL" if n[State.VERIFIED] else "FAILED"
        elif n[State.DENIED] or t.refused or not states:
            outcome = "PARTIAL" if n[State.VERIFIED] else "BLOCKED"
        else:
            outcome = "PARTIAL" if gave_up is not False or unchecked else "COMPLETE"
        self.log.append(task_id, (E.TASK_COMPLETED, None, T.TaskCompleted(
            outcome=outcome, counts={k.value: v for k, v in n.items() if v})))
        return outcome


__all__ = ["Config", "Core", "InvalidTransition", "Reply"]
