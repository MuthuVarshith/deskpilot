"""NVIDIA, Gemini, and a model on this computer. They turn a checked, masked request into the provider's own format.

Used only by gateway.py, which has already masked and audited the body. An error never carries
the provider's words, because they can repeat what we sent. Sources, read December 2026:
https://docs.nvidia.com/nim/large-language-models/3.0.0/reference/api-reference.html
https://ai.google.dev/gemini-api/docs/interactions-overview
"""

import http.client
import json
import ssl
import threading
import time
from collections.abc import Callable
from typing import Any

from .gateway import Action, ProviderError

MAX_ANSWER = 2_000_000
MAX_LOCAL = 2000                             # tokens, about four minutes on a laptop
ACTION_SCHEMA = Action.model_json_schema()
ERRORS = {401: "KEY_REFUSED", 403: "KEY_REFUSED", 408: "TIMEOUT", 429: "RATE_LIMITED", 500: "UNAVAILABLE", 502: "UNAVAILABLE",
          503: "UNAVAILABLE", 504: "TIMEOUT"}
Connect = Callable[[str, float], http.client.HTTPConnection]


def tls(host: str, timeout: float) -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(host, timeout=timeout,
                                       context=ssl.create_default_context())


class HttpProvider:
    hosted = True
    host: str
    timeout: float | None = None                  # None: the gateway's own limit

    def __init__(self, key: Callable[[], str], connect: Connect = tls):
        self.key, self.connect = key, connect
        self._lock, self._open = threading.Lock(), None

    def headers(self) -> dict[str, str]:
        raise NotImplementedError

    def translate(self, req: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def read(self, answer: dict[str, Any]) -> tuple[str, bool, dict[str, int]]:
        """The text, whether it is complete, and the usage."""
        raise NotImplementedError

    def request(self, method: str, path: str, body: dict[str, Any] | None,
                timeout: float) -> dict[str, Any]:
        """One request. Redirects are not followed, so the key goes to one host only."""
        headers = {"Content-Type": "application/json", **self.headers()}
        if any(not v.isascii() or not v.isprintable() for v in headers.values()):
            raise ProviderError("BAD_KEY")         # Python's own error would quote the key
        conn = self.connect(self.host, timeout)
        with self._lock:
            self._open = conn
        try:
            conn.request(method, path, json.dumps(body).encode() if body is not None else None,
                         headers)
            r = conn.getresponse()
            raw = r.read(MAX_ANSWER + 1)
            status, wait = r.status, r.headers.get("Retry-After", "")
        except TimeoutError:
            raise ProviderError("TIMEOUT") from None
        except (OSError, http.client.HTTPException, AttributeError):   # also after cancel()
            raise ProviderError("UNAVAILABLE") from None
        finally:
            with self._lock:
                self._open = None
            conn.close()
        if status != 200:
            raise ProviderError(ERRORS.get(status, "REJECTED"),
                                float(wait) if wait.isdecimal() else None)
        try:
            answer = json.loads(raw) if len(raw) <= MAX_ANSWER else None
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise ProviderError("BAD_OUTPUT")
        return answer

    def complete(self, body: bytes, timeout: float) -> dict[str, Any]:
        req = json.loads(body)
        path, out = self.translate(req)
        t = time.monotonic()
        answer = self.request("POST", path, out, timeout)
        try:
            text, whole, usage = self.read(answer)
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError("BAD_OUTPUT") from None
        if not whole:                              # half an action must never be used
            raise ProviderError("BAD_OUTPUT")
        return {"text": text, "wants_action": bool(req.get("wants_action")),
                "usage": {**usage, "ms": round((time.monotonic() - t) * 1000)}}

    def count_tokens(self, body: bytes) -> int:
        """An estimate. The provider reports the real number with each answer."""
        return len(body) // 3

    def cancel(self) -> None:
        with self._lock:
            if self._open is not None:
                self._open.close()

    def probe(self, model: str) -> dict[str, Any]:
        """Ask the real service what this model can do today. Sends only fixed, invented text."""
        found: dict[str, Any] = {"text": False, "structured": False,
                                 "images": "NOT TESTED", "tools": "NOT TESTED"}
        ask = {"model": model, "max_tokens": 1024}
        try:
            a = self.complete(json.dumps({**ask, "messages": [
                {"role": "user", "content": "Reply with the single word: ready"}]}).encode(), 60)
            found["text"] = "ready" in a["text"].lower()
            found["ms"] = a["usage"]["ms"]
            a = self.complete(json.dumps({**ask, "wants_action": True, "messages": [
                {"role": "user", "content": "Propose the action demo.echo with the argument "
                 "word set to blue. The reason is a test. The expected effect is empty."}]}
                ).encode(), 60)
            act = Action.model_validate_json(a["text"])
            found["structured"] = act.action == "demo.echo" and act.arguments == {"word": "blue"}
        except ProviderError as exc:
            found["error"] = exc.kind
        except ValueError:
            pass                                   # answered, but not in the asked form
        return found


class Nvidia(HttpProvider):
    host = "integrate.api.nvidia.com"

    def headers(self):
        return {"Authorization": f"Bearer {self.key()}"}

    def translate(self, req):
        # A result from a tool has no tool call before it here, so it travels as user text.
        messages = [{"role": "user" if m["role"] == "tool" else m["role"], "content": as_text(m)}
                    for m in req["messages"]]
        out = {"model": req["model"], "max_tokens": req["max_tokens"], "messages": messages,
               "stream": False}
        if req.get("wants_action"):
            out["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "action", "schema": ACTION_SCHEMA}}
        return "/v1/chat/completions", out

    def read(self, answer):
        c, u = answer["choices"][0], answer.get("usage") or {}
        return c["message"]["content"] or "", c.get("finish_reason") == "stop", {
            "input_tokens": u.get("prompt_tokens", 0),
            "output_tokens": u.get("completion_tokens", 0)}

    def models(self) -> list[str]:
        return sorted(m["id"] for m in self.request("GET", "/v1/models", None, 30)["data"])


class Gemini(HttpProvider):
    host = "generativelanguage.googleapis.com"

    def headers(self):
        return {"x-goog-api-key": self.key()}

    def translate(self, req):
        system = [m["content"] for m in req["messages"] if m["role"] == "system"]
        steps = [{"type": "model_output" if m["role"] == "assistant" else "user_input",
                  "content": [{"type": "text", "text": as_text(m)}]}
                 for m in req["messages"] if m["role"] != "system"]
        # Google keeps every request unless store is false.
        out = {"model": req["model"], "input": steps, "store": False,
               "generation_config": {"max_output_tokens": req["max_tokens"]}}
        if system:
            out["system_instruction"] = "\n\n".join(system)
        if req.get("wants_action"):
            out["response_format"] = {"type": "text", "mime_type": "application/json",
                                      "schema": ACTION_SCHEMA}
        return "/v1beta/interactions", out

    def read(self, answer):
        text = "".join(c["text"] for s in answer["steps"] if s["type"] == "model_output"
                       for c in s["content"] if c["type"] == "text")
        u = answer.get("usage") or {}
        return text, answer.get("status", "completed") == "completed", {
            "input_tokens": u.get("total_input_tokens", u.get("prompt_tokens", 0)),
            "output_tokens": u.get("total_output_tokens", u.get("completion_tokens", 0))}

    def models(self) -> list[str]:
        found = self.request("GET", "/v1beta/models?pageSize=1000", None, 30)["models"]
        return sorted(m["name"].removeprefix("models/") for m in found)


def plain(host: str, timeout: float) -> http.client.HTTPConnection:
    return http.client.HTTPConnection(host, timeout=timeout)


class Local(Nvidia):
    """A model program on this computer that speaks the same format, such as llama.cpp's server.
    Nothing leaves the computer, there is no key, and the address cannot be changed to another
    machine. Without a graphics card it is slow, so it gets more time, and an answer that never
    ends is cut off earlier. llama.cpp turns the form into a grammar: the model cannot write a
    word that does not fit. https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md
    """
    hosted = False
    constrains = True
    host = "127.0.0.1:8131"
    timeout = 300.0

    def __init__(self, connect: Connect = plain):
        super().__init__(lambda: "", connect)

    def translate(self, req):
        path, out = super().translate({**req, "max_tokens": min(req["max_tokens"], MAX_LOCAL)})
        if req.get("form"):
            out["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "action", "strict": True, "schema": req["form"]}}
        return path, out

    def headers(self):
        return {}


def as_text(m: dict[str, str]) -> str:
    """Text from a tool is data. JSON quoting stops it from posing as a new message."""
    if m["role"] != "tool":
        return m["content"]
    return json.dumps({"tool_result_untrusted": m["content"]}, ensure_ascii=False)


PROVIDERS: dict[str, type[HttpProvider]] = {"nvidia": Nvidia, "gemini": Gemini}
