"""Mouse and keyboard tools against an invented desktop. The real one is in test_22."""

import pytest

from deskpilot.agent_host.scripted import make
from deskpilot.core.broker import desktop
from testlab.fake_desktop import FakeDesktop


class Hand:
    """Proposes desktop actions the way the planner does."""

    def __init__(self, core, e):
        self.core, self.task, self.screen = core, e.task, 0

    def __call__(self, tool, **args):
        t = self.core.tools.get("desktop." + tool)
        if "screen" in t.args.model_fields and "screen" not in args:
            args["screen"] = self.screen
        raw = make(self.task, t.name, args, t.kind)
        raw["target_app"] = {"app_id": "desktop", "object_type": "window", "object_id": None}
        r = self.core.propose(raw)
        if isinstance(r.observation, dict) and "screen" in r.observation:
            self.screen = r.observation["screen"]
        return r

    def finish(self):
        return self.core.complete(self.task)


def on(env, body, fake):
    def inside(core, e):
        fake.attach(core)
        desktop.register(core.registry)
        return body(Hand(core, e), core)
    return env().run(inside)


def test_a_sum_is_complete_only_after_a_proven_check(env):
    def body(do, core):
        a = do("open", app="calculator")
        b = do("press", app="calculator", keys=["1", "2", "Enter"])
        assert a.state == b.state == "VERIFIED" and a.grade == b.grade == "B", (a, b)
        assert b.observation["elements"][0] == {"n": 1, "role": "Text", "name": "Result",
                                                "value": "3"}
        c = do("check", app="calculator", shows=["3"])
        assert (c.state, c.grade) == ("VERIFIED", "B"), c
        return do.finish()
    assert on(env, body, FakeDesktop()) == "COMPLETE"


def test_without_the_check_it_is_only_partly_done(env):
    def body(do, core):
        do("open", app="calculator")
        assert do("click", app="calculator", element=2).state == "VERIFIED"
        return do.finish()
    assert on(env, body, FakeDesktop()) == "PARTIAL"


@pytest.mark.parametrize(("shows", "why"), [("8", "NOT_SHOWN"), ("Add", "WAS_THERE_BEFORE")])
def test_the_check_cannot_be_fooled_with_old_or_missing_text(env, shows, why):
    def body(do, core):
        do("open", app="calculator")
        do("click", app="calculator", element=2)
        r = do("check", app="calculator", shows=[shows])
        return [r.state, r.detail, do.finish()]
    assert on(env, body, FakeDesktop()) == ["FAILED", why, "PARTIAL"]


def test_a_driver_that_lies_is_not_believed(env):
    def body(do, core):
        do("open", app="calculator")
        r = do("click", app="calculator", element=2)
        return [r.state, r.detail, do.finish()]
    assert on(env, body, FakeDesktop(lies=True)) == ["UNCERTAIN", "NOTHING_CHANGED", "UNCERTAIN"]


def test_a_click_that_never_happened_says_why_and_can_be_tried_again(env):
    fake = FakeDesktop(blocked="USER_MOVED_THE_MOUSE")

    def body(do, core):
        do("open", app="calculator")
        r = do("click", app="calculator", element=2)
        assert (r.state, r.effect, r.detail) == ("FAILED", "ABSENT", "USER_MOVED_THE_MOUSE")
        fake.blocked = ""
        assert do("click", app="calculator", element=2).state == "VERIFIED"
        assert do("check", app="calculator", shows=["7"]).state == "VERIFIED"
        return do.finish()
    assert on(env, body, fake) == "COMPLETE"


def test_an_old_screen_number_is_refused_and_the_new_screen_comes_back(env):
    fake = FakeDesktop()

    def body(do, core):
        do("open", app="calculator")
        do("click", app="calculator", element=2)
        again = do("click", app="calculator", element=2, screen=1)
        assert (again.state, again.detail) == ("REFUSED", "DUPLICATE_EFFECT")
        r = do("click", app="calculator", element=3, screen=1)
        assert (r.state, r.detail) == ("CANCELLED", "CHANGED:OLD_SCREEN")
        assert r.observation["screen"] == 3
        fake.shown = "changed by someone else"
        r = do("press", app="calculator", keys=["1"])
        assert (r.state, r.detail) == ("CANCELLED", "CHANGED:SCREEN_CHANGED")
        return len(fake.pressed)
    assert on(env, body, fake) == 2


def test_a_change_by_someone_else_is_no_proof_of_keys_that_were_not_sent(env):
    """Seen on 28 December 2026 in the older Calculator: nothing was sent, its menus went away, and
    the step counted as VERIFIED."""
    fake = FakeDesktop()
    fake.hand, fake.meanwhile = 1, "9"

    def body(do, core):
        do("open", app="calculator")
        r = do("press", app="calculator", keys=["1", "2"])
        return [r.state, r.detail, r.effect, fake.shown]
    assert on(env, body, fake) == ["UNCERTAIN", "USER_MOVED_THE_MOUSE", "UNKNOWN", "09"]


def test_a_window_that_lost_the_keyboard_is_the_same_window(env):
    """On 28 December 2026: Calculator was opened, then another window came to the front."""
    fake = FakeDesktop()

    def body(do, core):
        fake.focus = 0
        do("open", app="calculator")
        fake.focus = None
        r = do("press", app="calculator", keys=["1", "2"])
        assert r.state == "VERIFIED", r
        fake.focus, fake.lies = 1, True            # in front again, and the keys did nothing
        r = do("press", app="calculator", keys=["3"])
        assert (r.state, r.detail) == ("UNCERTAIN", "NOTHING_CHANGED")
        do("look", app="calculator")
        fake.focus = 2                             # inside the window the keyboard went elsewhere
        r = do("press", app="calculator", keys=["4"])
        assert (r.state, r.detail) == ("CANCELLED", "CHANGED:SCREEN_CHANGED")
        return len(fake.pressed)
    assert on(env, body, fake) == 3


@pytest.mark.parametrize("name", ["Delete", "Send", "Don't Save", "Empty Recycle Bin", ""])
def test_a_risky_button_needs_the_person(env, name):
    fake = FakeDesktop(extra=[("Button", name, "", [])])

    def body(do, core):
        do("open", app="calculator")
        r = do("click", app="calculator", element=4)
        assert r.state == "AWAITING_APPROVAL"
        v = core.approval_view(r.operation_id)
        assert v["values"][1]["value"] == (name or "a Button without a name")
        assert len(fake.pressed) == 1
        core.decide(v["approval_id"], v["fingerprint"], False)
        do("click", app="calculator", element=2)
        do("check", app="calculator", shows=["7"])
        assert [p[0] for p in fake.pressed] == ["open", "click"]
        return do.finish()
    assert on(env, body, fake) == "PARTIAL"                      # the refused step was never done


def test_yes_is_risky_when_the_question_is(env):
    question = ("Text", "Report.txt already exists. Do you want to replace it?", "", [])
    fake = FakeDesktop(extra=[question, ("Button", "Yes", "", [])])

    def body(do, core):
        do("open", app="calculator")
        return [do("click", app="calculator", element=5).state,
                do("press", app="calculator", keys=["Enter"]).state]
    assert on(env, body, fake) == ["AWAITING_APPROVAL"] * 2


def test_passwords_are_neither_typed_nor_read(env):
    fake = FakeDesktop(extra=[("Edit", "Password", "", ["password"])])

    def body(do, core):
        do("open", app="notepad")
        r = do("type", app="notepad", element=2, text="hello")
        return [r.state, r.detail]
    assert on(env, body, fake) == ["CANCELLED", "CHANGED:PASSWORD_FIELD"]


def test_a_card_number_on_the_screen_is_hidden_from_the_model(env):
    fake = FakeDesktop(extra=[("Text", "Card 4111 1111 1111 1111", "", [])])

    def body(do, core):
        return str(do("open", app="notepad").observation)
    seen = on(env, body, fake)
    assert "4111" not in seen and "Card [" in seen


def test_typed_text_is_compared_with_the_field(env):
    def body(do, core):
        do("open", app="notepad")
        a = do("type", app="notepad", element=1, text="one\ntwo")
        b = do("type", app="notepad", element=1, text="three", replace=True)
        c = do("check", app="notepad", shows=["three"])
        return [a.state, b.state, c.state, do.finish()]
    assert on(env, body, FakeDesktop()) == ["VERIFIED"] * 3 + ["COMPLETE"]


@pytest.mark.parametrize("start", ["", "Tea", "Tea\n"])
@pytest.mark.parametrize("text", ["Milk", "\nMilk"])
def test_a_new_line_never_adds_an_empty_one(env, start, text):
    fake = FakeDesktop()
    fake.text = start

    def body(do, core):
        do("open", app="notepad")
        return do("type", app="notepad", element=1, text=text, new_line=True).state, fake.text
    assert on(env, body, fake) == ["VERIFIED", "Tea\nMilk" if start else "Milk"]


def test_a_new_line_that_joined_the_last_one_is_not_accepted(env):
    fake = FakeDesktop()
    fake.text = "Tea\n"
    call = fake.call

    def joins(kind, req):
        if req["driver"] == "desktop_type":
            fake.text = "Tea"
        return call(kind, req)
    fake.call = joins

    def body(do, core):
        do("open", app="notepad")
        return do("type", app="notepad", element=1, text="Milk", new_line=True).state, fake.text
    assert on(env, body, fake) == ["UNCERTAIN", "TeaMilk"]


def test_only_allowed_apps_and_only_windows_it_opened(env):
    fake = FakeDesktop()

    def body(do, core):
        a = do("look", app="notepad")
        b = do("open", app="mail")
        c = do("open", app="calculator", path="/etc/passwd")
        return [a.state, a.detail, b.state, b.detail, c.state, fake.pressed]
    assert on(env, body, fake) == ["CANCELLED", "CHANGED:OPEN_THE_APP_FIRST", "CANCELLED",
                                   "CHANGED:APP_NOT_ALLOWED", "DENIED", []]


@pytest.mark.parametrize("exe", ["cmd.exe", "PowerShell.exe", r"C:\Windows\regedit.exe"])
def test_programs_that_run_commands_can_never_be_added(exe):
    with pytest.raises(ValueError, match="may not control"):
        desktop.allowed({"x": {"start": exe, "programs": ["notepad.exe"]}})


def test_the_address_bar_of_explorer_is_closed():
    """Typing a program name there and pressing Enter would start it."""
    from deskpilot.core.broker.tools import Context
    s = desktop.Screens()
    s.windows["explorer"] = {"hwnd": 1, "pid": 1}
    bar = {"n": 1, "id": [1], "role": "Edit", "name": "Address Bar", "auto": "TextBox",
           "value": "", "state": [], "rect": [0, 0, 9, 9]}
    file = {**bar, "n": 2, "id": [2], "role": "ListItem", "name": "tool"}
    kind = {**bar, "n": 3, "id": [3], "name": "Type", "auto": "System.ItemTypeText",
            "value": "Application"}
    s.add("explorer", {"title": "Docs", "elements": [bar, file, kind]})
    ctx = Context({}, [], screens=s)
    typed = desktop.TypeText(app="explorer", screen=1, element=1, text="cmd")
    assert desktop.still_the_same(typed, ctx, None) == "ADDRESS_BAR"
    double = desktop.Click(app="explorer", screen=1, element=2, double=True)
    assert desktop.cautions(double, ctx) == ("OPENS_OR_DELETES_A_FILE",)
    kind["value"] = "File folder"
    assert desktop.cautions(double, ctx) == ()
    enter = desktop.Press(app="explorer", screen=1, keys=("Enter",))
    assert desktop.cautions(enter, ctx) == ("OPENS_OR_DELETES_A_FILE",)


def test_unsaved_changes_do_not_pass_the_check():
    from deskpilot.core.broker.tools import Context
    s = desktop.Screens()
    s.windows["notepad"], s.first["notepad"] = {"hwnd": 1, "pid": 1}, []
    now = {"title": "*a.txt - Notepad", "elements": [
        {"n": 1, "role": "Edit", "name": "Text", "value": "Milk", "state": []}]}

    def back(**kw):
        f = desktop.check_back(desktop.Check(app="notepad", shows=("Milk",), **kw),
                               Context({}, [], screens=s), None,
                               lambda r: {"outcome": "RESPONDED", "body": now}, now)
        return f.records[0]["shows"], f.detail
    assert back() == (False, "CHANGES_ARE_NOT_SAVED")
    assert back(unsaved_is_fine=True) == (True, "")
    now["title"] = "a.txt - Notepad"
    assert back() == (True, "")


def test_ctrl_and_s_are_joined_but_nothing_forbidden_gets_in():
    ok = desktop.Press.model_validate_json('{"app":"notepad","screen":1,"keys":["Ctrl","s"]}')
    assert ok.keys == ("Ctrl+S",)
    for keys in ('["Ctrl","V"]', '["Alt","F4"]', '["Win"]', '["Ctrl"]'):
        with pytest.raises(ValueError):
            desktop.Press.model_validate_json('{"app":"notepad","screen":1,"keys":%s}' % keys)


def test_the_model_is_reminded_of_the_check(env):
    """A model that says finish too early gets one more chance, and it is told why."""
    import json

    from deskpilot.agent_host.planner import Planner
    script = iter([("desktop.open", {"app": "calculator"}),
                   ("desktop.press", {"app": "calculator", "screen": 1, "keys": ["1", "2"]}),
                   ("finish", {}),
                   ("desktop.check", {"app": "calculator", "shows": ["3"]}), ("finish", {})])

    def body(do, core):
        class Port:
            propose = staticmethod(lambda raw: core.propose(raw).as_dict())
            wait = staticmethod(lambda r: r)
            history = staticmethod(list)

        def ask(messages):
            assert "calculator" in messages[0]["text"]
            name, args = next(script)
            return {"action": {"action": name, "arguments": args, "reason": "",
                               "expected_effect": {}}}
        p = Planner(Port, do.task, core.context(do.task), ask,
                    lambda gave_up: core.complete(do.task, gave_up))
        return [p.run(), json.dumps(p.steps).count("Not finished yet")]
    assert on(env, body, FakeDesktop()) == ["COMPLETE", 1]


def planned(do, core, script, before_ask=lambda messages: None):
    """The real planner with a model that says what `script` says. Returns it and its result."""
    from deskpilot.agent_host.planner import Planner
    script, asked = iter(script), []

    class Port:
        propose = staticmethod(lambda raw: core.propose(raw).as_dict())
        wait = staticmethod(lambda r: r)
        history = staticmethod(list)

    def ask(messages):
        asked.append(messages)
        before_ask(messages)
        name, args = next(script)
        return {"action": {"action": name, "arguments": args, "reason": "", "expected_effect": {}}}
    p = Planner(Port, do.task, core.context(do.task), ask,
                lambda gave_up: core.complete(do.task, gave_up))
    return p.run(), p.why, asked


OPEN = ("desktop.open", {"app": "calculator"})
SUM = ("desktop.press", {"app": "calculator", "screen": 1, "keys": ["1", "2"]})
CHECK = ("desktop.check", {"app": "calculator", "shows": ["3"], "finish": True})


def test_a_proven_check_can_end_the_task_without_another_question_to_the_model(env):
    def body(do, core):
        outcome, why, asked = planned(do, core, [OPEN, SUM, CHECK])
        return outcome, why, len(asked)
    assert on(env, body, FakeDesktop()) == ["COMPLETE", "FINISH", 3]


@pytest.mark.parametrize("end", ["finish", "give_up"])
def test_a_check_that_is_not_proven_never_ends_the_task(env, end):
    wrong = ("desktop.check", {**CHECK[1], "shows": ["4"]})

    def body(do, core):
        outcome, why, asked = planned(do, core, [OPEN, SUM, wrong, *[("finish", {})] * 2, (end, {})])
        return outcome, len(asked), "NOT_SHOWN" in asked[3][-1]["text"]
    assert on(env, body, FakeDesktop()) == ["PARTIAL", 6, True]


def test_the_model_must_look_first_when_the_check_shows_something_new(env):
    fake = FakeDesktop()

    def body(do, core):
        def later(messages):
            if len(messages) == 6:                 # it has seen the sum, and now it checks
                fake.extra = [("Text", "An error came up", "", [])]
        outcome, why, asked = planned(do, core, [OPEN, SUM, CHECK, ("finish", {})], later)
        return outcome, len(asked), "An error came up" in asked[3][-1]["text"]
    assert on(env, body, fake) == ["COMPLETE", 4, True]


def test_only_a_check_can_end_the_task(env):
    def body(do, core):
        press = ("desktop.press", {**SUM[1], "finish": True})
        outcome, why, asked = planned(do, core, [OPEN, press, ("give_up", {})])
        return outcome, len(asked), '"DENIED"' in asked[2][-1]["text"]
    assert on(env, body, FakeDesktop()) == ["PARTIAL", 3, True]


def test_an_old_screen_is_sent_without_what_the_next_one_repeats(env):
    import json
    fake = FakeDesktop(extra=[("Button", f"Key {i}", "", []) for i in range(30)])

    def body(do, core):
        _, _, asked = planned(do, core, [OPEN, SUM, CHECK, ("finish", {})])
        return [[json.loads(m["text"])["observation"] for m in ms if m["role"] == "tool"]
                for ms in asked]
    seen = on(env, body, fake)
    assert len(seen[1][0]["elements"]) == 33 and "left_out" not in seen[1][0]       # the newest
    old, new = seen[2]
    assert old["elements"] == [{"n": 1, "role": "Text", "name": "Result", "value": "0"}]
    assert old["left_out"].startswith("32 ") and len(new["elements"]) == 33


def test_two_equal_elements_are_not_taken_for_one():
    from deskpilot.agent_host.planner import without_same
    row = lambda n: {"n": n, "role": "ListItem", "name": "Tea"}  # noqa: E731
    left = without_same({"screen": 1, "elements": [row(1), row(2)]}, {"elements": [row(7)]})
    assert left["elements"] == [row(2)] and left["left_out"].startswith("1 ")


def reads(fake, do, tool, **args):
    calls, real = [], fake.call
    fake.call = lambda kind, req: (calls.append([kind, req["driver"]]), real(kind, req))[1]
    r = do(tool, **args)
    fake.call = real
    return r, [k for k, d in calls if d == "desktop_screen"]


def test_a_look_is_still_read_twice_by_two_processes_but_not_a_third_time(env):
    fake = FakeDesktop()

    def body(do, core):
        do("open", app="calculator")
        press, a = reads(fake, do, "press", app="calculator", keys=["1", "2"])
        look, b = reads(fake, do, "look", app="calculator")
        check, c = reads(fake, do, "check", app="calculator", shows=["3"])
        failed, d = reads(fake, do, "check", app="calculator", shows=["4"])
        assert [press.state, look.state, check.state, failed.state] == [*["VERIFIED"] * 3, "FAILED"]
        assert look.observation["elements"] == check.observation["elements"]
        assert check.observation["screen"] == 4 and failed.observation["screen"] == 5
        return a, b, c, d[-1]
    twice = ["act-desktop", "read-desktop"]
    # An action: just before it, the proof after it, and once more for the agent.
    assert on(env, body, fake) == [["read-desktop"] * 3, twice, twice, "read-desktop"]


def test_a_window_that_was_still_moving_is_read_again_for_the_agent(env):
    fake = FakeDesktop()

    def body(do, core):
        do("open", app="calculator")
        real = fake.call
        fake.call = lambda kind, req: {**real(kind, req), "detail_code": "MOVING"}
        return len(reads(fake, do, "look", app="calculator")[1])
    assert on(env, body, fake) == 3


# -- secrets that only their place gives away ------------------------------------------------

def at(x, y, role, name, value="", w=60):
    return role, name, value, [x, y, w, 20]


def seen_by_model(*elements, unlisted=()):
    from deskpilot.core.privacy.vault import Vault
    make = lambda i, e: {"n": i, "id": [i], "role": e[0], "name": e[1], "value": e[2],  # noqa: E731
                         "state": [], "auto": "", "rect": e[3]}
    s = {"screen": 1, "app": "x", "title": "Window",
         "elements": [make(i + 1, e) for i, e in enumerate(elements)],
         "unlisted": [make(0, e) for e in unlisted]}
    vault = Vault()
    return vault.mask_all(desktop.for_model(s, vault))["elements"]


@pytest.mark.parametrize("name", [
    "PIN", "Enter your UPI PIN", "MPIN", "OTP", "CVV", "Security code", "Card number", "Passcode",
    "పిన్", "పాస్‌వర్డ్", "ಪಿನ್", "ಒಟಿಪಿ", "पिन", "पासवर्ड", "ओटीपी"])
def test_a_short_value_in_a_secret_field_never_reaches_the_model(name):
    own = seen_by_model(at(0, 0, "Edit", name, "4711"))
    label = seen_by_model(at(0, 0, "Text", name), at(70, 0, "Edit", "", "4711"),
                          at(0, 40, "Text", "Name"), at(70, 40, "Edit", "", "Asha"))
    text = seen_by_model(at(0, 0, "Text", name), at(70, 0, "Text", "4711"))
    assert "4711" not in str([own, label, text])
    assert own[0]["name"] == name and own[0]["value"] == "[FIELD_1]"     # it still sees the field
    assert label[1]["value"] == "[FIELD_1]" and label[3]["value"] == "Asha"


def test_code_boxes_and_labels_that_are_not_listed():
    boxes = [at(70 + i * 30, 0, "Edit", f"Digit {i + 1}", str(d), 25) for i, d in enumerate([4, 7, 1])]
    assert [e.get("value", "") for e in seen_by_model(at(0, 0, "Text", "Enter OTP"), *boxes)] == \
        ["", "[FIELD_1]", "[FIELD_2]", "[FIELD_3]"]
    left = seen_by_model(at(70, 0, "Edit", "", "4711"), unlisted=[at(0, 0, "Group", "PIN")])
    above = seen_by_model(at(0, 25, "Edit", "", "4711"), unlisted=[at(0, 0, "Group", "PIN")])
    card = seen_by_model(*(at(70 * i, 0, "Edit", "", x) for i, x in enumerate(
        ["4111", "1111", "1111", "1111"])))
    assert "4711" not in str([left, above]) and "11" not in str([e["value"] for e in card])


def test_what_is_harmless_stays_visible():
    rows = [at(0, 0, "Text", "Result", "4711"), at(0, 40, "Edit", "Text Editor", "Room 12, 4711"),
            at(0, 100, "ListItem", "Card list.txt", "12 KB"), at(0, 200, "Text", "Shipping pins"),
            at(70, 200, "Edit", "Count", "12"), at(0, 300, "Button", "Account"),
            at(70, 300, "Edit", "Year", "2026")]
    shown = seen_by_model(*rows)
    assert [e.get("value", "") for e in shown] == [r[2] for r in rows]


@pytest.mark.parametrize("text", ["my PIN 4711", "OTP is 482 913", "UPI PIN 4711.", "code: PIN: 4711"])
def test_a_pin_in_a_sentence_is_hidden(text):
    assert not {"4711", "482", "913"} & set("".join(
        c if c.isalnum() else " " for c in seen_by_model(at(0, 0, "Edit", "Notes", text))[0]["value"]).split())


def test_a_pin_on_the_screen_is_nowhere_in_what_the_agent_gets(env):
    fake = FakeDesktop(extra=[("Edit", "PIN", "4711", []), ("Text", "PIN", "", []),
                              ("Edit", "", "4712", [])])

    def body(do, core):
        a = do("open", app="notepad")
        b = do("type", app="notepad", element=1, text="hello")
        c = do("look", app="notepad")
        # Without the random numbers of the steps, which can hold these digits by chance.
        return str([(x.detail, x.observation) for x in (a, b, c)]), b.state, c.state
    seen, typed_, looked = on(env, body, fake)
    assert "471" not in seen and [typed_, looked] == ["VERIFIED", "VERIFIED"]


@pytest.mark.parametrize("word", ["calcolator", "Calculator", "calc ulator", "క్యాలిక్యులేటర్", ""])
def test_a_wrong_app_name_opens_nothing_and_names_the_right_ones(env, word):
    """Such words come from the speech model. The model may correct one. Code never does."""
    def body(do, core):
        a = do("open", app=word)
        return a.state, a.observation, do.finish()
    state, seen, outcome = on(env, body, FakeDesktop())
    assert state in ("CANCELLED", "DENIED") and outcome in ("FAILED", "BLOCKED")
    assert seen == {"no_such_app": True, "apps_you_may_open": ["notepad", "calculator",
                                                              "explorer"]}


def test_after_a_wrong_name_the_right_one_can_be_opened(env):
    def body(do, core):
        a = do("open", app="calcolator")
        b = do("open", app="calculator")
        do("press", app="calculator", keys=["1", "Enter"])
        do("check", app="calculator", shows=["1"])
        return [a.state, b.state, "apps_you_may_open" in b.observation, do.finish()]
    assert on(env, body, FakeDesktop()) == ["CANCELLED", "VERIFIED", False, "COMPLETE"]


def test_other_mistakes_do_not_speak_of_names(env):
    def body(do, core):
        return [do("open", app="calculator", colour="red").observation,
                do("look", app="notepad").observation]
    assert on(env, body, FakeDesktop()) == [
        None, {"app": "notepad", "window": "It is closed, or it cannot be read."}]
