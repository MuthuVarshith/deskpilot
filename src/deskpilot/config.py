"""config.json in DeskPilot's own folder. It holds no key: keys are in Windows Credential Manager."""

import json
import os
import sys
from pathlib import Path
from typing import Any

from .languages import ALL, chosen

KNOWN = {"provider", "model", "allowed_providers", "local_only", "folders", "apps", "desktop_apps",
         "tool_servers", "web", "services", "languages", "online_speech"}


def home() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "DeskPilot"
    return Path.home() / ".local" / "share" / "deskpilot"


def settings(folder: Path) -> dict[str, Any]:
    path = folder / "config.json"
    return checked(json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}, path)


def checked(found: dict[str, Any], path: Path) -> dict[str, Any]:
    """The same settings, or SystemExit with a sentence for the person."""
    if unknown := set(found) - KNOWN:
        raise SystemExit(f"{path}: unknown settings {sorted(unknown)}")
    if ("provider" in found) != ("model" in found):
        raise SystemExit(f"{path}: give both provider and model, or neither")
    if "languages" in found and not chosen(found["languages"]):
        raise SystemExit(f"{path}: languages must be a list, from {', '.join(ALL)}")
    from .model_gateway.addresses import BUILT_IN, BadAddress, check
    try:
        check(services := found.get("services", {}))
    except BadAddress as why:
        raise SystemExit(f"{path}: {why}") from None
    if found.get("provider", "nvidia") not in (*BUILT_IN, *services):
        raise SystemExit(f"{path}: the provider {found['provider']!r} is not known. For a service "
                         "of your own, add its address under \"services\"")
    if "online_speech" in found and not (
            isinstance(o := found["online_speech"], dict) and {"service", "model"} <= set(o) <= {"service", "model", "voice"}
            and all(isinstance(x, str) and x for x in o.values())
            and o["service"] in (*BUILT_IN, *services)):
        raise SystemExit(f"{path}: online_speech needs a known service and a model")
    return found


def with_model(config: dict[str, Any], provider: str, model: str, address: str | None = None
               ) -> dict[str, Any]:
    """The settings with this model chosen. `address` only for a service of the user's own."""
    new = config | {"provider": provider, "model": model, "allowed_providers": sorted(
        {*config.get("allowed_providers", []), provider})}
    if address:
        new["services"] = config.get("services", {}) | {provider: {"address": address}}
    return new


def save(folder: Path, config: dict[str, Any]) -> None:
    checked(config, folder / "config.json")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    new = folder / "config.json.new"
    new.write_text(json.dumps(config, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(new, folder / "config.json")               # never half a file
