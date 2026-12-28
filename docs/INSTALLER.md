# Installer

Owner of: what is installed, where it goes, what stays after removing it, and how the installer is made.

One file, `DeskPilot-Setup-<version>.exe`, installs DeskPilot for the Windows user who runs it. It asks for no administrator rights and needs no other program: Python, SQLite and the window's page are inside. Microsoft Edge and its WebView2, which come with Windows 11, are used for browser tasks and for the window. If WebView2 is missing, as on some Windows 10 computers, DeskPilot says so at its start.

## 1. What goes where

| What | Where | After an update | After removing DeskPilot |
| --- | --- | --- | --- |
| The program | `%LOCALAPPDATA%\Programs\DeskPilot` (`python`, `src`, `desktop`, `LICENSE`) | Replaced | Gone |
| Start menu | “DeskPilot”, “Set up DeskPilot” and “Uninstall DeskPilot” | Replaced | Gone |
| The user's data: log, saved tasks, settings, recordings, speech models | `%LOCALAPPDATA%\DeskPilot` | Stays | **Stays** |
| Files DeskPilot made | The folders chosen in the settings, first `Documents\DeskPilot` | Stay | **Stay** |
| The keys of AI services | Windows Credential Manager, entries “DeskPilot” | Stays | **Stays** |

The uninstaller says that these stay. To remove them too, delete the folder and the entry in Credential Manager by hand.

Installing and removing stop while DeskPilot is running and ask to quit it first (Settings, Quit DeskPilot). A quiet installation then ends with an error and changes nothing.

## 2. First start

DeskPilot opens its window without any setting. When a task is started without an AI model, it says so and shows the place to connect one.

“Set up DeskPilot” (`python -m deskpilot.setup`) opens a console window. The installer also offers it at its end. It

1. asks which AI service to use: one of the well-known ones, a program on this computer, or another service by its address (MODEL_GATEWAY.md section 6). Enter takes NVIDIA, or the one chosen before;
2. asks for the key of that service, if it needs one. The typing is not shown. The key goes only into Windows Credential Manager, never into a file, an argument or a log;
3. reads the list of models that this key can use, suggests one that fits (Enter takes it), and lets the user choose another by number, by a part of the name or by the whole name;
4. writes the service, the model and, if none was chosen before, the folder `Documents\DeskPilot` into `config.json`. Other settings stay;
5. asks the model for one word and for one invented action, and says whether it answers and in the form DeskPilot needs. Only fixed, invented text is sent;
6. offers voice (VOICE.md): first through the chosen AI service, if it can listen, with nothing to download, and then the speech models for this computer, about 790 MB. Only a clear yes switches either on.

It can be run again at any time, for example to change the model or the key. The panel can do the same for the model without a restart (Settings, “AI model”). It does not choose a folder; until the setup program or the user has put one into the settings, DeskPilot reads and writes no files. DeskPilot reads its settings when it starts.

## 3. What is inside

- The official Python package for embedding, from python.org. Its `python313._pth` file lists the only places it loads from, so `PYTHONPATH`, another Python and the user's own packages change nothing.
- The packages in `requirements-runtime.lock`, checked by hash: the tested versions from `requirements.lock` without the test tools. Make it again together with `requirements.lock`; the first lines of the file show the command.
- Not inside: a browser and the programs that listen and speak. The window and browser tasks use what Windows has. numpy and sherpa-onnx come with the voice models (VOICE.md), so only people who want to speak have them. Parts of packages that DeskPilot never loads are left out (`UNUSED` in `tools/build_installer.py`).
- The same layout as the repository, so the program finds the page in one way everywhere.

“DeskPilot” starts with `pythonw.exe`, which has no console. A reason not to start is therefore shown in a message window, and an error goes to `data\stderr.log`. Everything the supervisor starts uses `python.exe` with a hidden console, because otherwise each console program below it would open a window.

## 4. Making it

Push to `main` or a `claude/` branch with `[installer]` in the commit message. `.github/workflows/installer.yml` then makes the installer (`tools/build_installer.py`, `installer/deskpilot.iss`, Inno Setup 6), keeps it as an artifact for 7 days, and tries it (`tools/try_installer.py`): install with the administrator group switched off, look at the files and entries, start from the Start menu, press the buttons, set up an invented key in the console window, update, remove, and check what stayed. No secret is used. Python, SQLite and Inno Setup are fixed by version and SHA-256 or SHA3-256.

Measured there on 27 December 2026 (Windows Server 2025, one run each):

| | Before (7a37e37) | Now |
| --- | --- | --- |
| Installer | 202 MB | 32 MB |
| Installed | 746 MB | 121 MB |
| Time to install | 25 s | 11 s |
| Window after the click | 1.2 s | 10 s the first time, 2.3 s later |
| Memory of all idle processes | 181 MB, button only | 267 MB, full window |

The speech models are a separate download of about 790 MB, only for people who want their voice to stay on the computer. Online speech needs no download.

## 5. What it does not do

- **It is not signed.** Windows SmartScreen warns about an unknown publisher (“More info”, then “Run anyway”), and some companies block such files. The SHA-256 is printed by the workflow, so a copy can be compared.
- It does not update itself. A new version is installed over the old one.
- It does not start DeskPilot with Windows.
- It does not support ARM or 32-bit Windows, or Windows before 10.
- Everything in the program folder can be changed by programs of the same user, as with every installation without administrator rights.

NOT TESTED: a normal laptop, Windows 10 and 11, a real account without administrator rights, SmartScreen, a virus scanner that objects, the installer's own pages (the test installs quietly), and a real key typed or pasted into the setup window.
