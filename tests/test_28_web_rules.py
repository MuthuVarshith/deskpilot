"""Rules for websites in the person's own browser, on an invented site without a browser."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from deskpilot.agent_host.planner import WEB_RULES
from deskpilot.agent_host.scripted import make
from deskpilot.core.broker import web
from deskpilot.core.ipc import api
from testlab.harness import without_digests
from testlab.fake_web import HOST, FakeWeb, el
from tests.test_17_planner import plan

ASK = "Book a bus on bus.example from Pune to Hyderabad for two people"


class Tab:
    """Proposes the way the planner does, and answers the way the person does."""

    def __init__(self, core, request=ASK):
        self.core, self.task, self.screen = core, core.create_task(request), 0
        self.replies, self.seen = [], []
        self.shell = api.methods(core, self.task)[api.Role.SHELL]

    def __call__(self, tool, *, say=True, code=None, **args):
        t = self.core.tools.get("web." + tool)
        if "screen" in t.args.model_fields and "screen" not in args and tool != "open":
            args["screen"] = self.screen
        raw = make(self.task, t.name, args, t.kind)
        raw["target_app"] = {"app_id": "web", "object_type": "page", "object_id": None}
        r = self.keep(self.core.propose(raw).as_dict())
        self.asked = None
        if r["state"] == "AWAITING_APPROVAL":
            [self.asked] = self.shell["approval.waiting"]()
            a, f = self.asked["approval_id"], self.asked["fingerprint"]
            if say is not None:
                r = self.keep(self.shell["code.give"](a, f, code) if code is not None
                              else self.shell["approval.decide"](a, f, say))
        return r

    def keep(self, r):
        self.replies.append(r)
        o = r["observation"]
        if isinstance(o, dict) and "screen" in o:
            self.screen, self.seen = o["screen"], o.get("elements", [])
        return r

    def n(self, name):
        return next(e["n"] for e in self.seen if name in e["name"])

    def click(self, name, **kw):
        return self("click", element=self.n(name), **kw)


def on(env, fake, body, request=ASK, page=True, **settings):
    e = env()

    def inside(core, e):
        fake.attach(core)
        web.register(core.registry, settings)
        t = Tab(core, request)
        if page:
            r = t("open", url=HOST + "/")
            assert r["state"] == "VERIFIED" and r["grade"] == "B", r
        return body(t, core)
    return e.run(inside), e


def sent(fake, *kinds):
    return [r["driver"] for k, r in fake.calls if k == "act-web"
            and r["driver"].removeprefix("web_") in (kinds or (
                "click", "type", "choose", "code", "back"))]


# -- the whole booking ---------------------------------------------------------------------

def test_a_booking_stops_before_payment_and_the_code_is_nowhere(env, capfd):
    fake = FakeWeb()

    def body(t, core):
        assert t("type", element=t.n("From"), text="Pune")["state"] == "VERIFIED"
        assert t("choose", element=t.n("To"), option="Hyderabad")["state"] == "VERIFIED"
        assert t.click("Search buses")["state"] == "VERIFIED"
        r = t.click("Select seats")
        assert r["observation"]["needs_person"] == "CODE"
        r = t("your_turn", what="CODE", element=t.n("OTP"), code="482 913")
        assert (r["state"], r["grade"]) == ("VERIFIED", "B"), r
        view = t.asked
        r = t.click("Verify")
        assert r["observation"]["needs_person"] == "CAPTCHA"
        r = t("your_turn", what="CAPTCHA", say=None)
        fake.values["robot"] = ["checked"]                    # the person did it
        r = t.keep(t.shell["approval.decide"](t.asked["approval_id"], t.asked["fingerprint"],
                                              True))
        assert r["state"] == "VERIFIED", r
        r = t.click("Continue")
        assert r["observation"]["elements"][0]["name"] == "Signed in with [CODE]"
        t("type", element=t.n("Name"), text="Asha Rao")
        r = t.click("Continue")
        assert r["observation"]["needs_person"] == "PAYMENT"
        assert t("check", shows=["Total ₹1,240", "Asha Rao"])["state"] == "VERIFIED"
        out = core.complete(t.task)
        return [out, view, core.your_turn(t.task), json.dumps(t.replies),
                json.dumps(core.history(t.task)), json.dumps(core.context(t.task))]
    (out, view, left, *told), e = on(env, fake, body)
    assert (out, left) == ("COMPLETE", "PAYMENT")
    assert view["action"] == "web.your_turn" and view["why_asked"] == ["YOUR_TURN"]
    assert [(v["field"], v["value"]) for v in view["values"]] == [
        ("what", "CODE"), ("site", "bus.example"), ("field", "Enter OTP")]
    said = capfd.readouterr()
    for text in (*told, said.out, said.err):
        assert "482913" not in text and "482 913" not in text
    files = [f for f in e.data.rglob("*") if f.is_file()]
    assert any(f.name == "deskpilot.db" for f in files)
    for f in files:
        raw = without_digests(f.read_bytes())
        assert b"482913" not in raw and b"482 913" not in raw, f


def test_only_the_acting_worker_gets_the_code(env):
    def body(t, core):
        fake.go("code")
        t("look")
        t("your_turn", what="CODE", element=t.n("OTP"), code="482913")
        return [[k, r["driver"]] for k, r in fake.calls if "482913" in json.dumps(r)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [["act-web", "web_code"]]


def test_a_model_plans_it_and_never_sees_the_code(env):
    """The real planner and model gateway, with an invented model."""
    fake = FakeWeb("code")

    def body(t, core):
        def think(results):
            last = results[-1].get("observation") if results else None
            if not results:
                return "web.open", {"url": HOST}
            if len(results) == 1:
                return "web.your_turn", {"what": "CODE", "screen": last["screen"], "element": 2}
            if len(results) == 2:
                return "web.look", {}
            if len(results) == 3:
                return "finish", {}                       # too early: it is reminded
            if results[-1]["state"] == "NOT_FINISHED":
                assert "web.check" in results[-1]["detail"]
                return "web.check", {"shows": ["Signed in"]}
            return "finish", {}
        plain = core.decide

        def person(approval, mark, yes):
            """Answers every question with yes, and this one with the code."""
            core.decide = plain
            try:
                return core.give_code(approval, mark, "482913")
            finally:
                core.decide = person
        core.decide = person
        return plan(core, SimpleNamespace(task=t.task), think, approve=True)
    fake.tricks["moves_on"] = True
    r, _ = on(env, fake, body, page=False)
    assert (r["outcome"], r["why"]) == ("COMPLETE", "FINISH"), r
    sent_out = "".join(r["bodies"])
    assert "[CODE]" in sent_out and "482913" not in sent_out and "482 913" not in sent_out
    assert WEB_RULES.strip()[:40] in json.loads(r["bodies"][0])["messages"][0]["content"]


# -- the code ------------------------------------------------------------------------------

def at_code(t, fake):
    fake.go("code")
    t("look")


def test_a_yes_without_a_code_types_nothing(env):
    def body(t, core):
        at_code(t, fake)
        r = t("your_turn", what="CODE", element=t.n("OTP"))
        return [r["state"], r["detail"], sent(fake)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["CANCELLED", "CHANGED:NO_CODE", []]


@pytest.mark.parametrize("bad", ["12", "1234567890123", "12 34!", "", 482913, None, "<b>123"])
def test_a_strange_code_is_refused_and_can_be_given_again(env, bad):
    def body(t, core):
        at_code(t, fake)
        t("your_turn", what="CODE", element=t.n("OTP"), say=None)
        a, f = t.asked["approval_id"], t.asked["fingerprint"]
        r = core.give_code(a, f, bad)
        wrong = core.give_code(a, "0" * 64, "482913")
        good = core.give_code(a, f, "౪౮౨-913")               # Telugu digits
        again = core.give_code(a, f, "482913")
        return [r.detail, wrong.detail, good.state, again.detail, fake.typed_codes]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["BAD_CODE", "NO_CODE_WANTED", "VERIFIED", "NO_CODE_WANTED",
                                      ["482913"]]


def test_a_code_goes_only_into_a_code_field_and_never_confirms_a_payment(env):
    def body(t, core):
        a = t("your_turn", what="CODE", element=t.n("From"))
        at_code(t, fake)
        b = t("your_turn", what="CODE")
        fake.frames = [{"host": "pay.example", "title": "", "kind": "PAYMENT"}]
        t("look")
        c = t("your_turn", what="CODE", element=t.n("OTP"))
        return [[x["state"], x["detail"]] for x in (a, b, c)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [["DENIED", "NOT_A_CODE_FIELD"]] * 2 + [
        ["DENIED", "PAYMENT_IS_YOURS"]]


def test_a_code_that_did_not_arrive_whole_is_not_proven(env):
    def body(t, core):
        at_code(t, fake)
        r = t("your_turn", what="CODE", element=t.n("OTP"), code="482913")
        return [r["state"], r["detail"]]
    fake = FakeWeb(drops=1)
    assert on(env, fake, body)[0] == ["FAILED", "OTHER_LENGTH"]


def test_a_short_code_is_hidden_wherever_it_stands():
    w = web.Web()
    w.give("op", "4821")
    s = w.clean({"tab": "4821", "loader": "4821", "url": "https://x.example/?c=4821", "elements": [
        {"id": 4821, "name": "4 8 2 1", "value": "48-21", "state": ["x4821"], "text": "a4821b"}]})
    assert (s["tab"], s["loader"], s["elements"][0]["id"]) == ("4821", "4821", 4821)
    s.pop("tab"), s.pop("loader"), s["elements"][0].pop("id")
    assert "21" not in json.dumps(s)


def test_a_short_secret_is_known_by_its_place(env):
    def body(t, core):
        fake.extra = [el("Text", "Ticket PIN", rect=[10, 100, 80, 20]),
                      el("Text", "7305", rect=[100, 100, 40, 20]),
                      el("Text", "Seat", rect=[10, 500, 80, 20]),
                      el("Text", "1862", rect=[100, 500, 40, 20]),
                      el("textbox", "మీ పిన్", "9417", rect=[10, 600, 80, 20])]
        t("look")
        assert t("check", shows=["7305"])["state"] == "VERIFIED"      # the core itself still knows
        return [json.dumps(t.replies, ensure_ascii=False), json.dumps(core.history(t.task)),
                json.dumps(core.context(t.task))]
    fake = FakeWeb()
    told, _ = on(env, fake, body)
    assert "7305" not in told[0] and "9417" not in "".join(told)
    assert "[FIELD_1]" in told[0] and "1862" in told[0] and "Ticket PIN" in told[0]


def test_nothing_that_says_pay_can_be_pressed_in_another_shape(env):
    def body(t, core):
        fake.go("passenger")
        fake.extra = [el("Heading", "Pay ₹1,240"), el("tab", "Pay ₹1,240"),
                      el("button", "Continue", text="Pay now"), el("radio", "Pay now"),
                      el("link", "Continue"), el("Text", "Next", state=["clickable"]),
                      el("Text", "Total ₹1,240")]
        out = []
        for i in range(4, 10):
            t("look")
            t.asked = None
            r = t("click", element=i, say=False)
            out.append([r["detail"], t.asked and t.asked["why_asked"]])
        return out, sent(fake)
    fake = FakeWeb()
    (out, pressed), _ = on(env, fake, body)
    assert [x[0] for x in out[:3]] == ["PAYMENT_IS_YOURS"] * 3 and not pressed
    assert out[3][1] == ["MAY_NOT_BE_UNDONE"], out
    assert [x[1] for x in out[4:]] == [["AMOUNT_ON_THE_PAGE"]] * 2, out


def test_a_page_without_protection_is_not_shown_and_gets_no_code(env):
    def body(t, core):
        fake.go("code")
        t("look")
        n = t.n("OTP")
        fake.url = "http://bus.example/login"
        r = t("your_turn", what="CODE", element=n, code="482913")
        seen = t("look")["observation"]
        return r["state"], "without protection" in seen["page"], "elements" in seen
    fake = FakeWeb()
    (state, said, shown), _ = on(env, fake, body)
    assert state != "VERIFIED" and said and not shown and not fake.typed_codes


def test_a_typed_captcha_answer_counts_as_solved():
    def left(*es):
        return web.unsolved({"elements": list(es), "frames": []})
    assert left(el("textbox", "Enter captcha"))
    assert not left(el("textbox", "Enter captcha", "xk3f"), el("button", "Refresh captcha"),
                    el("image", "captcha"))
    assert left(el("button", "Verify you are human"))


def test_part_of_a_number_or_word_proves_nothing(env):
    def body(t, core):
        t.click("Search buses")
        return [t("check", shows=[x])["detail"] for x in ("Night bus ₹1", "Night bu", "ight bus")] \
            + [t("check", shows=["Night bus ₹1,240"])["state"]]
    assert on(env, FakeWeb(), body)[0] == ["NOT_SHOWN"] * 3 + ["VERIFIED"]


FACTS = "Book a bus on bus.example for Asha Rao, age 34, phone 5550100"


def test_a_check_cannot_finish_what_was_never_entered(env):
    """The page shows something new, but the person's details were typed nowhere."""
    def body(t, core):
        t.click("Search buses")
        r = t("check", shows=["Night bus"])
        return r["detail"], r["observation"]["not_used"], core.complete(t.task)
    assert on(env, FakeWeb(), body, FACTS)[0] == [
        "NOT_USED", ["Asha Rao", "34", "5550100"], "PARTIAL"]


def test_an_open_check_for_a_person_is_not_the_end(env):
    def body(t, core):
        fake.go("code")
        t("look")
        first = t.click("Verify") and t("check", shows=["Continue"])["detail"]
        return first, core.complete(t.task)
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["PERSON_IS_NEEDED", "PARTIAL"]


def test_a_text_that_only_stands_in_a_field_is_not_sent(env):
    def body(t, core):
        fake.go("passenger")
        t("look")
        t("type", element=t.n("Name"), text="Asha Rao")
        out = [t("check", shows=["Asha Rao"])["detail"],
               t("check", shows=["Asha Rao"], not_sent_is_fine=True)["state"]]
        t.click("Continue")
        return [*out, t("check", shows=["Asha Rao"])["state"], core.complete(t.task)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["NOT_SENT", "VERIFIED", "VERIFIED", "COMPLETE"]


@pytest.mark.parametrize(("request_", "entered", "page", "missing"), [
    ("On 2027-01-15 for 2 people, age 34", ["2027-01-15"], [], ["34"]),
    ("On 15 January 2027", ["Fri 15"], [], []),                        # a year is often not shown
    ("Phone 555 0100", ["555-0100"], [], []),
    ("Age 34", ["5550134"], [], ["34"]),                               # part of another number
    ("Age 34", [], ["Asha Rao, 34"], []),
    ("Age 34", ["https://bus.example/w/ab34cd/"], [], ["34"]),          # by chance in an address
    ("On 15 January", ["January 15th"], [], []),
    ("A bus for Asha Rao", [], ["Passenger name"], ["Asha Rao"]),
    ("The passenger is Asha Rao, and look for London", ["asha rao"], [], []),
    ("The passenger is Asha Rao", ["Asha", "Rao"], [], []),
    ("The passenger is Asha Rao", ["Asha"], [], ["Asha Rao"]),
    ("A bus for asha rao", [], [], []),                                # not recognised, see the docs
    ("ఫోన్ ౫౫౫౦౧౦౦", ["5550100"], [], []),
    ("At most ₹1,240", ["₹1240"], [], []),
    ("At most 500", [], ["Total 450"], ["500"]),
    ('Search for "blue cup" and write to a@b.example', ["Blue cup"], [], ["a@b.example"]),
    ("Use the password [PASSWORD_12]", [], [], []),                    # hidden, never on a page
    ("Open seat12 for me", [], [], [])])
def test_which_details_are_missing(request_, entered, page, missing):
    w = web.Web(request_)
    w.first, w.entered = ["Home 34 500"], entered
    assert web.not_used(w, page) == missing


def test_a_later_detail_can_replace_an_earlier_one():
    w = web.Web("Age 34\nNo, 35", later=("No, 35",))
    w.first, w.entered = [], ["35"]
    assert web.not_used(w, []) == []
    w.entered = ["34"]
    assert web.not_used(w, []) == ["35"]
    w = web.Web("Phone 5550100, mail a@b.example, age 34")
    w.first, w.signed_in = [], True                # they typed their own number and address
    assert web.not_used(w, []) == ["34"]


def test_opening_the_first_page_again_does_not_finish_the_work(env):
    def body(t, core):
        t("type", element=t.n("From"), text="Pune")
        t("open", url=HOST + "/")
        return t("check", shows=["Blue Sky Bus"])["detail"], core.complete(t.task)
    assert on(env, FakeWeb(), body)[0] == ["WAS_THERE_BEFORE", "PARTIAL"]


def test_a_site_named_as_forbidden_is_not_agreed():
    assert web.named("bus.example", "Book on bus.example, never use evil.example")
    assert not web.named("evil.example", "Book on bus.example, never use evil.example")
    assert web.named("b.example", "Do not use a.example. Book on b.example")


# -- the person's own turn -----------------------------------------------------------------

def test_the_tab_is_not_read_while_the_person_signs_in(env):
    def body(t, core):
        fake.go("password")
        assert t("look")["observation"]["needs_person"] == "SIGN_IN"
        t("your_turn", what="SIGN_IN", say=None)
        before = len(fake.calls)
        for _ in range(3):
            t.shell["approval.waiting"]()
            core.status(t.task, t.replies[-1]["operation_id"])
        quiet = len(fake.calls) == before
        first = t.keep(t.shell["approval.decide"](t.asked["approval_id"],
                                                  t.asked["fingerprint"], True))
        t("your_turn", what="SIGN_IN", say=None)
        fake.go("passenger")
        second = t.keep(t.shell["approval.decide"](t.asked["approval_id"],
                                                   t.asked["fingerprint"], True))
        return [quiet, first["state"], first["detail"], second["state"],
                "leak-me" in json.dumps(t.replies)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [True, "FAILED", "STILL_THERE", "VERIFIED", False]


def test_the_person_can_say_no(env):
    def body(t, core):
        fake.go("password")
        t("look")
        r = t("your_turn", what="SIGN_IN", say=False)
        t("check", shows=["Password"])
        return [r["state"], r["detail"], core.complete(t.task)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["DENIED", "PERSON_SAID_NO", "PARTIAL"]


def test_an_unanswered_question_is_asked_again(env):
    def body(t, core):
        fake.go("password")
        t("look")
        t("your_turn", what="SIGN_IN", say=None)
        old, real = t.asked, core.clock
        core.clock = lambda: real() + timedelta(seconds=500)
        [same] = t.shell["approval.waiting"]()                 # it lives ten minutes
        core.clock = lambda: real() + timedelta(seconds=700)
        [new] = t.shell["approval.waiting"]()
        late = t.shell["approval.decide"](old["approval_id"], old["fingerprint"], True)
        fake.go("passenger")
        r = t.shell["approval.decide"](new["approval_id"], new["fingerprint"], True)
        return [same["approval_id"] == old["approval_id"], new["approval_id"] != old["approval_id"],
                new["fingerprint"] == old["fingerprint"], late["detail"], r["state"]]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [True, True, True, "APPROVAL_NOT_OPEN", "VERIFIED"]


def test_other_questions_come_back_too(env):
    """They used to disappear after two minutes, and the task waited for ever."""
    def body(core, e):
        w = core.propose(e.send(core))
        shell = api.methods(core, e.task)[api.Role.SHELL]
        [old] = shell["approval.waiting"]()
        real = core.clock
        core.clock = lambda: real() + timedelta(seconds=121)
        [new] = shell["approval.waiting"]()
        r = core.decide(new["approval_id"], new["fingerprint"], True)
        return [new["approval_id"] != old["approval_id"], r.operation_id == w.operation_id, r.state]
    assert env().run(body) == [True, True, "VERIFIED"]


# -- money, CAPTCHA and private fields -----------------------------------------------------

@pytest.mark.parametrize("name", ["Pay ₹1,240", "Continue"])      # the second one says "Pay now"
def test_it_never_pays_and_never_asks_to(env, name):
    def body(t, core):
        fake.go("review")
        t("look")
        r = t.click(name)
        return [r["state"], r["detail"], t.asked, sent(fake)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["DENIED", "PAYMENT_IS_YOURS", None, []]


@pytest.mark.parametrize("words", [
    "Pay now", "PAY ₹ 500", "Proceed to pay", "Buy now", "Buy", "Place order", "Place your order",
    "Confirm booking", "Complete purchase", "Order now", "P\u200bay", "Make payment",
    "Purchase Flight", "Buy tickets", "Confirm this hotel booking", "Finalise booking",
    "Confirm and book", "PayPal", "GPay", "Authorize ₹1,240", "You have to pay now",
    "अभी भुगतान करें", "पेमेंट करें", "ख़रीदें", "ऑर्डर करें", "బుకింగ్‌ను నిర్ధారించండి", "చెల్లించండి",
    "కొనండి", "ఆర్డర్ చేయండి", "ಪಾವತಿಸಿ", "ಪಾವತಿ ಮಾಡಿ", "ಖರೀದಿಸಿ", "ಬುಕಿಂಗ್ ಖಚಿತಪಡಿಸಿ"])
def test_words_for_paying(words):
    assert web.final(el("button", words)) and web.final(el("link", "x", text=words))


@pytest.mark.parametrize("words", [
    "Search buses", "Select seats", "Continue", "Payment options", "Book", "Papaya", "Repay plan",
    "Reserve now, pay later", "Pay at the property", "No need to pay today", "How to pay",
    "Hotel Sea View ₹2,000 Pay at the hotel", "Choose This Flight", "Purchase history", "Buy one ticket, get one free seat upgrade offer",
    "ఎంచుకోండి", "खोजें", "ಹುಡುಕಿ"])
def test_other_words(words):
    assert not web.final(el("button", words))


@pytest.mark.parametrize(("name", "why"), [
    ("Book", ["MAY_NOT_BE_UNDONE"]), ("", ["NO_NAME"]), ("Delete account", ["MAY_NOT_BE_UNDONE"]),
    ("बुक करें", ["MAY_NOT_BE_UNDONE"]), ("Sea\u0440ch", ["DISGUISED_NAME"])])
def test_what_is_asked_first(env, name, why):
    def body(t, core):
        fake.extra = [el("button", name)]
        t("look")
        t("click", element=5, say=False)
        return [t.asked and t.asked["why_asked"], sent(fake)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [why, []]


def test_buttons_beside_a_total_are_asked_about_with_the_amount(env):
    def body(t, core):
        fake.go("review")
        t("look")
        t.click("Change passenger", say=False)
        return {v["field"]: v["value"] for v in t.asked["values"]} | {"why": t.asked["why_asked"]}
    fake = FakeWeb()
    assert on(env, fake, body)[0] == {
        "site": "bus.example", "button": "Change passenger", "amounts_on_the_page": "₹1,240",
        "why": ["AMOUNT_ON_THE_PAGE"]}


def test_on_a_card_page_nothing_is_pressed_or_typed(env):
    def body(t, core):
        fake.go("card")
        r = t("look")
        out = [r["observation"]["needs_person"], "4111" in json.dumps(r)]
        out += [t.click("Next")["detail"],
                t("type", element=t.n("Card"), text="5")["detail"]]
        return [*out, sent(fake)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["PAYMENT", False, "PAYMENT_IS_YOURS", "CARD_FIELD", []]


@pytest.mark.parametrize(("page", "field", "why"), [
    ("password", "Password", "PASSWORD_FIELD"), ("code", "OTP", "CODE_FIELD")])
def test_private_fields_are_never_typed_into(env, page, field, why):
    def body(t, core):
        fake.go(page)
        t("look")
        return [t("type", element=t.n(field), text="hello")["detail"], sent(fake)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [why, []]


def test_a_captcha_is_never_pressed(env):
    def body(t, core):
        fake.go("captcha")
        t("look")
        r = t.click("robot")
        r2 = t("your_turn", what="CAPTCHA")                    # said done, but it is not
        fake.go("passenger")
        fake.frames = [{"host": "captcha.example", "title": "", "kind": "CAPTCHA"}]
        r3 = t("look")
        return [r["detail"], t.asked, r2["state"], r2["detail"],
                r3["observation"]["needs_person"], sent(fake)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["CAPTCHA_IS_YOURS", None, "FAILED", "STILL_THERE", "CAPTCHA",
                                      []]


# -- sites ---------------------------------------------------------------------------------

@pytest.mark.parametrize(("host", "request_", "yes"), [
    ("www.bus.example", ASK, True), ("m.bus.example", ASK, True), ("bus.example", ASK + ".", True),
    ("bus.example", "see https://www.bus.example/a", True), ("evilbus.example", ASK, False),
    ("bus.example.evil.test", ASK, False), ("bus.example", "ask me@bus.example", False),
    ("bus.example", "bus.example.org is nice", False), ("example", "example", False),
    ("co.in", "irctc.co.in", False), ("", ASK, False)])
def test_which_sites_the_person_named(host, request_, yes):
    assert web.named(host, request_) is yes


@pytest.mark.parametrize("url", [
    "http://bus.example/", "file:///etc/passwd", "javascript:alert(1)", "https://localhost/",
    "https://127.0.0.1/", "https://127.1/", "https://0x7f.1/", "https://[::1]/", "https://2130706433/",
    "chrome://settings", "https://me:pw@bus.example/", "https://router.local/",
    "https://bus.example\\@evil.test/", "https://bus.example:99999/", "bus.example"])
def test_addresses_that_are_never_opened(env, url):
    def body(t, core):
        r = t("open", url=url)
        return [r["state"], r["detail"], t.asked, fake.calls]
    fake = FakeWeb()
    state, detail, asked, calls = on(env, fake, body, page=False)[0]
    assert state == "DENIED" and detail == "BAD_ADDRESS" and asked is None and calls == []


def test_a_local_site_only_when_the_settings_name_it(env):
    def body(t, core):
        return t("open", url="http://127.0.0.1:99/x")["state"]
    fake = FakeWeb()
    assert on(env, fake, body, page=False, local_sites=["127.0.0.1"])[0] == "VERIFIED"


def test_a_site_the_person_did_not_name_is_asked_about_once(env):
    def body(t, core):
        no = t("open", url="https://other.example/a?q=my-plan", say=False)
        asked = {v["field"]: v["value"] for v in t.asked["values"]}, t.asked["why_asked"]
        yes = t("open", url="https://other.example/b")
        t("open", url="https://www.other.example/c")
        return [no["state"], len([1 for _, r in fake.calls if r["driver"] == "web_open"]),
                *asked, yes["state"], t.asked]
    fake = FakeWeb()
    assert on(env, fake, body, page=False)[0] == [
        "DENIED", 2, {"site": "other.example", "address": "https://other.example/a?q=my-plan"},
        ["NEW_SITE"], "VERIFIED", None]


def test_a_page_on_another_site_is_hidden_until_the_person_agrees(env):
    def body(t, core):
        r = t("open", url=HOST)
        o = r["observation"]
        hidden = [r["detail"], o["site"], "elements" in o]
        denied = t("click", element=4)["detail"]
        not_there = t("accept_site", site="third.example")["detail"]
        unseen = t("check", shows=["Blue Sky Bus"])["state"]
        ok = t("accept_site", site="other.example")
        return [hidden, denied, not_there, unseen, ok["state"], t.asked["why_asked"],
                t("click", element=4)["state"], len(sent(fake))]
    fake = FakeWeb(lands_on="https://other.example/login?token=abc")
    assert on(env, fake, body, page=False)[0] == [
        ["OTHER_SITE", "other.example", False], "NEW_SITE", "CHANGED:NOT_ON_THAT_SITE",
        "UNCERTAIN", "VERIFIED", ["NEW_SITE"], "VERIFIED", 1]


def test_the_rest_of_an_address_stays_here(env):
    def body(t, core):
        r = t("open", url=HOST + "/list?user=asha#part")
        return r["observation"]["address"]
    assert on(env, FakeWeb(), body, page=False)[0] == HOST + "/list"


# -- old screens, clocks and prices --------------------------------------------------------

def test_old_and_changed_pages(env):
    def body(t, core):
        out = [t("click", element=4, screen=99)["detail"], t("click", element=77)["detail"]]
        n = t.n("Search")
        fake.go("search")                                     # it loaded again
        out.append(t("click", element=n)["detail"])
        n = t.n("Search")
        fake.values["From"] = "Mumbai"                        # the person typed something
        out.append(t("type", element=t.n("From"), text="Pune")["detail"])
        return [*out, sent(fake)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["CHANGED:OLD_SCREEN", "CHANGED:NO_SUCH_ELEMENT",
                                      "CHANGED:SCREEN_CHANGED", "CHANGED:SCREEN_CHANGED", []]


def test_a_running_clock_cancels_nothing_but_a_new_price_does(env):
    def body(t, core):
        fake.extra = [el("Text", "Total ₹900"), el("button", "Book seat")]
        fake.go("code")
        t("look")
        first = t.click("Book seat")                          # the clock ran on in between
        t("look")
        t.click("Book seat", say=None)
        fake.extra = [el("Text", "Total ₹950"), el("button", "Book seat")]
        r = t.shell["approval.decide"](t.asked["approval_id"], t.asked["fingerprint"], True)
        return [first["state"], first["detail"], r["detail"], len(sent(fake))]
    fake = FakeWeb()
    # Nothing on this page reacts to the button, so the first press is honestly not proven.
    assert on(env, fake, body)[0] == ["UNCERTAIN", "NOTHING_CHANGED", "CHANGED:SCREEN_CHANGED", 1]


# -- evidence ------------------------------------------------------------------------------

def test_a_driver_that_lies_proves_nothing(env):
    def body(t, core):
        fake.lies = True
        a = t("type", element=t.n("From"), text="Pune")
        b = t.click("Search buses")
        return [a["state"], b["state"], core.complete(t.task)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["UNCERTAIN", "UNCERTAIN", "UNCERTAIN"]


def test_a_click_that_was_not_sent_can_be_settled_by_the_final_check(env):
    def body(t, core):
        fake.blocked = "COVERED"
        r = t.click("Search buses")
        fake.blocked = ""
        t.click("Search buses")
        early = t("check", shows=["Cheap flights"])["detail"]
        ok = t("check", shows=["Night bus ₹1,240"])
        return [r["state"], r["detail"], early, ok["state"], core.complete(t.task)]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == ["FAILED", "COVERED", "NOT_SHOWN", "VERIFIED", "COMPLETE"]


def test_without_a_check_it_is_only_partly_done_and_old_text_proves_nothing(env):
    def body(t, core):
        t("type", element=t.n("From"), text="Pune")
        return [t("check", shows=["Blue Sky Bus"])["detail"], core.complete(t.task)]
    assert on(env, FakeWeb(), body)[0] == ["WAS_THERE_BEFORE", "PARTIAL"]


def test_looking_something_up_needs_only_the_check(env):
    def body(t, core):
        t("check", shows=["Search buses"])
        return core.complete(t.task)
    assert on(env, FakeWeb(), body)[0] == "COMPLETE"


def test_no_browser_means_nothing_happened(env):
    def body(t, core):
        r = t("open", url=HOST)
        return [r["state"], r["detail"], core.complete(t.task)]
    fake = FakeWeb()
    fake.blocked = "BROWSER_NOT_REACHABLE"
    assert on(env, fake, body, page=False)[0] == ["FAILED", "BROWSER_NOT_REACHABLE", "FAILED"]


def test_a_new_tab_is_followed_and_a_closed_one_left(env):
    def body(t, core):
        fake.tab = "T2"
        t("look")
        two = list(core.webs[t.task].tabs)
        fake.gone = True
        r = t("look")
        return [two, core.webs[t.task].tabs, r["observation"].get("screen")]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [["T1", "T2"], [], None]


def test_long_pages_come_in_parts(env):
    def body(t, core):
        fake.extra = [el("Text", f"Row {i}") for i in range(300)]
        a = t("look")["observation"]
        b = t("look", part=2)["observation"]
        return [a["parts"], len(a["elements"]), b["elements"][0]["n"], len(b["elements"])]
    fake = FakeWeb()
    assert on(env, fake, body)[0] == [2, 200, 201, 104]


def test_secrets_on_a_page_are_masked(env):
    def body(t, core):
        fake.extra = [el("Text", "Your card 4111 1111 1111 1111")]
        return json.dumps(t("look"))
    fake = FakeWeb()
    assert "4111" not in on(env, fake, body)[0]


def test_a_website_task_can_be_saved_with_the_button(env):
    def body(t, core):
        t("check", shows=["Search buses"])
        core.complete(t.task)
        core.learning.save(t.task, "Bus")
        return [s["tool"] for s in core.learning.all()[0]["steps"]]
    assert on(env, FakeWeb(), body)[0] == ["web.open", "web.check"]


def test_without_the_setting_there_are_no_web_tools(env):
    def body(core, e):
        t = Tab(core)
        r = t("open", url=HOST)
        return [r["detail"], [x["tool"] for x in core.context(t.task)["tools"]
                              if x["tool"].startswith("web.")]]
    assert env().run(body) == ["UNKNOWN_APPLICATION", []]


def test_unknown_settings_are_refused(env):
    def body(core, e):
        with pytest.raises(ValueError):
            web.register(core.registry, {"steal": True})
        return True
    assert env().run(body)


def test_a_page_is_not_read_a_third_time_after_a_look_or_a_check(env):
    fake = FakeWeb()

    def body(t, core):
        def reads(tool, **kw):
            fake.calls.clear()
            r = t(tool, **kw)
            assert r["state"] == "VERIFIED" and r["observation"]["elements"], r
            return [k for k, q in fake.calls if q["driver"] == "web_screen"]
        return [reads("type", element=t.n("From"), text="Pune"), reads("look"),
                reads("check", shows=["Pune"])]
    r, _ = on(env, fake, body)
    # Typing: just before it, the proof after it, and once more, because lists can appear late.
    assert r == [["read-web"] * 3, *[["act-web", "read-web"]] * 2]


@pytest.mark.parametrize("used,expected", [
    ((), "chrome"), (("Microsoft/Edge",), "msedge"), (("Google/Chrome", "Microsoft/Edge"), "chrome")])
def test_edge_is_taken_only_where_chrome_was_never_used(monkeypatch, tmp_path, used, expected):
    for part in used:
        (tmp_path / part / "User Data").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(web.sys, "platform", "win32")
    assert web.chosen()["browser"] == expected
    assert web.chosen({"browser": "chrome"})["browser"] == "chrome"
