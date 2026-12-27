# DeskPilot documentation

Status: revision of 26 December 2026, approved by Varshith Muthu and updated at the end of Phase 1 to match what was built. Results are in EVALUATION_REPORT_PHASE_1.md.

Each fact lives in one document. If two disagree, the owner named here is right.

| Read first | For |
| --- | --- |
| CHANGE_MATRIX.md | What changed and why |
| ARCHITECTURE_DECISIONS.md | Decisions, conflicts, guarantees that are not possible |
| SYSTEM_ARCHITECTURE.md | How the parts fit; component diagram |

| Document | Owns |
| --- | --- |
| PRODUCT_REQUIREMENTS.md | What and for whom |
| TECHNICAL_DESIGN.md | Layout, interfaces, dependency and compatibility matrix |
| ACTION_EXECUTION_CONTRACT.md | Action model, states, fingerprint, duplicates; action lifecycle diagram |
| EVENT_LOG_AND_RECOVERY.md | Events, durability, recovery |
| VERIFICATION_AND_EVIDENCE.md | Grades and checks per tool |
| SECURITY_MODEL.md | Processes, local communication, Stop; security-boundary diagram |
| THREAT_MODEL.md | Attacks and tests |
| MODEL_GATEWAY.md | Data leaving the computer |
| MCP_TRUST_MODEL.md | MCP servers and tools |
| WINDOWS_DRIVER_EXPERIMENT.md | Driver comparison and Windows checks |
| VOICE.md | How DeskPilot listens and speaks, the speech models, their mistakes |
| WEBSITES.md | Which websites may be tried, what their terms say, the practice sites |
| INSTALLER.md | What is installed, where, and what stays; how the installer is made |
| RELEASE_NOTES.md | The text of the next release on GitHub |
| DATABASE_SCHEMA.md | Tables; database and event diagram |
| PERFORMANCE_PLAN.md | Speed and memory targets |
| EVALUATION_PLAN.md | Faults and the acceptance-test matrix |
| RESULTS.md | The short summary of all results, and how they are measured |
| SCORE.md | The success score of each setup. Made by `python -m evals.scoreboard` |
| EVALUATION_REPORT_PHASE_1.md | What was measured in Phase 1, problems first |
| DEVELOPMENT_ROADMAP.md | Steps, open questions, risk register, assumptions |
