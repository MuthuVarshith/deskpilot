"""DeskPilot after a long time without work, or after the computer slept. On 28 December 2026 every
question to the AI model failed on a real laptop once ten minutes had passed since the last one."""

import io
import json
import os
import sys
import threading
import time
from types import SimpleNamespace

import psutil
import pytest

from deskpilot.core import main as program
from deskpilot.core.ipc import auth, framing, server
from deskpilot.core.ipc.api import new_address
from deskpilot.core.ipc.auth import SESSION_SECONDS, Client, Role, new_key
from deskpilot.core.ipc.server import Server, connect, dial
from deskpilot.model_gateway import main as gateway
from tests.test_19_panel import browser_tool, desk, says  # noqa: F401
from tests.test_19_panel import pytestmark as needs_panel

PAUSES = [100, 239, 241, 479, 480, 599, 600, 601, 1440, 60 * 60 * 9]


@pytest.fixture
def clock(monkeypatch):
    """The time of both ends, as after a real pause: both are on the same computer."""
    ahead = SimpleNamespace(seconds=0.0)
    monkeypatch.setattr(auth, "time", SimpleNamespace(
        monotonic=lambda: time.monotonic() + ahead.seconds))
    return ahead


class Place:
    """A server, what it was asked, and who left it for good."""

    def __init__(self, folder, role, methods, connections=2):
        self.key, self.role, self.left = new_key(), role, []
        self.server = Server(new_address(folder, "t"), {role: self.key}, {role: methods},
                             connections=connections, gone=self.left.append)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def dial(self):
        return dial(self.server.path, self.role, self.key)


@pytest.fixture
def place(tmp_path):
    seen = []
    p = Place(tmp_path, Role.AGENT, {"note": lambda x: seen.append(x) or len(seen)})
    p.seen = seen
    yield p
    p.server.close()


def until(f, limit=5.0):
    end = time.monotonic() + limit
    while not f():
        assert time.monotonic() < end
        time.sleep(0.01)


@pytest.mark.parametrize("pause", PAUSES)
def test_a_line_works_after_any_pause_and_nobody_seems_to_have_left(place, clock, pause):
    c = place.dial()
    assert c.call("note", x=0) == 1
    for i in range(1, 6):
        until(lambda: place.server.here[Role.AGENT] == 1)      # the old one has closed
        clock.seconds += pause
        assert c.call("note", x=i) == i + 1
    assert place.seen == [0, 1, 2, 3, 4, 5] and place.left == [] and place.server.refused == 0
    c.sock.close()
    until(lambda: place.left == [Role.AGENT])


def test_a_slow_server_does_not_take_a_new_connection_for_a_farewell(place, clock, monkeypatch):
    """The new connection counts before the old one closes, however busy the computer is."""
    real = server.server_side
    monkeypatch.setattr(server, "server_side", lambda *a: (real(*a), time.sleep(0.2))[0])
    c = place.dial()
    for i in range(1, 4):
        assert c.call("note", x=i) == i
        until(lambda: place.server.here[Role.AGENT] == 1)
        clock.seconds += SESSION_SECONDS + 1
    assert place.left == []


def test_the_check_itself_is_as_strict_as_before(place, clock):
    """An old session is still refused, also its renewal. Only a new full proof helps."""
    old = Client(connect(place.server.path), Role.AGENT, place.key)
    old.call("note", x=0)
    clock.seconds += SESSION_SECONDS + 1
    with pytest.raises((framing.Closed, OSError)):
        old.call("note", x=1)
    until(lambda: place.server.refused == 1)
    c = place.dial()
    c.key = new_key()                              # it lost the right key
    clock.seconds += SESSION_SECONDS + 1
    with pytest.raises((framing.Closed, OSError, auth.AuthError)):
        c.call("note", x=2)
    assert place.seen == [0]


class Deaf:
    """The call goes out, and the answer never comes."""

    def __init__(self, sock):
        self.sock = sock

    def sendall(self, data):
        self.sock.sendall(data)

    def recv(self, n):
        return b""

    def close(self):
        self.sock.close()


def test_a_call_that_may_have_arrived_is_never_sent_again(place):
    c = place.dial()
    c.sock = Deaf(c.sock)
    with pytest.raises(framing.Closed):
        c.call("note", x="once")
    until(lambda: place.seen == ["once"])
    assert c.call("note", x="next") == 2 and place.seen == ["once", "next"]


def test_a_message_that_is_too_large_does_not_spoil_the_line(place):
    c = place.dial()
    with pytest.raises(framing.BadMessage):
        c.call("note", x="a" * framing.MAX_MESSAGE)
    assert c.call("note", x="b") == 1


def test_a_server_that_is_gone_gives_an_ordinary_error(tmp_path):
    with pytest.raises(OSError):
        dial(new_address(tmp_path, "nobody"), Role.AGENT, new_key())


@pytest.mark.parametrize("pause", [599, 601, 1440])
def test_the_real_gateway_still_reaches_its_model(tmp_path, clock, monkeypatch, pause):
    """The gateway's own `main`, its line to the core, and an agent's line to it."""
    rows, ends = [], []
    core = Place(tmp_path, Role.GATEWAY, {
        "audit.reserve": lambda row: rows.append(row) or True,
        "audit.outcome": lambda request_id, outcome: ends.append((request_id, outcome)) or True})
    address, agent, shell = new_address(tmp_path, "gateway"), new_key(), new_key()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
        "core": str(core.server.path), "core_key": core.key.hex(), "listen": address,
        "agent_key": agent.hex(), "shell_key": shell.hex(),
        "sink": str(tmp_path / "sent.jsonl")}) + "\n"))
    threading.Thread(target=gateway.main, daemon=True).start()

    def line():
        try:
            return dial(address, Role.AGENT_TO_GATEWAY, agent)
        except OSError:
            return None
    lines = []
    until(lambda: lines.append(line()) or lines[-1])

    def ask(client, text):
        return client.call("model.ask", request={
            "task_id": "t", "provider": "fake", "model": "fake-1",
            "messages": [{"role": "user", "text": text}]})
    assert ask(lines[-1], "one")["text"] == "ok"
    clock.seconds += pause
    assert ask(lines[-1], "two")["text"] == "ok"       # the same task, after a long wait
    clock.seconds += pause
    assert ask(line(), "three")["text"] == "ok"        # a new task
    sent = (tmp_path / "sent.jsonl").read_text().splitlines()
    assert len(sent) == len(rows) == len({r["request_id"] for r in rows}) == 3
    assert ends == [(r["request_id"], "OK") for r in rows] and core.left == []


def test_the_panel_can_say_this_reason():
    assert "MODEL_NOT_REACHED" in program.STOPPED


LONG = float(os.environ.get("DESKPILOT_PAUSE", 0))


@needs_panel
@pytest.mark.skipif(not LONG, reason="waits for real: set DESKPILOT_PAUSE to more than 600 seconds")
@pytest.mark.parametrize("asleep", [False, True])
def test_the_whole_program_after_a_real_pause(desk, asleep):  # noqa: F811
    """`asleep`: all of DeskPilot stands still meanwhile, while the clock goes on."""
    d = desk(agent="model", script=[says("give_up")] * 2)
    sent, log = d.e.data.parent / "sent.jsonl", d.e.data / "stderr.log"
    window = d.shell_pid()

    def ask(n):
        d.ask_open(f"Write poem number {n}")
        d.until(lambda: sent.exists() and len(sent.read_text("utf-8").splitlines()) == n, 30)
        d.page.get_by_text("The AI model did not see how to go on.").wait_for(timeout=30_000)
        d.page.get_by_role("button", name="Close").click()
    ask(1)
    mine = [p for p in psutil.Process(d.supervisor).children(recursive=True)
            if p.status() != "zombie" and "python" in p.name().lower()]
    for p in mine if asleep else []:
        p.suspend()
    time.sleep(LONG)
    for p in reversed(mine) if asleep else []:
        p.resume()
    time.sleep(5)
    ask(2)
    words = log.read_text(errors="replace") if log.exists() else ""
    print("processes:", len(mine), words[-2000:])
    assert "refused" not in words and d.shell_pid() == window      # the same window all the time
