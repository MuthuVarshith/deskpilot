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
