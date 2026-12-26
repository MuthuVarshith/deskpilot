# Working on DeskPilot

Read `docs/README.md` first. Each fact has one owner document, and the documents win over code comments. If the code must differ, change the owner document in the same piece of work.

Rules that must not be weakened:

- The agent has no permission of its own. Only the action gateway in `core/broker` reaches a driver.
- Never retry a possibly sent action without reading the application first.
- Only evidence grades A and B are VERIFIED. The driver's answer is never evidence.
- Secrets are never written to the log, the database or a log file. Use invented data only.
- The scorer's truth file is never given to DeskPilot.
- A test that did not run is NOT TESTED. Linux results say nothing about Windows.
- Nothing may evaluate model text or run a shell command.
- Varshith Muthu reviews the first whole version, and then the result of each round (changed from "each phase" on 26 December 2026, see DEVELOPMENT_ROADMAP.md).

Commands: `PYTHONPATH=src:. pytest` and `PYTHONPATH=src:. python -m evals.sweep --seeds 1`. Run both after any change in `core`, `supervisor` or `workers`.

`core/contract/transitions.py` mirrors the table in ACTION_EXECUTION_CONTRACT.md, and `core/db/schema.sql` must equal the block in DATABASE_SCHEMA.md. Tests check both.
