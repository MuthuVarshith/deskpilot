# DeskPilot

A desktop agent that proves what it did. The agent only proposes actions. A separate harness checks them, asks a person when needed, carries them out, and then reads the application again to see what really happened.

**Status: end of Phase 1.** The harness works against mock applications on Linux. There is no real model, no real application, no desktop control and no floating button yet. On Windows only the building blocks (Job Objects, named pipes, event log) have been tested. Results, with failures first, are in [docs/EVALUATION_REPORT_PHASE_1.md](docs/EVALUATION_REPORT_PHASE_1.md).

## Run it

Needs Linux, Python 3.12 or later and SQLite 3.51.3 or later. No account or API key is used.

```bash
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock
export PYTHONPATH=src:.

pytest                                  # about 15 seconds
python -m evals.sweep --seeds 1         # every crash point once, under 2 minutes
python -m evals.sweep --seeds 20        # the full evaluation; continues if interrupted
python -m evals.measure                 # Stop timing and speed
```

## Where things are

| Folder | Contents |
| --- | --- |
| `src/deskpilot/core` | Contracts, event log, policy, action gateway, verification, privacy, MCP trust, local communication |
| `src/deskpilot/supervisor` | Starts first; owns Stop and every worker |
| `src/deskpilot/workers` | The only code that touches files or applications |
| `src/deskpilot/model_gateway` | The only exit to a model provider; a fake one for now |
| `src/deskpilot/agent_host` | The scripted agent |
| `testlab` | Mock CRM, tasks and mail that misbehave on request |
| `evals` | Scenarios, scorer, full evaluation, measurements |
| `docs` | Design; start with `docs/README.md` |
