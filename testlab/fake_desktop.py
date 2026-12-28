"""An invented desktop for tests without Windows: a notepad-like and a calculator-like window."""

from PIL import Image, ImageDraw

WHITE, SECRET = "#ffffff", "#ff0000"               # how the invented window looks in a film


class FakeDesktop:
    def __init__(self, lies=False, blocked="", extra=(), files=False):
        self.meanwhile = ""                        # what someone else changes then
        self.hand, self.focus = 0, None            # which element has the keyboard
        self.lies, self.blocked, self.extra = lies, blocked, list(extra)
        self.app, self.text, self.shown, self.pressed = None, "", "0", []
        self.alive, self.title = True, "Window"
        self.files = files                         # shows a file name, and a star if not saved
        self.does = {}                             # name of a button: what a click on it does
        self.unlisted = []
        self.drafts = []                           # the texts of its other tabs
        self.slow = 0                              # how many readings show no text field yet
        self.front = None                          # a window that DeskPilot did not open
        self.film, self.film_calls, self.film_fails = None, [], ""

    def attach(self, core):
        real = core.pool.call

        def call(kind, req, timeout):
            if kind == "read-film":
                return self.filming(req)
            return self.call(kind, req) if kind.endswith("-desktop") else real(kind, req, timeout)
        core.pool.call = call

    # -- the film, with a red place wherever the invented window has something -------------

    def picture(self, req):
        es = self.elements()
        page = Image.new("RGB", (100, 20 * len(es) + 40), WHITE)
        for e in es:
            x, y, w, h = e["rect"]
            ImageDraw.Draw(page).rectangle((x, y, x + w - 1, y + h - 1), fill=SECRET)
        return [((0, 0), page)]

    def filming(self, req):
        from deskpilot.workers.film import Film
        self.film_calls.append(req)
        if self.film_fails:
            return {"outcome": "UNKNOWN", "detail_code": self.film_fails}
        self.film = self.film or Film(grab=self.picture)
        return getattr(self.film, req["driver"].removeprefix("film_"))(req)

    # -- a window of the person ----------------------------------------------------------

    def in_front(self, what, req):
        ok, f = {"outcome": "RESPONDED", "detail_code": "OK"}, self.front
        if what == "front":
            if not f or req["programs"] and f["program"] not in req["programs"]:
                return {"outcome": "UNKNOWN", "detail_code": "NO_WINDOW"}
            return {**ok, "body": {
                "hwnd": 9, "pid": 8, "reader": "r", "area": [0, 0, 1000, 800], "bars": [],
                "tabs": [[str(i), i == f.get("on", 0)] for i in range(f.get("tabs", 1))],
                "marks": [[str(i), 100 * i - f["at"]] for i in range(5)] if req["marks"] else [],
                **{k: f[k] for k in ("program", "title", "state", "rect")},
                "has_word": bool(req["word"]) and req["word"] in f["title"]}}
        self.pressed.append((what, {k: v for k, v in req.items() if k in (
            "notches", "do", "url", "start")}))
        if self.lies:
            return {**ok, "body": {"sent": True}}
        if what == "scroll":
            f["at"] -= 50 * req["notches"]
        if what == "tab":
            f["title"], f["tabs"], f["on"] = "New Tab", f.get("tabs", 1) + 1, f.get("tabs", 1)
        if what == "site":
            f["title"], f["tabs"], f["on"] = "YouTube", f.get("tabs", 1) + 1, f.get("tabs", 1)
        if what == "open":
            f["program"] = req["programs"][0]
            return {**ok, "body": {"hwnd": 9, "pid": 8}}
        if what == "place":
            f["state"] = {"minimize": "minimized", "maximize": "maximized"}.get(req["do"], "normal")
            if req["do"] in ("left", "right"):
                f["rect"] = [500 if req["do"] == "right" else 0, 0, 500, 800]
        return {**ok, "body": {"sent": True}}

    # -- the applications -----------------------------------------------------------------

    def elements(self):
        base = [("Edit", "Text Editor", self.text, [])] if self.app == "notepad.exe" else [
            ("Text", "Result", self.shown, []), ("Button", "7", "", []), ("Button", "Add", "", [])]
        if self.slow:
            self.slow, base = self.slow - 1, [("Button", "File", "", [])]
        return [{"n": i + 1, "id": [42, i], "role": r, "name": n, "auto": "", "value": v,
                 "state": [*s, *["focused"] * (i == self.focus)], "rect": [0, i * 20, 100, 20]}
                for i, (r, n, v, s) in enumerate([*base, *self.extra])]

    def call(self, kind, req):
        ok = {"outcome": "RESPONDED", "detail_code": "OK"}
        what = req["driver"].removeprefix("desktop_")
        if what in ("front", "scroll", "place", "tab", "site") or what == "open" and self.front:
            return self.in_front(what, req)
        if what == "screen":
            if not self.alive:
                return {"outcome": "UNKNOWN", "detail_code": "WINDOW_IS_GONE"}
            return {**ok, "body": {"title": self.title, "program": self.app,
                                   "elements": self.elements(), "unlisted": self.unlisted}}
        if what == "exists":
            return {**ok, "body": {"exists": self.alive}}
        assert kind == "act-desktop"
        if self.hand and what != "open":           # the person's hand is on the mouse, this often
            self.hand -= 1
            self.shown += self.meanwhile
            return {"outcome": "NOT_SENT", "detail_code": "USER_MOVED_THE_MOUSE"}
        if self.blocked and what != "open":
            return {"outcome": "NOT_SENT", "detail_code": self.blocked}
        self.pressed.append((what, req.get("name") or req.get("text") or req.get("keys")))
        if self.lies and what != "open":
            return {**ok, "body": {"sent": True}}
        if what == "open":
            self.app, self.alive = req["programs"][0], True
            if "calc" in self.app:
                self.shown = "0"
            if self.files:
                self.title = req["path"].replace("\\", "/").rsplit("/", 1)[-1] or "Untitled"
            return {**ok, "body": {"hwnd": 1, "pid": 2}}
        if what == "click":
            if req["name"] == "7":
                self.shown = self.shown.lstrip("0") + "7"
            if req["name"] == "Close":
                self.alive = False
            self.does.get(req["name"], lambda: None)()
        if what == "type":
            self.text = req["text"] if req["replace"] else self.text + req["text"]
            if self.files:
                self.title = "*" + self.title.lstrip("*")
        if what == "press":
            if "Ctrl+N" in req["keys"]:            # the newer Notepad: another tab
                self.drafts.append(self.text)
                self.text = ""
            elif "Ctrl+S" in req["keys"]:
                self.title = self.title.lstrip("*")
            else:
                self.shown = str(sum(int(k) for k in req["keys"] if k.isdigit()))
        return {**ok, "body": {"sent": True}}
