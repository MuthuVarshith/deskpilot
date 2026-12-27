"""The address of a service that the user adds: config.json, "services". No other place may name one."""

import re
from urllib.parse import urlsplit

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")
BUILT_IN = ("nvidia", "gemini", "openai", "anthropic", "openrouter", "groq", "mistral", "deepseek",
            "xai", "together", "local", "ollama", "lmstudio", "fake")
HERE = ("127.0.0.1", "localhost")


class BadAddress(ValueError):
    pass


def split(address: str) -> tuple[bool, str, str]:
    """https or not, the host with its port, and the path before /chat/completions. An address
    without https is accepted only on this computer, because the key would travel readable."""
    try:
        u = urlsplit(address.strip())
        host, port = u.hostname or "", u.port
    except (ValueError, AttributeError):
        raise BadAddress("this is not an address") from None
    if u.scheme not in ("https", "http") or not re.fullmatch(r"[a-z0-9.-]+", host):
        raise BadAddress("write it like https://api.example.com/v1")
    if u.username is not None or u.password is not None or "?" in address or "#" in address:
        raise BadAddress("only the address, without a user name, a key, ? or #")
    if u.scheme == "http" and host not in HERE:
        raise BadAddress("it must begin with https://, except for a program on this computer")
    path = u.path.rstrip("/").removesuffix("/chat/completions").rstrip("/")
    if not re.fullmatch(r"(/[\w.~-]+)*", path, re.A) or ".." in path:
        raise BadAddress("the part after the host is not usable")
    host = "127.0.0.1" if host == "localhost" else host
    return u.scheme == "https", f"{host}:{port}" if port else host, path or "/v1"


def name_for(address: str) -> str:
    """The name a service gets when the user gives only its address."""
    name = re.sub(r"[^a-z0-9]+", "-", split(address)[1])[:28].strip("-")
    return name if "-" in name else name + "-ai"          # no built-in name has a dash


def check(services: object) -> None:
    """Raises BadAddress if the setting is not {name: {"address": ...}}."""
    if not isinstance(services, dict):
        raise BadAddress("services must be a list of names, each with an address")
    for name, s in services.items():
        if not NAME.fullmatch(name) or name in BUILT_IN:
            raise BadAddress(f"{name!r} cannot be the name of a service of your own")
        if not isinstance(s, dict) or set(s) != {"address"} or not isinstance(s["address"], str):
            raise BadAddress(f"{name}: give exactly one address")
        try:
            split(s["address"])
        except BadAddress as why:
            raise BadAddress(f"{name}: {why}") from None
