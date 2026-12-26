"""Print the summary of a sweep on one line, then its first bad runs."""

import json
import sys
from pathlib import Path

from evals.sweep import bad

out = Path(sys.argv[1])
if (out / "summary.json").exists():
    print("SUMMARY", json.dumps(json.loads((out / "summary.json").read_text())))
for r in [r for r in map(json.loads, (out / "runs.jsonl").read_text().splitlines()) if bad(r)][:4]:
    print("BAD", json.dumps(r)[:3000])
