"""Register the mock applications as a user would approve real ones. Holds no truth path."""

from deskpilot.core.contract.models import Route

CONTROL = "control@example.com"


def register(core, base: str, mode: str, timeout_ms: int = 150, settle_ms: int = 450) -> None:
    instance = base.rsplit("/", 1)[1]
    core.registry.register("files", {"kind": "local"}, "1", {
        Route.API: {"status": "CONFIRMED", "best_grade": "A", "detail": {"timeout_ms": 5000}}})
    for part, app in (("crm", "mock_crm"), ("tasks", "mock_tasks"), ("mail", "mock_mail")):
        core.registry.register(app, {"app": app, "instance": instance}, "1", {
            Route.API: {"status": "CONFIRMED", "best_grade": "A", "detail": {
                "base_url": f"{base}/{part}", "timeout_ms": timeout_ms, "settle_ms": settle_ms,
                "idempotency": mode == "M1", "search_reliable": mode != "M4",
                "control_email": CONTROL if app == "mock_crm" else ""}}})


def register_web(core, base: str, search_reliable: bool = True) -> None:
    """The CRM without its API: only its web pages, described as a user would approve them."""
    from testlab.mock_apps import COLUMNS, LABELS
    core.registry.register("mock_crm", {"app": "mock_web_crm", "instance": base.rsplit("/", 1)[1]},
                           "1", {Route.BROWSER_DOM: {
        "status": "CONFIRMED", "best_grade": "B", "detail": {
            "base_url": f"{base}/web", "home": "/home", "timeout_ms": 8000, "settle_ms": 450,
            "search_reliable": search_reliable, "control_email": CONTROL,
            "pages": {"customers": {
                "form": {"path": "/customers/new", "labels": LABELS, "button": "Save customer"},
                "list": {"path": "/customers", "table": "Customers", "columns": COLUMNS,
                         "total": "Number of customers"}}}}}})


def register_desktop(core) -> None:
    from deskpilot.core.broker import desktop
    desktop.register(core.registry)
