"""Set up DeskPilot: `python -m deskpilot.setup`, or "Set up DeskPilot" in the Start menu.

It asks for the NVIDIA key, which goes only into Windows Credential Manager, and writes
config.json. It can be run again at any time. Other settings in config.json stay as they are.
"""

import importlib.util
import json
import os
import runpy
import sys
from pathlib import Path

import keyring

from .__main__ import home, settings
from .model_gateway import keys
from .model_gateway.gateway import ProviderError
from .model_gateway.providers import PROVIDERS

PROVIDER = "nvidia"
MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"          # it did the most test tasks right
VOICE = "deskpilot.setup_voice"
TRIES = 3


def documents() -> Path:
    """The real one, which can be another drive or OneDrive."""
    if sys.platform == "win32":
        from win32com.shell import shell, shellcon
        return Path(shell.SHGetKnownFolderPath(shellcon.FOLDERID_Documents))
    return Path.home() / "Documents"


def configure(folder: Path, work: Path) -> dict:
    """Adds the model, and a folder to work in if none was chosen. A model of the same provider
    that the person chose before is kept."""
    config = settings(folder)
    if config.get("provider") != PROVIDER:
        config |= {"provider": PROVIDER, "model": MODEL}
    config["allowed_providers"] = sorted({*config.get("allowed_providers", []), PROVIDER})
    if "folders" not in config:
        work.mkdir(parents=True, exist_ok=True)
        config["folders"] = [str(work)]
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    new = folder / "config.json.new"
    new.write_text(json.dumps(config, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(new, folder / "config.json")               # never half a file
    return config


def model() -> None:
    print("DeskPilot needs a key for an AI model from NVIDIA. You can make one for free at\n"
          "https://build.nvidia.com\n\n"
          "Paste it here (a right click pastes) and press Enter. It is not shown. It is kept in\n"
          "Windows Credential Manager. To leave everything as it is, just press Enter.\n")
    for _ in range(TRIES):
        answer = keys.ask(PROVIDER)
        if answer != "NOT_A_KEY":
            break
        print("That does not look like a key. Nothing was saved. Try again.")
    if answer != "SAVED":
        print("No key was saved.")
        return
    config = configure(home(), documents() / "DeskPilot")
    print("Saved. Asking the model for one word, to see that it works ...")
    found = PROVIDERS[PROVIDER](lambda: keys.read(PROVIDER)).probe(config["model"])
    if found["text"]:
        print("The model answers.")
    else:
        print(f"The model did not answer: {found.get('error', 'an unexpected answer')}.\n"
              "KEY_REFUSED means that the key is wrong. Otherwise try again later.")
    print("\nDeskPilot may read and write files in:")
    for f in config["folders"]:
        print("  ", f)
    print(f"This and more can be changed in {home() / 'config.json'}")


def voice() -> None:
    if importlib.util.find_spec(VOICE) is None:
        return
    print("\nDeskPilot can also listen to you and talk with you. For that it downloads its speech\n"
          "models once, about 760 MB. Your voice never leaves this computer.")
    if input("Download it now? (y/n) ").strip().lower() in ("y", "yes"):
        runpy.run_module(VOICE, run_name="__main__")


def main() -> None:
    try:
        for step in (model, voice):
            try:
                step()
            except SystemExit as why:                     # its text is for the person
                if isinstance(why.code, str):
                    print(why.code)
        print("\nReady. If DeskPilot is running, quit it and start it again.")
    except (keys.NoSafeStore, keyring.errors.KeyringError, ProviderError, OSError) as exc:
        print(f"Setting up did not work: {type(exc).__name__}")
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        return
    if sys.stdin.isatty():
        input("Press Enter to close this window.")


if __name__ == "__main__":
    main()
