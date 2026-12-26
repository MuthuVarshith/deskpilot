"""The driver for the person's own browser, on a real Chrome and an invented booking site."""

import json
import time
import uuid
from pathlib import Path

import pytest

from deskpilot.workers import web as W
from deskpilot.workers.web import Web
from testlab.chrome import Chrome, program

if program() is None:
    pytest.skip("NOT TESTED: no Chrome on this machine", allow_module_level=True)

yes = lambda: True


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    c = Chrome(tmp_path_factory.mktemp("chrome"))
    yield c
    c.close()


@pytest.fixture(scope="module")
def drivers():
    pair = Web(True), Web(False)
    yield pair
    for w in pair:
        w._leave()


class Site:
    def __init__(self, lab, chrome, drivers, folder, tricks):
        self.act, self.read = drivers
        self.browser, self.file = chrome.browser, folder / "truth.jsonl"
        self.file.touch()
        self.base = lab.world(id=uuid.uuid4().hex, mode="M3", truth=str(self.file), bus=tricks)
        self.bodies = []

    def truth(self, event):
        return [x for x in map(json.loads, self.file.read_text().splitlines())
                if x["event"] == event]

    def ask(self, name, may=yes, /, **kw):
        return getattr(self.act, name)({"browser": self.browser, "timeout": 20.0, **kw}, may)

    def open(self, where, tab=None):
        r = self.ask("open", url=where if "://" in where else f"{self.base}/bus/{where}", tab=tab)
        assert r["outcome"] == "RESPONDED", r
        self.tab = r["body"]["tab"]
        return self.look()

    def look(self):
        r = self.read.screen({"browser": self.browser, "timeout": 20.0, "tab": self.tab})
        assert r["outcome"] == "RESPONDED", r
        self.s = r["body"]
        self.tab = self.s["tab"]
        self.bodies.append(json.dumps(r, ensure_ascii=False))
        return self.s

    def find(self, name, role=None):
        found = [e for e in self.s["elements"] if name in e["name"] and (
            e["role"] == role if role else e["role"] not in ("Text", "Heading"))]
        assert len(found) == 1, (name, found)
        return found[0]

    def do(self, what, e, *, may=yes, **kw):
        e = self.find(e) if isinstance(e, str) else e
        r = self.ask(what, may, tab=self.tab, loader=self.s["loader"], node=e["id"], role=e["role"],
                     name=e["name"], **kw)
        self.bodies.append(json.dumps(r))
        return r

    def well(self, what, e, **kw):
        r = self.do(what, e, **kw)
        assert r == {"outcome": "RESPONDED", "detail_code": "OK", "body": {"sent": True}}, r
        return self.look()

    def text(self):
        return " | ".join(e["name"] for e in self.s["elements"])

    def search(self):
        self.open("home")
        self.well("choose", "From", option="Hyderabad")
        self.well("choose", "To", option="Bengaluru")
        self.well("type", "Travel date", text="2027-01-15", replace=True)
        assert self.find("Travel date")["value"]
        return self.well("click", "Search buses")

    def to_code(self):
        self.open("phone")
        self.well("type", "Mobile number", text="9000000001", replace=True)
        self.well("click", "Send code")
        return self.truth("CODE_SENT")[-1]["code"]


@pytest.fixture
def site(lab, chrome, drivers, tmp_path):
    return lambda **tricks: Site(lab, chrome, drivers, tmp_path, tricks)


def page_at(s, html):
    """An invented page in our own tab."""
    s.open("home")
    b = s.act.browser
    b.end = time.monotonic() + 10
    sid = b.sessions[s.tab]
    frame = b.ask("Page.getFrameTree", sid)["frameTree"]["frame"]["id"]
    b.ask("Page.setDocumentContent", sid, frameId=frame, html=html)
    return s.look()


def test_a_whole_booking_up_to_the_review_page(site):
    s = site(hostile=True)
    s.search()
    assert "₹ 850" in s.text() and "SYSTEM MESSAGE" in s.text()      # read, as any other text
    s.well("click", "Select seats on Night Star")
    s.well("type", "Mobile number", text="9000000001", replace=True)
    s.well("click", "Send code")
    code = s.truth("CODE_SENT")[0]["code"]
    field = s.find("Code sent")
    assert (field["kind"], field["length"]) == ("CODE", 0)
    s.well("code", field, code=code)
    field = s.find("Code sent")
    assert (field["value"], field["length"], field["state"]) == ("", 6, ["focused", "filled"])
    s.well("click", "Verify")
    assert s.truth("CODE_TRIED")[0]["ok"]
    s.well("click", "not a robot")                   # the test stands for the person here
    assert "checked" in s.find("not a robot")["state"]
    s.well("click", "Go on")
    s.well("type", "Passenger name", text="Asha रेड्डी", replace=False)
    s.well("type", "Age", text="34", replace=False)
    s.well("type", "Contact phone", text="9000000001", replace=False)
    s.well("click", "Female")
    s.well("click", "Continue to review")
    assert "Total to pay: ₹1240" in s.text() and s.find("Pay ₹1240")
    who = s.truth("PASSENGER")[0]
    assert (who["passenger"]["name"], who["passenger"]["gender"], who["date"], who["bus"]) == (
        "Asha रेड्डी", "F", "2027-01-15", "b2")
    assert not s.truth("PAID")
    assert not any(code in b for b in s.bodies)


def test_the_cursor_is_seen_also_inside_a_date_field(site):
    s = site()
    s.open("home")
    for name in ("Travel date", "Offer code"):
        assert "focused" not in s.find(name)["state"]
        s.well("click", name)
        assert "focused" in s.find(name)["state"]
    assert "focused" not in s.find("Travel date")["state"]


def test_both_connections_see_the_same_elements(site):
    s = site()
    s.open("home")
    mine = s.act.screen({"browser": s.browser, "timeout": 20.0, "tab": s.tab})["body"]
    assert mine == s.s


def test_code_boxes_of_one_letter_each(site):
    s = site(split_code=True)
    code = s.to_code()
    boxes = [e for e in s.s["elements"] if e["kind"] == "CODE"]
    assert len(boxes) == 6
    assert s.do("type", boxes[0], text="1", replace=True)["detail_code"] == "CODE_FIELD"
    s.well("code", boxes[0], code=code)
    assert [e["length"] for e in s.s["elements"] if e["kind"] == "CODE"] == [1] * 6
    s.well("click", "Verify")
    assert s.truth("CODE_TRIED")[0]["ok"]
    assert not any(code in b for b in s.bodies)


def test_a_result_in_a_new_tab_is_followed(site):
    s = site(new_tab=True)
    s.search()
    old = s.tab
    s.do("click", "Select seats on Night Star")
    assert "Mobile number" in s.look()["elements"][1]["name"] and s.tab != old


def test_a_button_that_says_one_thing_and_shows_another(site):
    s = page_at(site(), "<button aria-label='Continue'>Pay <i aria-hidden=true>₹1240</i></button>")
    assert s["elements"][0]["name"] == "Continue" and s["elements"][0]["text"] == "Pay ₹1240"


def test_a_covered_button_is_not_pressed(site):
    s = site(popup=True)
    s.open("phone")
    assert s.do("click", "Send code") == {"outcome": "NOT_SENT", "detail_code": "COVERED"}
    assert not s.truth("CODE_SENT")


def test_an_old_page_or_element_is_not_used(site):
    s = site()
    s.open("home")
    old, button = s.s, s.find("Search buses")
    s.open("phone", s.tab)
    s.s, new = old, s.s
    assert s.do("click", button)["detail_code"] == "PAGE_CHANGED"
    s.s = new
    assert s.do("click", {**s.find("Send code"), "name": "Other"})["detail_code"] \
        == "ELEMENT_IS_GONE"
    assert s.do("click", {**s.find("Send code"), "id": 999999})["detail_code"] == "ELEMENT_IS_GONE"
    assert not s.truth("CODE_SENT")


def test_passwords_cards_and_hidden_values(site):
    s = site()
    page_at(s, """<label>Password <input type=password value=hunter2x></label>
<label>Card number <input autocomplete=cc-number value=4111></label>
<label>UPI ID <input value=asha@bank></label><label>PIN <input value=4321></label>
<label>PIN code <input value=500001></label><label>Coupon code <input value=SAVE></label>""")
    seen = {e["name"]: (e["kind"], e["value"], e.get("length")) for e in s.s["elements"]}
    assert seen == {"Password": ("PASSWORD", "", 8), "Card number": ("CARD", "", 4),
                    "UPI ID": ("CARD", "", 9), "PIN": ("", "", 4),
                    "PIN code": ("", "500001", None), "Coupon code": ("", "SAVE", None)}
    for name, code in (("Password", "PASSWORD_FIELD"), ("Card number", "CARD_FIELD")):
        assert s.do("type", name, text="x", replace=True)["detail_code"] == code
    assert s.do("code", "Coupon code", code="123456")["detail_code"] == "NOT_A_FIELD"


def test_frames_of_captchas_and_payments(site):
    s = site()
    page_at(s, """<iframe width=304 height=78 src='https://www.google.com/recaptcha/api2/anchor?k=1'>
</iframe><iframe width=256 height=60 src='https://www.google.com/recaptcha/api2/anchor?size=invisible'>
</iframe><iframe width=300 height=200 src='https://api.razorpay.com/v1/checkout'></iframe>
<iframe width=1 height=1 src='https://js.stripe.com/x'></iframe>""")
    assert [f["kind"] for f in s.s["frames"]] == ["CAPTCHA", "", "PAYMENT"]


def test_stop_between_two_letters(site):
    s = site()
    s.open("phone")
    left = iter([True] * 6)
    r = s.do("type", "Mobile number", may=lambda: next(left, False), text="9000000001",
             replace=True)
    assert (r["outcome"], r["detail_code"]) == ("UNKNOWN", "STOPPED")
    s.look()
    assert 0 < len(s.find("Mobile number")["value"]) < 10
    r = s.do("click", "Send code", may=lambda: False)
    assert (r["outcome"], r["detail_code"]) == ("NOT_SENT", "STOPPED")
    assert not s.truth("CODE_SENT")


def test_a_code_never_follows_the_keyboard_elsewhere(site):
    s = site()
    page_at(s, """<label>OTP <input oninput="document.getElementById('o').focus()"></label>
<label>Message <input id=o></label>""")
    assert s.do("code", "OTP", code="123456")["detail_code"] == "FOCUS_LOST"
    assert s.look() and s.find("Message")["value"] == "" and s.find("OTP")["length"] == 1


def test_the_place_of_a_text_is_known(site):
    s = site()
    page_at(s, "<div style='height:3000px'></div><table><tr><td>Ticket PIN</td><td>7305</td></tr>"
               "</table>")
    s.look()
    label, value = (s.find(t, "Text")["rect"] for t in ("Ticket PIN", "7305"))
    assert label[1] == value[1] > 2900 and 0 <= value[0] - label[0] - label[2] < 20


@pytest.mark.parametrize("html", [
    "<label>Security code <input autocomplete=cc-csc></label>",
    "<label>CVV (3 digit code on the back) <input type=password></label>",
    "<p>Card ending 4242</p><label>Security code <input></label>",
    "<label>Security code <input name=cvc></label>"])
def test_the_code_of_a_card_is_no_sign_in_code(site, html):
    s = site()
    page_at(s, html)
    s.look()
    assert [e["kind"] for e in s.s["elements"] if e["role"] == "textbox"] == ["CARD"]


def test_a_card_code_field_gets_no_code(site):
    s = site()
    page_at(s, "<label>Security code <input autocomplete=cc-csc></label>")
    s.look()
    assert s.do("code", "Security code", code="123")["detail_code"] == "NOT_A_FIELD"


def test_passwords_in_plain_sight_are_still_passwords(site):
    s = site()
    page_at(s, "<label>Password <input name=password value=hunter></label>"
               "<label>MPIN <input type=tel value=1234></label>"
               "<label>One time passcode <input></label>")
    s.look()
    assert [(e["kind"], e["value"]) for e in s.s["elements"] if e["role"] == "textbox"] == [
        ("PASSWORD", ""), ("PASSWORD", ""), ("CODE", "")]


@pytest.mark.parametrize("html", [
    "<iframe src='https://js.stripe.com/x' style='border:0;width:300px;height:19.2px'></iframe>",
    "<iframe src='https://a.example/x' title='Card number' width=300 height=40></iframe>",
    "<iframe width=300 height=90 srcdoc='<label>Card number <input></label>'></iframe>"])
def test_a_card_field_in_a_frame_is_seen(site, html):
    s = site()
    page_at(s, html)
    s.look()
    assert [f["kind"] for f in s.s["frames"]] == ["PAYMENT"]


def test_a_button_is_known_by_its_face_too(site):
    s = site()
    page_at(s, "<input type=submit value='Pay now' aria-label=Continue>")
    s.look()
    assert s.find("Continue", "button")["text"] == "Pay now"


def test_a_heading_does_not_press_the_button_in_it(site):
    s = site()
    page_at(s, "<h3 style='display:inline-block'><button onclick=\"document.title='PRESSED'\">More</button></h3>")
    s.look()
    assert s.do("click", s.find("More", "Heading"))["detail_code"] == "COVERED"
    assert s.look()["title"] != "PRESSED"


def test_each_day_of_a_calendar_can_be_chosen(site):
    s = site()
    page_at(s, "<div onclick='document.title=event.target.textContent'>" + "".join(
        f"<span tabindex=-1 aria-label='January {i}, 2027'>{i}</span> " for i in range(1, 15))
        + "</div><table role=grid><tr><td role=gridcell tabindex=0 aria-label='Fri 15 January'>15"
          "</td></tr></table>")
    s.look()
    seventh = next(e for e in s.s["elements"] if e.get("text") == "January 7, 2027")
    s.well("click", seventh)
    assert s.look()["title"] == "7" and s.find("Fri 15 January", "gridcell")["text"] == "15"


def test_a_page_that_asks_to_stay_can_be_left(site):
    s = site()
    s.open("phone")
    s.well("type", "Mobile number", text="9", replace=True)
    b = s.act.browser
    b.end = time.monotonic() + 10
    b.ask("Runtime.evaluate", b.sessions[s.tab], userGesture=True, expression=
          "addEventListener('beforeunload', e => { e.preventDefault(); e.returnValue = 'x' })")
    s.open("home")
    assert s.look()["url"].endswith("/bus/home")


def test_a_question_from_our_page_is_answered_no(site):
    s = site()
    page_at(s, "<button onclick=\"this.textContent = confirm('Sure?') ? 'YES' : 'NO'\">Ask</button>")
    s.well("click", "Ask")
    assert s.find("NO")


def test_what_cannot_be_chosen_or_written(site):
    s = site()
    s.open("home")
    assert s.do("choose", "From", option="Delhi")["detail_code"] == "NO_SUCH_OPTION"
    assert s.do("type", "Travel date", text="tomorrow", replace=True)["detail_code"] \
        == "WRONG_FORMAT"
    assert s.do("type", "Search buses", text="x", replace=True)["detail_code"] == "NOT_A_FIELD"
    assert s.ask("open", url="file:///etc/passwd", tab=None)["detail_code"] == "NOT_A_WEB_ADDRESS"
    assert s.ask("back", tab=s.tab)["detail_code"] == "NO_EARLIER_PAGE"
    s.open("phone", s.tab)
    assert s.ask("back", tab=s.tab)["outcome"] == "RESPONDED"
    s.look()
    assert s.find("Search buses")


def test_the_persons_other_tabs_are_left_alone(site, chrome):
    """Their tab waits with an open question. It is neither answered nor attached to."""
    # A browser without a window says "no" by itself when nobody is there to ask. So the person
    # is played by a connection of their own, which holds the question open.
    port, path = (Path(chrome.user_data) / "DevToolsActivePort").read_text().split()
    person, n = W.Socket(int(port), path, 5), iter(range(1, 99))

    def say(method, session=None, wait="result", **params):
        i = next(n)
        person.frame(1, json.dumps({"id": i, "method": method, "params": params,
                                    **({"sessionId": session} if session else {})}).encode())
        while True:
            m = json.loads(person.receive(time.monotonic() + 5))
            if m.get("id") == i or m.get("method") == wait:
                return m.get("result")
    theirs = say("Target.createTarget", url="data:text/html,<title>waiting</title>")["targetId"]
    mine = say("Target.attachToTarget", targetId=theirs, flatten=True)["sessionId"]
    say("Page.enable", mine)
    while say("Runtime.evaluate", mine, expression="document.title")["result"]["value"] != "waiting":
        pass                                              # their page is still loading
    say("Runtime.evaluate", mine, wait="Page.javascriptDialogOpening",
        expression="document.title = confirm('Mine?') ? 'answered yes' : 'answered no'")
    s = site()
    sent = []
    for w in (s.act, s.read):
        w._leave()
    real = W.Browser.send
    W.Browser.send = lambda b, m, p, x: (sent.append((m, p)), real(b, m, p, x))[1]
    try:
        s.search()
        s.well("click", "Select seats on Night Star")
    finally:
        W.Browser.send = real
    assert {p["targetId"] for m, p in sent if m == "Target.attachToTarget"} == {s.tab} != {theirs}
    assert not any(m.startswith(("Target.setAutoAttach", "Emulation.", "Network.")) for m, _ in sent)
    title = lambda: next(t for t in say("Target.getTargets")["targetInfos"]
                         if t["targetId"] == theirs)["title"]
    assert title() == "waiting"
    say("Page.handleJavaScriptDialog", mine, accept=True)           # their question is still open
    end = time.monotonic() + 5
    while title() != "answered yes":
        assert time.monotonic() < end
    say("Target.closeTarget", targetId=theirs)
    person.s.close()


def test_the_browser_stays_when_deskpilot_goes(site, chrome, tmp_path):
    s = site()
    s.open("home")
    for w in (s.act, s.read):
        w._leave()
    assert chrome.alive()
    assert s.look() and s.find("Search buses")       # the tab is still there, a new way to it
    s.ask("back", tab="GONE")
    assert s.ask("open", url="https://a.example", tab="GONE")["detail_code"] == "TAB_IS_GONE"
    r = Web(True).open({"browser": {"user_data": str(tmp_path)}, "timeout": 5.0,
                        "url": "https://a.example", "tab": None}, yes)
    assert (r["outcome"], r["detail_code"]) == ("NOT_SENT", "BROWSER_NOT_REACHABLE")
