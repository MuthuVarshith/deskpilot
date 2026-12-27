# Technical design

Owner of: code layout, interfaces between modules, dependencies and compatibility.

## 1. Layout

```text
deskpilot/
  supervisor/     Stop, process group, desktop lease
  core/
    contract/     models, states, transitions, fingerprint
    events/       log, replay, recovery
    policy/       risk, permissions, approvals
    broker/       action gateway, router, capability registry
    verify/       graders and read-back
    privacy/      labels, detectors, value vault
    mcp_trust/    server registry, tool snapshots
    ipc/          messages, roles, pipe and socket transports
    db/           tables and migrations
  model_gateway/  outbound rules, providers
  agent_host/     scripted agent, later the model planner
  workers/        files, api, browser, desktop
  shell/          the window: WebView2, and the calls that its page may make
  languages.py    the languages a person can speak to it
  desktop/        the page in the window: React, TypeScript, Tailwind
  testlab/        mock CRM, tasks, mail, truth record, faults
  evals/          runner, scorer, reports
  tests/
  docs/
```

Import rules, checked by a test: `agent_host` and `model_gateway` cannot import `broker` or `workers`; `workers` cannot import `model_gateway`; nothing in the product can import `testlab`.

## 2. Interfaces

| Interface | Methods | First version |
| --- | --- | --- |
| Agent | `next(observation)` returns a proposal, question or finish | Scripted |
| Driver | `discover`, `read`, `act`, `cancel`, `health` | Files, mock API |
| Verifier | `read_back(operation)`, `grade(expected, observed)` | Per tool |
| Provider | `probe`, `complete`, `count_tokens`, `cancel` | Fake provider |
| Transport | `serve`, `connect`, authenticated messages | Unix socket on Linux, named pipe on Windows |
| Process control | `start`, `end`, `end_all` | Process group on Linux, Job Object on Windows |

The last two have two versions because Phase 1 development runs on Linux. The Linux versions are for development and tests. They are not a claim about Windows.

## 3. Concurrency

- One core process and one writer. asyncio handles waiting; anything that can block runs in a worker process.
- One desktop action at a time, protected by the lease.
- One write at a time for each task in Phase 1. Parallel work comes later, if measurements ask for it.
- asyncio cancellation is only the polite first step. Stop never relies on it.

### Starting

`python -m deskpilot` runs the supervisor. It starts the core (`core/main.py`), which starts the model gateway, the shell, and one agent for each task. Only one copy can run for each user. Settings are in `config.json` in DeskPilot's folder (`%LOCALAPPDATA%\DeskPilot`): provider, model, allowed providers, folders and applications. Keys are never in it.

The page is built with `npm ci` and `npm run build` in `desktop`. On Windows, `python tools/get_webview.py` fetches the two files that connect Python with WebView2. Tests open the window with `testlab/panel_window.py`: the real one on Windows, and the same page and calls in Chromium on Linux. INSTALLER.md describes the installed program and the setup program.

## 4. Dependencies and compatibility

Versions are the latest on PyPI and npm on 25 December 2026. The Phase 1 rows were installed and tested together on Linux with Python 3.13. pywin32 was not. Exact versions with hashes are in `requirements.lock`; pip-audit reported no known vulnerability on 25 December 2026.

| Component | Latest | Needs | Licence | Used for | Phase |
| --- | --- | --- | --- | --- | --- |
| Python | 3.13 planned, 3.12 minimum | | PSF | Backend | 1 |
| SQLite | 3.51.3 minimum | Checked at start-up | Public domain | Event log | 1 |
| Pydantic | 2.14.4 | Python 3.10 | MIT | Contracts | 1 |
| SQLAlchemy | 2.1.10 | Python 3.11 | MIT | Data layer | 1 |
| Alembic | 1.20.1 | Python 3.10 | MIT | Migrations | 1 |
| rfc8785 | 0.1.4 | Python 3.8 | Apache-2.0 | Canonical JSON | 1 |
| FastAPI | 0.168.5 | Python 3.11 | MIT | Mock applications; optional HTTP mode | 1 |
| Uvicorn | 0.58.0 | Python 3.11 | BSD-3-Clause | Same | 1 |
| openpyxl | 3.1.5 | Python 3.8 | MIT | Spreadsheets | 1 |
| pytest | 9.2.0 | Python 3.10 | MIT | Tests | 1 |
| Hypothesis | 6.179.0 | Python 3.11 | MPL-2.0 | Generated tests, development only | 1 |
| pywin32 | 312 | Windows, Python 3.9 | PSF | Pipes, Job Objects | 1, Windows |
| keyring | 25.7.0 | Python 3.9 | MIT | Credential Manager | 2 |
| Playwright | 1.66.1 | Python 3.10 | Apache-2.0 | Tests only. The product drives Edge itself (`workers/browser.py`) | 2 |
| google-genai | 3.12.0 | Python 3.11 | Apache-2.0 | Gemini | 2 |
| WebView2 | Part of Windows 11; the SDK is 1.0.4443.33 | Windows | BSD-style for the SDK | Window | Smaller DeskPilot |
| pythonnet | 3.2.1 | .NET Framework 4, part of Windows | MIT | Calls WebView2 | Smaller DeskPilot |
| React, TypeScript, Tailwind | 19.3.1, 7.1.2, 4.3.5 | | MIT, Apache-2.0, MIT | Shell | 2 |
| pywinauto | 0.6.9 | Windows | BSD-3-Clause | Candidate only | Experiment |
| comtypes | 1.5.1 | Windows, Python 3.10 | MIT | Candidate only | Experiment |
| MCP SDK | 2.4.1 | Python 3.11 | MIT | Client and server | 6 |

**Known points to check**

- Python 3.13.17 for Windows includes SQLite 3.50.4, which is too old. `tools/get_sqlite.py` fetches the official 3.55.0 library, and `core/db/sqlite_dll.py` loads it first.
- NVIDIA's endpoint uses the OpenAI request format. The client library is free, and using it needs no OpenAI account.
- rfc8785's last release was in September 2024. It is small, so its published test vectors go into our tests.

Not used: Redis, PostgreSQL, Kubernetes, vector databases, cloud orchestration, multi-agent frameworks.
