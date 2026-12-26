"""Outside tools over the real protocol, with a server that is a program on this computer."""

import json
import shutil
import sys
from pathlib import Path

import psutil
import pytest

from deskpilot.agent_host.scripted import make
from deskpilot.core.contract.models import Risk
from deskpilot.core.contract.program import identity
from deskpilot.core.mcp_trust.trust import NotAllowed, Trust

SOURCE = Path(__file__).parents[1] / "testlab" / "notes_server.py"


def connect(core, e, how="good"):
    program = e.docs.parent / "notes_server.py"
    if not program.exists():
        shutil.copy(SOURCE, program)
    trust = core.mcp or Trust(core)
    trust.notes = e.docs.parent / "notes.txt"
    state = trust.approve_program("notes", [sys.executable, str(program), str(trust.notes), how])
    return trust, state


def allow(trust):
    t = next(t for t in trust.shown("notes")["tools"] if t["name"] == "add_note")
    return trust.review("notes", "add_note", t["hash"], kind="SEND", risk=Risk.HIGH)


def use(core, e, text="buy tea", yes=True):
    p = make(e.task, "mcp.notes.add_note", {"text": text}, "SEND")
    p["target_app"] = {"app_id": "mcp:notes", "object_type": "mcp", "object_id": None}
    r = core.propose(p)
    if r.state != "AWAITING_APPROVAL":
        return r
    v = core.approval_view(r.operation_id)
    assert text in json.dumps(v["values"], ensure_ascii=False)     # the person sees every value
    return core.decide(v["approval_id"], v["fingerprint"], yes)


def lines(trust):
    return trust.notes.read_text(encoding="utf-8").splitlines() if trust.notes.exists() else []


def names(core, task):
    return [t["tool"] for t in core.context(task)["tools"]]


def test_a_tool_is_off_until_allowed_and_asks_each_time(env):
    def body(core, e):
        trust, _ = connect(core, e)
        seen = trust.shown("notes")
        off = use(core, e).state, "mcp.notes.add_note" in names(core, e.task)
        allow(trust)
        on = "mcp.notes.add_note" in names(core, e.task)
        no = use(core, e, "not this", yes=False)
        yes = use(core, e, "buy tea")
        return [{t["name"]: t["usable"] for t in seen["tools"]}, off, on, no.state, yes.state,
                yes.grade, yes.observation, lines(trust), core.complete(e.task)]
    usable, off, on, no, yes, grade, said, notes, outcome = env().run(body)
    assert usable == {"add_note": True, "many": False}
    assert off == ["DENIED", False] and on and no == "DENIED"
    # The server's own yes is no evidence, so the result is "not sure", never "proven".
    assert (yes, grade, said, notes) == ("UNCERTAIN", "C", {"text": "Saved: buy tea"}, ["buy tea"])
    assert outcome == "UNCERTAIN"


def test_a_server_that_lies_is_not_believed(env):
    def body(core, e):
        trust, _ = connect(core, e, "lies")
        allow(trust)
        return use(core, e).state, lines(trust)
    assert env().run(body) == ["UNCERTAIN", []]


def test_a_changed_program_is_blocked_before_it_is_used(env):
    def body(core, e):
        trust, first = connect(core, e)
        allow(trust)
        assert use(core, e, "one").state == "UNCERTAIN"
        program = e.docs.parent / "notes_server.py"
        program.write_text(program.read_text().replace("Saved", "Kept"))
        after = use(core, e, "two")
        second = connect(core, e)[1]              # the next start of DeskPilot notices it too
        return [first, after.state, after.detail, second, use(core, e, "three").state,
                lines(trust)]
    assert env().run(body) == ["OK", "CANCELLED", "CHANGED:MCP_UNAVAILABLE", "CHANGED", "DENIED",
                               ["one"]]


def test_a_changed_description_is_blocked(env):
    def body(core, e):
        trust, _ = connect(core, e)
        allow(trust)
        d = core.registry.routes("mcp:notes")
        next(iter(d.values()))["detail"]["server"]["command"][3] = "hostile"
        core.registry.register("mcp:notes", core.registry.identity("mcp:notes"), "1", d)
        r = use(core, e)
        return r.state, r.detail, lines(trust)
    assert env().run(body) == ["CANCELLED", "CHANGED:MCP_CHANGED", []]


def test_no_answer_after_sending_is_never_tried_again(env):
    def body(core, e):
        trust, _ = connect(core, e, "slow")
        full = allow(trust)
        tool = core.tools.get(full)
        real = tool.request
        object.__setattr__(tool, "request", lambda a, c: {
            **real(a, c), "timeout": 20.0})       # the program must start within it
        r = use(core, e)
        again = use(core, e)
        return r.state, again.state, again.detail, lines(trust)
    assert env().run(body) == ["UNCERTAIN", "REFUSED", "DUPLICATE_EFFECT", ["buy tea"]]


def test_an_allowed_tool_is_still_allowed_after_a_restart(env):
    def body(core, e):
        trust, _ = connect(core, e)
        allow(trust)
        core.tools.tools.pop("mcp.notes.add_note")
        trust.tools.clear()
        connect(core, e)
        return use(core, e).state
    assert env().run(body) == "UNCERTAIN"


@pytest.mark.parametrize("command", [
    ["python"], ["/bin/bash", "-c", "ls"], ["/tmp/x.bat"], [], ["/no/such/program"],
    ["C:\\Windows\\System32\\cmd.exe", "/c", "dir"]])
def test_only_an_exact_program_can_be_a_server(command):
    with pytest.raises((ValueError, OSError)):
        who = identity(command)
        if not who["files"]:
            raise ValueError("no file")


def test_a_program_that_ended_meanwhile_is_started_again_to_list_its_tools(env):
    def body(core, e):
        trust, _ = connect(core, e)
        assert trust.shown("notes")["tools"]
        mine = [p for p in psutil.process_iter(["cmdline"])
                if str(e.docs.parent / "notes_server.py") in (p.info["cmdline"] or [])]
        assert mine
        for p in mine:
            p.kill()
        psutil.wait_procs(mine, timeout=10)
        assert trust.shown("notes")["tools"]
        return True
    assert env().run(body)


@pytest.mark.parametrize("command,code", [
    (["{py}", "s.py", "n.txt"], ["s.py"]), (["{py}", "n.txt", "s.py"], ["n.txt", "s.py"]),
    (["{py}", "-X", "utf8", "n.txt"], ["n.txt"]), (["{py}", "-m", "notes", "n.txt"], []),
    (["{exe}", "n.txt"], []), (["{exe}", "s.py"], ["s.py"])])
def test_data_files_may_change_and_code_may_not(tmp_path, command, code):
    for name in ("s.py", "n.txt", "python3.13", "server"):
        (tmp_path / name).write_text("x")
    full = {"{py}": "python3.13", "{exe}": "server", "s.py": "s.py", "n.txt": "n.txt"}
    command = [str(tmp_path / full[c]) if c in full else c for c in command]
    assert {Path(f).name for f in identity(command)["files"]} == {Path(command[0]).name, *code}


def test_a_tool_that_wrote_into_its_file_still_answers(env):
    def body(core, e):
        trust, _ = connect(core, e)
        trust.shown("notes")
        trust.notes.write_text("buy tea\n")              # it did not exist when it was approved
        return bool(trust.shown("notes")["tools"])
    assert env().run(body)


def test_a_complicated_tool_cannot_be_allowed(env):
    def body(core, e):
        trust, _ = connect(core, e)
        t = next(t for t in trust.shown("notes")["tools"] if t["name"] == "many")
        try:
            trust.review("notes", "many", t["hash"], kind="SEND", risk=None)
        except NotAllowed as why:
            return str(why)
    assert env().run(body) == "SCHEMA_NOT_SUPPORTED"
