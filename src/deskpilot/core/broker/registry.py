"""Capability registry and route choice. Mirrors docs/SYSTEM_ARCHITECTURE.md sections 4 and 5."""

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, text

from ..contract.models import Route

ORDER = [Route.API, Route.BROWSER_DOM, Route.UI_AUTOMATION, Route.VISION, Route.COORDINATES]
GOOD = ("A", "B")


@dataclass(frozen=True)
class Choice:
    route: Route | None
    detail: dict[str, Any]
    weak: bool = False               # usable only with a person's approval and a warning
    reason: str = ""


class CapabilityRegistry:
    def __init__(self, engine: Engine):
        self.engine = engine

    def register(self, app_id: str, identity: dict[str, Any], version: str,
                 routes: dict[Route, dict[str, Any]]) -> None:
        """`routes` maps a route to status, best_grade and detail."""
        with self.engine.begin() as c:
            c.execute(text("INSERT INTO applications(app_id, identity) VALUES (:a, :i) "
                           "ON CONFLICT(app_id) DO UPDATE SET identity = :i"),
                      {"a": app_id, "i": json.dumps(identity)})
            c.execute(text("DELETE FROM app_capabilities WHERE app_id = :a"), {"a": app_id})
            for route, r in routes.items():
                c.execute(text(
                    "INSERT INTO app_capabilities(app_id, app_version, route, status, "
                    "best_grade, detail, checked_at) VALUES (:a, :v, :r, :s, :g, :d, NULL)"),
                    {"a": app_id, "v": version, "r": route.value, "s": r["status"],
                     "g": r.get("best_grade"), "d": json.dumps(r.get("detail", {}))})

    def identity(self, app_id: str) -> dict[str, Any] | None:
        with self.engine.begin() as c:
            v = c.execute(text("SELECT identity FROM applications WHERE app_id = :a"),
                          {"a": app_id}).scalar()
        return json.loads(v) if v else None

    def routes(self, app_id: str) -> dict[Route, dict[str, Any]]:
        with self.engine.begin() as c:
            return {Route(r[0]): {"status": r[1], "best_grade": r[2], "detail": json.loads(r[3])}
                    for r in c.execute(text(
                        "SELECT route, status, best_grade, detail FROM app_capabilities "
                        "WHERE app_id = :a"), {"a": app_id})}

    def choose(self, app_id: str, is_write: bool) -> Choice:
        usable = {r: v for r, v in self.routes(app_id).items()
                  if v["status"] == "CONFIRMED" and v["best_grade"] is not None}
        for r in ORDER:
            if r in usable and (not is_write or usable[r]["best_grade"] in GOOD):
                return Choice(r, usable[r]["detail"])
        for r in ORDER:
            if r in usable:
                return Choice(r, usable[r]["detail"], weak=True, reason="NO_GOOD_EVIDENCE")
        return Choice(None, {}, reason="NO_VERIFIABLE_ROUTE")
