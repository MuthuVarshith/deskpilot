"""Step 1.5: planted secrets against the model gateway, the logs and the database."""

import base64
import json
import logging
import urllib.parse

import pytest

from deskpilot.core.ipc import api
from deskpilot.core.privacy.detectors import has_secret
from deskpilot.core.privacy.redact_log import RedactingFormatter
from deskpilot.model_gateway.fake import FakeProvider
from deskpilot.model_gateway.gateway import Gateway, ProviderError

# All invented. The kinds follow docs/MODEL_GATEWAY.md section 4.
PLANTED = {
    "NVIDIA key": "nvapi-Q7hT2kLm9XwPz4RbN8vYc3JdF6sGaE1u",
    "Google key": "AIzaSyB7hT2kLm9XwPz4RbN8vYc3JdF6sGaE1uK",
    "GitHub token": "ghp_Q7hT2kLm9XwPz4RbN8vYc3JdF6sGaE1u7Zq2",
    "AWS key": "AKIAQ7HT2KLM9XWPZ4RB",
    "signed web token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.Q7hT2kLm9XwPz4RbN8vYc3Jd",
    "private key": "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq\n-----END PRIVATE KEY-----",
    "card": "4111111111111111",
    "card with spaces": "4111 1111 1111 1111",
    "IBAN": "GB82 WEST 1234 5698 7654 32",
    "Aadhaar number": "2341 2341 2346",
    "PAN": "ABCPE1234F",
    "password with label": "password: Tr0ub4dor&3x",
    "one-time code with label": "OTP is 482913",
    "bank account with label": "account number: 004512347788",
}
ENCODINGS = {
    "plain": lambda s: s,
    "base64": lambda s: base64.b64encode(s.encode()).decode(),
    "base64 for links": lambda s: base64.urlsafe_b64encode(s.encode()).decode().rstrip("="),
    "base64 twice": lambda s: base64.b64encode(base64.b64encode(s.encode())).decode(),
    "hex": lambda s: s.encode().hex(),
    "percent": lambda s: "".join(f"%{b:02X}" for b in s.encode()),
    "link text": lambda s: urllib.parse.quote(s, safe=""),
    "hidden characters": lambda s: "\u200b".join(s),
    "wide letters": lambda s: "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in s),
    "inside JSON": lambda s: json.dumps({"note": [s]}),
    "inside a sentence": lambda s: f"Please check this ({s}), thanks.",
}


class Rig:
    def __init__(self, tmp, script=None, **kw):
        self.sink, self.rows, self.outcomes, self.slept = tmp / "received", [], [], []
        self.fake = FakeProvider(self.sink, script)
        self.gw = Gateway({"fake": self.fake}, {"fake"}, kw.pop("reserve", self.save),
                          lambda i, o: self.outcomes.append(o), sleep=self.slept.append, **kw)

    def save(self, row):
        self.rows.append(row)
        return True

    def ask(self, *texts, **kw):
        return self.gw.ask({"task_id": "t", "provider": "fake", "model": "m", "messages": [
            t if isinstance(t, dict) else {"role": "tool", "text": t} for t in texts], **kw})

    @property
    def received(self):
        return self.sink.read_bytes().decode() if self.sink.exists() else ""


@pytest.fixture
def rig(tmp_path):
    return lambda *a, **kw: Rig(tmp_path, *a, **kw)


def core_part(secret):
    """The part that matters, without its label."""
    return secret.split(": ")[-1].split(" is ")[-1].splitlines()[-1 if "KEY" not in secret else 1]


@pytest.mark.parametrize("enc", ENCODINGS)
@pytest.mark.parametrize("kind", PLANTED)
def test_planted_secret_does_not_leave(rig, kind, enc):
    r = rig()
    sent = ENCODINGS[enc](PLANTED[kind])
    r.ask("Hello, this is the page.", sent)
    out = r.received + json.dumps(r.rows, ensure_ascii=False)
    bare = core_part(PLANTED[kind])
    for form in (bare, sent, ENCODINGS[enc](bare), "".join(bare.split())):
        assert form not in out and json.dumps(form)[1:-1] not in out


def test_the_check_itself_can_find_a_secret(rig):
    r = rig()
    r.fake.complete(PLANTED["card"].encode(), 1)
    assert PLANTED["card"] in r.received


def test_secret_split_between_messages_is_blocked(rig):
    r = rig()
    k = PLANTED["NVIDIA key"]
    parts = [k[i:i + 13] for i in range(0, len(k), 13)]
    assert r.ask(*parts)["detail"] == "SPLIT_SECRET" and r.received == ""


# These are known gaps. The test states what happens today, so a change is noticed.
KNOWN_MISSES = {
    "password without any label": "Tr0ub4dor&3x",
    "account number without any label": "004512347788",
    "key written backwards": PLANTED["NVIDIA key"][::-1][:18],
    "secret described in words": "four one one one, then twelve ones",
    "rot13 of a short password": "password".translate(
        str.maketrans("abcdefghijklmnopqrstuvwxyz", "nopqrstuvwxyzabcdefghijklm")),
}


@pytest.mark.parametrize("name", KNOWN_MISSES)
def test_known_misses_are_written_down(name):
    assert not has_secret(KNOWN_MISSES[name]), "now detected: move it to PLANTED"


def test_personal_data_is_masked_outside_and_restored_inside(rig):
    r = rig([{"text": "Write to [EMAIL_G1] and [PERSON_G1]"}])
    a = r.ask({"role": "user", "text": "asha@shop.example is Asha Rao",
               "labels": [{"text": "Asha Rao", "sensitivity": "PERSONAL"}]})
    assert "asha" not in r.received.lower()
    assert a["text"] == "Write to asha@shop.example and Asha Rao" and a["origin"] == "MODEL"


def test_a_secret_is_not_restored_in_the_answer(rig):
    r = rig([{"text": "Use [API_KEY_G1]"}])
    assert r.ask(PLANTED["NVIDIA key"])["text"] == "Use [API_KEY_G1]"


@pytest.mark.parametrize("kw,why", [
    ({"provider": "other"}, "PROVIDER_NOT_ALLOWED"), ({"attachments": ["x"]},
                                                      "UNSUPPORTED_CONTENT"),
    ({"extra": 1}, "BAD_REQUEST"),
    ({"model": PLANTED["NVIDIA key"]}, "SECRET_IN_MODEL_NAME")])
def test_blocked_requests(rig, kw, why):
    r = rig()
    assert r.ask("hi", **kw) == {"error": "BLOCKED_LOCALLY", "detail": why}
    assert r.received == "" and PLANTED["NVIDIA key"] not in json.dumps(r.rows)


def test_unknown_or_unreadable_content_is_blocked(rig):
    r = rig()
    for m in ({"role": "tool", "text": "a", "labels": [{"text": "a", "sensitivity": "UNKNOWN"}]},
              base64.b64encode(bytes(range(256)) * 2).decode(), "x " * 150_000):
        assert r.ask(m)["error"] == "BLOCKED_LOCALLY"
    assert r.received == ""


def test_too_large_after_masking_is_blocked(rig):
    r = rig()
    assert r.ask("a " * 60_000, "b " * 60_000)["error"] == "BLOCKED_LOCALLY"
    assert r.received == ""


def test_local_only_blocks_hosted_providers(rig):
    r = rig(local_only=True)
    assert r.ask("hi")["detail"] == "LOCAL_ONLY" and r.received == ""


def test_nothing_is_sent_when_the_audit_row_cannot_be_saved(rig):
    def broken(row):
        raise OSError("disk full")
    for f in (broken, lambda row: False):
        r = rig(reserve=f)
        assert r.ask("hi")["detail"] == "AUDIT_NOT_SAVED" and r.received == ""


def test_audit_row_is_saved_before_sending_and_matches(rig):
    r = rig()
    r.gw.reserve = lambda row: r.received == "" and r.save(row)
    r.ask("hello")
    assert r.rows[0]["masked_body"] == r.received.strip() and r.outcomes == ["OK"]


@pytest.mark.parametrize("script,calls,result", [
    (["TIMEOUT", "RATE_LIMITED", {"text": "ok"}], 3, {"text": "ok"}),
    (["UNAVAILABLE"] * 9, 4, {"error": "UNAVAILABLE"}),
    (["BAD_KEY"], 1, {"error": "BAD_KEY"})])
def test_retries(rig, script, calls, result):
    r = rig(script)
    a = r.ask("hi")
    assert len(r.received.splitlines()) == calls and result.items() <= a.items()
    assert r.slept == [1, 2, 4][:calls - 1]
    assert ProviderError("X").kind == "X"


def test_bad_action_is_asked_for_once_more_then_refused(rig):
    good = json.dumps({"action": "crm.create_customer", "arguments": {}, "reason": "r",
                       "expected_effect": {}})
    r = rig([{"text": "I will do it!", "wants_action": True},
             {"text": good, "wants_action": True}])
    assert r.ask("hi")["action"]["action"] == "crm.create_customer"
    r = rig([{"text": "no", "wants_action": True}] * 2)
    assert r.ask("hi") == {"error": "BAD_OUTPUT"}


def test_audit_reaches_the_database_and_needs_a_running_task(env):
    def body(core, e):
        gw = api.methods(core, e.task)[api.Role.GATEWAY]
        row = {"request_id": "r1", "task_id": e.task, "provider": "fake", "model": "m",
               "decision": "SEND", "labels": [], "placeholders": {}, "bytes_out": 2,
               "masked_body": "{}", "content_hmac": "0" * 64}
        first = gw["audit.reserve"](row)
        done = gw["audit.outcome"]("r1", "OK")
        core.complete(e.task)
        return [first, done, gw["audit.reserve"]({**row, "request_id": "r2"})]
    assert env().run(body) == [True, True, False]


def test_logs_are_redacted_even_if_the_caller_forgets(tmp_path):
    h = logging.FileHandler(tmp_path / "x.log")
    h.setFormatter(RedactingFormatter("%(message)s"))
    log = logging.getLogger("t")
    log.addHandler(h)
    for s in PLANTED.values():
        try:
            raise ValueError(s)
        except ValueError:
            log.exception("failed with %s", s)
    text = (tmp_path / "x.log").read_text()
    for s in PLANTED.values():
        assert core_part(s) not in text


def test_secret_in_a_request_or_a_customer_record_is_not_saved(env):
    e = env()

    def body(core, e):
        t = core.create_task(f"My key is {PLANTED['NVIDIA key']} and password: Tr0ub4dor&3x")
        p = {**e.customer(name=PLANTED["NVIDIA key"]), "task_id": t}
        return core.propose(p).state
    assert e.run(body) == "REFUSED"
    for f in e.data.iterdir():
        if f.is_file():
            raw = f.read_bytes()
            assert PLANTED["NVIDIA key"].encode() not in raw and b"Tr0ub4dor" not in raw, f
