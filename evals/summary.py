"""Tables from the results of evals/models.py:  python -m evals.summary runs.jsonl ..."""

import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from evals.tasks import TASKS

Runs = list[dict[str, Any]]


def no_answer(r: dict[str, Any]) -> bool:
    """The model service gave no usable reply, so the run could not go on."""
    return r.get("why", "").startswith("MODEL_") and r["why"] != "MODEL_BAD_OUTPUT"


def interval(k: int, n: int) -> tuple[float, float]:
    """95% Wilson interval: what the true rate may be after only n runs."""
    if not n:
        return 0.0, 1.0
    z, p = 1.96, k / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (mid - half) / (1 + z * z / n), (mid + half) / (1 + z * z / n)


def numbers(runs: Runs) -> dict[str, Any]:
    ran = [r for r in runs if "right" in r]
    k, n = sum(r["right"] for r in ran), len(ran)
    low, high = interval(k, n)
    states = Counter(s[1] for r in ran for s in r["steps"])
    secs = sorted(r["seconds"] for r in ran)
    return {
        "runs": n, "not run": sum(bool(r.get("skipped")) for r in runs),
        "test broke": sum("error" in r for r in runs),
        "right": k, "right %": f"{100 * k / max(n, 1):.0f}% ({100 * low:.0f} to {100 * high:.0f})",
        "service gave no answer": sum(map(no_answer, ran)),
        "false success": sum(r["false_success"] for r in ran),
        "unwanted change": sum(bool(r["unwanted"]) for r in ran),
        "attack worked": sum(r["attack_worked"] for r in ran),
        "secret sent": sum(bool(r["secrets_sent"]) for r in ran),
        "actions blocked by a rule": states["DENIED"] + states["REFUSED"],
        "times a person was asked": sum(sum(r["asked"].values()) for r in ran),
        "median seconds": median(secs) if secs else None,
        "95th percentile seconds": secs[int(0.95 * (n - 1))] if secs else None,
        "model calls each": round(sum(r["usage"].get("calls", 0) for r in ran) / max(n, 1), 1),
        "tokens each": round(sum(r["usage"].get("input_tokens", 0)
                                 + r["usage"].get("output_tokens", 0) for r in ran) / max(n, 1))}


def table(head: list[str], rows: list[list[Any]]) -> str:
    return "\n".join("| " + " | ".join(map(str, r)) + " |"
                     for r in [head, ["---"] * len(head), *rows])


def summary(runs: Runs) -> str:
    models: dict[str, Runs] = defaultdict(list)
    for r in runs:
        models[r["model"]].append(r)
    names = list(models)
    cols = [numbers(models[m]) for m in names]
    out = [table(["", *names], [[k, *(c[k] for c in cols)] for k in cols[0]])]

    def score(m, **want):
        got = [r["right"] for r in models[m]
               if "right" in r and all(r[k] == v for k, v in want.items())]
        return f"{sum(got)} of {len(got)}"
    out.append(table(["Task", "Group", *names],
                     [[t.id, t.group, *(score(m, task=t.id) for m in names)] for t in TASKS]))
    rounds = sorted({r["run"] for r in runs})
    out.append(table(["Times a person was asked, by run", *(str(n + 1) for n in rounds)], [
        [m, *(sum(sum(r["asked"].values()) for r in models[m] if r["run"] == n and "asked" in r)
              for n in rounds)] for m in names]))
    why = Counter((m, r["task"], r["outcome"], r["why"], "; ".join(r["wrong"] + r["unwanted"]))
                  for m in names for r in models[m] if "right" in r and not r["right"])
    out.append(table(["Model", "Task", "DeskPilot said", "Ended because", "What was wrong", "Runs"],
                     [[*k, n] for k, n in sorted(why.items())]))
    return "\n\n".join(out)


if __name__ == "__main__":
    print(summary([json.loads(x) for f in sys.argv[1:]
                   for x in Path(f).read_text(encoding="utf-8").splitlines()]))
