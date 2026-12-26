"""A saved desktop task is repeated without a model, and the film of a run. Both against an
invented desktop. The real applications are in test_22."""

import json
import re
from types import SimpleNamespace

import pytest
from PIL import Image

from deskpilot.agent_host.replay import Replay
from deskpilot.core.broker import desktop
from deskpilot.core.learning import saved as L
from deskpilot.core.main import Program
from testlab.fake_desktop import FakeDesktop
from tests.test_17_planner import plan
from tests.test_24_learning import again, s

CARD = "4111 1111 1111 1111"                       # a well-known test number


def does(*steps):
    """A model that carries out these steps. Elements are given by name."""
    def think(results):
        if len(results) >= len(steps):
            return "finish", {}
        name, args = steps[len(results)]
        args = dict(args)
        if name in ("click", "type", "press"):
            seen = results[-1]["observation"]
            args["screen"] = seen["screen"]
            if "element" in args:
                name_, nth = args["element"] if isinstance(args["element"], tuple) else (
                    args["element"], 0)
                args["element"] = [e["n"] for e in seen["elements"]
                                   if e.get("name", "") == name_][nth]
        return "desktop." + name, args
    return think


def note(e, file="notes.txt", line="Milk"):
    return does(("open", {"app": "notepad", "path": str(e.docs / file)}),
                ("type", {"app": "notepad", "element": "Text Editor", "text": line,
                          "new_line": True}),
                ("press", {"app": "notepad", "keys": ["Ctrl+S"]}),
                ("check", {"app": "notepad", "shows": [line]}))


NOTE = 'Open "notes.txt", add the line "Milk" and save'
SUM = does(("open", {"app": "calculator"}),
           ("press", {"app": "calculator", "keys": [*"12+34", "Enter"]}),
           ("check", {"app": "calculator", "shows": ["10"]}))      # it adds the digits


def first(core, e, fake, request, think):
    fake.attach(core)
    desktop.register(core.registry)
    e.task = core.create_task(request)
    r = plan(core, e, think, approve=True)
    assert r["outcome"] == "COMPLETE", r
    return core.learning.save(e.task, "Mine")


def tools(r):
    return [f"{a.removeprefix('desktop.')} {state}" for a, state in r["states"]]


# -- repeating ---------------------------------------------------------------------------------

def test_a_note_is_written_again_with_new_words_and_no_model(env):
    fake = FakeDesktop(files=True)

    def body(core, e):
        got = first(core, e, fake, NOTE, note(e))
        fake.pressed, fake.text = [], "Tea"
        r = again(core, e, got["saved_id"], ["list.txt", "Rice"])
        return got["without_model"], r, fake.pressed, fake.text
    alone, r, pressed, text = env().run(body)
    assert alone and (r["outcome"], r["bodies"], r["asked"]) == ("COMPLETE", [], [])
    assert text == "Tea\nRice" and [p[0] for p in pressed] == ["open", "type", "press"]
    assert tools(r)[-1] == "check VERIFIED"


def test_the_same_line_can_be_added_to_the_same_file_every_day(env):
    fake = FakeDesktop(files=True)

    def body(core, e):
        got = first(core, e, fake, NOTE, note(e))
        r = again(core, e, got["saved_id"], ["notes.txt", "Milk"])      # it is there already
        return r["outcome"], fake.text
    assert env().run(body) == ["COMPLETE", "Milk\nMilk"]


def test_a_repeat_is_complete_only_if_the_last_check_is_proven(env):
    """This time the application does not save. The steps before the check look right."""
    fake = FakeDesktop(files=True)

    def body(core, e):
        got = first(core, e, fake, NOTE, note(e))
        real = fake.call

        def forgets(kind, req):
            r = real(kind, req)
            if req["driver"] == "desktop_press":
                fake.title = "*" + fake.title
                fake.unlisted, fake.extra = [], [("Text", "Saving", "", [])]
            return r
        fake.call = forgets
        return again(core, e, got["saved_id"], ["list.txt", "Rice"])
    r = env().run(body)
    assert tools(r)[-1] == "check FAILED" and r["asked"] == ["STEP_NOT_PROVEN"]
    assert r["outcome"] == "PARTIAL" and r["bodies"] == []


BUTTONS = [("Text", "Asha", "", []), ("Button", "Edit", "", []),
           ("Text", "Ravi", "", []), ("Button", "Edit", "", [])]


@pytest.mark.parametrize("change", ["renamed", "missing", "doubled", "moved", "same"])
def test_a_changed_screen_ends_it_before_anything_is_pressed(env, change):
    fake = FakeDesktop(extra=BUTTONS)
    fake.does["Edit"] = lambda: setattr(fake, "shown", "Editing")
    new = {"renamed": [*BUTTONS[:3], ("Button", "Change", "", [])], "missing": BUTTONS[:3],
           "doubled": [*BUTTONS, BUTTONS[3]], "moved": [*BUTTONS[2:], *BUTTONS[:2]],
           "same": BUTTONS}[change]

    def body(core, e):
        got = first(core, e, fake, "Edit Ravi in the calculator", does(
            ("open", {"app": "calculator"}),
            ("click", {"app": "calculator", "element": ("Edit", 1)}),
            ("check", {"app": "calculator", "shows": ["Editing"]})))
        fake.pressed, fake.extra = [], new
        r = again(core, e, got["saved_id"], [])
        return r["outcome"], r["asked"], [p[0] for p in fake.pressed]
    assert env().run(body) == (["COMPLETE", [], ["open", "click"]] if change == "same" else
                               ["PARTIAL", ["SCREEN_LOOKS_DIFFERENT"], ["open"]])


def test_keys_are_not_sent_to_a_window_that_has_something_new(env):
    fake = FakeDesktop()

    def body(core, e):
        got = first(core, e, fake, "What is 12+34?", SUM)
        fake.pressed, fake.extra = [], [("Button", "Update now", "", [])]
        return again(core, e, got["saved_id"], ["12+34"])["asked"], len(fake.pressed)
    assert env().run(body) == [["SCREEN_LOOKS_DIFFERENT"], 1]


def test_yes_is_not_an_answer_to_another_question(env):
    def asks(text):
        return [("Text", text, "", []), ("Button", "Yes", "", [])]
    fake = FakeDesktop(extra=asks("Keep the large size?"))
    fake.does["Yes"] = lambda: setattr(fake, "shown", "Done")

    def body(core, e):
        got = first(core, e, fake, "Make the calculator large", does(
            ("open", {"app": "calculator"}), ("click", {"app": "calculator", "element": "Yes"}),
            ("check", {"app": "calculator", "shows": ["Done"]})))
        fake.pressed, fake.extra = [], asks("Use the new prices?")
        return again(core, e, got["saved_id"], [])["asked"], len(fake.pressed)
    assert env().run(body) == [["SCREEN_LOOKS_DIFFERENT"], 1]


def test_a_result_that_is_not_known_is_never_taken_for_proven(env):
    """The same sum repeats alone. Another sum is worked out, but nobody knows what to look for."""
    fake = FakeDesktop()

    def body(core, e):
        got = first(core, e, fake, "What is 12+34?", SUM)
        same = again(core, e, got["saved_id"], ["12+34"])
        other = again(core, e, got["saved_id"], ["5+6"])
        return got["without_model"], same, other, fake.shown
    alone, same, other, shown = env().run(body)
    assert not alone and (same["outcome"], same["bodies"]) == ("COMPLETE", [])
    assert tools(other) == ["open VERIFIED", "press VERIFIED"] and shown == "11"
    assert (other["outcome"], other["asked"]) == ("PARTIAL", ["NEEDS_A_DECISION"])


@pytest.mark.parametrize(("tool", "args", "where", "want"), [
    ("desktop.press", {"keys": "37+5\tEnter\t"}, {}, "ALWAYS"),         # 37 was on the screen
    ("desktop.press", {"keys": f"{s(0)}+2"}, {}, "ALWAYS"),
    ("desktop.press", {"keys": "\tCtrl+S\t"}, {}, "NEVER"),
    ("desktop.check", {"shows": ["4"]}, {}, "IF_CHANGED"),              # not the 4 of 34
    ("desktop.open", {"path": "/docs/march.txt"}, {}, "ALWAYS"),        # "the newest file"
    ("desktop.open", {"path": f"/docs/{s(0)}"}, {}, "NEVER"),
    ("desktop.click", {"element": 4}, {"role": "ListItem", "name": "march"}, "ALWAYS"),
    ("desktop.click", {"element": 4}, {"role": "ListItem", "name": s(0)}, "NEVER"),
    ("desktop.click", {"element": 4}, {"role": "Button", "name": "1"}, "ALWAYS"),
    ("desktop.click", {"element": 4}, {"role": "Button", "name": "Three"}, "ALWAYS"),
    ("desktop.click", {"element": 4}, {"role": "Button", "name": "Save"}, "NEVER")])
def test_what_was_read_or_chosen_from_the_screen_is_decided_again(tool, args, where, want):
    assert L.who_decides(tool, {"app": "x", **args}, "Add 12 and 34 to the newest file", False,
                         where) == want


@pytest.mark.parametrize("yes", [True, False])
def test_a_risky_button_asks_in_every_repeat(env, yes):
    fake = FakeDesktop(extra=[("Button", "Delete", "", [])])
    fake.does["Delete"] = lambda: setattr(fake, "shown", "Deleted")
    more = ("click", {"app": "calculator", "element": "7"})        # goes on after the question

    def body(core, e):
        def model(results):                        # it looks again after the person's yes
            return does(("open", {"app": "calculator"}),
                        ("click", {"app": "calculator", "element": "Delete"}),
                        ("look", {"app": "calculator"}), more,
                        ("check", {"app": "calculator", "shows": ["Deleted7"]}))(results)
        got = first(core, e, fake, "Delete it and press 7", model)
        fake.pressed = []
        w = core.learning.prepare(got["saved_id"], ["7"])
        e.task = core.create_task(w["request"], saved_id=got["saved_id"])
        r = plan(core, e, None, replay=Replay(w["steps"]), may_use_model=lambda why: False,
                 approve=yes)
        return r, [p[1] for p in fake.pressed], len(core.log.tasks[e.task].approvals)
    r, pressed, asked = env().run(body)
    assert asked == 1 and r["bodies"] == []
    assert (r["outcome"], pressed[1:]) == (("COMPLETE", ["Delete", "7"]) if yes
                                           else ("PARTIAL", []))


def test_a_secret_in_the_new_words_is_never_typed(env):
    fake = FakeDesktop(files=True)

    def body(core, e):
        got = first(core, e, fake, NOTE, note(e))
        fake.pressed = []
        r = again(core, e, got["saved_id"], ["notes.txt", CARD])
        rows = json.dumps([dict(x) for x in core.log.rows(e.task)], default=str)
        card = r"4111\D{0,3}1111"                  # "4111" alone is also in some random numbers
        return (r["outcome"], [p[0] for p in fake.pressed], bool(re.search(card, rows)),
                "4111" in fake.text)
    assert env().run(body) == ["PARTIAL", ["open"], False, False]


def test_after_a_restart_no_model_takes_over_unasked(env):
    fake = FakeDesktop(files=True)

    def body(core, e):
        core.complete(e.task, True)
        got = first(core, e, fake, NOTE, note(e))
        e.task = core.create_task("Again", saved_id=got["saved_id"])
        started = []
        p = SimpleNamespace(core=core, start_agent=lambda *a: started.append(a), current=None,
                            agent_config={"model": "m"})
        Program.carry_on(p)
        asked = []
        r = plan(core, e, None, replay=Replay(started[0][1]),
                 may_use_model=lambda why: asked.append(why) or False)
        return started[0][0] == e.task, r["bodies"], asked
    assert env().run(body) == [True, [], ["NEEDS_A_DECISION"]]


# -- the film -----------------------------------------------------------------------------------

def screen(*elements, title="Window", **kw):
    return {"title": title, **kw, "elements": [
        {"n": i, "role": r, "name": n, "value": v, "state": list(st), "rect": [0, i * 20, 100, 20]}
        for i, (r, n, v, st) in enumerate(elements)]}


def hidden(s_):
    out = desktop.to_cover(s_, frozenset())
    return out if out is None else sorted(r[1] // 20 for r in out)


def test_what_a_film_must_not_show():
    assert hidden(screen(
        ("Edit", "Text", "nothing special… ½", ()), ("Edit", "Secret", "", ("password",)),
        ("Text", f"Card {CARD}", "", ()), ("Edit", "Notes", f"a\r\nmy card: {CARD}", ()),
        ("Edit", "Long", "x " * 2000, ()), ("Text", "y" * 300, "", ()),
        ("Edit", "PIN", "4711", ()), ("Button", "7", "", ()))) == [1, 2, 3, 4, 5, 6]


def test_a_secret_in_several_places_is_covered_too():
    boxes = [("Edit", "", part, ()) for part in CARD.split()]
    assert hidden(screen(("Text", "Total", "", ()), *boxes)) == [1, 2, 3, 4]
    assert hidden(screen(("Text", "Password:", "", ()), ("Text", "blue-horse", "", ()))) == [1]


def test_a_secret_that_is_drawn_but_not_listed_is_covered():
    s_ = screen(("Text", "Hello", "", ()), unlisted=[
        {"role": "Group", "name": f"Card {CARD}", "value": "", "state": [], "rect": [0, 80, 9, 9]}])
    assert hidden(s_) == [4]


@pytest.mark.parametrize("s_", [
    screen(("Text", "a", "", ()), title=f"{CARD} - Notes"),
    screen(*[("Text", "a", "", ())] * desktop.CUT_LIST),
    screen(("Text", "a", "", ()), unlisted=[screen(("Text", "a", "", ()))["elements"][0]] * 250)])
def test_no_picture_of_what_could_not_be_checked(s_):
    assert hidden(s_) is None


def filmed(core, e, fake, think, film=True, **kw):
    fake.attach(core)
    desktop.register(core.registry)
    e.task = core.create_task("Do it")
    if film:
        core.filming[e.task] = True
    program = SimpleNamespace(core=core, data=e.data, films={}, talk=SimpleNamespace(
        ended=lambda *a: None))
    r = plan(core, e, think, approve=True, **kw)
    Program.finished(program, e.task)
    return r, program.films.get(e.task), e.data.parent / "recordings"


def pictures(path):
    gif = Image.open(path)
    out = []
    for i in range(gif.n_frames):
        gif.seek(i)
        out.append(gif.convert("RGB"))
    return out


def near(a, b):
    return all(abs(x - y) < 24 for x, y in zip(a, b, strict=True))


def test_the_film_has_one_picture_for_each_step_and_covers_the_password(env):
    fake = FakeDesktop(extra=[("Edit", "Password", "", ["password"]),
                              ("Text", f"Card {CARD}", "", []), ("Text", "Hello", "", [])])

    def body(core, e):
        r, path, _ = filmed(core, e, fake, SUM)
        captions = [c["caption"] for c in fake.film_calls if c["driver"] == "film_shot"]
        return r["outcome"], path, captions
    outcome, path, captions = env().run(body)
    assert outcome == "COMPLETE" and captions == [
        "Open in calculator", "Press in calculator", "Check in calculator"]
    shots = pictures(path)
    assert len(shots) == 3
    for p in shots:                                # the window is 100 wide and 160 high
        x, y = (1280 - 100) // 2, (800 - 44 - 160) // 2
        look = [p.getpixel((x + 50, y + 20 * i + 10)) for i in range(6)]
        red, cover = (255, 0, 0), (0x22, 0x30, 0x2b)
        assert [near(c, red) for c in look] == [True, True, True, False, False, True], look
        assert all(near(p.getpixel((x + dx, y + dy)), cover)
                   for dx in range(100) for dy in range(60, 100))


@pytest.mark.parametrize("what", ["title", "moves", "cut"])
def test_a_picture_that_cannot_be_trusted_is_not_kept(env, what):
    fake = FakeDesktop()
    if what == "title":
        fake.title = f"Card {CARD}"
    if what == "cut":
        fake.extra = [("Text", "a", "", [])] * 250
    real = fake.picture

    def moves(req):
        fake.extra = [*fake.extra, ("Text", f"Card {CARD}", "", [])]     # it came just now
        return real(req)

    def body(core, e):
        if what == "moves":
            fake.picture = moves
        r, path, folder = filmed(core, e, fake, does(("open", {"app": "calculator"})))
        return path, folder.exists(), r["states"][0]
    assert env().run(body) == ["", False, ["desktop.open", "VERIFIED"]]


def test_nothing_is_recorded_unless_it_was_switched_on(env):
    fake = FakeDesktop()

    def body(core, e):
        r, path, folder = filmed(core, e, fake, SUM, film=False)
        worker = "read-film" in core.pool.workers
        return r["outcome"], path, folder.exists(), fake.film_calls, worker
    assert env().run(body) == ["COMPLETE", None, False, [], False]


@pytest.mark.parametrize("how", ["WORKER_DIED", "WORKER_TIMEOUT", "raises", "disk"])
def test_a_broken_film_never_harms_the_work(env, how):
    fake = FakeDesktop()
    if how in ("raises", "disk"):
        real = fake.picture
        fake.picture = lambda req: real(req) if how == "disk" else 1 / 0
    else:
        fake.film_fails = how

    def body(core, e):
        if how == "disk":
            (e.data.parent / "recordings").write_text("a file, not a folder")
        r, path, _ = filmed(core, e, fake, SUM)
        return r["outcome"], path, len(fake.film_calls)
    outcome, path, calls = env().run(body)
    assert (outcome, path) == ("COMPLETE", "")
    assert how in ("raises", "disk") or calls == 1             # it does not wait again and again


def test_stop_ends_the_film_and_leaves_no_file(env):
    """The real film worker, which is ended by Stop like every other one."""
    e = env()

    def body(core, e):
        import time
        fake = FakeDesktop()
        fake.attach(core)
        fake.filming = None                        # must not be used here
        desktop.register(core.registry)
        core.filming[e.task] = True
        assert core.pool.call("read-files", {"driver": "x"}, 5)["outcome"] == "NOT_SENT"
        e.stop()
        while not core.pool.control.stopped:
            time.sleep(0.01)
        core.handle_stops()
        fake.film_fails = ""
        core.pool.call = type(core.pool).call.__get__(core.pool)       # the real workers again
        program = SimpleNamespace(core=core, data=e.data, films={}, talk=SimpleNamespace(
        ended=lambda *a: None))
        outcome = Program.finished(program, e.task, True)
        return outcome, program.films[e.task], (e.data.parent / "recordings").exists()
    assert e.run(body) == ["BLOCKED", "", False]
