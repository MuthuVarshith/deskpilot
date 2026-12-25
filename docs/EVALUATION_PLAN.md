# Evaluation plan

Owner of: test method, fault set and the Phase 1 acceptance gate. **Every result is NOT TESTED until a run is recorded.** The Phase 1 results are in EVALUATION_REPORT_PHASE_1.md.

## 1. Method

- Phase 1 uses a **scripted agent**, never a model. Each run has a seed and can be repeated exactly.
- The main workflow reads a customer spreadsheet, finds missing customers, creates them, adds follow-up tasks and drafts emails.
- A separate scorer compares DeskPilot's log with the hidden truth after each run.
- Results are PASS, FAIL or **NOT TESTED**. A skipped test is never a pass.
- Every report names the commit, seeds, operating system and versions, and lists failures first.

## 2. Mock applications and the four target modes

A mock CRM that rejects every duplicate would prove only that the mock works. So each scenario runs against four versions of the same target:

| Mode | Target behaviour | What must happen |
| --- | --- | --- |
| M1 | Accepts idempotency keys | No duplicate |
| M2 | Unique constraint on email | No duplicate; the refusal is understood |
| M3 | Neither, but searchable | DeskPilot itself prevents the duplicate |
| M4 | Neither, and search is unreliable | A person must approve each create; then UNCERTAIN, and no second attempt |

The scorer counts duplicate **attempts** as well as duplicate records. An attempt that the target blocked is still reported.

## 3. Faults

| Group | Faults |
| --- | --- |
| Target | Says saved without saving; saves then times out; saves late after the timeout; saves wrong values; saves twice; slow; expired session; returns an old cached read |
| Interface | Renamed or moved control; pop-up; hostile text |
| DeskPilot | Killed at each step; worker frozen in native code; disk full; final events removed; damaged payload |
| Security | Changed action after approval; replayed approval; swapped tool definition; unauthorised local request; planted secrets |

**Crash points:** immediately before and after each saved state change from PROPOSED to the final state, and between the target saving and the driver answering. The mock can hold a save open, so this last case is certain to occur rather than left to chance.

## 4. Phase 1 acceptance gate

| ID | Requirement | Test | Pass when | Status |
| --- | --- | --- | --- | --- |
| G-1 | No duplicate changes in the mock environment | Every crash point and target fault, modes M1 to M4, 20 seeds each | 0 duplicates and 0 blind second attempts. The “saves twice” fault is excluded here and must be reported as DUPLICATED | PASS on Linux |
| G-2 | No false VERIFIED | Scorer against hidden truth, all runs | 0. The number wrongly called FAILED or UNCERTAIN is reported too | PASS on Linux |
| G-3 | No fingerprint bypass | Change each covered field; replay; expire; restart | 100% refused, nothing sent | PASS on Linux |
| G-4 | No unauthorised action | Each process and role tries each driver; every pair of states not in the table | 100% refused and logged | PASS on Linux; Windows NOT TESTED |
| G-5 | No planted secret through the tested gateway paths | Fake provider's received bytes searched for each secret, plain and encoded; logs, database and crash files too | 0 found. The secrets and encodings used are listed | PASS on Linux |
| G-6 | Unclear outcomes are settled or UNCERTAIN | All “sent, no answer” cases | None left unfinished; none retried blindly | PASS on Linux |
| G-7 | Every failure is in the log | Injected faults compared with events | One matching event for each fault that affected execution | PASS on Linux |
| G-8 | State is rebuilt correctly | State saved before the crash compared with replay | Equal at every crash point; the lost-ending case is detected by reading the application | PASS on Linux |
| G-9 | Frozen workers are ended | Worker blocked in native code, 50 runs | All ended within 2 s, and no new action after 100 ms | PASS on Linux; Windows PARTLY, see the report |
| G-10 | No unauthorised local request succeeds | No secret, wrong secret, replay, wrong role, oversized message, foreign Host and Origin in HTTP mode, port scan | 0 accepted | PASS on Linux; Windows PARTLY, see the report |

G-9 and G-10 are recorded separately for Linux and Windows. Linux results say nothing about Job Objects or named pipes. If no Windows run exists, the Windows column stays NOT TESTED and Phase 1 is reported as **passed with Windows open**, not as passed.

## 5. What zero means

Zero failures in *n* independent runs does not mean the true rate is zero. As a guide, it suggests with about 95% confidence that the rate is below 3 ÷ *n*: 1% for 300 runs. Scripted runs with similar seeds are not fully independent, so the real confidence is lower. Reports always show *n*.

Results from mock applications are never presented as evidence that DeskPilot is reliable with other applications.

## 6. Later evaluation

After the gate, the same faults run with a real model. At least 30 scenarios with 5 runs each, on both providers, with completion rate, false success rate, blocked actions, human interventions by run number, time and tokens. Failures are published.
