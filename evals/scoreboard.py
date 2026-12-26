"""One page with the success score of each setup:  python -m evals.scoreboard

It reads evals/results/*_round_N.jsonl and writes docs/SCORE.md. A setup is one set of tasks with
one model. Only its newest round counts; rounds and setups are never added together. The date and
the machine of each file are in evals/results/about.json.
"""

import json
import re
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from evals.summary import Runs, interval, table

ROOT = Path(__file__).parent.parent
RESULTS, PAGE = ROOT / "evals" / "results", ROOT / "docs" / "SCORE.md"

SETS = {                                       # title, not tested, how to run it again
    "office_tasks": (
        "Office tasks", "Real applications, longer work, and the same task many times. The CRM, "
        "mail and task list are test applications.",
        "python -m evals.models nvidia MODEL --runs 1 --out FOLDER"),
    "desktop": (
        "Mouse and keyboard tasks", "A normal laptop, programs other than Notepad, Calculator and "
        "File Explorer, several screens, and a person working at the same time.",
        "python -m evals.desktop nvidia MODEL --out FOLDER"),
    "local_models": (
        "Office tasks with a model on this computer", "A normal laptop, Windows with a local "
        "model, mouse and keyboard with a local model, and the other 20 office tasks.",
        "python -m evals.models local NAME --runs 1 --jobs 1 --per-minute 1000 "
        "--tasks $(cat evals/local_tasks.txt) --out FOLDER"),
}
BAD = {"false_success": "false success", "unwanted": "unwanted action",
       "secrets_sent": "secret sent"}
INTRO = """# Success score

Made by `python -m evals.scoreboard` from the files in `evals/results`. Do not edit it by hand.

A task is **right** only if a separate program found exactly the wanted result, and DeskPilot also
gave the right answer about it. **False success** means that DeskPilot said COMPLETE although
the result was not right. That is the worst mistake, so it always stands next to the score.

All data is invented. Most tasks ran once for each model. So 10 of 10 is not a guarantee: the column
"may really be" shows which success rates still fit so few runs (95% interval). Compare only rows
under the same heading, because the headings have different tasks."""


def newest(folder: Path) -> dict[tuple[str, str], tuple[int, str, Runs]]:
    """(set of tasks, model): the newest round that holds this model, its file and its runs."""
    out: dict[tuple[str, str], tuple[int, str, Runs]] = {}
    for f in folder.glob("*_round_*.jsonl"):
        name, number = re.fullmatch(r"(.+)_round_(\d+)\.jsonl", f.name).groups()
        by_model: dict[str, Runs] = defaultdict(list)
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            by_model[r["model"]].append(r)
        for model, runs in by_model.items():
            if (name, model) not in out or int(number) > out[name, model][0]:
                out[name, model] = int(number), f.name, runs
    return out


def count(runs: Runs, key: str) -> Any:
    """How many runs had it. A test that did not look for it says so, instead of 0."""
    if any(key not in r for r in runs):
        return "NOT MEASURED"
    return sum(bool(r[key]) for r in runs)


def score(runs: Runs) -> str:
    return f"{sum(r['right'] for r in runs)} of {len(runs)}"


def cell(runs: Runs) -> str:
    """The score of one group, with everything bad in it next to it."""
    if not runs:
        return "NOT TESTED"
    bad = [f"{n} {word}" for key, word in BAD.items() if (n := count(runs, key)) not in (
        0, "NOT MEASURED")]
    return score(runs) + (f" ({', '.join(bad)})" if bad else "")


def about(info: dict[str, Any], file: str, model: str) -> tuple[str, str, str]:
    a = info.get(file, {})
    machine = next((m for start, m in a.get("machines", {}).items() if model.startswith(start)),
                   a.get("machine", "UNKNOWN"))
    return a.get("date", "UNKNOWN"), machine, a.get("note", "")


def section(name: str, setups: dict[str, tuple[int, str, Runs]], info: dict[str, Any]) -> str:
    title, untested, again = SETS.get(name, (name, "UNKNOWN", "UNKNOWN"))
    head, ran, notes = [], {}, {}
    order = sorted(setups, key=lambda m: (-sum(r.get("right", False) for r in setups[m][2]), m))
    for model in order:
        number, file, all_runs = setups[model]
        runs = [r for r in all_runs if "right" in r]
        lost = len(all_runs) - len(runs)
        if not runs:
            head.append([model, "NOT TESTED", *[""] * 7])
            continue
        low, high = interval(sum(r["right"] for r in runs), len(runs))
        date, machine, note = about(info, file, model)
        notes[file] = f"- Round {number} (`{file}`): {note}"
        head.append([
            model, f"**{score(runs)}**" + (f" ({lost} did not run)" if lost else ""),
            f"{100 * low:.0f} to {100 * high:.0f}%", *(count(runs, k) for k in BAD),
            f"{median(r['seconds'] for r in runs):g}", number, f"{date}; {machine}"])
        ran[model] = runs
    groups = [[g, *(cell([r for r in runs if r["group"] == g]) for runs in ran.values())]
              for g in sorted({r["group"] for runs in ran.values() for r in runs})]
    return "\n\n".join([
        f"## {title}",
        table(["Model", "Right", "May really be", *(w.capitalize() for w in BAD.values()),
               "Seconds, median", "Round",
               "When and where"], head),
        "By group of tasks. Anything bad stands in brackets:", table(["Group", *ran], groups),
        "\n".join(notes.values()), f"NOT TESTED: {untested}", f"Run it again: `{again}`"])


def page(folder: Path) -> str:
    found = newest(folder)
    info = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    names = [*(n for n in SETS if any(n == s for s, _ in found)),
             *sorted({s for s, _ in found} - set(SETS))]
    return "\n\n".join([INTRO, *(section(
        n, {m: v for (s, m), v in found.items() if s == n}, info) for n in names)]) + "\n"


if __name__ == "__main__":
    PAGE.write_text(page(RESULTS), encoding="utf-8")
    print(PAGE)
