"""Step 1.1: contracts, state machine, event log, replay, fingerprint."""

import itertools
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import rfc8785
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from deskpilot.core.contract import fingerprint as fp
from deskpilot.core.contract import transitions
from deskpilot.core.contract.models import ActionProposal, Grade, Risk, Route, State
from deskpilot.core.db.engine import UnsafeDatabase, check_sqlite_version, migrate, open_engine
from deskpilot.core.events import types as T
from deskpilot.core.events.log import EventLog, TaskLocked
from deskpilot.core.events.state import ReplayError, TaskState, apply
from deskpilot.core.events.types import E

DOCS = Path(__file__).parents[1] / "docs"
KEY = b"k" * 32


def proposal(**kw):
    base = dict(
        task_id=str(uuid.uuid4()), operation_id=str(uuid.uuid4()), tool="crm.create_customer",
        arguments={"email": "a@example.com", "name": "A"},
        target_app=dict(app_id="mock_crm", object_type="customer", object_id=None),
        reason="missing", expected_effect=dict(kind="CREATE", values={"email": "a@example.com"}),
        data_labels=[], preconditions=[],
        deadline=(datetime.now(UTC) + timedelta(hours=1)).isoformat())
    base.update(kw)
    return base


def parse(d):
    return ActionProposal.model_validate_json(json.dumps(d))


# -- contract ------------------------------------------------------------------

@pytest.mark.parametrize("field,value", [
    ("assigned_risk", "LOW"), ("evidence_grade", "A"), ("state", "VERIFIED"),
    ("arguments", {"x": 1.5}), ("arguments", {"x": [{"y": 0.1}]}),
    ("deadline", "2026-12-26T00:00:00"), ("tool", "rm -rf /"), ("reason", ""),
    ("task_id", "not-a-uuid"),
])
def test_bad_proposals_are_rejected(field, value):
    with pytest.raises(ValidationError):
        parse(proposal(**{field: value}))


def test_transition_table_matches_the_document():
    doc = (DOCS / "ACTION_EXECUTION_CONTRACT.md").read_text(encoding="utf-8").split("## 3.")[1].split("## 4.")[0]
    rows = set(re.findall(r"^\| ([A-Z_]+) \| ([A-Z_]+) \| ", doc, re.M))
    assert rows == {(a.value, b.value) for a, b in transitions.ALLOWED}


def test_every_unlisted_transition_is_refused():
    refused = 0
    for a, b in itertools.product(State, State):
        if (a, b) not in transitions.ALLOWED:
            with pytest.raises(transitions.InvalidTransition):
                transitions.check(a, b)
            refused += 1
    assert refused == 13 * 13 - 22


def test_schema_sql_matches_the_document():
    import deskpilot.core.db.engine as eng
    doc = (DOCS / "DATABASE_SCHEMA.md").read_text(encoding="utf-8")
    assert (eng.HERE / "schema.sql").read_text(encoding="utf-8") == re.search(r"```sql\n(.*?)```", doc, re.S)[1]


# -- fingerprint -----------------------------------------------------------------

def test_every_covered_field_changes_the_fingerprint():
    d = proposal(preconditions=[dict(check="crm.absent", expected="a@example.com")])
    base = fp.action_fingerprint(KEY, parse(d), Route.API, "1", "1")
    changed = {
        "tool": {"tool": "crm.update_customer"},
        "arguments": {"arguments": {"email": "b@example.com", "name": "A"}},
        "target app": {"target_app": {**d["target_app"], "app_id": "other"}},
        "target object": {"target_app": {**d["target_app"], "object_id": "7"}},
        "object type": {"target_app": {**d["target_app"], "object_type": "task"}},
        "effect kind": {"expected_effect": dict(kind="UPDATE", values={"email": "a@example.com"})},
        "effect values": {"expected_effect": dict(kind="CREATE", values={"email": "x"})},
        "preconditions": {"preconditions": []},
        "task": {"task_id": str(uuid.uuid4())},
        "operation": {"operation_id": str(uuid.uuid4())},
        "deadline": {"deadline": (datetime.now(UTC) + timedelta(hours=9)).isoformat()},
    }
    seen = {base}
    for name, c in changed.items():
        value = fp.action_fingerprint(KEY, parse({**d, **c}), Route.API, "1", "1")
        assert value not in seen, name
        seen.add(value)
    for args in [(Route.BROWSER_DOM, "1", "1"), (Route.API, "2", "1"), (Route.API, "1", "2")]:
        assert fp.action_fingerprint(KEY, parse(d), *args) not in seen
    assert fp.action_fingerprint(b"z" * 32, parse(d), Route.API, "1", "1") not in seen


def test_fingerprint_ignores_key_order_but_not_lookalikes():
    d = proposal()
    a = fp.action_fingerprint(KEY, parse(d), Route.API, "1", "1")
    d["arguments"] = dict(reversed(d["arguments"].items()))
    assert fp.action_fingerprint(KEY, parse(d), Route.API, "1", "1") == a
    d["arguments"]["name"] = "\u0410"          # Cyrillic A
    assert fp.action_fingerprint(KEY, parse(d), Route.API, "1", "1") != a


def test_rfc8785_published_vector():
    # RFC 8785 section 3.2.4 / 3.2.2 sample, checking the library we depend on.
    data = {"numbers": [333333333.33333329, 1E30, 4.50, 2e-3, 0.000000000000000000000000001],
            "string": "\u20ac$\u000F\u000aA'\u0042\u0022\u005c\\\"\u002f",
            "literals": [None, True, False]}
    assert rfc8785.dumps(data).decode() == (
        '{"literals":[null,true,false],"numbers":[333333333.3333333,1e+30,4.5,0.002,1e-27],'
        '"string":"€$\\u000f\\nA\'B\\"\\\\\\\\\\"/"}')


def test_effect_key_ignores_case_and_operation_but_not_scope():
    k = lambda email, scope=None: fp.effect_key(KEY, "crm", "CREATE", "customer",
                                                {"email": email}, scope)
    assert k("A@Example.com ") == k("a@example.com")
    assert k("a@example.com") != k("b@example.com")
    assert k("a@example.com", "t1") != k("a@example.com", "t2")


# -- log -------------------------------------------------------------------------

@pytest.fixture
def log(tmp_path):
    engine = open_engine(tmp_path / "d.db")
    migrate(engine)
    return EventLog(engine, "launch-1")


def start(log):
    task, op = str(uuid.uuid4()), str(uuid.uuid4())
    log.append(task, (E.TASK_CREATED, None, T.TaskCreated(request_ref="r", limits={})))
    log.append(task, (E.ACTION_PROPOSED, op, T.ActionProposed(
        proposal=proposal(task_id=task, operation_id=op), effect_kind="CREATE",
        effect_key="k" + op, effect_generation=1, tool_schema_version="1")))
    return task, op


def to_verified(log, task, op):
    log.append(task, (E.ACTION_VALIDATED, op, T.ActionValidated(ok=True)))
    log.append(task, (E.POLICY_EVALUATED, op, T.PolicyEvaluated(
        decision="ALLOW", risk=Risk.MEDIUM, route=Route.API, policy_version="1",
        fingerprint="f")))
    log.append(task, (E.ACTION_INTENT_COMMITTED, op, T.IntentCommitted(
        effect_key="k", idempotency_key="i")))
    log.append(task, (E.DISPATCH_STARTED, op, T.DispatchStarted(
        worker="w", stop_number=1, approval_id=None)))
    log.append(task, (E.DRIVER_RETURNED, op, T.DriverReturned(
        driver="d", outcome="RESPONDED", reported_success=True, detail_code="201")))
    log.append(task, (E.VERIFICATION_STARTED, op, T.VerificationStarted(
        mode="INITIAL", read_route=Route.API)))
    log.append(task, (E.ACTION_VERIFIED, op, T.Outcome(
        grade=Grade.A, verifier="v", effect="PRESENT")))


def test_replay_equals_live_state_and_projection(log):
    task, op = start(log)
    to_verified(log, task, op)
    replayed = log.replay(task)
    assert replayed == log.tasks[task]
    o = replayed.operations[op]
    assert log.projection(task)[op] == (o.state.value, o.grade, o.last_seq)


def test_no_shortcut_to_verified(log):
    task, op = start(log)
    with pytest.raises(transitions.InvalidTransition):
        log.append(task, (E.ACTION_VERIFIED, op, T.Outcome(
            grade=Grade.A, verifier="v", effect="PRESENT")))
    assert log.replay(task).operations[op].state is State.PROPOSED


def test_grade_c_cannot_be_verified(log):
    task, op = start(log)
    to_verified(log, task, op)
    t = log.replay(task)
    t2 = TaskState(task)
    rows = log.rows(task)[:-1]
    for r in rows:
        ev = E(r["event_type"])
        apply(t2, r["seq"], ev, r["operation_id"], "l", T.parse(ev, 1, r["payload"]))
    with pytest.raises(ReplayError):
        apply(t2, t.last_seq, E.ACTION_VERIFIED, op, "l",
              T.Outcome(grade=Grade.C, verifier="v", effect="PRESENT"))


def test_complete_is_refused_while_something_is_open(log):
    task, op = start(log)
    with pytest.raises(ReplayError):
        log.append(task, (E.TASK_COMPLETED, None, T.TaskCompleted(outcome="COMPLETE", counts={})))


def test_failed_transaction_changes_nothing(log):
    task, op = start(log)
    before = log.tasks[task]
    n = len(log.rows(task))
    with pytest.raises(Exception):     # second live effect with the same key
        log.append(task, (E.ACTION_PROPOSED, str(uuid.uuid4()), T.ActionProposed(
            proposal=proposal(), effect_kind="CREATE", effect_key="k" + op,
            effect_generation=1, tool_schema_version="1")))
    assert log.tasks[task] == before and len(log.rows(task)) == n


@pytest.mark.parametrize("damage", [
    "UPDATE events SET payload = '{\"ok\":false,\"failed_checks\":[]}' WHERE seq = 3",
    "UPDATE events SET payload = '{}' WHERE seq = 3",
    "UPDATE events SET event_type = 'NOPE' WHERE seq = 3",
    "UPDATE events SET schema_version = 9 WHERE seq = 3",
    "DELETE FROM events WHERE seq = 3",
])
def test_damage_locks_the_task(log, damage):
    task, op = start(log)
    to_verified(log, task, op)
    other, _ = start(log)
    with log.engine.begin() as c:
        for t in ("events_no_update", "events_no_delete"):
            c.exec_driver_sql(f"DROP TRIGGER {t}")
        c.exec_driver_sql(damage + f" AND task_id = '{task}'")
    again = EventLog(log.engine, "launch-2")
    assert list(again.load_all()) == [task]
    with pytest.raises(TaskLocked):
        again.append(task, (E.STOP_REQUESTED, None, T.Note()))
    assert again.tasks[other].status == "RUNNING"


@pytest.mark.parametrize("sql", [
    "UPDATE events SET payload = '{}'", "DELETE FROM events",
    "INSERT OR REPLACE INTO events SELECT * FROM events",
])
def test_events_cannot_be_changed(log, sql):
    start(log)
    with pytest.raises(Exception, match="append-only"):
        with log.engine.begin() as c:
            c.exec_driver_sql(sql)


def test_lost_final_event_is_not_detectable(log):
    """Documents a limit: only a read of the application can reveal this."""
    task, op = start(log)
    to_verified(log, task, op)
    with log.engine.begin() as c:
        c.exec_driver_sql("DROP TRIGGER events_no_delete")
        c.exec_driver_sql("DELETE FROM events WHERE seq = (SELECT MAX(seq) FROM events)")
    assert log.replay(task).operations[op].state is State.VERIFICATION_PENDING


def test_old_sqlite_is_refused():
    with pytest.raises(UnsafeDatabase):
        check_sqlite_version((3, 51, 2))
    check_sqlite_version((3, 51, 3))


def test_pragmas_are_set(tmp_path):
    e = open_engine(tmp_path / "x.db")
    with e.begin() as c:
        assert c.exec_driver_sql("PRAGMA synchronous").scalar() == 2
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"


@settings(max_examples=300, deadline=None)
@given(st.lists(st.sampled_from(list(State)), max_size=14))
def test_random_paths_never_skip_a_gate(path):
    """Any path the table accepts passes every gate before VERIFIED, and never cancels after sending."""
    state, seen = None, []
    for s in path:
        try:
            transitions.check(state, s)
        except transitions.InvalidTransition:
            continue
        state = s
        seen.append(s)
    if State.VERIFIED in seen:
        for gate in (State.VALIDATED, State.APPROVED, State.INTENT_COMMITTED,
                     State.DISPATCH_STARTED, State.VERIFICATION_PENDING):
            assert gate in seen
    if State.DISPATCH_STARTED in seen:
        assert State.CANCELLED not in seen[seen.index(State.DISPATCH_STARTED):]
