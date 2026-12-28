# DeskPilot

**An open-source AI agent for Windows that does the work on your computer, and proves what it did.**

Tell it a task by typing or speaking. DeskPilot plans the steps, works in your applications and websites with a visible mouse pointer, and after every step it reads the application again to see what really happened. If it cannot tell, it says so.

**Made by Varshith Muthu** · [muthuvarshith290@gmail.com](mailto:muthuvarshith290@gmail.com) · [MIT licence](LICENSE)

[![DeskPilot's full window, a sum in Calculator with its proof, and a spoken task in Notepad](docs/media/demo.gif)](docs/media/demo.mp4)

[Watch the demo video](docs/media/demo.mp4) with sound, under three minutes: the full window, a spoken task, short commands without AI, Hindi, Telugu and Kannada, a sum with its plan and proof, and a booking that stops before the payment.

## Why DeskPilot

- **Proof, not promises.** Many agents trust their own click. In DeskPilot one part acts and a different part checks the result.
- **You stay in charge.** The AI model can only propose. Fixed rules decide what is allowed, what needs your yes, and what is refused.
- **Your choice of model.** The model is a replaceable part behind one gateway, used with your own API key or run on your own computer.
- **It gets cheaper with use.** A proven task is saved, and the next time it runs from its saved steps, without the model as long as they fit.
- **Local first.** Your keys, the log and the saved tasks stay on your computer. Voice works through your own AI service if you switch that on, or on your computer after a download.

![DeskPilot's full window after a sum: every step with its proof, and Work, Saved tasks, Planned and Settings on the left](docs/media/window.png)

The full window: your task, each step with its proof, and what was done before.

| | |
| --- | --- |
| ![The plan of a task, with Start and Don't start](docs/media/panel-plan.png) | ![Calculator with the right sum, and DeskPilot as a thin bar in the corner](docs/media/desktop.png) |
| The plan is shown first, if you want that | While it works in real programs, it is only a thin bar |

## How it works

```mermaid
flowchart LR
    U([You]) -->|type or speak| P[Window or small bar]
    P --> C
    A[Agent] -->|proposes a step| C[Core:<br/>rules, approvals, log]
    A -->|request| G[Model gateway:<br/>hides secrets]
    G --> N[(The AI model<br/>you connect)]
    C -->|one checked action| W[Worker that acts]
    W --> X[(Applications<br/>and websites)]
    R[Another worker<br/>that reads back] --> X
    C -->|asks for proof| R
    U -. Stop .-> S[Supervisor]
    S -->|ends| W
```

What happens to one task, from start to end:

1. **You ask.** Speech becomes text through the AI service you chose for it, or on your computer. A short command such as "open Chrome", or a task that was saved before, needs no AI model.
2. **The model proposes.** For a new task the agent asks your model for the next steps. Secrets that DeskPilot recognises are replaced before anything leaves the computer.
3. **The core checks.** It looks at the action, its target and its risk, then allows it, asks you, or refuses it.
4. **One worker acts.** The intention is written to the log first. The worker uses the most reliable way there is: a direct interface, the web page itself, Windows' own accessibility interface, and mouse and keyboard.
5. **Another worker checks.** It reads the application again. Only strong evidence counts as proven. Otherwise the step is reported as failed or uncertain, and it is never blindly repeated.
6. **You see the result,** step by step with its proof. A task that was proven is saved for the next time.

The whole design is in [SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md).

## Connect your own model

DeskPilot is not built around one AI company. Everything it asks a model goes through one gateway with one interface, so the rules, the proof and the saved tasks stay the same whichever model answers.

![Three ways to connect a model in DeskPilot's window: a well-known service with a key, a program on your own computer, or any other service by its address](docs/media/models.png)

| Way | You can use | State |
| --- | --- | --- |
| A well-known service, with your own key | OpenAI, Anthropic Claude, Google Gemini, NVIDIA, OpenRouter, Groq, Mistral, DeepSeek, xAI, Together | NVIDIA was used in our tests. The others are built, not yet tried with the real service |
| Any other service with an OpenAI-style address (https) | Its address, your key and the name of the model | Built, not yet tried with a real service |
| A model on your own computer, without a key | Ollama, LM Studio, llama.cpp | llama.cpp was tried on Linux. The others are built, not yet tried |

Choose the service in the window under Settings, or in "Set up DeskPilot". Type your key and pick one of the models it can use. The window asks the model first, and keeps the key and the choice only if it answers.

Keys are kept in Windows Credential Manager and are read only by the gateway, never by the agent. A key belongs to its address, so it is never sent to another one. Secrets that DeskPilot recognises are hidden from every model, local ones too. A provider's own terms apply to what you send to it. More: [MODEL_GATEWAY.md](docs/MODEL_GATEWAY.md).

## What it can do

- **Work in applications** with a visible mouse pointer and the keyboard: Notepad, Calculator and File Explorer.
- **Work on websites** in your own Chrome, in a tab of its own. Where Chrome is missing it takes Microsoft Edge, which is not tested yet. It fills in forms and stops before the payment.
- **Listen on your own computer,** if you prefer that, in 13 languages after a download of about 790 MB. English, Hindi, Telugu and Kannada were tried with real speech models, the other nine not yet.
- **Voice without a download, if you switch it on.** The microphone button and the spoken conversation then use an AI service you choose, for about 100 languages by the makers' own count. Google Gemini can also answer aloud, by its own list in all 13 languages. Your voice, and what DeskPilot says, go to that service. A voice cannot be masked, and the service may charge for it or keep it. While a website waits for a sign-in code, nothing you say is sent.
- **Repeat without AI.** A proven task is saved by itself. Asked for again, it runs from the saved steps while they fit.
- **Start later:** once, every day or every week, while the computer is on and DeskPilot is running.
- **Use outside tools (MCP)** that run on your computer, after you allow each one.
- **Show everything, or stay out of the way.** DeskPilot opens as a full window with your work, saved tasks, planned tasks and settings. While it works it is only a thin bar with the current step and Stop.
- **Talk with you.** Switch a conversation on, and DeskPilot reads back what it heard, starts unless you object, and answers aloud. You can interrupt or correct it while it works. A spoken yes never answers an approval or a payment.
- **Do short commands at once,** without an AI model, in English, Hindi, Telugu and Kannada: "open Chrome", "scroll down", "what is 24 times 17". The list is fixed; everything else goes to the model.

![A booking on an invented bus site, filled in up to the payment](docs/media/booking.png)

A booking on an invented site. DeskPilot fills it in and stops before the payment.

## Speak your language

![The languages you can tick in the settings](docs/media/settings.png)

![The same conversation in English, Hindi, Telugu and Kannada](docs/media/languages.png)

DeskPilot reads back what it heard and answers in the same language. You tick the languages you speak in the settings: English, Hindi, Telugu, Kannada, Tamil, Malayalam, Marathi, Bengali, Gujarati, Punjabi, Odia, Assamese and Nepali. The first four were tried with real speech models. The other nine are built and not yet tried, and for Gujarati and Odia the answer is shown, not spoken.

## How it stays safe

- **The agent has no permission of its own.** It can only propose. One gateway decides and acts.
- **You approve what matters.** The exact action is shown, and a change after your yes makes it invalid.
- **It never pays.** Paying buttons are refused, and it types no password or card number. It cannot recognise every disguised button, so look at the page yourself.
- **It hides secrets** in text before it goes to a model, on your computer. This can miss something. A voice cannot be masked, so online speech is off until you switch it on.
- **It does not guess.** A step that may already have been sent is never repeated blindly.
- **Stop works even when the rest hangs,** by button and by shortcut. It blocks the next step, but cannot take back one already sent.

The rules and their limits are in [SECURITY_MODEL.md](docs/SECURITY_MODEL.md).

## Install

You need 64-bit Windows 10 or 11, and an AI model for new tasks: an API key of a service you choose, or a model on your own computer.

1. Download `DeskPilot-Setup-<version>.exe` from [Releases](https://github.com/MuthuVarshith/deskpilot/releases). The first release is being prepared; until it is there, run DeskPilot from source. The file is 32 MB, installs 121 MB and needs no administrator rights.
2. **It is not signed,** so Windows warns about an unknown publisher: "More info", then "Run anyway". The release has the file's SHA-256 to compare.
3. Let "Set up DeskPilot" run at the end. It asks which AI model you want to use, keeps your key in Windows Credential Manager, and offers voice: through that service if it can listen, with nothing to download, or on your computer after a download of about 790 MB.

If you use NVIDIA's free trial, its terms exclude production use and personal or confidential data. More: [INSTALLER.md](docs/INSTALLER.md).

## State of the project

DeskPilot is at version 0.1.0, an early version. It was tried on Windows test machines in the cloud with invented data. What it got right and wrong is in [RESULTS.md](docs/RESULTS.md).

It can still make mistakes. In the tests it sometimes did not finish, and in 3 of 90 office tasks and 1 of 19 bookings it said "complete" when the result was not right. The cause in the booking was found and corrected. Look at the result of anything important yourself.

Not tested yet:

- Windows 10, and the finished installer on Windows 11. A first short try on a normal Windows 11 laptop, without an AI model, worked in Calculator. In Notepad two letters were lost once, and DeskPilot noticed it and said it was not sure. It now types more slowly; whether that helps is not confirmed yet.
- A person's own voice, a real microphone, or noise in a room.
- Online speech with any real service or language. It was tried only against stand-ins.
- A real shop or booking site beyond its first page, and Chrome's own permission questions in a normal profile.
- Desktop programs other than the three above, several screens, and a person working at the same time.
- Any AI service other than NVIDIA with its real service, and how often a task works when it is repeated many times.
- Live conversation with a real person and real speakers. With a made voice and a real AI model it works, as the video shows.

## Run from source

Needs Python 3.12 or later and SQLite 3.51.3 or later. The tests use no account or API key.

```bash
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock
export PYTHONPATH=src:.

pytest
python -m evals.sweep --seeds 1         # every crash point once
```

To start DeskPilot on Windows, build the window's page first:

```powershell
cd desktop; npm ci; npm run build; cd ..
python tools/get_sqlite.py
python tools/get_webview.py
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
| `desktop` | The page of the window and the small bar |
| `installer`, `tools` | The Windows installer and how it is made and tried |
| `testlab`, `evals` | Test applications, tasks, the scorer and the results |
| `docs` | Design and results; start with [docs/README.md](docs/README.md) |

## Contribute

Ideas, faults and pull requests are welcome. Start with [docs/README.md](docs/README.md), which says where each fact is written down, and run `pytest` before you send a change. Please use only invented data in tests, and never put a key in the code.

## Licence and contact

DeskPilot is free to use, change and share under the [MIT licence](LICENSE). The speech models are downloaded separately and have their own licences, listed in [VOICE.md](docs/VOICE.md).

Varshith Muthu, [muthuvarshith290@gmail.com](mailto:muthuvarshith290@gmail.com)

<sub>About the pictures: the video and the pictures of the window, the plan, Calculator and the booking come from one run on GitHub's Windows Server 2025 on 27 December 2026, with a real AI model and invented data. A program pressed DeskPilot's buttons in the place of a person, and the spoken sentence is a made voice. Waiting is shown faster, and the video says so. The film was made again on 28 December with the version that has the voice settings: every part passed, but the speech model wrote "notebared" for "Notepad" and the AI model understood it anyway. The picture of the settings is from that run; the video shows the settings as they were a day earlier. The conversation in four languages shows an earlier look of the small panel with DeskPilot's own sentences, but the spoken requests were put in by hand on Linux. The picture of the three ways to connect a model shows parts of the real page on Linux, before anything was connected. DeskPilot normally keeps itself out of screenshots; for these it was allowed.</sub>
