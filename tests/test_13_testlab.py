"""Step 1.3: do the mock applications really misbehave the way each fault says?"""

import json
import time

import pytest

BODY = {"email": "a@b.example", "name": "Asha", "company": "", "account_ref": ""}


@pytest.fixture
def world(lab, tmp_path):
    def new(mode="M3", fault=None):
        truth = tmp_path / f"{mode}{fault}.jsonl"
        base = lab.world(id=f"{mode}{fault}{time.monotonic_ns()}", mode=mode, truth=str(truth),
                         faults={"customers": {"1": fault}} if fault else {})
        path = base.split(str(lab.port))[1]
        return path + "/crm/customers", lambda: [
            json.loads(x) for x in truth.read_text().splitlines()]
    return new


def saved(truth):
    return [x["record"] for x in truth() if x["event"] == "SAVED"]


@pytest.mark.parametrize("fault,status,count", [
    (None, 201, 1), ("CLAIM_NO_SAVE", 201, 0), ("SAVE_THEN_TIMEOUT", 201, 1),
    ("LATE_SAVE", 201, 1), ("WRONG_VALUES", 201, 1), ("SAVE_TWICE", 201, 2), ("SLOW", 201, 1),
    ("SESSION_EXPIRED", 401, 0), ("STALE_READ", 201, 1)])
def test_faults(lab, world, fault, status, count):
    path, truth = world(fault=fault)
    t0 = time.monotonic()
    got, _ = lab.call("POST", path, BODY)
    took = time.monotonic() - t0
    assert got == status and len(saved(truth)) == count
    if fault in ("SAVE_THEN_TIMEOUT", "LATE_SAVE"):
        assert took > 0.15                       # longer than DeskPilot's time limit
    if fault == "WRONG_VALUES":
        assert saved(truth)[0]["name"] != "Asha"
    if fault == "STALE_READ":
        assert json.loads(lab.call("GET", path)[1])["total"] == 0
        time.sleep(0.15)
        assert json.loads(lab.call("GET", path)[1])["total"] == 1


@pytest.mark.parametrize("mode,records", [("M1", 2), ("M2", 1), ("M3", 2)])
def test_second_request_without_a_key(lab, world, mode, records):
    path, truth = world(mode)
    lab.call("POST", path, BODY)
    lab.call("POST", path, BODY)
    assert len(saved(truth)) == records


def test_unreliable_search_forgets(lab, world):
    path, _ = world("M4")
    lab.call("POST", path, BODY)
    assert {json.loads(lab.call("GET", path)[1])["total"] for _ in range(60)} == {0, 1}


def test_no_request_can_read_the_truth(lab, world):
    path, _ = world()
    wid = path.split("/")[2]
    for p in ("/truth", f"/w/{wid}/truth", f"/admin/worlds/{wid}", "/admin/worlds"):
        assert lab.call("GET", p)[0] in (404, 405)
