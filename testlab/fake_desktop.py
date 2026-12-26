"""An invented desktop for tests without Windows. One notepad-like and one calculator-like window."""

ROLE_TEXT = "Text"


class FakeDesktop:
    def __init__(self, lies=False, blocked="", extra=()):
        self.lies, self.blocked, self.extra = lies, blocked, list(extra)
        self.app, self.text, self.shown, self.pressed = None, "", "0", []
        self.alive = True

    def attach(self, core):
        real = core.pool.call
        core.pool.call = lambda kind, req, timeout: self.call(kind, req) \
            if kind.endswith("-desktop") else real(kind, req, timeout)

    def elements(self):
        base = [("Edit", "Text Editor", self.text, [])] if self.app == "notepad.exe" else [
            ("Text", "Result", self.shown, []), ("Button", "7", "", []), ("Button", "Add", "", [])]
        return [{"n": i + 1, "id": [42, i], "role": r, "name": n, "auto": "", "value": v,
                 "state": list(s), "rect": [0, i * 20, 100, 20]}
                for i, (r, n, v, s) in enumerate([*base, *self.extra])]

    def call(self, kind, req):
        ok = {"outcome": "RESPONDED", "detail_code": "OK"}
        what = req["driver"].removeprefix("desktop_")
        if what == "screen":
            if not self.alive:
                return {"outcome": "UNKNOWN", "detail_code": "WINDOW_IS_GONE"}
            return {**ok, "body": {"title": "Window", "program": self.app,
                                   "elements": self.elements()}}
        if what == "exists":
            return {**ok, "body": {"exists": self.alive}}
        assert kind == "act-desktop"
        if self.blocked and what != "open":
            return {"outcome": "NOT_SENT", "detail_code": self.blocked}
        self.pressed.append((what, req.get("name") or req.get("text") or req.get("keys")))
        if self.lies and what != "open":
            return {**ok, "body": {"sent": True}}
        if what == "open":
            self.app = req["programs"][0]
            return {**ok, "body": {"hwnd": 1, "pid": 2}}
        if what == "click":
            if req["name"] == "7":
                self.shown = self.shown.lstrip("0") + "7"
            if req["name"] == "Close":
                self.alive = False
        if what == "type":
            self.text = req["text"] if req["replace"] else self.text + req["text"]
        if what == "press":
            self.shown = str(sum(int(k) for k in req["keys"] if k.isdigit()))
        return {**ok, "body": {"sent": True}}
