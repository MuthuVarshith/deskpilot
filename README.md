# DeskPilot

A desktop agent that proves what it did. The agent only proposes actions. A separate harness checks them, asks a person when needed, carries them out, and then reads the application again to see what really happened.

**Status: Phase 2, under way.** The harness, browser control and the floating button work against mock applications on Linux and on Windows Server. Three real NVIDIA models finished one small task with invented data. No real application or website has been used yet, and there is no desktop control. [docs/PROGRESS.md](docs/PROGRESS.md) has the steps. Phase 1 results, with failures first, are in [docs/EVALUATION_REPORT_PHASE_1.md](docs/EVALUATION_REPORT_PHASE_1.md).

## Run it

Needs Python 3.12 or later and SQLite 3.51.3 or later. The tests use no account or API key.

```bash
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock
export PYTHONPATH=src:.

pytest                                  # about 90 seconds
python -m evals.sweep --seeds 1         # every crash point once, under 2 minutes
python -m evals.sweep --seeds 20        # the full evaluation; continues if interrupted
python -m evals.measure                 # Stop timing and speed
```

To start DeskPilot itself on Windows, build the panel first:

```powershell
cd desktop; npm ci; npx install-electron; npm run build; cd ..
python tools/get_sqlite.py
$env:PYTHONPATH = "src"; python -m deskpilot
```

Or install it like any other program, with its own Python: [docs/INSTALLER.md](docs/INSTALLER.md).

## Where things are

| Folder | Contents |
| --- | --- |
| `src/deskpilot/core` | Contracts, event log, policy, action gateway, verification, privacy, MCP trust, local communication |
| `src/deskpilot/supervisor` | Starts first; owns Stop and every worker |
| `src/deskpilot/workers` | The only code that touches files or applications |
| `src/deskpilot/model_gateway` | The only exit to a model provider; NVIDIA, Gemini, and a fake one for tests |
| `src/deskpilot/agent_host` | The scripted agent, and the planner that uses a model |
| `desktop` | The floating button and panel |
| `testlab` | Mock CRM, tasks and mail that misbehave on request |
| `installer` | The script for the Windows installer |
| `evals` | Scenarios, scorer, full evaluation, measurements |
| `docs` | Design; start with `docs/README.md` |
