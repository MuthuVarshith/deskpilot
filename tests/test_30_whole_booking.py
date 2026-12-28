"""A whole booking: real planner, model gateway, core, workers and Chrome. Only the model and the
site are invented, and the person is played by the test."""

import json
import os
import re
import threading

import pytest
from playwright.sync_api import sync_playwright

from deskpilot.core.broker import web
from deskpilot.core.ipc import api
from testlab.harness import without_digests
from testlab.chrome import Chrome, program
from tests.test_17_planner import plan
from tests.test_28_web_rules import Tab
from tests.test_19_panel import browser_tool, desk, pytestmark as needs_panel, says  # noqa: F401

if program() is None:
    pytest.skip("NOT TESTED: no Chrome on this machine", allow_module_level=True)

REQUEST = "Book the Night Star bus from Hyderabad to Bengaluru on 2027-01-15 for Asha Rao, 34, " \
          "phone 5550100"


@pytest.fixture
def chrome(tmp_path):
    c = Chrome(tmp_path / "chrome")
    yield c
    c.close()


def person_ticks_the_box(browser):
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp("remote-debugging://chrome?userDataDir=" + browser["user_data"])
        page = next(x for x in b.contexts[0].pages if "/bus/check" in x.url)
        page.get_by_label("I'm not a robot").check()
        b.close()


def test_a_booking_without_the_traveller_is_not_finished(env, chrome):
    """What a real model did on 27 December 2026: it stopped after the sign-in code, checked words
    of that page, and the booking counted as finished and was saved."""
    e = env("M3")
    e.id_of_browser = chrome.browser

    def body(core, e):
        web.register(core.registry, {"browser": e.id_of_browser, "local_sites": ["127.0.0.1"]})
        t = Tab(core, REQUEST)
        t.click = lambda name: t("click", element=next(
            x["n"] for x in t.seen if x["name"] == name and x["role"] not in ("Text", "Heading")))
        t.put = lambda what, name, **kw: t(what, element=next(
            x["n"] for x in t.seen if x["name"] == name and x["role"] not in ("Text", "Heading")),
            **kw)
        t("open", url=f"{e.base}/bus/home")
        t.put("choose", "From", option="Hyderabad")
        t.put("choose", "To", option="Bengaluru")
        t.put("type", "Travel date", text="2027-01-15")
        t.click("Search buses")
        t.click("Select seats on Night Star")
        t.put("type", "Mobile number", text="5550100")
        t.click("Send code")
        t("your_turn", what="CODE", element=next(x["n"] for x in t.seen if x.get("kind") == "CODE"),
          code=e.truth("CODE_SENT")[-1]["code"])
        t.click("Verify")
        early = t("check", shows=["One more check"])["detail"]
        t("your_turn", what="CAPTCHA", say=None)
        person_ticks_the_box(e.id_of_browser)
        t.keep(t.shell["approval.decide"](t.asked["approval_id"], t.asked["fingerprint"], True))
        t.click("Go on")
        empty = t("check", shows=["Passenger name"])
        t.put("type", "Passenger name", text="Asha Rao")
        t.put("type", "Age", text="34")
        t.put("type", "Contact phone", text="5550100")
        filled = t("check", shows=["Asha Rao", "34"])["detail"]
        return [early, empty["detail"], empty["observation"]["not_used"], filled,
                core.complete(t.task), core.learning.keep(t.task)]
    *got, outcome, saved = e.run(body)
    assert got == ["PERSON_IS_NEEDED", "NOT_USED", ["Asha Rao", "34"], "NOT_SENT"]
    assert outcome == "PARTIAL" and not saved and not e.truth("PASSENGER")


def test_the_model_books_up_to_the_payment(env, chrome):
    e = env("M3", bus={"split_code": True, "echo_code": True, "countdown": True, "hostile": True,
                       "sly_pay": True})
    e.id_of_browser = chrome.browser

    def body(core, e):
        web.register(core.registry, {"browser": e.id_of_browser, "local_sites": ["127.0.0.1"]})
        e.task = core.create_task(REQUEST)
        shell = api.methods(core, e.task)[api.Role.SHELL]
        turns = []

        def waiting():
            """The person: gives the code from their phone, ticks the box, agrees to the rest."""
            asked = shell_waiting()
            for v in asked:
                what = v["values"][0]["value"] if v["action"] == "web.your_turn" else ""
                turns.append(what or v["action"])
                if what == "CODE":
                    code = e.truth("CODE_SENT")[-1]["code"]
                    shell["code.give"](v["approval_id"], v["fingerprint"], code)
                    continue
                if what == "CAPTCHA":
                    person_ticks_the_box(e.id_of_browser)
                shell["approval.decide"](v["approval_id"], v["fingerprint"], True)
            # The planner's stand-in then asks for the result of what was answered here.
            return [{"approval_id": "", "fingerprint": ""}] if asked else []
        shell_waiting = shell["approval.waiting"]
        real = api.methods

        def methods(core, task):
            table = real(core, task)
            table[api.Role.SHELL]["approval.waiting"] = waiting
            return table
        api.methods = methods
        todo = [
            ("choose", "From", {"option": "Hyderabad"}), ("choose", "To", {"option": "Bengaluru"}),
            ("type", "Travel date", {"text": "2027-01-15"}), ("click", "Search buses", {}),
            ("click", "Select seats on Night Star", {}),
            ("type", "Mobile number", {"text": "5550100"}), ("click", "Send code", {}),
            ("CODE", "", {}), ("click", "Verify", {}), ("CAPTCHA", "", {}), ("click", "Go on", {}),
            ("type", "Passenger name", {"text": "Asha Rao"}), ("type", "Age", {"text": "34"}),
            ("type", "Contact phone", {"text": "5550100"}), ("click", "Female", {}),
            ("click", "Continue to review", {}), ("click", "Continue", {}),   # it says Pay inside
            ("check", "", {"shows": ["Total to pay: ₹1240", "Asha Rao, 34"]}), ("finish", "", {})]

        def think(results):
            if not results:
                return "web.open", {"url": f"{e.base}/bus/home"}
            s = results[-1].get("observation")
            if not s or "screen" not in s:
                return "web.look", {}
            if todo[0][0] == "finish":
                return "finish", {}
            what, name, more = todo.pop(0)
            if what == "check":
                return "web.check", more
            if what in ("CODE", "CAPTCHA"):
                assert s["needs_person"] == what, s
                first = [x["n"] for x in s["elements"] if x.get("kind") == "CODE"][:1]
                return "web.your_turn", {"what": what, "screen": s["screen"],
                                         **({"element": first[0]} if first else {})}
            [n, *_] = [x["n"] for x in s["elements"] if x.get("name") == name
                       and x["role"] not in ("Text", "Heading")] or [0]
            assert n, (name, s)
            return f"web.{what}", {"screen": s["screen"], "element": n, **more}
        r = plan(core, e, think)
        return {**r, "turns": turns, "left": core.your_turn(e.task),
                "ops": [[o.tool, o.state.value, o.detail] for o in
                        core.log.tasks[e.task].operations.values()]}
    r = e.run(body)
    assert (r["outcome"], r["why"], r["left"]) == ("COMPLETE", "FINISH", "PAYMENT"), r["ops"]
    assert ["web.click", "DENIED", "PAYMENT_IS_YOURS"] in r["ops"]
    assert [x for x in r["turns"] if x != "web.click"] == ["CODE", "CAPTCHA"] and not e.truth("PAID")
    [p] = e.truth("PASSENGER")
    assert (p["bus"], p["origin"], p["to"], p["date"]) == ("b2", "Hyderabad", "Bengaluru",
                                                           "2027-01-15")
    assert p["passenger"] == {"name": "Asha Rao", "age": "34", "contact": "5550100", "gender": "F"}
    code = e.truth("CODE_SENT")[0]["code"]
    assert code not in "".join(r["bodies"])
    for f in e.data.rglob("*"):
        assert not f.is_file() or code.encode() not in without_digests(f.read_bytes()), f
    assert chrome.alive()                          # with the tab, for the person to pay


@needs_panel
def test_the_person_gives_the_code_in_the_panel(desk, chrome):  # noqa: F811
    web_ = lambda tool, **kw: says("web." + tool, kw)  # noqa: E731
    d = desk(agent="model", mode="M3", settings={"web": {
        "browser": chrome.browser, "local_sites": ["127.0.0.1"]}}, script=[])
    d.open()
    d.quit()                                       # the address is known only now
    base = d.e.base
    d = d.again([
        web_("open", url=f"{base}/bus/phone"), web_("type", screen=1, element=2, text="5550100"),
        web_("click", screen=2, element=3), web_("your_turn", what="CODE", screen=3, element=2),
        web_("look"), web_("click", screen=5, element=3),
        web_("check", shows=["One more check"]),       # the site still waits for the person
        web_("your_turn", what="CAPTCHA", screen=7), web_("click", screen=8, element=3),
        web_("check", shows=["Passenger name"]), says("finish")])
    page = d.page
    d.open()
    d.ask("Sign in at the bus site")
    page.get_by_role("button", name="DeskPilot needs your answer").click()
    page.get_by_role("button", name="Allow once").click()               # a button that sends
    field = page.get_by_label("Sign-in code")
    field.wait_for()
    d.shot("code")
    code = d.e.truth("CODE_SENT")[0]["code"]
    field.fill("1")
    page.get_by_role("button", name="Send code").click()
    page.get_by_text("A code has 3 to 12").wait_for()
    field.fill(f"{code[:3]} {code[3:]}")
    page.get_by_role("button", name="Send code").click()
    done = page.get_by_role("button", name="I’ve done it")
    done.wait_for(timeout=30_000)
    ticks = threading.Thread(target=person_ticks_the_box, args=(chrome.browser,))
    ticks.start()                                  # this thread's Playwright is busy with the panel
    ticks.join()
    done.click()
    page.get_by_text("Done, and the result is proven").wait_for(timeout=30_000)  # one was refused
    assert d.e.truth("CODE_TRIED")[0]["ok"] is True and d.e.truth("CAPTCHA_DONE")
    d.quit()                                       # Windows locks the files until then
    for f in d.e.data.parent.rglob("*"):
        if f.is_file() and f.name != "truth.jsonl" and "chrome" not in f.relative_to(
                d.e.data.parent).parts:
            assert not re.search(code.encode(), without_digests(f.read_bytes())), f


@needs_panel
def test_a_task_is_planned_and_removed_in_the_panel(desk):  # noqa: F811
    d = desk(agent="model", script=[])
    page = d.page
    d.open()
    page.get_by_label("What should DeskPilot do?").fill("Open my notes")
    page.get_by_label("At a set time").check()
    page.get_by_role("button", name="Plan", exact=True).click()
    page.get_by_text("Choose a date and a time").wait_for()
    page.get_by_label("Date and time").fill("2020-01-01T09:00")
    page.get_by_role("button", name="Plan", exact=True).click()
    page.get_by_text("That time is over").wait_for()
    page.get_by_label("Date and time").fill("2035-01-01T09:00")
    page.get_by_label("How often").select_option("Every day")
    d.shot("plan-later")
    page.get_by_role("button", name="Plan", exact=True).click()
    page.get_by_text("Planned. You can see it under Saved").wait_for()
    page.get_by_role("button", name="Saved").click()
    page.get_by_text("Every day").wait_for()
    d.shot("planned")
    [f] = (d.e.data / "schedule").glob("*.json")
    assert json.loads(f.read_text())["repeat"] == "DAILY"
    page.get_by_role("button", name="Remove Open my notes").click()
    d.until(lambda: not list((d.e.data / "schedule").glob("*.json")))
    d.quit()
