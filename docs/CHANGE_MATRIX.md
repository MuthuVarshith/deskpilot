# Change matrix

Compares the design before this revision with each of the 18 sections of the request. A review record: the other documents hold the design itself.

“Mandatory” means needed to pass the Phase 1 gate.

| # | Existing design | Change | Reason | Documents affected | Mandatory | Validation |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | One outbound gateway and one harness, boundaries implied | Two gateways as separate processes; keys only in the model gateway | One fault should not open both | SECURITY_MODEL, MODEL_GATEWAY | Yes | G-4, G-5 |
| 2 | Eight proposal fields; result states only | Ten fields, strict models, 13 states, 22 allowed transitions, all others refused | Unclear states caused unclear recovery | ACTION_EXECUTION_CONTRACT | Yes | G-4, transition tests |
| 3 | Operation ID, search before create | Effect key, settle time, retry table, limits stated by target type | A new ID could repeat old work; “not found” too early could cause a duplicate | ACTION_EXECUTION_CONTRACT | Yes | G-1, G-6 |
| 4 | Grades A to D, with B as a reload and C as the same screen | New definitions; only A and B are VERIFIED; per-tool table; independence rules | Success messages are not proof | VERIFICATION_AND_EVIDENCE | Yes | G-2 |
| 5 | Append-only log, state rebuilt | Event list, schemas, hash chain, recovery for every state, durability limits, minimum SQLite version | Recovery was described, not specified | EVENT_LOG_AND_RECOVERY, DATABASE_SCHEMA | Yes | G-7, G-8 |
| 6 | Approval tied to a fingerprint | Exact fields, canonical form, single use, expiry, recheck before sending | “Exact action” needed a definition | ACTION_EXECUTION_CONTRACT | Yes | G-3 |
| 7 | Separate Stop process | Supervisor that starts first, Stop number, Job Objects, held-key release, own input marked | asyncio cannot stop a frozen call | SECURITY_MODEL | Yes; Windows part separate | G-9, W-1, W-3, W-4 |
| 8 | Launch token and origin check on a local web API | Named pipe, two-way proof, roles; strict rules for optional HTTP | Removes the browser's path to DeskPilot | SECURITY_MODEL | Yes; Windows part separate | G-10, W-2 |
| 9 | pywinauto or Microsoft hybrid, comparison planned | Full experiment with conditions, measures and a rule fixed in advance | Avoid choosing by preference | WINDOWS_DRIVER_EXPERIMENT | No, Phase 4 | W-8 |
| 10 | DeskPilot assigns risk to MCP tools | Registration, snapshots, change blocking, revocation, evidence limits | A tool can change after it is trusted | MCP_TRUST_MODEL | Rules yes, connections no | T-03, T-16 |
| 11 | Shield, recording only while teaching | Capture audit, retention, synthetic image set, a testable meaning of “cannot classify” | “When unsure” could not be tested | MODEL_GATEWAY | Text yes, images design only | G-5, T-09 |
| 12 | Route order | Capability registry; no route without verification | A fast route may be unprovable | SYSTEM_ARCHITECTURE | Registry yes, in small form | Router tests |
| 13 | 8 threats | 22 threats, each with boundary, mitigation, remaining risk and test | Requested | THREAT_MODEL | Yes | Its test column |
| 14 | Six steps | Same six, with proof required for each | Clear stopping points | DEVELOPMENT_ROADMAP | Yes | Step gates |
| 15 | Three gate conditions | Ten, with pass rules, run counts and NOT TESTED status | Results must be real | EVALUATION_PLAN | Yes | G-1 to G-10 |
| 16 | One architecture page and prompt v2 | 16 documents, each fact with one owner | Avoid conflicting copies | All | Yes | Consistency check |
| 17 | Foundations agreed | Kept. FastAPI has a smaller role | Named pipes | ARCHITECTURE_DECISIONS | Yes | Review |
| 18 | Review before building, then “start building” | No code until this revision is approved | Latest instruction | DEVELOPMENT_ROADMAP | Yes | Varshith Muthu's approval |
