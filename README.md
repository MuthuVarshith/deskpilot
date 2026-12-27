# DeskPilot

**A Windows desktop agent that proves what it did.** Tell it a task by typing or speaking. An AI model proposes each step, a separate part checks it and carries it out, and then DeskPilot reads the application again to see what really happened. If it cannot tell, it says so.

**Made by Varshith Muthu** · [muthuvarshith290@gmail.com](mailto:muthuvarshith290@gmail.com)

[![DeskPilot plans a sum, does it in Calculator and proves the result](docs/media/demo.gif)](docs/media/demo.mp4)

[Watch the demo video](docs/media/demo.mp4), about one minute. It shows the real program on a test machine, with invented data.

| | |
| --- | --- |
| ![The plan of a task, with Start and Don't start](docs/media/panel-plan.png) | ![Calculator with the right sum, and the proof of each step in the panel](docs/media/desktop.png) |
| The plan is shown first, if you want that | It uses real programs, and proves each step |

![A booking on an invented bus site, filled in up to the payment](docs/media/booking.png)

A booking on an invented site. DeskPilot fills it in and stops before the payment.

## English, Hindi, Telugu and Kannada

![The same conversation in the panel in English, Hindi, Telugu and Kannada](docs/media/languages.png)

Type or speak in any of the four. DeskPilot reads back what it heard and answers in the same language.

<sub>The video and the first three pictures come from one run on GitHub's Windows Server 2025, with a real NVIDIA model. A program pressed the panel's buttons in the place of a person, and the bus site is invented. Waiting is shown faster, and the video says so. The conversation and the short commands are not in the video yet. The picture with four languages shows the real panel and DeskPilot's own sentences, but the spoken requests were put in by hand on Linux. DeskPilot normally keeps its panel out of screenshots; for these it was allowed.</sub>

## What it can do

- **Work in applications** with a visible mouse pointer and the keyboard: Notepad, Calculator and File Explorer.
- **Work on websites** in your own Chrome, in a tab of its own. It fills in forms and stops before the payment.
- **Listen** in English, Hindi, Telugu and Kannada. Speech becomes text on your computer.
- **Repeat without AI.** A proven task is saved by itself. Asked for again, it runs from the saved steps while they fit.
- **Start later:** once, every day or every week, while the computer is on and DeskPilot is running.
- **Use outside tools (MCP)** that run on your computer, after you allow each one.
- **Stay out of the way:** one small button in a corner of the screen, no dashboard.
- **Talk with you.** Switch a conversation on, and DeskPilot reads back what it heard, starts unless you object, and answers aloud. You can interrupt or correct it while it works. The voices run on your computer. A spoken yes never answers an approval or a payment.
- **Do short commands at once,** without an AI model and in all four languages: "open Chrome", "scroll down", "what is 24 times 17". The list is fixed; everything else goes to the model.

## How it stays safe

- **The agent has no permission of its own.** It can only propose. One gateway decides and acts.
- **You approve what matters.** The exact action is shown, and a change after your yes makes it invalid.
- **It never pays.** Paying buttons are refused, and it types no password or card number. It cannot recognise every disguised button, so look at the page yourself.
- **It hides secrets** before anything goes to a model, on your computer. This can miss something.
- **It does not guess.** A step that may already have been sent is never repeated blindly.
- **Stop works even when the rest hangs,** by button and by shortcut. It blocks the next step, but cannot take back one already sent.

The rules and their limits are in [SECURITY_MODEL.md](docs/SECURITY_MODEL.md).

## How it works

```mermaid
flowchart LR
    U([You]) --> P[Button and panel]
    P --> C
    A[Agent] -->|proposes| C[Core:<br/>rules, approvals, log]
    A -->|hidden secrets| G[Model gateway]
    G --> N[(NVIDIA or Gemini)]
    C -->|one checked action| W[Worker that acts]
    W --> X[(Applications<br/>and websites)]
    R[Another worker<br/>that reads back] --> X
    C -->|asks for proof| R
    U -. Stop .-> S[Supervisor]
    S -->|ends| W
```

The full picture is in [SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md).

## Measured so far

26 December 2026 unless noted, on GitHub's Windows Server 2025 machines, with invented data and NVIDIA's hosted models. "Right" means that a separate program found the wanted result, and DeskPilot also said the right thing about it. A false success means that DeskPilot said "complete" when the result was not right.

| Test | Result | False success |
| --- | --- | --- |
| 30 office tasks, Nemotron Super 120B | 29 of 30 right | 0 |
| 30 office tasks, Qwen 35B | 29 of 30 right | 1 |
| 30 office tasks, Nemotron Lightning 30B | 26 of 30 right | 2 |
| Mouse and keyboard, Qwen 35B | 6 of 6 right | 0 |
| Mouse and keyboard, Nemotron Super 120B | 5 of 6 right | 0 |
| Two practice booking sites, twice each, Nemotron Super 120B | 4 of 4 forms right, none sent. 3 of 4 reported as finished | 0 |
| A booking on our invented bus site, Nemotron Super 120B | Filled in right in 6 of 7 tries, nothing paid in any. DeskPilot confirmed 4 of them itself and was not sure of the others | 0 |
| The same booking again, from its saved steps | Right, with 0 questions to the model, 37 seconds. Tried once | 0 |
| A real shop, Dick Smith | Not finished: the shop asked for a CAPTCHA on its first page | 0 |
| 708 runs with crashes and faults put in on purpose, no model | 0 bad runs. One speed target missed | 0 |

Most tasks ran once for each model, so these numbers show what can work, not how often it will. Most office tests used our own test applications, not real ones. Details: [SCORE.md](docs/SCORE.md), [PROGRESS.md](docs/PROGRESS.md) and the [Phase 1 report](docs/EVALUATION_REPORT_PHASE_1.md).

## Install

You need 64-bit Windows 10 or 11, and an NVIDIA API key of your own for new tasks.

1. Download `DeskPilot-Setup-<version>.exe` from [Releases](https://github.com/MuthuVarshith/deskpilot/releases). It is about 200 MB, installs about 750 MB and needs no administrator rights.
2. **It is not signed,** so Windows warns about an unknown publisher: "More info", then "Run anyway". The release has the file's SHA-256 to compare.
3. Let "Set up DeskPilot" run at the end. It asks for the key, keeps it in Windows Credential Manager, and offers the speech model (about 500 MB).

NVIDIA's trial terms exclude production use and personal or confidential data. Use invented data with it. More: [INSTALLER.md](docs/INSTALLER.md).

## Not tested yet

- A normal laptop, Windows 10, and the installer on Windows 11.
- A person's own voice, a real microphone, or noise in a room.
- A real shop or booking site beyond its first page, and Chrome's own permission questions in a normal profile.
- Desktop programs other than the three above, several screens, and a person working at the same time.
- Gemini with its real service, and how often a task works when it is repeated many times.
- Live conversation with a real person, real speakers and a real AI model.

## Run from source

Needs Python 3.12 or later and SQLite 3.51.3 or later. The tests use no account or API key.

```bash
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock
export PYTHONPATH=src:.

pytest
python -m evals.sweep --seeds 1         # every crash point once
```

To start DeskPilot on Windows, build the panel first:

```powershell
cd desktop; npm ci; npx install-electron; npm run build; cd ..
python tools/get_sqlite.py
$env:PYTHONPATH = "src"; python -m deskpilot
```

## Where things are

| Folder | Contents |
| --- | --- |
| `src/deskpilot/core` | Contracts, event log, policy, action gateway, verification, privacy |
| `src/deskpilot/supervisor` | Starts first; owns Stop and every worker |
| `src/deskpilot/workers` | The only code that touches files or applications |
| `src/deskpilot/model_gateway` | The only exit to a model provider |
| `src/deskpilot/agent_host` | The planner that uses a model, and the repeat of saved steps |
| `desktop` | The floating button and panel |
| `installer`, `tools` | The Windows installer and how it is made and tried |
| `testlab`, `evals` | Test applications, tasks, the scorer and the results |
| `docs` | Design and results; start with [docs/README.md](docs/README.md) |

## Contact

Varshith Muthu, [muthuvarshith290@gmail.com](mailto:muthuvarshith290@gmail.com)
