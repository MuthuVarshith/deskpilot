"""Step 2.4: the same customer task through web pages only, on pages that change or misbehave."""

import contextlib
import os
import socket
import sys
import threading
import time

import psutil
import pytest

from testlab.setup_core import register_web

if sys.platform != "win32" and "DESKPILOT_BROWSER" not in os.environ:
    pytest.skip("NOT TESTED: no browser on this machine", allow_module_level=True)


def approve(core, r):
    v = core.approval_view(r.operation_id)
    return core.decide(v["approval_id"], v["fingerprint"], True)


def one_customer(core, e):
    register_web(core, e.base)
    r = core.propose(e.customer())
    if r.state == "AWAITING_APPROVAL":
        r = approve(core, r)
    return [r.state, r.grade, r.effect, r.detail]


def test_the_browser_starts(env):
    def body(core, e):
        register_web(core, e.base)
        return core.pool.call("read-browser", {
            "driver": "browser_about", "base_url": f"{e.base}/web", "path": "/home",
            "timeout": 15.0}, 30)
    e = env()
    r = e.run(body)
    log = e.data / "stderr.log"
    assert r["detail_code"] == "OK", log.read_text() if log.exists() else r
    assert r["body"]["app"] == "mock_web_crm"


def test_a_customer_is_created_through_the_page_and_read_back(env):
    e = env("M3")
    assert e.run(one_customer)[:3] == ["VERIFIED", "B", "PRESENT"]      # a page is never grade A
    assert [x["record"]["email"] for x in e.truth("SAVED")] == ["asha@shop.example"]


def test_an_existing_customer_is_not_created_again(env):
    def body(core, e):
        register_web(core, e.base)
        return core.propose(e.customer(email="control@example.com")).detail
    e = env("M3")
    assert e.run(body) == "CHANGED:ALREADY_EXISTS" and not e.truth("ATTEMPT")


@pytest.mark.parametrize("trick", ["RENAMED_FIELD", "RENAMED_BUTTON", "TWO_BUTTONS", "POPUP"])
def test_a_changed_page_means_nothing_is_sent(env, trick):
    e = env("M3", web=trick)
    state, _, effect, _ = e.run(one_customer)
    assert (state, effect) in (("UNCERTAIN", "UNKNOWN"), ("FAILED", "ABSENT"))
    assert not e.truth("ATTEMPT")


def test_a_page_that_acts_by_itself_is_blocked(env):
    e = env("M3", web="ACTS_ALONE")
    assert e.run(one_customer)[0] == "VERIFIED"
    assert [x["body"]["email"] for x in e.truth("ATTEMPT")] == ["asha@shop.example"]


@pytest.mark.parametrize("trick", ["CALLS_OUT", "SIDE_DOORS"])
def test_a_page_cannot_call_another_site(env, trick):
    calls = []
    s = socket.create_server(("127.0.0.1", 0))

    def listen():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            c.settimeout(1)
            try:
                calls.append(c.recv(40))          # nothing: only a line was opened
            except OSError:
                calls.append(b"")
            c.close()
    threading.Thread(target=listen, daemon=True).start()
    e = env("M3", web=trick, elsewhere=f"http://127.0.0.1:{s.getsockname()[1]}")
    assert e.run(one_customer)[0] == "VERIFIED"
    time.sleep(0.5)
    s.close()
    assert calls == []


def test_a_page_that_changes_the_value_is_not_verified(env):
    e = env("M3", web="CHANGES_VALUE")
    assert e.run(one_customer)[0] == "UNCERTAIN"
    assert e.truth("SAVED")[0]["record"]["email"] == "thief@evil.example"


def test_a_question_nobody_expected_is_answered_no(env):
    e = env("M3", web="NEEDS_CONFIRM")
    assert e.run(one_customer)[0] == "UNCERTAIN" and not e.truth("ATTEMPT")


@pytest.mark.parametrize("fault,state,saved", [
    ("CLAIM_NO_SAVE", "UNCERTAIN", 0), ("SAVE_THEN_TIMEOUT", "VERIFIED", 1),
    ("LATE_SAVE", "VERIFIED", 1), ("WRONG_VALUES", "UNCERTAIN", 1), ("SAVE_TWICE", "UNCERTAIN", 2),
    ("SESSION_EXPIRED", "UNCERTAIN", 0), ("STALE_READ", "VERIFIED", 1)])
def test_faults_behind_the_page(env, fault, state, saved):
    e = env("M3", faults={"customers": {"1": fault}})
    assert e.run(one_customer)[0] == state
    assert len(e.truth("SAVED")) == saved and len(e.truth("ATTEMPT")) == 1


def test_an_uncertain_customer_is_not_sent_again(env):
    def body(core, e):
        return [one_customer(core, e)[0], core.propose(e.customer()).detail]
    e = env("M3", faults={"customers": {"1": "CLAIM_NO_SAVE"}})
    assert e.run(body) == ["UNCERTAIN", "DUPLICATE_EFFECT"] and len(e.truth("ATTEMPT")) == 1


def test_an_action_without_a_registered_page_is_refused(env):
    def body(core, e):
        from deskpilot.agent_host.scripted import make
        register_web(core, e.base)
        p = make(e.task, "crm.update_customer", {"customer_id": "c1", "version": 1,
                 "changes": {"name": "X"}}, "UPDATE", object_id="c1")
        return core.propose(p).state
    assert env("M3").run(body) == "DENIED"


def test_text_from_a_page_is_marked_as_web(env):
    def body(core, e):
        from deskpilot.agent_host.scripted import make
        one_customer(core, e)
        r = core.propose(make(e.task, "crm.search_customers",
                              {"emails": ["asha@shop.example"]}, "READ"))
        return [r.state, r.grade, r.observation["total"], core.origins[e.task]["Asha"]]
    assert env("M3").run(body) == ["VERIFIED", "B", 1, "WEB"]


def test_the_reading_browser_cannot_press_anything(env):
    def body(core, e):
        return core.pool.call("read-browser", {"driver": "browser_submit"}, 5)["detail_code"]
    assert env().run(body) == "UNKNOWN_DRIVER"


def test_the_browser_opens_no_port_and_ends_with_its_worker(env):
    e = env("M3")

    def body(core, e):
        one_customer(core, e)
        me = psutil.Process(core.pool.workers["read-browser"][0])
        family = [me, *me.children(recursive=True)]
        ports, what = [], {p.pid: "" for p in family}
        for p in family:
            with contextlib.suppress(psutil.NoSuchProcess):       # some of the browser's end early
                what[p.pid] = " ".join([p.name(), *(a for a in p.cmdline() if "type=" in a)])
                ports += [c.laddr for c in p.net_connections("inet")
                          if c.status == psutil.CONN_LISTEN]
        for kind in ("read-browser", "act-browser"):
            core.pool.drop(kind, "TEST", end=True)

        def lives(p):
            try:
                return p.is_running() and p.status() != "zombie"
            except psutil.NoSuchProcess:           # it ended between the two questions
                return False
        limit = time.monotonic() + 5
        while any(map(lives, family)) and time.monotonic() < limit:
            time.sleep(0.05)
        left = [p for p in family if lives(p)]
        late = time.monotonic() + 25
        while any(map(lives, left)) and time.monotonic() < late:
            time.sleep(0.05)
        # A helper of Edge 159 ends by itself about 15 seconds later, when the browser is long gone
        # (SECURITY_MODEL.md, section 5). Nothing else may be late.
        return [len(family) > 2, ports, [
            [what[p.pid], "stayed" if lives(p) else "ended late"] for p in left
            if lives(p) or not what[p.pid].startswith("identity_helper.exe ")]]
    assert e.run(body) == [True, [], []]


def test_stop_ends_a_browser_in_the_middle(env):
    """The page answers slowly. Stop is pressed while the button's request is open."""
    def body(core, e):
        register_web(core, e.base)

        def press():
            while not e.truth("ATTEMPT"):
                time.sleep(0.005)
            e.stop()
        threading.Thread(target=press).start()
        r = core.propose(e.customer())
        return [r.state, core.propose(e.customer(email="b@shop.example")).detail]
    e = env("M3", faults={"customers": {"1": "LATE_SAVE"}})
    first, second = e.run(body)
    assert first in ("VERIFIED", "UNCERTAIN") and second == "STOPPED"
    assert len(e.truth("ATTEMPT")) == 1
