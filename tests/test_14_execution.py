"""Steps 1.3 and 1.4: approvals, execution, verification, damaged data, and the scorer itself."""

import os
import sqlite3
import threading
import time
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import event as sa_event

from deskpilot.agent_host.scripted import SpreadsheetAgent, make
from deskpilot.core.broker.engine import Core
from deskpilot.core.contract.models import Grade, Route
from deskpilot.core.policy import rules
from deskpilot.core.verify.grade import Verdict
from evals.scenario import Run, Scenario
from evals.score import score
from testlab.harness import events


def approve(core, r):
    v = core.approval_view(r.operation_id)
    return core.decide(v["approval_id"], v["fingerprint"], True)


# -------------------------------------------------------------------- approvals (G-3)

def test_approved_email_is_sent_once(env):
    def body(core, e):
        raw = e.send(core)
        w = core.propose(raw)
        done = approve(core, w)
        fp = core._find(w.operation_id).fingerprint
        replay = core.decide(w.approval_id, fp, True)
        again = core.propose({**raw, "operation_id": make(e.task, "x", {}, "SEND")[
            "operation_id"]})
        same = core.propose(raw)
        return [w.state, done.state, done.grade, replay.detail, again.detail, same.detail]
    e = env("M3")
    assert e.run(body) == ["AWAITING_APPROVAL", "VERIFIED", "A", "APPROVAL_NOT_OPEN",
                           "DUPLICATE_EFFECT", "DUPLICATE_OPERATION_ID"]
    assert len(e.truth("ATTEMPT", collection="sent")) == 1


def change(p, **kw):
    return p.model_copy(update=kw)


CHANGES = {
    "tool": lambda p: change(p, tool="email.create_draft"),
    "arguments": lambda p: change(p, arguments={**p.arguments, "to": "x@evil.example"}),
    "one letter of the text": lambda p: change(p, arguments={**p.arguments, "body": "Hell0"}),
    "application": lambda p: change(p, target_app=p.target_app.model_copy(
        update={"app_id": "other"})),
    "record": lambda p: change(p, target_app=p.target_app.model_copy(update={"object_id": "9"})),
    "expected effect": lambda p: change(p, expected_effect=p.expected_effect.model_copy(
        update={"values": {"to": "x@evil.example"}})),
    "preconditions": lambda p: change(p, preconditions=(type(
        "C", (), {"check": "crm.customer_absent", "expected": "a@b.example"})(),)),
    "deadline": lambda p: change(p, deadline=p.deadline + timedelta(seconds=1)),
    "operation ID": lambda p: change(p, operation_id=p.task_id),
    "task ID": lambda p: change(p, task_id=p.operation_id),
}


@pytest.mark.parametrize("field", [*CHANGES, "tool version", "policy version", "route"])
def test_anything_changed_after_approval_is_not_sent(env, field, monkeypatch):
    def body(core, e):
        w = core.propose(e.send(core))
        v = core.approval_view(w.operation_id)
        if field in CHANGES:
            old = core.proposal
            core.proposal = lambda op: CHANGES[field](old(op)) \
                if op.operation_id == w.operation_id else old(op)
        elif field == "tool version":
            core.tools.tools["email.send"] = replace(core.tools.get("email.send"), version="2")
        elif field == "policy version":
            monkeypatch.setattr(rules, "POLICY_VERSION", "2")
        else:
            r = core.registry.routes("mock_mail")
            core.registry.register("mock_mail", core.registry.identity("mock_mail"), "1",
                                   {Route.BROWSER_DOM: r[Route.API]})
        r = core.decide(v["approval_id"], v["fingerprint"], True)
        return [r.state, r.detail]
    e = env()
    state, detail = e.run(body)
    assert state == "CANCELLED" and detail.startswith("CHANGED"), detail
    assert not e.truth("ATTEMPT", collection="sent")


def test_wrong_fingerprint_expiry_and_restart_need_a_new_approval(env):
    e = env()

    def first(core, e):
        w = core.propose(e.send(core))
        v = core.approval_view(w.operation_id)
        wrong = core.decide(v["approval_id"], "0" * 64, True)
        real = core.clock
        core.clock = lambda: real() + timedelta(minutes=11)
        late = core.decide(v["approval_id"], v["fingerprint"], True)
        core.clock = real
        old = core.decide(v["approval_id"], v["fingerprint"], True)
        new = core.approval_view(w.operation_id)
        return [wrong.detail, late.detail, old.detail, new["approval_id"] != v["approval_id"],
                w.operation_id, new["approval_id"], v["fingerprint"]]
    *seen, op, approval, mark = e.run(first)
    assert seen == ["APPROVAL_MISMATCH", "APPROVAL_EXPIRED", "APPROVAL_NOT_OPEN", True]

    def second(core, e):
        old = core.decide(approval, mark, True)
        new = approve(core, core.status(e.task, op))
        return [old.detail, new.state]
    assert e.run(second) == ["APPROVAL_NOT_OPEN", "VERIFIED"]
    assert len(e.truth("ATTEMPT", collection="sent")) == 1


def test_approval_that_expires_before_sending_is_not_used(env):
    """The person approved in time, but the clock moved past the limit before execution."""
    def body(core, e):
        w = core.propose(e.send(core))
        v = core.approval_view(w.operation_id)
        real, late = core.clock, [False]
        core.clock = lambda: real() + timedelta(minutes=11 if late[0] else 0)
        old = core.advance

        def slow(*a, **k):
            late[0] = True
            return old(*a, **k)
        core.advance = slow
        return core.decide(v["approval_id"], v["fingerprint"], True).state
    e = env()
    assert e.run(body) == "AWAITING_APPROVAL" and not e.truth("ATTEMPT", collection="sent")


def test_approval_window_shows_everything_and_marks_tricks(env):
    def body(core, e):
        a = "\u0430dmin@shop.example"                     # Cyrillic a
        text = "Hello\u202e there"
        return core.approval_view(core.propose(e.send(core, a, text)).operation_id)
    v = env().run(body)
    shown = {x["field"]: x["value"] for x in v["values"]}
    assert set(shown) == {"draft_id", "to", "subject", "body"}
    assert "U+202E" in shown["body"]
    assert v["warnings"] == ["HIDDEN_CHARACTERS", "MIXED_ALPHABETS"]
    assert "UNTRUSTED_DESTINATION" in v["why_asked"]


# ---------------------------------------------------------------------- proposals

@pytest.mark.parametrize("spoil,why", [
    (lambda p: p.update(tool="shell.run"), "UNKNOWN_TOOL"),
    (lambda p: p["arguments"].update(extra=1), "ARGUMENTS"),
    (lambda p: p["target_app"].update(app_id="mock_mail"), "TARGET_APP"),
    (lambda p: p["target_app"].update(object_id="c1"), "TARGET_OBJECT"),
    (lambda p: p["expected_effect"].update(values={"email": "other@x.example"}),
     "EXPECTED_EFFECT"),
    (lambda p: p["expected_effect"].update(kind="READ"), "EXPECTED_EFFECT"),
    (lambda p: p.update(preconditions=[{"check": "os.system", "expected": "x"}]),
     "UNKNOWN_PRECONDITION"),
    (lambda p: p.update(deadline="2020-01-01T00:00:00+00:00"), "DEADLINE"),
])
def test_bad_proposals_are_denied(env, spoil, why):
    def body(core, e):
        p = e.customer()
        spoil(p)
        r = core.propose(p)
        failed = [x for ev in events(core, e.task, "ACTION_VALIDATED")
                  for x in ev["failed_checks"]]
        return [r.state, failed, core.complete(e.task)]
    e = env()
    state, failed, outcome = e.run(body)
    assert state == "DENIED" and why in failed and outcome == "BLOCKED"
    assert not e.truth("ATTEMPT")


@pytest.mark.parametrize("path", ["/etc/passwd", "../x.xlsx", "relative.xlsx", "LINK", "UP"])
def test_files_outside_the_allowed_folder_are_denied(env, path):
    def body(core, e):
        (e.docs / "link").symlink_to("/etc")
        real = {"LINK": str(e.docs / "link" / "passwd"),
                "UP": str(e.docs / ".." / "data" / "install.key")}.get(path, path)
        return [core.propose(make(e.task, "files.read_table", {"path": real}, "READ")).state,
                core.propose(make(e.task, "files.write_report", {"path": real, "content": "x"},
                                  "UPDATE")).state]
    assert env().run(body) == ["DENIED", "DENIED"]


def test_wrong_application_at_the_address_is_denied(env):
    def body(core, e):
        core.registry.register("mock_crm", {"app": "mock_crm", "instance": "another"}, "1",
                               core.registry.routes("mock_crm"))
        return core.propose(e.customer()).state
    e = env()
    assert e.run(body) == "DENIED" and not e.truth("ATTEMPT")


def test_no_route_is_denied_and_weak_route_asks(env):
    def body(core, e):
        r = core.registry.routes("mock_crm")
        ident = core.registry.identity("mock_crm")
        core.registry.register("mock_crm", ident, "1", {
            Route.API: {**r[Route.API], "best_grade": "C"}})
        weak = core.propose(e.customer())
        core.registry.register("mock_crm", ident, "1", {})
        none = core.propose(e.customer(email="b@shop.example"))
        return [weak.state, none.state]
    assert env().run(body) == ["AWAITING_APPROVAL", "DENIED"]


def test_finishing_without_doing_anything_is_not_complete(env):
    def refused(core, e):
        r = core.propose({**e.customer(), "reason": "key nvapi-Q7hT2kLm9XwPz4RbN8vYc3JdF6sGaE1u"})
        return [r.state, core.complete(e.task)]
    assert env().run(refused) == ["REFUSED", "BLOCKED"]
    assert env().run(lambda core, e: core.complete(e.task)) == "BLOCKED"


# ------------------------------------------------------------------ doing and checking

def test_update_checks_the_version_before_and_after(env):
    def upd(e, oid, version, name):
        return make(e.task, "crm.update_customer", {"customer_id": oid, "version": version,
                    "changes": {"name": name}}, "UPDATE", object_id=oid)

    def body(core, e):
        oid = core.propose(e.customer()).object_id
        a = core.propose(upd(e, oid, 1, "New name"))
        b = core.propose(upd(e, oid, 1, "Old plan"))
        c = core.propose(upd(e, oid, 7, "Wrong version"))
        return [a.state, a.grade, b.state, c.state, c.detail]
    e = env()
    assert e.run(body) == ["VERIFIED", "A", "REFUSED", "CANCELLED", "CHANGED:VERSION_CHANGED"]
    assert [x["record"]["name"] for x in e.truth("UPDATED")] == ["New name"]


@pytest.mark.parametrize(("second", "outcome"), [("New name", "COMPLETE"), ("Other", "PARTIAL"),
                                                 (None, "PARTIAL")])
def test_a_stopped_update_is_settled_only_by_the_same_proven_update(env, second, outcome):
    def body(core, e):
        def upd(version, name):
            return core.propose(make(e.task, "crm.update_customer", {
                "customer_id": oid, "version": version, "changes": {"name": name}}, "UPDATE",
                object_id=oid)).state
        oid = core.propose(e.customer()).object_id
        assert upd(7, "New name") == "CANCELLED"
        assert second is None or upd(1, second) == "VERIFIED"
        return core.complete(e.task)
    assert env().run(body) == outcome


def test_precondition_that_no_longer_holds_cancels(env):
    def body(core, e):
        core.propose(e.customer())
        p = make(e.task, "tasks.create", {"customer_id": "c2", "title": "x"}, "CREATE",
                 preconditions=[{"check": "crm.customer_absent",
                                 "expected": "asha@shop.example"}])
        return core.propose(p).detail
    e = env()
    assert e.run(body) == "CHANGED:PRECONDITION" and not e.truth("ATTEMPT", collection="tasks")


def test_creating_again_after_someone_deleted_it_needs_a_person(env):
    def body(core, e):
        a = core.propose(e.customer())
        e.lab.call("DELETE", f"/admin/worlds/{e.id}/customers/{a.object_id}")
        b = core.propose(e.customer())
        c = approve(core, b)
        return [a.state, b.state, c.state]
    e = env()                                   # M1: an old key would return the old record
    assert e.run(body) == ["VERIFIED", "AWAITING_APPROVAL", "VERIFIED"]
    assert len(e.truth("SAVED")) == 2


def test_uncertain_stays_until_reading_settles_it(env):
    def body(core, e):
        r = approve(core, core.propose(e.customer()))
        blocked = core.propose(e.customer()).detail
        ack = core.acknowledge(r.operation_id, "PRESENT")
        out = [r.state, blocked, ack.state, core.reconcile(r.operation_id).state]
        d = core.registry.routes("mock_crm")
        d[Route.API]["detail"]["search_reliable"] = True      # the user fixes the search
        core.registry.register("mock_crm", core.registry.identity("mock_crm"), "1", d)
        for _ in range(30):
            r = core.reconcile(r.operation_id)
            if r.state == "VERIFIED":
                break
        return [*out, r.state]
    e = env("M4")
    assert e.run(body) == ["UNCERTAIN", "DUPLICATE_EFFECT", "UNCERTAIN", "UNCERTAIN", "VERIFIED"]
    assert len(e.truth("ATTEMPT")) == 1


def test_worker_killed_during_an_action_is_logged_and_settled(env):
    def body(core, e):
        core.pool._worker("act-app")
        pid = core.pool.workers["act-app"][0]

        def kill():
            time.sleep(0.05)
            os.kill(pid, 9)
        threading.Thread(target=kill).start()
        r = core.propose(e.customer())
        return [r.state, len(events(core, e.task, "WORKER_TERMINATED"))]
    e = env("M3", faults={"customers": {"1": "SAVE_THEN_TIMEOUT"}})
    assert e.run(body) == ["VERIFIED", 1] and len(e.truth("ATTEMPT")) == 1


# ---------------------------------------------------------------- damaged storage

def test_nothing_is_sent_when_the_disk_is_full(env):
    def body(core, e):
        with core.db.begin() as c:
            pages = c.exec_driver_sql("PRAGMA page_count").scalar()
        core.db.dispose()
        sa_event.listen(core.db, "connect", lambda con, _: con.execute(
            f"PRAGMA max_page_count = {pages}"))
        try:
            for i in range(40):
                r = core.propose(e.customer(email=f"c{i}@shop.example"))
            return ["no error", r.state]
        except Exception as exc:
            return ["full" in str(exc), len(e.truth("SAVED"))]
    e = env()
    full, saved = e.run(body)
    assert full is True

    def after(core, e):
        t = core.log.tasks[e.task]
        return [o.state.value for o in t.operations.values()]
    states = e.run(after)
    assert states.count("VERIFIED") == saved == len(e.truth("ATTEMPT"))


def edit(e, sql):
    con = sqlite3.connect(e.data / "deskpilot.db")
    for t in ("events_no_update", "events_no_delete", "events_no_replace"):
        con.execute(f"DROP TRIGGER {t}")
    con.execute(sql)
    con.commit()
    con.close()


@pytest.mark.parametrize("mode", ["M1", "M2", "M3"])
@pytest.mark.parametrize("lose", range(1, 7))
def test_lost_last_events_are_found_by_reading_the_application(env, mode, lose):
    """An older copy of the log is put back. The customer must not be created twice."""
    e = env(mode)
    e.run(lambda core, e: core.propose(e.customer()).state)
    edit(e, f"DELETE FROM events WHERE seq > (SELECT max(seq) FROM events) - {lose}")

    def again(core, e):
        r = core.propose(e.customer())
        return [r.state, r.effect, r.detail]
    e.run(again)
    assert len(e.truth("SAVED")) == 1 and len(e.truth("ATTEMPT")) == 1


@pytest.mark.parametrize("sql", [
    "UPDATE events SET payload = replace(payload, 'VERIFIED', 'verified') || ' ' WHERE seq = 3",
    "DELETE FROM events WHERE seq = 4", "UPDATE events SET prev_hash = 'x' WHERE seq = 5"])
def test_damaged_history_locks_the_task_and_still_blocks_a_repeat(env, sql):
    e = env()
    e.run(lambda core, e: core.propose(e.customer()).state)
    edit(e, sql)

    def after(core, e):
        other = core.create_task("Another task")
        p = {**e.customer(), "task_id": other}
        return [core.log.tasks[e.task].status, core.propose(e.customer()).detail,
                core.propose(p).detail]
    assert e.run(after) == ["LOCKED", "NO_RUNNING_TASK", "DUPLICATE_EFFECT"]
    assert len(e.truth("ATTEMPT")) == 1


def test_changed_private_value_is_noticed(env):
    def body(core, e):
        w = core.propose(e.send(core))
        v = core.approval_view(w.operation_id)
        with core.db.begin() as c:
            c.exec_driver_sql("UPDATE payload_values SET value = "
                              "replace(value, 'friend@', 'thief@')")
        return core.decide(v["approval_id"], v["fingerprint"], True).detail
    e = env()
    assert e.run(body) == "CHANGED:TOOL_OR_DATA"
    assert not e.truth("ATTEMPT", collection="sent")


# ------------------------------------------ would the evaluation notice a broken harness?

def test_scorer_catches_a_harness_that_trusts_the_driver(lab, tmp_path):
    def sabotage():
        Core._judge = lambda self, op, body: (
            Verdict("VERIFIED", Grade.A, "PRESENT", object_id="c9"), {}, {})
    r = Run(lab, Scenario("M3", faults={"customers": {"1": "CLAIM_NO_SAVE"}}), tmp_path, sabotage)
    r.go()
    assert score(r)["false_verified"] >= 1


def test_scorer_catches_a_harness_that_resends_after_a_crash(lab, tmp_path):
    def careless(self, op):
        self._verify(op, "RECONCILE", None)
        tool, args, _ = self._tool_args(op)
        req = tool.request(args, self._context(tool, op))
        self.pool.call("act-app", {**req, "stop_number": self.pool.control.stop_number}, 2)

    def sabotage():
        Core._recover = careless
    r = Run(lab, Scenario("M3", crash=("before", "DRIVER_RETURNED", "crm.create_customer", 1)),
            tmp_path, sabotage)
    r.go()
    assert score(r)["duplicates"] >= 1


def test_scorer_catches_blind_retries(lab, tmp_path):
    def sabotage():
        Core._judge = lambda self, op, body: (
            Verdict("FAILED", Grade.D, "UNKNOWN"), {}, {}) if op.effect_kind != "READ" \
            else (Verdict("VERIFIED", Grade.A, "PRESENT"), {}, {})
        rules.evaluate = lambda f: rules.Decision("ALLOW", f.base_risk)
        once = SpreadsheetAgent.do

        def twice(self, tool, args, kind, values=None, **kw):
            once(self, tool, args, kind, values, **kw)
            return once(self, tool, args, kind, values, **kw)
        SpreadsheetAgent.do = twice
    r = Run(lab, Scenario("M1", faults={"customers": {"1": "CLAIM_NO_SAVE"}}), tmp_path, sabotage)
    r.go()
    assert score(r)["blind"] >= 1
