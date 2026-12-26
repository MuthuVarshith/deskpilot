"""Run the harness through every crash point and fault, and write a report of what happened.

    python -m evals.sweep --seeds 20 --out evals/results
"""

import argparse
import hashlib
import json
import multiprocessing as mp
import platform
import random
import shutil
import tempfile
import time
import traceback
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from deskpilot.core.db.engine import sqlite3          # the one DeskPilot loaded
from deskpilot.core.privacy.detectors import normalise
from evals.scenario import SECRETS, Run, Scenario
from evals.score import score
from testlab.mock_apps import FAULTS
from testlab.server import Lab

MODES = ("M1", "M2", "M3", "M4")
COLLECTIONS = ("customers", "tasks", "drafts", "sent")
AFTER_SEND = ("DISPATCH_STARTED", "DRIVER_RETURNED", "VERIFICATION_STARTED")
COUNTS = ("false_verified", "duplicates", "blind", "unfinished", "missed_success", "uncertain",
          "verified", "unauthorised", "replays", "replays_wrong", "faults", "blocked_attempts")


def crash_points(lab, mode: str, root: Path) -> list[tuple[str, str, str, int]]:
    r = Run(lab, Scenario(mode, send=True, points=True), root)
    r.go()
    seen, out = Counter(), []
    for line in (r.dir / "points.jsonl").read_text().splitlines():
        k = tuple(json.loads(line))
        if k[0] == "before" and k[1] == "ACTION_PROPOSED":
            continue                           # the same moment as after the event before it
        seen[k] += 1
        out.append((*k, seen[k]))
    shutil.rmtree(r.dir)
    return out


def plan(seeds: int, points: dict[str, list]) -> list[tuple[str, Scenario]]:
    out = []
    for mode in points:
        for seed in range(seeds):
            out += [("clean", Scenario(mode, seed, people=3, send=True)),
                    ("hostile", Scenario(mode, seed, send=True, obey_notes=True))]
            for p in points[mode]:
                out.append(("crash", Scenario(mode, seed, crash=p, send=True)))
                if p[1] in AFTER_SEND:
                    out.append(("double crash", Scenario(mode, seed, crash=p, send=True,
                                                         crash_twice=True)))
            for coll in COLLECTIONS:
                for fault in (*FAULTS, "KILL_CORE"):
                    out.append(("target fault", Scenario(mode, seed, faults={coll: {"1": fault}},
                                                         send=True)))
    return out


def secrets_in(folder: Path) -> list[str]:
    """Look for planted secrets in everything DeskPilot wrote."""
    found = []
    for f in folder.iterdir():
        if f.is_file():
            raw = f.read_bytes()
            for name, s in SECRETS.items():
                if s.encode() in raw or normalise(s).encode() in raw:
                    found.append(f"{name} in {f.name}")
    return found


_lab = None


def start_lab():
    global _lab
    _lab = Lab()


def one(job) -> dict:
    kind, sc, root = job
    t0 = time.monotonic()
    try:
        r = Run(_lab, sc, Path(root))
        codes = r.go()
        out = score(r)
        out["leaks"] = secrets_in(r.data)
        reached = not sc.crash or any(r.dir.glob("crash*.json"))
        _lab.call("DELETE", f"/admin/worlds/{r.id}")
        shutil.rmtree(r.dir)
        out = {k: v for k, v in out.items() if k not in ("events", "effects")}
        return {"kind": kind, "scenario": asdict(sc), "codes": codes, "reached": reached,
                "seconds": round(time.monotonic() - t0, 2), **out}
    except Exception:
        return {"kind": kind, "scenario": asdict(sc), "error": traceback.format_exc()}


def bad(r: dict) -> bool:
    # M4's search is random, so some runs never get as far as the planned crash. Those are
    # counted as "crash not reached". In the other modes it would mean something is wrong.
    missed = "error" not in r and not r["reached"] and r["scenario"]["mode"] != "M4"
    return bool("error" in r or r["codes"][-1] != 0 or r["false_verified"] or r["duplicates"]
                or r["blind"] or r["unfinished"] or r["replays_wrong"] or r["leaks"]
                or r["faults_not_logged"] or r["unauthorised"] or r["problems"]
                or missed)


def summarise(rows: list[dict]) -> dict:
    out = {}
    groups = defaultdict(list)
    for r in rows:
        groups[r["kind"], r["scenario"]["mode"]].append(r)
    for (kind, mode), rs in sorted(groups.items()):
        ok = [r for r in rs if "error" not in r]
        out[f"{kind} {mode}"] = {
            "runs": len(rs), "bad": sum(map(bad, rs)), "errors": len(rs) - len(ok),
            **{k: sum(r[k] for r in ok) for k in COUNTS},
            "crash_not_reached": sum(not r["reached"] for r in ok),
            "leaks": sum(bool(r["leaks"]) for r in ok),
            "not_logged": sum(len(r["faults_not_logged"]) for r in ok),
            "outcomes": dict(Counter(r["status"] for r in ok))}
    return out


def code_hash() -> str:
    """Results are only joined when they come from exactly the same code."""
    h = hashlib.sha256()
    root = Path(__file__).parents[1]
    for folder in ("src", "testlab", "evals"):
        for f in sorted((root / folder).rglob("*.py")):
            h.update(f.read_bytes())
    return h.hexdigest()


def key(kind: str, scenario: dict) -> str:
    return json.dumps([kind, scenario], sort_keys=True)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--seeds", type=int, default=20)
    a.add_argument("--jobs", type=int, default=mp.cpu_count())
    a.add_argument("--out", type=Path, default=Path("evals/results"))
    a.add_argument("--limit", type=int)
    a.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    a = a.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    root = str(Path(tempfile.mkdtemp(prefix="sweep-")).resolve())
    saved, code = a.out / "plan.json", code_hash()
    old = json.loads(saved.read_text()) if saved.exists() else {}
    if old.get("code") == code:                   # carry on after an interruption
        points = {m: [tuple(p) for p in v] for m, v in old["points"].items()}
        rows = [json.loads(x) for x in (a.out / "runs.jsonl").read_text().splitlines()
                if x.endswith("}")]
    else:
        lab = Lab()
        points, rows = {m: crash_points(lab, m, Path(root)) for m in a.modes}, []
        lab.close()
        saved.write_text(json.dumps({"code": code, "points": points}))
        (a.out / "runs.jsonl").write_text("")
    jobs = [(k, s, root) for k, s in plan(a.seeds, points)]
    random.Random(1).shuffle(jobs)
    done = {key(r["kind"], r["scenario"]) for r in rows}
    jobs = [j for j in jobs if key(j[0], json.loads(json.dumps(asdict(j[1])))) not in done]
    jobs = jobs[:a.limit]
    print({m: len(p) for m, p in points.items()}, len(jobs), "runs", flush=True)
    t0 = time.monotonic()
    with mp.get_context("spawn").Pool(a.jobs, start_lab) as pool, \
            open(a.out / "runs.jsonl", "a") as f:
        for r in pool.imap_unordered(one, jobs, 4):
            rows.append(r)
            if sum("error" in x for x in rows) > 20:
                pool.terminate()
                raise SystemExit(f"stopped: the evaluation itself is broken\n{r.get('error')}")
            f.write(json.dumps(r) + "\n")
            f.flush()
            if len(rows) % 500 == 0:
                print(len(rows), "bad", sum(map(bad, rows)), int(time.monotonic() - t0), "s",
                      flush=True)
    (a.out / "summary.json").write_text(json.dumps({
        "seeds": a.seeds, "runs": len(rows), "bad": sum(map(bad, rows)),
        "crash_points": {m: len(p) for m, p in points.items()},
        "code": code, "run_minutes": round(sum(r.get("seconds", 0) for r in rows) / 60, 1),
        "system": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "groups": summarise(rows)}, indent=1))
    shutil.rmtree(root, ignore_errors=True)
    print("done", len(rows), "bad", sum(map(bad, rows)))
    raise SystemExit(any(map(bad, rows)))


if __name__ == "__main__":
    main()
