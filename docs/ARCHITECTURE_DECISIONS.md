# Architecture decisions

Owner of: decisions and their reasons, conflicts and guarantees that are not possible.

Status of all entries below: **proposed in this revision**, except those marked Kept, which were already agreed.

## 1. Decisions

| ID | Decision | Reason | Reconsider if |
| --- | --- | --- | --- |
| AD-01 | Kept: local-first, Python backend, thin desktop shell, SQLite, no training. Electron and Playwright were replaced, see AD-17, harness before model | Agreed earlier | A measured need appears |
| AD-02 | Changed on 27 December 2026: a full window that becomes a thin bar, background first. Before: only a floating button | Varshith Muthu's choice | |
| AD-03 | The two gateways are separate processes | One protects data, one protects applications. A mistake in one should not open the other | Memory target is missed by a wide margin |
| AD-04 | The supervisor starts first and owns the workers | Stop must outlive every other part | |
| AD-05 | Named pipe instead of a local web server | Removes a whole class of browser attacks | Python cannot use it reliably on Windows |
| AD-06 | FastAPI only for mocks and an optional HTTP mode | Follows from AD-05; Uvicorn has no named-pipe option | AD-05 changes |
| AD-07 | Effect key in addition to operation ID | A planner could repeat the same work with a new ID | |
| AD-08 | Only grades A and B are VERIFIED | Required by Varshith Muthu | |
| AD-09 | FAILED needs authoritative evidence | Calling an unknown result FAILED invites a duplicate | |
| AD-10 | CANCELLED means certainly not sent | Otherwise Stop could hide a completed action | |
| AD-11 | Personal values are kept outside the event log | An append-only log and the right to delete would conflict | |
| AD-12 | SQLite 3.51.3 or later | WAL-reset bug | |
| AD-13 | Approvals end when DeskPilot restarts | Simple, and avoids trusting the clock | |
| AD-14 | MCP trust rules in Phase 1, connections in Phase 6 | Rules belong in the harness, and need no protocol | |
| AD-15 | Windows driver not chosen | No measurement exists | After W-8 |
| AD-16 | Four target modes in the test lab | A mock that blocks duplicates would hide a harness fault | |
| AD-17 | The window is WebView2 of Windows, called from Python. The browser worker drives Edge by itself, without Playwright. The speech programs come with the voice models | DeskPilot was 202 MB to download and 746 MB installed, mostly a second browser, a driver for browsers and speech programs that not everybody uses | WebView2 is missing on many computers |
| AD-18 | Speech through the person's own AI service is offered first, for the microphone button and the conversation. It is off until they switch it on. Speech on the computer stays the private choice | No download of 790 MB, and many more languages. Sound cannot be masked, so the person must choose it, and sign-in codes are kept out of it | A small speech model does as well on a normal laptop |

## 2. Conflicts found and how they were settled

| ID | Conflict | Settled as |
| --- | --- | --- |
| C-1 | Earlier “start building” against “do not start implementing” | The later instruction wins. No code |
| C-2 | Two different definitions of grades B and C | The new ones, with “same screen” kept at C |
| C-3 | FastAPI as the main API against a preference for named pipes | Named pipes |
| C-4 | The states VALIDATED and DENIED had no event | Events added, marked with * in EVENT_LOG_AND_RECOVERY.md |
| C-5 | CANCELLED after dispatch would hide a possible effect | Goes to verification instead |
| C-6 | Append-only log against deletable history | Values kept separately |
| C-7 | MCP in Phase 1.2 against MCP in Phase 6 | Split, see AD-14 |
| C-8 | Screenshot tests asked for now, vision used later | Design in Phase 1, tests with the first vision use, before anything is sent |
| C-9 | Stop and pipes are Windows features, Phase 1 runs on Linux | Two versions, two result columns |
| C-10 | Unique constraints in the mocks could hide duplicates | Four target modes |
| C-11 | Microsoft Hybrid Computer Use was a candidate and is absent from the new list | Left out; can be added if the three fail |
| C-12 | Prompt v2 section 20 proposed a second verifier agent, a model router and an open benchmark. The revision says not to expand scope or add multi-agent designs | Parked. Not in any phase unless Varshith Muthu asks |
| C-13 | The preferred order puts UI Automation third, but some of its actions cannot be verified | Verification is checked before the order applies |

## 3. Guarantees that are not possible

| Wanted | Why it cannot be promised | What is promised instead |
| --- | --- | --- |
| Exactly-once actions in any application | The answer can be lost after the target saved. Only the target can remove a repeat | No blind repeat; unknown is called UNCERTAIN |
| No secret ever sent | A detector cannot know what it missed | No planted secret passed the tested paths; blocked when a check could not run |
| Stop prevents everything after the key press | An action can pass its final check at the same instant | No new action after a short, measured time |
| Undo an action already accepted | The application owns it | Read back and report, or a separate verified correction |
| Approval matches the application at the exact moment of action | Another person can change the record between the last check and the write | Recheck just before; conditional write where supported |
| Only the gateway can read provider keys | Windows does not separate programs of the same user | Our other processes never do, and this is tested |
| Saved means saved, on any computer | A drive can report a flush it did not do | Safe if Windows and the drive behave as documented |
| Detect a lost final event from the log | Nothing later refers to it | Reconcile with the application |
| Always tell the user's input from others' | Windows can remove a hook silently | A heartbeat, and foreground mode off when it fails |
| Background control of every application | It depends on each application | Discover, report, and ask for the foreground |
| Zero failures proves zero risk | A test covers what it ran | Zero in *n* runs, with *n* shown |
