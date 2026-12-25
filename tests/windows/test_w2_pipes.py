"""W-2: the named pipe is private, cannot be claimed first, and proves both sides. Windows only."""

import os
import struct
import sys
import threading

import pytest

if sys.platform != "win32":
    pytest.skip("NOT TESTED: needs Windows", allow_module_level=True)

import pywintypes
import win32api
import win32con
import win32file
import win32pipe
import win32security

from deskpilot.core.ipc import framing
from deskpilot.core.ipc import pipe_windows as pw
from deskpilot.core.ipc.auth import AuthError, Client, Role, Session, role_key, server_side

SECRET = b"s" * 32
KEYS = {r: role_key(SECRET, r) for r in (Role.SHELL, Role.AGENT)}
ACCESS_DENIED = 5


def entries(handle):
    sd = win32security.GetSecurityInfo(handle, win32security.SE_KERNEL_OBJECT,
                                       win32security.DACL_SECURITY_INFORMATION)
    acl = sd.GetSecurityDescriptorDacl()
    assert acl is not None, "no access list means everyone"
    return [(win32security.ConvertSidToStringSid(acl.GetAce(i)[-1]), acl.GetAce(i)[1])
            for i in range(acl.GetAceCount())]


def test_only_this_logon_session_is_on_the_access_list():
    pipe = pw.create(pw.new_name())
    found = entries(pipe.handle)
    assert len(found) == 1 and found[0][0].startswith("S-1-5-5-")
    assert not found[0][1] & 0x4                  # may not create more pipe instances
    pipe.close()


def test_the_check_can_see_the_unsafe_windows_default():
    h = win32pipe.CreateNamedPipe(pw.new_name(), win32pipe.PIPE_ACCESS_DUPLEX, 0, 1, 512, 512,
                                  0, None)
    assert "S-1-1-0" in [sid for sid, _ in entries(h)]        # Everyone
    h.Close()


def test_a_name_that_is_already_claimed_is_refused():
    name = pw.new_name()
    squatter = win32pipe.CreateNamedPipe(name, win32pipe.PIPE_ACCESS_DUPLEX, 0, 8, 512, 512, 0,
                                         None)
    with pytest.raises(pywintypes.error) as e:
        pw.create(name)
    assert e.value.winerror == ACCESS_DENIED
    squatter.Close()


def test_nobody_can_add_an_instance_to_the_server():
    """The server makes every instance at once. One more is refused, also with its rights."""
    name = pw.new_name()
    pipes = pw.create_all(name, 3)
    for n in (3, 8, 255):
        with pytest.raises(pywintypes.error):
            win32pipe.CreateNamedPipe(name, win32pipe.PIPE_ACCESS_DUPLEX, 0, n, 512, 512, 0, None)
    for p in pipes:
        p.close()


def test_a_server_does_not_start_if_someone_got_in_between():
    name = pw.new_name()
    held = [pw.create(name, i == 0, 3) for i in range(2)]     # the second one is the intruder's
    held.append(pw.create(name, False, 3))
    with pytest.raises(pywintypes.error):
        pw.create(name, False, 3)
    for p in held:
        p.close()


def test_someone_else_cannot_open_it():
    name = pw.new_name()
    pipe = pw.create(name)
    win32security.ImpersonateAnonymousToken(win32api.GetCurrentThread())
    try:
        with pytest.raises(pywintypes.error) as e:
            pw.connect(name)
    finally:
        win32security.RevertToSelf()
    assert e.value.winerror == ACCESS_DENIED
    pw.connect(name).close()                      # the same pipe opens for us
    pipe.close()


def test_the_network_path_is_refused():
    name = pw.new_name()
    pipe = pw.create(name)
    # A name of this computer that Windows treats as remote. Errors differ between set-ups.
    with pytest.raises(pywintypes.error):
        win32file.CreateFile(name.replace("\\\\.", "\\\\127.0.0.1"), win32con.GENERIC_READ, 0,
                             None, win32con.OPEN_EXISTING, 0, None)
    pw.connect(name).close()
    pipe.close()


def serve(seen):
    """One connection, served with the real authentication and session code."""
    name = pw.new_name()
    pipe = pw.create(name)

    def run():
        try:
            pw.accept(pipe)
            seen["pid"] = pw.client_pid(pipe)
            role = server_side(pipe, KEYS)
            session = Session(role, KEYS[role])
            while True:
                method, _ = session.accept(framing.recv(pipe))
                seen.setdefault("calls", []).append((role.value, method))
                framing.send(pipe, {"result": "ok"})
        except (AuthError, framing.Closed, framing.BadMessage) as exc:
            seen["end"] = type(exc).__name__
        finally:
            pipe.close()
    t = threading.Thread(target=run)
    t.start()
    return name, t


def test_both_sides_prove_themselves_over_the_pipe():
    seen = {}
    name, t = serve(seen)
    sock = pw.connect(name)
    c = Client(sock, Role.SHELL, KEYS[Role.SHELL])
    assert c.call("approval.waiting") == "ok"
    c.renew()
    sock.close()
    t.join(10)
    assert seen["calls"] == [("SHELL", "approval.waiting"), ("SHELL", "session.renew")]
    assert seen["pid"] == os.getpid() and seen["end"] == "Closed"


@pytest.mark.parametrize("attack", ["wrong key", "agent as shell", "replay", "too large",
                                    "garbage"])
def test_bad_clients_are_refused(attack):
    seen = {}
    name, t = serve(seen)
    sock = pw.connect(name)
    with pytest.raises((AuthError, framing.Closed)):
        if attack == "wrong key":
            Client(sock, Role.SHELL, b"x" * 32)
        elif attack == "agent as shell":
            Client(sock, Role.SHELL, KEYS[Role.AGENT])
        elif attack == "replay":
            c = Client(sock, Role.AGENT, KEYS[Role.AGENT])
            c.call("task.history")
            framing.send(sock, {"n": 1, "method": "task.history", "params": {}})
            framing.recv(sock)
        elif attack == "too large":
            sock.sendall(struct.pack(">I", framing.MAX_MESSAGE + 1))
            framing.recv(sock)
        else:
            sock.sendall(b"\x00\x00\x00\x04oops")
            framing.recv(sock)
    sock.close()
    t.join(10)
    assert not t.is_alive()
    assert len(seen.get("calls", [])) == (1 if attack == "replay" else 0)


def test_a_false_server_is_noticed():
    name = pw.new_name()
    pipe = pw.create(name)

    def impostor():
        pw.accept(pipe)
        framing.recv(pipe)
        framing.send(pipe, {"nonce": "0" * 64, "proof": "0" * 64})
    t = threading.Thread(target=impostor)
    t.start()
    sock = pw.connect(name)
    with pytest.raises(AuthError, match="not DeskPilot"):
        Client(sock, Role.SHELL, KEYS[Role.SHELL])
    sock.close()
    t.join(10)
    pipe.close()
