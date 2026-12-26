"""Browser driver through Playwright. It follows a fixed form description from the capability
registry. It never runs code from a model or a page, and it guesses nothing: a label or button
that is missing, doubled or covered means nothing is sent.
"""

import os
import sys
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode, urlsplit

MAX_ROWS = 1000


def done(outcome: str, code: str, **kw: Any) -> dict[str, Any]:
    return {"outcome": outcome, "detail_code": code, **kw}


class NotFound(Exception):
    """The page is not what was registered. Raised only before anything is sent."""


class Browser:
    """One browser for one worker, and a new session for every request."""

    def __init__(self) -> None:
        self._play = self._browser = None

    def _start(self):
        if self._browser is None or not self._browser.is_connected():
            from playwright.sync_api import Error, sync_playwright
            if self._play is None:
                self._play = sync_playwright().start()
            # Edge is part of Windows, so nothing has to be downloaded. Playwright controls it
            # through a pipe, not an open port.
            path = os.environ.get("DESKPILOT_BROWSER")
            how = {"channel": "msedge"} if sys.platform == "win32" and not path else \
                {"executable_path": path} if path else {}
            try:
                self._browser = self._play.chromium.launch(
                    headless=True, chromium_sandbox=sys.platform == "win32", **how)
            except Error as exc:                 # no page is open yet, so this holds no content
                print("browser did not start:", str(exc)[:1500], file=sys.stderr, flush=True)
                raise
        return self._browser

    def _open(self, req: dict[str, Any], path: str):
        base = urlsplit(req["base_url"])
        home = (base.scheme, base.netloc)
        state = {"may_send": False, "blocked": 0}
        ctx = self._start().new_context(accept_downloads=False, service_workers="block")
        ctx.set_default_timeout(req["timeout"] * 1000)

        def guard(route):
            r = route.request
            u = urlsplit(r.url)
            if (u.scheme, u.netloc) != home or (r.method != "GET" and not state["may_send"]):
                state["blocked"] += 1           # another site, or a page acting by itself
                route.abort()
            else:
                route.continue_()
        ctx.route("**/*", guard)
        ctx.route_web_socket("**/*", lambda ws: ws.close())
        page = ctx.new_page()
        r = page.goto(req["base_url"] + path, wait_until="load")
        if r is None or r.status != 200:
            raise NotFound("PAGE_NOT_AVAILABLE")
        return ctx, page, state

    @staticmethod
    def _one(locator, code: str):
        if locator.count() != 1 or not locator.is_visible():
            raise NotFound(code)
        return locator

    def submit(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        """Fill one form and press its button once."""
        from playwright.sync_api import Error, TimeoutError
        form, ctx, sent = req["form"], None, False
        try:
            ctx, page, state = self._open(req, form["path"])
            filled = []
            for name, value in req["body"].items():
                box = self._one(page.get_by_label(form["labels"][name], exact=True),
                                "FIELD_NOT_FOUND")
                box.fill(value)
                filled.append((box, value))
            button = self._one(page.get_by_role("button", name=form["button"], exact=True),
                               "BUTTON_NOT_FOUND")
            button.click(trial=True)             # fails if a pop-up covers it
            if any(box.input_value() != value for box, value in filled):
                raise NotFound("FIELD_CHANGED")
            if not may_send():
                return done("NOT_SENT", "STOPPED")
            state["may_send"] = sent = True
            with page.expect_response(lambda r: r.request.method != "GET") as answer:
                button.click(no_wait_after=True)
            status = answer.value.status
            return done("RESPONDED", f"HTTP_{status}", status=200 if status < 400 else status)
        except NotFound as exc:
            return done("NOT_SENT", str(exc))
        except TimeoutError:
            return done("UNKNOWN" if sent else "NOT_SENT", "TIMEOUT")
        except Error:
            return done("UNKNOWN" if sent else "NOT_SENT", "BROWSER_ERROR")
        finally:
            self._close(ctx)

    def table(self, req: dict[str, Any]) -> dict[str, Any]:
        """Load the list page in a new session and read its table by its headings."""
        from playwright.sync_api import Error
        listing, ctx = req["list"], None
        try:
            query = urlencode(req["query"])
            ctx, page, _ = self._open(req, f"{listing['path']}?{query}")
            table = self._one(page.get_by_role("table", name=listing["table"], exact=True),
                              "TABLE_NOT_FOUND")
            heads = [h.strip() for h in table.get_by_role("columnheader").all_inner_texts()]
            wanted = listing["columns"]
            if any(heads.count(h) != 1 for h in wanted.values()):
                raise NotFound("COLUMN_NOT_FOUND")
            rows = table.locator("tbody").get_by_role("row")
            if rows.count() > MAX_ROWS:
                raise NotFound("TOO_MANY_ROWS")
            items = []
            for row in rows.all():
                cells = [c.strip() for c in row.get_by_role("cell").all_inner_texts()]
                if len(cells) != len(heads):
                    raise NotFound("TABLE_SHAPE")
                items.append({k: cells[heads.index(h)] for k, h in wanted.items()})
            total = self._one(page.get_by_label(listing["total"], exact=True),
                              "TOTAL_NOT_FOUND").inner_text().strip()
            if not total.isdecimal():
                raise NotFound("TOTAL_NOT_FOUND")
            return done("RESPONDED", "OK", status=200, body={"items": items, "total": int(total)})
        except NotFound as exc:
            return done("UNKNOWN", str(exc))
        except Error:                            # also a time limit
            return done("UNKNOWN", "BROWSER_ERROR")
        finally:
            self._close(ctx)

    def about(self, req: dict[str, Any]) -> dict[str, Any]:
        """The application's own name, from the page head."""
        from playwright.sync_api import Error
        ctx = None
        try:
            ctx, page, _ = self._open(req, req["path"])
            get = lambda n: page.locator(f'meta[name="{n}"]').get_attribute("content")
            return done("RESPONDED", "OK", status=200, body={
                "app": get("application-name"), "instance": get("application-instance")})
        except (NotFound, Error):
            return done("UNKNOWN", "PAGE_NOT_AVAILABLE")
        finally:
            self._close(ctx)

    @staticmethod
    def _close(ctx) -> None:
        from playwright.sync_api import Error
        if ctx is not None:
            try:
                ctx.close()
            except Error:
                pass
