# Progress

| Step | State |
| --- | --- |
| 1.1 to 1.6 | Built and tested on Linux with mock applications |
| Windows checks W-1 (Job Objects) and W-2 (named pipes) | PASS on Windows Server 2025 (GitHub Actions) |
| Review of Phase 1 | Approved by Yuvaraj, 25 December 2026 (UTC) |
| 2.0 Run the whole harness on Windows | Done, 708 runs with 0 bad. Speed target missed, see the evaluation report |
| 2.1 NVIDIA and Gemini adapters, key storage (W-6) | Built. Tested against a local stand-in. **No real service has been called yet** |
| 2.2 Planner that uses a model | Built. Tested with invented models only |
| 2.3 Live check of real models | Ready, needs Yuvaraj's keys as repository secrets |
| 2.4 Browser through Playwright | Built. Tested on a mock web CRM on Linux, and with Edge on Windows Server. No sign-in, and no real site yet |
| 2.5 Floating button (W-5) | Built, with the program that starts everything (`python -m deskpilot`). Tested on Linux and on Windows Server: start a task, approve, refuse, Stop by button and by shortcut, a crashed panel, hostile text, focus. Ready in 1.2 to 1.5 seconds there. NOT TESTED on a real laptop. The visible pointer waits for desktop control, because background work has nothing on screen to point at |

One known weakness, seen once: with ten test files running at the same time on the Windows machine, a page read took longer than its limit and a real success was called UNCERTAIN. That is the safe answer, and the browser tests now run alone.
