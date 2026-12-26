"""Parts of a page that sit in a frame: the driver on a real Chrome, then the rules without one."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from deskpilot.core.broker import web
from deskpilot.workers import web as W
from testlab.chrome import OTHER, Chrome, program
from testlab.fake_web import HOST, FakeWeb, el
from tests.test_27_web_driver import Site, chrome, drivers  # noqa: F401
from tests.test_28_web_rules import Tab, on, sent

needs_chrome = pytest.mark.skipif(program() is None, reason="NOT TESTED: no Chrome here")
BUTTON = "<button onclick=\"this.textContent='Pressed {0}'\">{0}</button>"


@pytest.fixture
def pages():
    """Invented pages. HOME is the site of the page, AWAY another one on the same server."""
    shown = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 1                              # Chrome also opens connections that it never uses

        def do_GET(self):
            path = self.path.split("?")[0]
            self.send_response(200 if path in shown else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(shown.get(path, "").replace("AWAY", away).replace(
                "HOME", home).encode())

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    home, away = (f"http://{h}:{server.server_port}" for h in ("127.0.0.1", OTHER))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield lambda **html: (shown.update({f"/{k}": v for k, v in html.items()}), home)[1]
    server.shutdown()
    server.server_close()


@pytest.fixture
def site(lab, chrome, drivers, tmp_path):  # noqa: F811
    return lambda **tricks: Site(lab, chrome, drivers, tmp_path, tricks)


@pytest.fixture
def at(site, pages):
    def go(**html):
        s = site()
        s.open(pages(**html) + "/top")
        return s
    return go


@pytest.fixture
def asked(monkeypatch):
    """Everything that is said to the browser."""
    out, real = [], W.Browser.send
    monkeypatch.setattr(W.Browser, "send", lambda b, m, p, x: (
        out.append((m, p)), real(b, m, p, x))[1])
    return out


def refused(s, *a, **kw):
    r = s.do(*a, **kw)
    assert r["outcome"] == "NOT_SENT", r
    return r["detail_code"]


# -- the driver ----------------------------------------------------------------------------

@needs_chrome
def test_a_seat_is_chosen_in_the_plan_of_another_site(site):
    s = site(seat_frame=True)
    s.open("seats")
    names = [e["name"] for e in s.s["elements"]]
    assert names.index("Scroll in the plan to see all seats.") < names.index("Seat 12A") \
        < names.index("Go on with this seat")
    assert {e["name"]: e.get("within") for e in s.s["elements"]}["Seat 12B"] == [f"http://{OTHER}"]
    assert s.find("Go on with this seat").get("within") is None
    s.well("type", "Note", text="near the रोड", replace=True)
    s.well("choose", "Deck", option="Upper")
    assert s.find("Note")["value"] == "near the रोड" and s.find("Deck")["value"] == "Upper"
    s.well("click", "Seat 12B")
    assert "Seat 12B is yours" in s.text() and not s.s["cut"]
    [seat] = s.truth("SEAT")
    assert (seat["seat"], seat["note"], seat["host"]) == ("12B", "near the रोड", OTHER)
    s.well("click", "Go on with this seat")
    assert s.find("Mobile number")


@needs_chrome
def test_frames_in_frames_are_clicked_in_the_right_place(at):
    down = "<div style='height:900px;width:900px'>.</div>"
    s = at(top=f"""{down}<iframe src='AWAY/one' width=400 height=200 style='margin:30px;border:9px
solid;padding:11px'></iframe><iframe width=300 height=100 srcdoc="{down}{BUTTON.format('Written')
.replace('"', '&quot;')}"></iframe><iframe src='/same' width=300 height=100></iframe>{down}""",
           one=f"{down}{BUTTON.format('One')}<iframe src='HOME/two' width=300 height=90></iframe>"
               f"<iframe src='AWAY/same' width=300 height=90></iframe>",
           two=down + BUTTON.format("Two"), same=down + BUTTON.format("Same"))
    away, home = f"http://{OTHER}", "http://127.0.0.1"
    want = [("One", [away]), ("Two", [away, home]), ("Same", [away, away]), ("Written", [home]),
            ("Same", [home])]
    buttons = lambda: [e for e in s.s["elements"] if e["role"] == "button"]
    assert [(e["name"], e["within"]) for e in buttons()] == want
    assert len({e["id"] for e in s.s["elements"]}) == len(s.s["elements"])
    for i in (4, 1, 0, 3, 2):                              # up and down the page
        s.well("click", buttons()[i])
        assert buttons()[i]["name"].startswith("Pressed")
    assert [e["name"] for e in buttons()] == [f"Pressed {n}" for n, _ in want]


@needs_chrome
@pytest.mark.parametrize("style, why", [
    ("transform:scale(.7)", "PLACE_NOT_CERTAIN"), ("transform:rotate(180deg)", "PLACE_NOT_CERTAIN"),
    ("pointer-events:none", "COVERED")])
def test_no_click_where_the_place_is_not_certain(at, style, why):
    s = at(top=f"<iframe src='AWAY/in' style='{style}'></iframe>", **{"in": BUTTON.format("Seat")})
    assert refused(s, "click", "Seat") == why
    assert s.look() and s.find("Seat")


@needs_chrome
def test_a_frame_covered_by_the_page_is_not_clicked(at):
    s = at(top="<iframe src='AWAY/in'></iframe><div style='position:fixed;inset:0;background:#fff'>"
               "Our app!</div>", **{"in": BUTTON.format("Seat") + "<input aria-label=Note>"})
    assert refused(s, "click", "Seat") == "COVERED"
    assert refused(s, "type", "Note", text="x", replace=True) == "COVERED"


@needs_chrome
def test_a_frame_with_another_page_in_it_is_not_used(at):
    s = at(top="<iframe id=f src='AWAY/in'></iframe>"
               "<button onclick=\"f.src='AWAY/in?2'\">Next</button>",
           **{"in": BUTTON.format("Seat")})
    old, seat = s.s, s.find("Seat")
    s.well("click", "Next")
    new = s.s
    assert s.find("Seat")["id"] != seat["id"] and new["loader"] == old["loader"]
    assert refused(s, "click", seat) == "PAGE_CHANGED"
    owner, frame, loader = seat["id"].split("/")[0].split(":")
    assert refused(s, "click", {**seat, "id": f"{owner}:{s.tab}:{loader}/5"}) == "ELEMENT_IS_GONE"
    s.well("click", "Seat")


@needs_chrome
def test_captcha_and_payment_frames_are_never_entered(at, asked, monkeypatch):
    s = at(top="<iframe src='AWAY/in'></iframe><iframe src='/in'></iframe>",
           **{"in": BUTTON.format("Seat")})
    away, _ = [e for e in s.s["elements"] if e["name"] == "Seat"]
    monkeypatch.setattr(W, "PAYMENT_HOSTS", (OTHER,))
    assert refused(s, "click", away) == "NOT_IN_THIS_FRAME"
    for w in (s.act, s.read):
        w._leave()
    asked.clear()
    for kind in ("PAYMENT", "CAPTCHA"):
        monkeypatch.setattr(W, "PAYMENT_HOSTS", ())
        monkeypatch.setattr(W, f"{kind}_HOSTS", (OTHER,))
        s.look()
        assert [f["kind"] for f in s.s["frames"]] == [kind, ""]
        assert [e["within"] for e in s.s["elements"]] == [["http://127.0.0.1"]]
        assert refused(s, "click", away) == "NOT_IN_THIS_FRAME"
    assert {p["targetId"] for m, p in asked if m == "Target.attachToTarget"} == {s.tab}
    # Also when the page hides behind its own address, or says that nothing is shown.
    s = at(top="<iframe src='/go'></iframe><iframe src='AWAY/in?size=invisible'></iframe>",
           go="<script>location='AWAY/in'</script>")
    assert [f["kind"] for f in s.s["frames"]] == ["CAPTCHA", ""] and not s.s["elements"]


@needs_chrome
def test_fields_that_are_the_persons_in_a_frame(at):
    s = at(top="<iframe src='AWAY/in' height=300></iframe><button>Next</button>", **{"in": """
<label>Password <input type=password value=hunter2x></label><label>OTP <input></label>
<label>City <input></label>"""})
    assert [(e["kind"], e["value"], e.get("length")) for e in s.s["elements"]
            if e["role"] == "textbox"] == [("PASSWORD", "", 8), ("CODE", "", 0), ("", "", None)]
    assert refused(s, "type", "Password", text="x", replace=True) == "PASSWORD_FIELD"
    assert refused(s, "type", "OTP", text="1", replace=True) == "CODE_FIELD"
    assert refused(s, "code", "City", code="482913") == "NOT_A_FIELD"
    s.well("code", "OTP", code="482913")
    assert s.find("OTP")["length"] == 6 and s.find("City")["value"] == ""
    assert not any("482913" in b or "hunter2x" in b for b in s.bodies)
    assert [f["kind"] for f in s.s["frames"]] == [""]
    s = at(top="<iframe src='AWAY/card'></iframe>",
           card="<input autocomplete=cc-number value=4111>")
    assert [f["kind"] for f in s.s["frames"]] == ["PAYMENT"] and "4111" not in s.bodies[-1]


@needs_chrome
@pytest.mark.parametrize("html", [
    "<label>Security code <input name=cvc></label>", "<label>CVV <input type=password></label>",
    "<p>Card ending 4242</p><label>Security code <input></label>"])
@pytest.mark.parametrize("height", [90, 19.2])
def test_the_code_of_a_card_in_a_frame_of_another_site(at, html, height):
    s = at(top=f"<iframe src='AWAY/in' style='border:0;height:{height}px'></iframe>",
           **{"in": f"<body style='margin:0'>{html}"})
    assert "PAYMENT" in [f["kind"] for f in s.s["frames"]]
    assert [e["kind"] for e in s.s["elements"] if e["role"] == "textbox"] == ["CARD"]


@needs_chrome
def test_the_page_around_a_frame_speaks_of_cards(at):
    code = "<label>Security code <input></label>"
    s = at(top="<p>Your card ending 4242</p><iframe src='AWAY/in'></iframe>", **{"in": code})
    assert "PAYMENT" in [f["kind"] for f in s.s["frames"]]
    s = at(top="<p>Sign in</p><iframe src='AWAY/in'></iframe>", **{"in": code})
    assert [f["kind"] for f in s.s["frames"]] == [""] and s.find("Security code")["kind"] == "CODE"


@needs_chrome
def test_the_face_of_a_button_in_a_frame(at):
    s = at(top="<iframe src='AWAY/in'></iframe>",
           **{"in": "<input type=submit value='Pay now' aria-label=Continue>"})
    assert s.find("Continue")["text"] == "Pay now" and web.final(s.find("Continue"))


@needs_chrome
def test_letters_never_leave_the_frame(at):
    s = at(top="""<iframe src='AWAY/away'></iframe><iframe src='/near'></iframe>
<label>Mine <input id=o></label><script>onmessage = () => o.focus()</script>""",
           away="<label>Away <input oninput=\"parent.postMessage(1, '*')\"></label>",
           near="<label>Near "
                "<input oninput=\"parent.document.getElementById('o').focus()\"></label>")
    for name in ("Away", "Near"):
        r = s.do("type", name, text="abcdefghijklmnopqrstuvwxyz", replace=True)
        assert (r["outcome"], r["detail_code"]) == ("UNKNOWN", "FOCUS_LOST")
        s.look()
        assert s.find("Mine")["value"] == "" and 0 < len(s.find(name)["value"]) < 26
    s.open(s.s["url"], s.tab)
    left = iter([True] * 6)
    r = s.do("click", "Mine", may=lambda: False)
    assert r["detail_code"] == "STOPPED"
    s = at(top="<iframe src='AWAY/plain'></iframe>", plain="<label>Plain <input></label>")
    r = s.do("type", "Plain", may=lambda: next(left, False), text="abcdefghij", replace=True)
    assert (r["outcome"], r["detail_code"]) == ("UNKNOWN", "STOPPED")
    assert s.look() and 0 < len(s.find("Plain")["value"]) < 6


@needs_chrome
def test_a_frame_that_hangs_does_not_stop_the_page(lab, pages, tmp_path):
    """In a Chrome of its own: tabs share the process that hangs."""
    c, pair = Chrome(tmp_path / "chrome"), (W.Web(True), W.Web(False))
    try:
        hangs(Site(lab, c, pair, tmp_path, {}), pages)
    finally:
        for w in pair:
            w._leave()
        c.close()


def hangs(s, pages):
    s.open(pages(top="<iframe src='AWAY/hang'></iframe>" + BUTTON.format("Go"), hang="""Loading
<script>setTimeout(() => { while (true); }, 200)</script>""") + "/top")
    time.sleep(0.5)
    began = time.monotonic()
    s.look()
    assert time.monotonic() - began < 8 and s.s["cut"] and s.find("Go")
    s.well("click", "Go")
    assert s.find("Pressed Go")


@needs_chrome
def test_hidden_frames_are_not_read_and_a_tab_from_a_frame_is_followed(at):
    s = at(top="""<iframe src='AWAY/x' width=20 height=9></iframe>
<iframe src='AWAY/x' style='visibility:hidden'></iframe><iframe src='AWAY/in'></iframe>""",
           x=BUTTON.format("Unseen"), new="<h1>The new tab</h1>",
           **{"in": "<button onclick=\"window.open('HOME/new')\">Open</button>"})
    assert "Unseen" not in s.bodies[-1] and not s.s["cut"]
    old = s.tab
    s.do("click", "Open")
    end = time.monotonic() + 8                             # a new tab begins empty
    while "The new tab" not in s.text():
        assert time.monotonic() < end
        s.look()
    assert s.tab != old


@needs_chrome
def test_only_our_tab_and_its_frames_are_attached_to(at, asked):
    """The person has the same other site open in a tab of their own."""
    s = at(top="<iframe src='AWAY/in'></iframe>", **{"in": BUTTON.format("Seat")})
    b = s.act.browser
    b.end = time.monotonic() + 10
    theirs = b.ask("Target.createTarget", url=s.s["url"].replace("127.0.0.1", OTHER).replace(
        "/top", "/in"))["targetId"]
    for w in (s.act, s.read):
        w._leave()
    asked.clear()
    s.look()
    s.well("click", "Seat")
    frame = s.find("Pressed")["id"].split(":")[1]
    assert {p["targetId"] for m, p in asked if m == "Target.attachToTarget"} == {s.tab, frame}
    assert theirs not in json.dumps(asked) and not any(
        m.startswith(("Target.setAutoAttach", "Emulation.", "Network.")) for m, _ in asked)
    s.act.browser.end = time.monotonic() + 10
    s.act.browser.ask("Target.closeTarget", targetId=theirs)


@needs_chrome
def test_a_seat_through_the_core(env, chrome):  # noqa: F811
    e = env("M3", bus={"seat_frame": True})
    e.id_of_browser = chrome.browser

    def body(core, e):
        out = []
        for sites in (["127.0.0.1"], ["127.0.0.1", OTHER]):
            web.register(core.registry, {"browser": e.id_of_browser, "local_sites": sites})
            t = Tab(core, "Take a seat")
            t("open", url=f"{e.base}/bus/seats")
            for _ in range(5):                     # on a busy machine the frame can come later
                if any(x.get("site") == OTHER for x in t.seen):
                    break
                t("look")
            out.append([x["name"] for x in t.seen if x.get("site") == OTHER])
            if len(sites) == 1:
                out.append([t("click", element=t.n(OTHER))["detail"],
                            "Seatwise" in json.dumps(t.replies)])
        r = t("type", element=t.n("Note"), text="window")
        out.append([r["state"], t.click("Seat 12A")["state"],
                    t("check", shows=["Seat 12A is yours"])["state"]])
        return out
    first, refused_, seen, states = e.run(body)
    assert (first, refused_) == ([OTHER], ["NEW_SITE", False])
    assert "Seat 12A" in seen and states == ["VERIFIED"] * 3
    [seat] = e.truth("SEAT")
    assert (seat["seat"], seat["note"]) == ("12A", "window")


def test_a_click_into_a_field_is_proven_by_the_cursor(env, chrome):  # noqa: F811
    e = env("M3", bus={})
    browser = chrome.browser

    def body(core, e):
        web.register(core.registry, {"browser": browser, "local_sites": ["127.0.0.1"]})
        t = Tab(core, "Book a bus")
        t("open", url=f"{e.base}/bus/home")
        out = [t.click("Travel date"), t.click("Travel date"), t.click("Offer code"),
               t("type", element=t.n("Travel date"), text="2027-01-15")]
        return [(r["state"], r["detail"]) for r in out]
    assert e.run(body) == [
        ["VERIFIED", ""], ["CANCELLED", "CHANGED:CURSOR_IS_THERE_USE_WEB_TYPE"],
        ["VERIFIED", ""], ["VERIFIED", ""]]


# -- the rules -----------------------------------------------------------------------------

def framed(e, *origins, loader="A", n=7):
    return {**e, "id": "".join(f"{i}:F{i}:{loader}/" for i, _ in enumerate(origins, 1)) + str(n),
            "within": list(origins)}


SEATS = "https://seats.example"


def test_a_frame_of_another_site_is_hidden_until_the_person_agrees(env):
    def body(t, core):
        t("look")
        shown = [x for x in t.seen if x["role"] == "Frame"]
        denied = [t("click", element=t.n("seats.example"))["detail"],
                  t("type", element=t.n("seats.example"), text="x")["detail"],
                  t("your_turn", what="CODE", element=t.n("seats.example"),
                    code="123456")["detail"]]
        hidden = json.dumps(t.replies) + json.dumps(core.context(t.task))
        unseen = t("check", shows=["Window seat"])["state"]
        no = t("accept_site", site="seats.example", say=False)["state"]
        still = json.dumps(t.replies)
        ok = t("accept_site", site="seats.example")
        view = {v["field"]: v["value"] for v in t.asked["values"]}, t.asked["why_asked"]
        seat = next(x for x in t.seen if x["name"] == "Seat 4")
        clicked = t.click("Seat 4", say=None)
        t.click("Search buses")
        fake.page = "search"
        t("look")
        return [shown, denied, "Window seat" in hidden + still or "Seat 4" in hidden + still,
                unseen, no, ok["state"], view, seat["site"], clicked["state"],
                t("check", shows=["Window seat"])["detail"],
                [r["node"] for k, r in fake.calls if r["driver"] == "web_click"]]
    fake = FakeWeb()
    fake.extra = [framed(el("Text", "Window seat"), SEATS),
                  framed(el("radio", "Seat 4"), SEATS, n=8)]
    [shown], denied, leaked, *rest = on(env, fake, body)[0]
    assert (shown["site"], shown["name"]) == ("seats.example", "seats.example")
    assert "web.accept_site" in shown["text"]
    assert denied == ["NEW_SITE"] * 3 and leaked is False
    assert rest == ["FAILED", "DENIED", "VERIFIED", [
        {"site": "seats.example", "shown_inside": "bus.example"}, ["NEW_SITE"]], "seats.example",
        "UNCERTAIN", "WAS_THERE_BEFORE", ["1:F1:A/8", 103]]


def test_which_frames_count_as_agreed():
    w = web.Web("Book on bus.example with seats.example", ("127.0.0.1",))
    b = {"tab": "T", "loader": "L", "url": HOST, "title": "", "frames": []}

    def left(*origins):
        [e] = web.only_agreed(w, {**b, "elements": [framed(el("button", "Seat"), *origins)]})[
            "elements"]
        return e["role"], e.get("site"), e.get("can_agree"), e["id"]
    assert left(HOST) == ("button", None, None, "1:F1:A/7")
    assert left(SEATS) == ("button", "seats.example", None, "1:F1:A/7")
    assert left("https://www.bus.example")[:2] == ("button", "www.bus.example")
    assert left(SEATS, HOST)[:2] == ("button", None)
    assert left("https://ads.example", HOST) == ("Frame", "ads.example", True, "1:F1:A")
    assert left(SEATS, "https://ads.example") == ("Frame", "ads.example", True, "1:F1:A/2:F2:A")
    assert left("http://bus.example")[:3] == ("Frame", "bus.example", False)
    assert left("http://seats.example")[2] is left("https://192.168.0.1")[2] is left("")[2] is False


def test_an_address_that_is_not_allowed_is_not_agreed_to_in_a_frame(env):
    def body(t, core):
        t("look")
        return [t("accept_site", site=s)["detail"] for s in ("192.168.0.1", "plain.example")]
    fake = FakeWeb()
    fake.extra = [framed(el("button", "Reset"), "http://192.168.0.1"),
                  framed(el("button", "Seat"), "http://plain.example", loader="B")]
    assert on(env, fake, body)[0] == ["CHANGED:NOT_ON_THAT_SITE"] * 2


def test_a_frame_that_loaded_again_is_another_place(env):
    def body(t, core):
        t("look")
        fake.extra = [framed(el("button", "Seat 4"), SEATS, loader="B")]
        return t.click("Seat 4")["detail"], sent(fake)
    fake = FakeWeb()
    fake.extra = [framed(el("button", "Seat 4"), SEATS)]
    assert on(env, fake, body, request="Seats on bus.example and seats.example")[0] == [
        "CHANGED:SCREEN_CHANGED", []]


def test_the_rules_of_the_page_hold_in_a_frame(env):
    def body(t, core):
        t("look")
        out = [t.click("Pay now")["detail"], t.click("human")["detail"],
               t("type", element=t.n("Secret"), text="x")["detail"],
               t("your_turn", what="CODE", element=t.n("OTP"), code="123456")["state"]]
        fake.extra.append(el("Text", "₹1,240"))
        t("look")
        out.append(t("your_turn", what="CODE", element=t.n("OTP"), code="123456")["detail"])
        t.click("Cancel seat", say=None)
        return [*out, {v["field"]: v["value"] for v in t.asked["values"]}, fake.typed_codes]
    fake = FakeWeb()
    fake.extra = [framed(x, SEATS, n=i) for i, x in enumerate((
        el("button", "Pay now"), el("checkbox", "I am human"), el("button", "Cancel seat"),
        el("textbox", "Secret", "leak-me", "PASSWORD"),
        el("textbox", "OTP", "", "CODE", length=6)))]
    *out, view, codes = on(env, fake, body, request="Seats on bus.example and seats.example")[0]
    assert out == ["PAYMENT_IS_YOURS", "CAPTCHA_IS_YOURS", "PASSWORD_FIELD", "VERIFIED",
                   "PAYMENT_IS_YOURS"]
    assert (view["site"], view["shown_inside"]) == ("seats.example", "bus.example")
    assert codes == ["123456"]


def test_shapes_of_a_paying_button_in_a_frame(env):
    def body(t, core):
        t("look")
        out = [t.click("Continue")["detail"], t.click("Pay ₹1,240")["detail"]]
        t.click("Go on", say=None)
        return out, t.asked["why_asked"], sent(fake)
    fake = FakeWeb()
    fake.extra = [framed(x, SEATS, n=i) for i, x in enumerate((
        el("button", "Continue", text="Pay now"), el("Heading", "Pay ₹1,240"),
        el("link", "Go on"), el("Text", "Total ₹1,240")))]
    assert on(env, fake, body, request="Seats on bus.example and seats.example")[0] == [
        ["PAYMENT_IS_YOURS"] * 2, ["AMOUNT_ON_THE_PAGE"], []]
