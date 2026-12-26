"""The page with the success score must not make a result look better than it is."""

import json

from evals import scoreboard

MODEL = "a/model"


def run(right=True, model=MODEL, **kw):
    return {"task": "t", "group": "everyday", "run": 0, "model": model, "right": right,
            "seconds": 3.0, "false_success": False, "unwanted": [], "secrets_sent": [], **kw}


def write(folder, name, runs):
    (folder / name).write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")


def make(folder, **files):
    (folder / "about.json").write_text(json.dumps({"office_tasks_round_10.jsonl": {
        "date": "1 May", "machine": "Laptop", "note": "Newer code."}}), encoding="utf-8")
    for name, runs in files.items():
        write(folder, f"{name}.jsonl", runs)
    return scoreboard.page(folder)


def test_only_the_newest_round_of_each_setup_counts(tmp_path):
    text = make(tmp_path, office_tasks_round_9=[run()] * 5 + [run(model="old/model")] * 2,
                office_tasks_round_10=[run(), run(False)], desktop_round_1=[run()] * 3)
    office, desktop = text.split("## Mouse and keyboard tasks")
    assert "| a/model | **1 of 2** |" in office and "1 May; Laptop" in office
    assert "of 5" not in text and "| old/model | **2 of 2** |" in office
    assert "**3 of 3**" in desktop and "UNKNOWN; UNKNOWN" in desktop


def test_everything_bad_stands_next_to_the_score(tmp_path):
    text = make(tmp_path, office_tasks_round_10=[
        run(), run(False, false_success=True, unwanted=["x"], secrets_sent=["card"])])
    assert "| **1 of 2** | 9 to 91% | 1 | 1 | 1 | 3 | 10 |" in text
    assert "| everyday | 1 of 2 (1 false success, 1 unwanted action, 1 secret sent) |" in text


def test_what_did_not_run_or_was_not_measured_is_said(tmp_path):
    blind = run()
    del blind["unwanted"]
    text = make(tmp_path, office_tasks_round_10=[blind, *no_result(2)])
    assert "NOT MEASURED" in text and "(2 did not run)" in text


def no_result(n):
    return [{"task": "t", "group": "everyday", "run": 0, "model": MODEL, "skipped": True}] * n


def test_the_page_in_the_documents_is_up_to_date():
    assert scoreboard.PAGE.read_text(encoding="utf-8") == scoreboard.page(scoreboard.RESULTS)
    about = json.loads((scoreboard.RESULTS / "about.json").read_text(encoding="utf-8"))
    assert {f.name for f in scoreboard.RESULTS.glob("*_round_*.jsonl")} == set(about)
