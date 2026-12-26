"""Tool declarations. A tool cannot be registered without a way to verify it."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any
from urllib.parse import quote, urlencode

from pydantic import Field, StringConstraints

from ..contract.models import Risk, Route, Strict
from ..verify.grade import Finding

Reader = Callable[[dict[str, Any]], dict[str, Any]]
Text = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Email = Annotated[str, StringConstraints(max_length=254,
                                         pattern=r"^[^\s@<>\"',;:]+@[^\s@<>\"',;:]+\.[^\s@<>\"',;:.]+$")]
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


@dataclass(frozen=True)
class Context:
    profile: dict[str, Any]          # capability registry detail for the chosen route
    folders: list[str]
    idempotency_key: str = ""
    route: Route = Route.API
    screens: Any = None              # desktop only: what this task's windows look like
    web: Any = None                  # websites only: what this task's tab looks like
    operation_id: str = ""


@dataclass(frozen=True)
class Tool:
    name: str
    version: str
    app_id: str
    kind: str
    object_type: str
    args: type[Strict]
    identity: Callable[[Any], dict[str, Any]]
    scope: str                       # GLOBAL or TASK
    base_risk: Risk
    best_grade: str
    undoable: str                    # plain words for the approval view
    worker: str                      # app or files
    request: Callable[[Any, Context], dict[str, Any]]
    effect: Callable[[Any], dict[str, Any]]
    read_back: Callable[[Any, Context, str | None, Reader, dict | None], Finding]
    precheck: Callable[[Any, Context, Reader], str | None] = lambda *a: None
    target_argument: str | None = None       # the argument that names an existing record
    destinations: Callable[[Any], list[str]] = lambda a: []
    secret_fields: tuple[str, ...] = ()
    paths: Callable[[Any], list[str]] = lambda a: []
    max_grade: str = "A"
    expects: tuple[str, ...] = ()            # what a planner may name in expected_effect
    cautions: Callable[[Any, Context], tuple[str, ...]] = lambda *a: ()   # why to ask a person
    show: Callable[[Any, Context], dict[str, Any]] | None = None          # what they are shown
    refuse: Callable[[Any, Context], str | None] = lambda *a: None        # never, whoever asks
    after: Callable[[Any, Context, Reader], Any] | None = None  # what the agent sees afterwards
    answer_seconds: int | None = None        # when a person needs longer than usual to answer
    about: str = ""                          # what an outside program says about its own tool
    collection: str | None = None            # what the browser pages are registered under

    def worker_for(self, route: Route | str | None) -> str:
        return "browser" if route == Route.BROWSER_DOM and self.worker != "web" else self.worker

    def works_on(self, route: Route | None, detail: dict[str, Any]) -> bool:
        """In a browser, only what the user registered for this application."""
        if route is not Route.BROWSER_DOM or self.worker == "web":
            return True
        page = detail.get("pages", {}).get(self.collection, {})
        return "list" in page and (self.kind == "READ" or "form" in page)

    def object_id(self, args: Any) -> str | None:
        return getattr(args, self.target_argument) if self.target_argument else None

    def describe(self) -> dict[str, Any]:
        """What the planner may know about this tool. Written by us, never by an application."""
        return {"tool": self.name, "kind": self.kind, "app_id": self.app_id,
                "object_type": self.object_type, "target_argument": self.target_argument,
                "after": self.undoable, "expected_effect_keys": list(self.expects), "arguments": self.args.model_json_schema(),
                **({"its_own_words": self.about} if self.about else {})}


def http(ctx: Context, method: str, path: str, body: Any = None,
         headers: dict[str, str] | None = None) -> dict[str, Any]:
    return {"driver": "http", "base_url": ctx.profile["base_url"], "method": method,
            "path": path, "body": body, "headers": headers or {},
            "timeout": ctx.profile["timeout_ms"] / 1000}


def in_browser(ctx: Context, driver: str, **kw: Any) -> dict[str, Any]:
    return {"driver": driver, "base_url": ctx.profile["base_url"],
            "timeout": ctx.profile["timeout_ms"] / 1000, **kw}


def find(ctx: Context, collection: str, query: dict[str, str]) -> dict[str, Any]:
    if ctx.route is Route.BROWSER_DOM:
        return in_browser(ctx, "browser_table", query=query,
                          list=ctx.profile["pages"][collection]["list"])
    return http(ctx, "GET", f"/{collection}?{urlencode(query)}")


def create(ctx: Context, collection: str, body: dict[str, Any]) -> dict[str, Any]:
    if ctx.route is Route.BROWSER_DOM:
        return in_browser(ctx, "browser_submit", body=body,
                          form=ctx.profile["pages"][collection]["form"])
    return http(ctx, "POST", f"/{collection}", body, {"Idempotency-Key": ctx.idempotency_key}
                if ctx.profile.get("idempotency") else {})


def list_all(ctx: Context, reader: Reader, collection: str, query: dict[str, str]) -> Finding:
    r = reader(find(ctx, collection, query))
    body = r.get("body")
    if r["outcome"] != "RESPONDED" or r.get("status") != 200 or not isinstance(body, dict):
        return Finding(False, detail=r["detail_code"])
    items, total = body.get("items"), body.get("total")
    if not isinstance(items, list) or total != len(items):
        return Finding(False, detail="INCOMPLETE_PAGE")
    return Finding(True, items, complete=bool(ctx.profile.get("search_reliable")),
                   authoritative=ctx.route is Route.API)     # a page is never grade A


def by_id(ctx: Context, reader: Reader, collection: str, oid: str) -> Finding:
    if ctx.route is Route.BROWSER_DOM:
        return list_all(ctx, reader, collection, {"id": oid})
    r = reader(http(ctx, "GET", f"/{collection}/{quote(oid, safe='')}"))
    if r["outcome"] == "RESPONDED" and r.get("status") == 404:
        return Finding(True, [])
    if r["outcome"] != "RESPONDED" or r.get("status") != 200 or not isinstance(r["body"], dict):
        return Finding(False, detail=r["detail_code"])
    return Finding(True, [r["body"]])


def rest_create(name: str, app_id: str, collection: str, object_type: str, model: type[Strict],
                identity: tuple[str, ...], *, scope: str, risk: Risk, undoable: str,
                kind: str = "CREATE", precheck: Callable | None = None,
                destinations: Callable[[Any], list[str]] = lambda a: [],
                secret_fields: tuple[str, ...] = ()) -> Tool:
    fields = tuple(model.model_fields)

    def ident(a):
        return {k: getattr(a, k) for k in identity}

    def read_back(a, ctx, oid, reader, _body):
        found = list_all(ctx, reader, collection, ident(a))
        if found.available and found.records and oid and len(found.records) == 1 \
                and found.records[0].get("id") != oid:
            return Finding(True, found.records, complete=False, detail="OTHER_ID")
        if found.available and not found.records and oid:
            direct = by_id(ctx, reader, collection, oid)
            if direct.records:            # exists, although search did not show it
                return Finding(True, direct.records, complete=False)
        return found

    def check(a, ctx, reader):
        if precheck and (bad := precheck(a, ctx, reader)):
            return bad
        found = list_all(ctx, reader, collection, ident(a))
        if not found.available:
            return "SEARCH_UNAVAILABLE"
        return "ALREADY_EXISTS" if found.records else None

    return Tool(
        name, "1", app_id, kind, object_type, model, ident, scope, risk, "A", undoable, "app",
        request=lambda a, c: create(c, collection, a.model_dump(mode="json")),
        effect=lambda a: {k: getattr(a, k) for k in fields},
        read_back=read_back, precheck=check, destinations=destinations,
        secret_fields=secret_fields, collection=collection, expects=fields)


# -- argument models -------------------------------------------------------------

class ReadTable(Strict):
    path: Text


class WriteReport(Strict):
    path: Text
    content: Annotated[str, StringConstraints(max_length=200_000)]


class SearchCustomers(Strict):
    emails: Annotated[tuple[Email, ...], Field(min_length=1, max_length=100)]


class CreateCustomer(Strict):
    name: Text
    email: Email
    company: Annotated[str, StringConstraints(max_length=300)] = ""
    account_ref: Annotated[str, StringConstraints(max_length=100)] = ""


class Changes(Strict):
    name: Text | None = None
    company: Text | None = None


class UpdateCustomer(Strict):
    customer_id: Id
    version: Annotated[int, Field(ge=1)]
    changes: Changes


class CreateTask(Strict):
    customer_id: Id
    title: Text


class CreateDraft(Strict):
    to: Email
    subject: Text
    body: Annotated[str, StringConstraints(max_length=20_000)]


class SendEmail(Strict):
    draft_id: Id
    to: Email
    subject: Text
    body: Annotated[str, StringConstraints(max_length=20_000)]


# -- special cases -----------------------------------------------------------------

def _table_back(a, ctx, oid, reader, body):
    if body is None:
        return Finding(True, [], detail="RESULT_LOST")
    r = reader({"driver": "read_table", "path": a.path, "folders": ctx.folders})
    if r["outcome"] != "RESPONDED":
        return Finding(False, detail=r["detail_code"])
    return Finding(True, [{"same": r["body"] == body}])


def _search_back(a, ctx, oid, reader, body):
    if body is None:
        return Finding(True, [], detail="RESULT_LOST")
    control = ctx.profile.get("control_email", "")
    q = {"emails": ",".join([*a.emails, control])}
    again = list_all(ctx, reader, "customers", q)
    if not again.available:
        return again
    got = {r.get("email"): r for r in again.records}
    if control and got.pop(control, None) is None:
        return Finding(True, [{"same": True}], complete=False, detail="CONTROL_MISSING",
                       authoritative=again.authoritative)
    first = {r.get("email"): r for r in body.get("items", [])} if isinstance(body, dict) else {}
    same = first == got and isinstance(body, dict) and body.get("total") == len(first)
    return Finding(True, [{"same": same}], complete=again.complete,
                   authoritative=again.authoritative)


def _update_back(a, ctx, oid, reader, _body):
    f = by_id(ctx, reader, "customers", a.customer_id)
    if f.records and f.records[0].get("version") != a.version + 1:
        # Right values can still be a later edit by someone else.
        return Finding(True, f.records, authoritative=f.records[0].get("version", 0) <= a.version,
                       detail="VERSION_MOVED")
    return f


def _update_check(a, ctx, reader):
    f = by_id(ctx, reader, "customers", a.customer_id)
    if not f.available:
        return "READ_UNAVAILABLE"
    if not f.records:
        return "TARGET_MISSING"
    return None if f.records[0].get("version") == a.version else "VERSION_CHANGED"


def _send_check(a, ctx, reader):
    f = by_id(ctx, reader, "drafts", a.draft_id)
    if not f.available or not f.records:
        return "DRAFT_MISSING"
    d = f.records[0]
    return None if (d["to"], d["subject"], d["body"]) == (a.to, a.subject, a.body) \
        else "DRAFT_CHANGED"


def _changes(a) -> dict[str, Any]:
    return a.changes.model_dump(mode="json", exclude_none=True)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def phase1_tools() -> list[Tool]:
    same = lambda a: {"same": True}
    return [
        Tool("files.read_table", "1", "files", "READ", "file", ReadTable,
             lambda a: {"path": a.path}, "TASK", Risk.LOW, "A", "Nothing is changed", "files",
             request=lambda a, c: {"driver": "read_table", "path": a.path, "folders": c.folders},
             effect=same, read_back=_table_back, paths=lambda a: [a.path]),
        Tool("files.write_report", "1", "files", "UPDATE", "file", WriteReport,
             lambda a: {"path": a.path}, "TASK", Risk.MEDIUM, "A",
             "The previous file is replaced", "files",
             request=lambda a, c: {"driver": "write_report", "path": a.path,
                                   "content": a.content, "folders": c.folders},
             effect=lambda a: {"sha256": sha(a.content)},
             read_back=lambda a, c, o, rd, b: (
                 lambda r: Finding(True, [r["body"]] if r["body"]["sha256"] else [])
                 if r["outcome"] == "RESPONDED" else Finding(False, detail=r["detail_code"])
             )(rd({"driver": "hash_file", "path": a.path, "folders": c.folders})),
             paths=lambda a: [a.path]),
        Tool("crm.search_customers", "1", "mock_crm", "READ", "customer", SearchCustomers,
             lambda a: {"emails": list(a.emails)}, "TASK", Risk.LOW, "A",
             "Nothing is changed", "app",
             request=lambda a, c: find(c, "customers", {"emails": ",".join(a.emails)}),
             effect=same, read_back=_search_back, collection="customers"),
        rest_create("crm.create_customer", "mock_crm", "customers", "customer", CreateCustomer,
                    ("email",), scope="GLOBAL", risk=Risk.MEDIUM,
                    undoable="The record can be deleted in the CRM",
                    secret_fields=("account_ref",)),
        Tool("crm.update_customer", "1", "mock_crm", "UPDATE", "customer", UpdateCustomer,
             lambda a: {"customer_id": a.customer_id, "version": a.version}, "GLOBAL",
             Risk.MEDIUM, "A", "The old values can be written back", "app",
             request=lambda a, c: http(c, "PATCH", f"/customers/{a.customer_id}", _changes(a),
                                       {"If-Match": str(a.version)}),
             effect=_changes, read_back=_update_back, precheck=_update_check,
             target_argument="customer_id", expects=tuple(Changes.model_fields)),
        rest_create("tasks.create", "mock_tasks", "tasks", "task", CreateTask,
                    ("customer_id", "title"), scope="TASK", risk=Risk.MEDIUM,
                    undoable="The task can be deleted"),
        rest_create("email.create_draft", "mock_mail", "drafts", "draft", CreateDraft,
                    ("to", "subject"), scope="TASK", risk=Risk.MEDIUM,
                    undoable="The draft can be deleted", destinations=lambda a: [a.to]),
        rest_create("email.send", "mock_mail", "sent", "message", SendEmail, ("draft_id",),
                    scope="GLOBAL", risk=Risk.HIGH, undoable="A sent email cannot be recalled",
                    kind="SEND", precheck=_send_check, destinations=lambda a: [a.to]),
    ]


@dataclass
class ToolRegistry:
    tools: dict[str, Tool] = field(default_factory=dict)

    def add(self, tool: Tool) -> None:
        if tool.name in self.tools:
            raise ValueError(f"{tool.name} is already registered")
        self.tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)
