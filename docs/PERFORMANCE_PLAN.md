# Performance plan

Owner of: speed and resource targets. The table holds targets. Phase 1 measurements, on Linux only, are in EVALUATION_REPORT_PHASE_1.md section 4.

Correctness comes first. A target is loosened before a safety check is removed.

| Measure | Target | Measured in |
| --- | --- | --- |
| Core overhead per action, without the application or model | under 50 ms at the 95th percentile | Phase 1 |
| One saved event with `synchronous=FULL` | recorded on a named drive, no target | Phase 1 |
| Rebuild a task of 1,000 events | under 1 s | Phase 1 |
| No new action after Stop | within 100 ms | Phase 1 |
| Frozen worker ended | within 2 s | Phase 1; Windows separately |
| Idle memory, all processes | under 400 MB | W-7 |
| Idle processor use | under 1% | W-7 |
| Start-up to a usable button | under 5 s | W-7 |

`FULL` flushes the disk on every saved step, so it costs time. An action writes about eight events, but several share a transaction. The two commits that matter most, intent and dispatch, are never batched with later work.

Six process types is more than the first design. If idle memory misses the target, workers start only when needed first. The two gateways are not merged to save memory.

Reports separate DeskPilot's own time, the model's time, the application's time and time waiting for a person. They name the computer, drive, Windows version and number of runs.

## Where the time of a task goes

Most of it is the model. In the rounds in `evals/results`, on GitHub's Windows Server with NVIDIA's free service, a small desktop task needs 4 to 9 model calls, and the model takes roughly half to nine tenths of the time, which leaves 5 to 15 seconds. The rest there is opening the application, the pointer that the person can follow, reading the window and starting processes. How those share the rest on Windows is NOT MEASURED.

`python -m evals.measure steps 5` shows the parts without a model: a note in an invented Notepad (35 elements or fewer) and the first half of a booking in a real Chrome on the invented bus site. It uses the real planner, core, log and workers.

Measured on 26 December 2026 on a Linux cloud machine (4 processors, ext4), two rounds of 5 runs before and three after; the last one is of the code as it is now. Another program used the machine at the same time. **These numbers say nothing about Windows.** Where several numbers stand, they are the medians of the rounds.

| Measure | Before | After |
| --- | --- | --- |
| Model calls, note of 4 actions | 5 | 4 |
| Model calls, 8 website steps | 9 | 8 |
| Characters sent to the model, whole note | 81,793 | 57,663 |
| Characters sent to the model, 8 website steps | 145,814 | 122,800 |
| Readings of the window by the reading worker, note | 10 | 9 |
| `web.check` in Chrome | 1,403 and 1,416 ms | 938, 935 and 943 ms |
| 8 website steps without the model | 12.7 and 12.8 s | 12.2, 12.1 and 12.3 s |
| 4 desktop actions without the model; the invented window answers at once | 58 and 52 ms | 56, 48 and 51 ms (no real difference) |
| Start of a task until the model is asked, programs already running | 94 and 96 ms | 89, 87 and 97 ms (not changed) |

The pretend model in this measurement uses `"finish": true` and never makes a mistake. Whether real models use it, and how often, is NOT TESTED.

One website step after the first takes about 1.7 s: the check before sending 0.47 s, sending 0.27 s, the proof 0.47 s, and the page for the agent 0.47 s. Of each 0.47 s, 0.45 s is the wait until the page is quiet. Policy takes about 3 ms and the log 8 to 11 ms.

What was changed, and what holds:

- **A proven check can end the task.** The model may add `"finish": true` to `desktop.check` or `web.check`. The planner takes it off, so the core never sees it. The task ends without one more model call only if the check is VERIFIED and the window or page shows nothing that the model had not seen before it. Otherwise the model is asked as before. The core still decides from the evidence what the end means.
- **An old screen is sent without what the next screen of the same window repeats.** Everything that differs stays, and the newest screen is always whole.
- **After `look` and `check` the agent gets the reading that proved them**, instead of a third one. The two independent readings stay. After an action that touches something the window is still read once more, because a list or a message can appear late, and missing it costs a model call.
- **Fewer questions to the model** (26 December 2026, SYSTEM_ARCHITECTURE.md, section 9). A note needs 2 answers of an invented model instead of 4, and an exact command needs none. Whether real models name steps ahead, and how much time that saves, is NOT TESTED. Measured on GitHub's Windows Server from the start of the task to its end, one run each, without starting the program and without speech: a new tab 0.4 s, minimise or maximise 0.1 to 0.5 s, scroll 1.1 s. The first scroll in a browser window takes up to 4 s, because Chrome lists its page only once a program asks for it.
