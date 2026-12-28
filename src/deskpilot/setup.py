"""Set up DeskPilot: `python -m deskpilot.setup`, or "Set up DeskPilot" in the Start menu.

It asks which AI service and model to use and for the key, which goes only into Windows Credential
Manager, and writes config.json. It can be run again at any time. Other settings stay as they are.
"""

import importlib.util
import runpy
import sys
from pathlib import Path

import keyring

from .config import home, save, settings, with_model
from .core.privacy.detectors import scan
from .model_gateway import keys
from .model_gateway.addresses import BadAddress, name_for
from .model_gateway.gateway import ProviderError
from .model_gateway.hearing import WAIT, as_wav, tone, try_voice
from .model_gateway.picking import fitting
from .model_gateway.providers import LOCAL, PROVIDERS, HttpProvider, make

PROVIDER = "nvidia"
MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"          # it did the most test tasks right
VOICE = "deskpilot.setup_voice"
TRIES = 3
SHOWN = 15                                                # model names at once
WHY = {
    "KEY_REFUSED": "The service refused the key.",
    "NO_CREDIT": "The account at the service has no credit left.",
    "REJECTED": "The service refused the request. Often the model name is wrong, or the account "
                "may not use this model.",
    "RATE_LIMITED": "The service says that there were too many requests. Try again later.",
    "TIMEOUT": "The answer took too long.",
    "UNAVAILABLE": "The service could not be reached. For a model on this computer, start its "
                   "program first.",
    "NOT_ON_THIS_COMPUTER": "Ollama runs this model in its cloud, not on this computer. For "
                            "that, choose \"Another service\" and give the cloud's own address.",
}


def documents() -> Path:
    """The real one, which can be another drive or OneDrive."""
    if sys.platform == "win32":
        from win32com.shell import shell, shellcon
        return Path(shell.SHGetKnownFolderPath(shellcon.FOLDERID_Documents))
    return Path.home() / "Documents"


def configure(folder: Path, work: Path, provider: str = PROVIDER, model: str = MODEL,
              address: str | None = None) -> dict:
    """Saves the chosen model, and a folder to work in if none was chosen."""
    config = with_model(settings(folder), provider, model, address)
    if "folders" not in config:
        work.mkdir(parents=True, exist_ok=True)
        config["folders"] = [str(work)]
    save(folder, config)
    return config


def choose_service(config: dict) -> tuple[str, str | None] | None:
    """The name of the service, and its address if it is the user's own."""
    own = config.get("services", {})
    now = config.get("provider", PROVIDER)
    order = [*PROVIDERS, *LOCAL, *own]
    print("Which AI service should DeskPilot use? You need an account and a key of your own there,"
          "\nexcept for a model on this computer.\n")
    for i, name in enumerate(order, 1):
        title = own[name]["address"] if name in own else {**PROVIDERS, **LOCAL}[name].title
        print(f" {i:2}  {title}{'  (chosen now)' if name == config.get('provider') else ''}")
    print(f" {len(order) + 1:2}  Another service with an OpenAI-style address\n")
    for _ in range(TRIES):
        said = input(f"Number, or Enter for {now}: ").strip()
        if not said:
            return now, own.get(now, {}).get("address")
        if said.isascii() and said.isdecimal() and 1 <= int(said) <= len(order) + 1:
            if int(said) == len(order) + 1:
                return choose_address()
            name = order[int(said) - 1]
            return name, own.get(name, {}).get("address")
        print("Type one of the numbers.")
    return None


def choose_address() -> tuple[str, str] | None:
    print("\nThe address is in the service's own documentation, often called \"base URL\".\n"
          "It looks like https://api.example.com/v1")
    for _ in range(TRIES):
        address = input("Address: ").strip()
        if not address:
            return None
        try:
            return name_for(address), address
        except BadAddress as why:
            print(f"That does not work: {why}.")
    return None


def choose_key(provider: HttpProvider, account: str, optional: bool) -> bool:
    try:
        keys.read(account)
        saved = True
    except ProviderError:
        saved = False
    if provider.page:
        print(f"\nYou can make a key at {provider.page}")
    print("\nPaste the key here (a right click pastes) and press Enter. It is not shown. It is kept"
          "\nin Windows Credential Manager.", "To keep the saved key, just press Enter." if saved
          else "Without a key, just press Enter." if optional
          else "To leave everything as it is, just press Enter.")
    for _ in range(TRIES):
        answer = keys.ask(account)
        if answer == "SAVED":
            print("The key is saved.")
            return True
        if answer == "EMPTY":
            break
        print("That does not look like a key. Nothing was saved. Try again.")
    else:
        return False
    if not saved and not optional:
        print("No key was saved.")
    return saved or optional


def choose_model(provider: HttpProvider, usual: str | None, service: str = "") -> str | None:
    """Enter takes the usual one. Everything else is a number, a part of a name or a whole name."""
    try:
        found = provider.models()
    except ProviderError as exc:
        found = []
        print("\nThe list of models could not be read.", WHY.get(exc.kind, exc.kind))
    fits, first = fitting(service, found)         # the suggested ones first
    usual = usual or (fits[0] if first else None)
    shown = fits if len(fits) <= SHOWN else []
    print(f"\nWhich model? {len(fits)} fit this work." if fits else "\nWhich model?")
    last = ""
    for _ in range(30):
        for i, name in enumerate(shown, 1):
            print(f" {i:2}  {name}")
        said = input("Number, name or part of a name"
                     + (f", or Enter for {usual}: " if usual else ": ")).strip()
        if not said:
            return usual
        if said.isascii() and said.isdecimal() and 1 <= int(said) <= len(shown):
            return shown[int(said) - 1]
        if any(h.kind == "API_KEY" for h in scan(said)):
            print("That looks like a key, not like a model. It was not saved.")
            continue
        if said in found or not found or said == last:
            return said
        hits = [n for n in found if said.lower() in n.lower()]
        shown, last = hits[:SHOWN], said
        if not hits:
            print("No model there has this in its name. To use exactly this name, type it again.")
        elif len(hits) > SHOWN:
            print(f"{len(hits)} models have this in their name. The first {SHOWN}:")
    return None


def model() -> None:
    if not sys.stdin.isatty():
        sys.exit("Open this program in a terminal and type the answers yourself.")
    before = settings(home())
    chosen = choose_service(before)
    if chosen is None:
        print("Nothing was changed.")
        return
    name, address = chosen
    services = before.get("services", {}) | ({name: {"address": address}} if address else {})
    provider = make(name, keys.read, services)
    if provider.hosted and before.get("local_only"):
        print(f"Your settings allow only models on this computer (\"local_only\" in\n"
              f"{home() / 'config.json'}). Nothing was changed.")
        return
    if name not in LOCAL and not choose_key(
            provider, keys.account(name, services), getattr(provider, "here", False)):
        print("Nothing else was changed.")
        return
    usual = before.get("model") if before.get("provider") == name \
        else MODEL if name == PROVIDER else None
    wanted = choose_model(provider, usual, name)
    if not wanted:
        print("No model was chosen, so the settings stay as they are.")
        return
    config = configure(home(), documents() / "DeskPilot", name, wanted, address)
    print(f"Saved: {wanted}. Asking it for one word, to see that it works ...")
    found = provider.probe(wanted)
    if not found["text"]:
        print("The model did not answer as expected.", WHY.get(
            found.get("error", ""), found.get("error", "")), "\nYou can run this program again.")
    elif not found.get("structured"):
        print("The model answers, but not in the form that DeskPilot needs for its steps.",
              WHY.get(found.get("error", ""), ""), "\nTasks will probably fail with it. Another "
              "model may do better.")
    else:
        print("The model answers, and in the form that DeskPilot needs.")
    if provider.hosted:
        print("\nThe service may charge your account. A small task needs about 4 to 9 requests, a "
              "long one\nmore. A saved task needs none.")
    print("\nDeskPilot may read and write files in:")
    for f in config["folders"]:
        print("  ", f)
    print(f"This and more can be changed in {home() / 'config.json'}")


def online_voice() -> bool:
    """Speech through the service that was just chosen. Only a clear yes switches it on."""
    now = settings(home())
    name, services = now.get("provider", ""), now.get("services", {})
    if now.get("online_speech"):
        print("Online speech is on. You can change it in DeskPilot, under Settings.")
        return True
    provider = make(name, keys.read, services) if name in PROVIDERS or name in services else None
    if provider is None or not provider.hears or now.get("local_only"):
        print("The easiest way is an AI service that can listen, such as Google Gemini: there is\n"
              "nothing to download. Open DeskPilot, then Settings, and switch on online speech.")
        return False
    print(f"It can use {provider.title} for that, and nothing has to be downloaded. Your voice, and\n"
          "what DeskPilot says to you, then go to that service. A voice cannot be masked, and the\n"
          "service may charge you and keep it.")
    if input("Use it for your voice? (y/n) ").strip().lower() not in ("y", "yes"):
        return False
    try:
        ear = provider.best_ear()
        provider.hear(ear, as_wav(tone()), WAIT)
    except ProviderError as exc:
        print("That did not work.", WHY.get(exc.kind, exc.kind))
        return False
    mouth = try_voice(provider)
    save(home(), settings(home()) | {"online_speech": {
        "service": name, "model": ear, **({"voice": mouth} if mouth else {})}})
    print(f"Online speech is on, with {ear}. " + (
        f"It answers with {mouth}." if mouth else "Windows speaks the answers, or they are shown."))
    return True


def voice() -> None:
    print("\nDeskPilot can also listen to you and talk with you.")
    if online_voice() or importlib.util.find_spec(VOICE) is None:
        return
    print("\nSpeech can also work on this computer alone. For that it downloads its speech models\n"
          "once, about 790 MB, and your voice stays here.")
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
