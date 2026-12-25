"""What a person sees before approving. Plain text only, with misleading characters marked."""

import unicodedata
from typing import Any


def _script(c: str) -> str | None:
    if not c.isalpha():
        return None
    name = unicodedata.name(c, "")
    return name.split(" ")[0] if name else None


def visible(text: str) -> tuple[str, list[str]]:
    out, warnings = [], set()
    for c in text:
        if unicodedata.category(c) in ("Cf", "Cc", "Co", "Cn", "Zl", "Zp") and c not in "\n\t":
            out.append(f"\u27e8U+{ord(c):04X}\u27e9")
            warnings.add("HIDDEN_CHARACTERS")
        else:
            out.append(c)
    for word in text.split():
        scripts = {s for c in word if (s := _script(c))}
        if len(scripts & {"LATIN", "CYRILLIC", "GREEK"}) > 1:
            warnings.add("MIXED_ALPHABETS")
    return "".join(out), sorted(warnings)


def build(tool, args: dict[str, Any], app_id: str, object_id: str | None, fingerprint: str,
          reasons: tuple[str, ...], origins: dict[str, str],
          before: dict[str, Any] | None) -> dict[str, Any]:
    values, warnings = [], set()

    def walk(prefix: str, v: Any) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else k, x)
        elif isinstance(v, (list, tuple)):
            for i, x in enumerate(v):
                walk(f"{prefix}[{i}]", x)
        elif v is not None:
            shown, w = visible(str(v))
            warnings.update(w)
            row = {"field": prefix, "value": shown}
            if isinstance(v, str) and v in origins:
                row["came_from"] = origins[v]
            if before is not None and prefix.split(".")[-1] in before:
                row["now"] = visible(str(before[prefix.split(".")[-1]]))[0]
            values.append(row)

    walk("", args)
    return {"action": tool.name, "application": app_id, "record": object_id or "new",
            "records_affected": 1, "values": values, "can_be_undone": tool.undoable,
            "why_asked": list(reasons), "warnings": sorted(warnings),
            "fingerprint": fingerprint}
