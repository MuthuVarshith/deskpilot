"""Tasks that run at a set time. Rules: docs/SYSTEM_ARCHITECTURE.md, "Tasks at a set time".

One small file for each planned task. It holds the person's request and a time, never a result or
a permission: when the time comes, the task starts exactly as if the person had typed it then.
"""

import hashlib
import json
import os
import re
import tempfile
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, StringConstraints, ValidationError, field_validator

from .broker.tools import Context, Reader, Tool, sha
from .contract.models import Risk, Route, Strict
from .privacy.detectors import has_secret
from .privacy.vault import PLACEHOLDER
from .verify.grade import Finding

LATE = timedelta(minutes=15)                       # later than this, the person decides
MAX_PLANNED = 50
ID = re.compile(r"^[0-9a-f]{32}$")


class NotPlanned(Exception):
    pass


class Plan(Strict):
    request: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    at: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d$")]
    repeat: Literal["ONCE", "DAILY", "WEEKDAYS", "WEEKLY"] = "ONCE"

    @field_validator("request")
    @classmethod
    def says_something(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("empty")
        return v

    @field_validator("at")
    @classmethod
    def exists(cls, v: str) -> str:
        if not 2000 <= datetime.fromisoformat(v).year <= 9000:
            raise ValueError("not a usable year")
        return v


class Planned(Plan):
    next: AwareDatetime | None                     # None: it will not start by itself again
    state: Literal["WAITING", "MISSED"]


def first_run(p: Plan) -> datetime:
    """The first time that fits, on or after `at`."""
    wall = datetime.fromisoformat(p.at)
    while p.repeat == "WEEKDAYS" and wall.weekday() > 4:
        wall += timedelta(days=1)
    return wall.astimezone(UTC)


def run_after(p: Plan, now: datetime) -> datetime | None:
    """The next time after `now`. The clock on the wall counts, so 9:00 stays 9:00 when daylight
    saving starts or ends."""
    if p.repeat == "ONCE":
        return None
    wall = datetime.fromisoformat(p.at)
    step = timedelta(days=7 if p.repeat == "WEEKLY" else 1)
    while wall.astimezone(UTC) <= now or p.repeat == "WEEKDAYS" and wall.weekday() > 4:
        wall += step
    return wall.astimezone(UTC)


def as_file(p: Plan) -> str:
    """Made from the plan alone, so that the saved file can be compared with it."""
    return Planned(request=p.request, at=p.at, repeat=p.repeat, next=first_run(p),
                   state="WAITING").model_dump_json()


def hides_something(request: str) -> bool:
    return has_secret(request) or PLACEHOLDER.search(request) is not None


class Schedule:
    def __init__(self, folder: Path, clock: Callable[[], datetime]):
        self.folder, self.clock = folder, clock
        folder.mkdir(mode=0o700, exist_ok=True)

    # -- the files ------------------------------------------------------------------------------

    def _path(self, plan_id: str) -> Path:
        if not isinstance(plan_id, str) or not ID.match(plan_id):
            raise NotPlanned("UNKNOWN")
        return self.folder / f"{plan_id}.json"

    def _read(self, path: Path) -> Planned | None:
        try:
            return Planned.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):              # damaged; ValidationError is a ValueError
            return None

    def _write(self, plan_id: str, text: str) -> None:
        path = self._path(plan_id)
        fd, tmp = tempfile.mkstemp(dir=self.folder)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def _files(self) -> list[tuple[str, Planned | None]]:
        return [(f.stem, self._read(f)) for f in sorted(self.folder.glob("*.json"))
                if ID.match(f.stem)]

    # -- what the person sees and does ------------------------------------------------------------

    def all(self) -> list[dict[str, Any]]:
        out = [{"id": i, **p.model_dump(mode="json")} if p else
               {"id": i, "request": "", "at": "", "repeat": "ONCE", "next": None,
                "state": "DAMAGED"} for i, p in self._files()]
        return sorted(out, key=lambda x: (x["next"] is not None, x["next"] or "", x["id"]))

    def refused(self, p: Plan) -> str | None:
        if hides_something(p.request):
            return "HOLDS_A_SECRET"
        if first_run(p) <= self.clock():
            return "TIME_IS_PAST"
        return "TOO_MANY" if len(self._files()) >= MAX_PLANNED else None

    def add(self, request: str, at: str, repeat: str = "ONCE") -> str:
        """By the person, in the panel."""
        try:
            p = Plan(request=request, at=at, repeat=repeat)
        except ValidationError:
            raise NotPlanned("NOT_A_TIME_OR_TASK") from None
        if why := self.refused(p):
            raise NotPlanned(why)
        plan_id = uuid.uuid4().hex
        self._write(plan_id, as_file(p))
        return plan_id

    def forget(self, plan_id: str) -> None:
        self._path(plan_id).unlink(missing_ok=True)

    # -- starting -----------------------------------------------------------------------------------

    def take(self, free: bool) -> tuple[str, Planned] | None:
        """One task that is due now, if DeskPilot is free. It is marked as missed on the disk first,
        and `started` takes that back. So a crash in between never runs it twice: it shows as missed
        and the person decides. What is too late is only marked."""
        now = self.clock()
        due = sorted((p.next, i, p) for i, p in self._files() if p and p.next and p.next <= now)
        for when, plan_id, p in due:
            late = now - when > LATE
            if not late and not free:
                continue
            p = p.model_copy(update={"next": run_after(p, now), "state": "MISSED"})
            self._write(plan_id, p.model_dump_json())
            if not late:
                return plan_id, p
        return None

    def missed(self, plan_id: str) -> Planned:
        p = self._read(self._path(plan_id))
        if p is None or p.state != "MISSED":
            raise NotPlanned("NOT_MISSED")
        return p

    def started(self, plan_id: str, p: Planned) -> None:
        if p.next is None:
            self.forget(plan_id)
        else:
            self._write(plan_id, p.model_copy(update={"state": "WAITING"}).model_dump_json())

    # -- the same thing, proposed by the agent -------------------------------------------------------

    def register(self, registry: Any) -> None:
        registry.register("schedule", {"kind": "local"}, "1", {Route.API: {
            "status": "CONFIRMED", "best_grade": "A", "detail": {"timeout_ms": 5000}}})

    def tool(self) -> Tool:
        def path(ctx: Context) -> str:
            name = hashlib.sha256(ctx.idempotency_key.encode()).hexdigest()[:32]
            return str(self.folder.resolve() / f"{name}.json")

        def effect(a: Plan) -> dict[str, Any]:
            return {**a.model_dump(mode="json"), "sha256": sha(as_file(a))}

        def read_back(a: Plan, ctx: Context, oid, reader: Reader, body) -> Finding:
            r = reader({"driver": "hash_file", "path": path(ctx),
                        "folders": [str(self.folder)]})
            if r["outcome"] != "RESPONDED":
                return Finding(False, detail=r["detail_code"])
            got = r["body"]["sha256"]
            want = effect(a)
            return Finding(True, [] if got is None else
                           [want if got == want["sha256"] else {"sha256": got}])

        return Tool(
            "schedule.create", "1", "schedule", "CREATE", "planned task", Plan,
            lambda a: a.model_dump(mode="json"), "GLOBAL", Risk.HIGH, "A",
            "It can be removed from the list before it starts", "files",
            request=lambda a, c: {"driver": "write_report", "path": path(c),
                                  "content": as_file(a), "folders": [str(self.folder)]},
            effect=effect, read_back=read_back, precheck=lambda a, c, r: self.refused(a),
            expects=tuple(Plan.model_fields), cautions=lambda a, c: ("STARTS_BY_ITSELF_LATER",))
