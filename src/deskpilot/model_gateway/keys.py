"""Keys of AI services in Windows Credential Manager, and a small command to manage them.
"Set up DeskPilot" asks for them too. A service is named as in config.json.

    python -m deskpilot.model_gateway.keys set nvidia       (asks for the key, does not show it)
    python -m deskpilot.model_gateway.keys remove nvidia
    python -m deskpilot.model_gateway.keys models nvidia    (lists the models your key can see)
    python -m deskpilot.model_gateway.keys probe nvidia MODEL
"""

import argparse
import getpass
import json
import sys
from datetime import UTC, datetime
from typing import Any

import keyring

from .gateway import ProviderError
from .providers import LOCAL, PROVIDERS, Own, make

SERVICE = "DeskPilot"


class NoSafeStore(ProviderError):
    def __init__(self) -> None:
        super().__init__("NO_SAFE_STORE")


def store():
    """Only Credential Manager. Never a plain file, whatever else is installed."""
    if sys.platform != "win32":
        raise NoSafeStore  # keys can only be saved on Windows
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


def account(provider: str, services: dict[str, Any]) -> str:
    """The name a key is saved under. For a service of the user's own it holds the address."""
    if provider in PROVIDERS:
        return provider
    return Own(provider, services[provider]["address"], read).account


def read(account: str) -> str:
    key = store().get_password(SERVICE, account)
    if not key:
        raise ProviderError("NO_KEY")
    return key


def is_key(key: str, account: str) -> bool:
    """Services of the user's own can have short keys. Credential Manager ends at 1,280."""
    return key.isascii() and key.isprintable() and " " not in key \
        and (20 if account in PROVIDERS else 1) <= len(key) <= 1200


def ask(account: str) -> str:
    """The person types the key. The answer is SAVED, EMPTY or NOT_A_KEY, never the key."""
    if not sys.stdin.isatty():
        sys.exit("Type the key yourself in a terminal. It is not accepted another way.")
    key = getpass.getpass(f"{account} key (not shown): ").strip()
    if not key:
        return "EMPTY"
    if not is_key(key, account):
        return "NOT_A_KEY"
    store().set_password(SERVICE, account, key)
    return "SAVED"


def main() -> None:
    from ..__main__ import home, settings
    services = settings(home()).get("services", {})
    p = argparse.ArgumentParser(description="Keys of the AI services that DeskPilot uses")
    p.add_argument("command", choices=("set", "remove", "models", "probe"))
    p.add_argument("service", choices=[*PROVIDERS, *LOCAL, *services])
    p.add_argument("model", nargs="?")
    a = p.parse_args()
    if a.command in ("set", "remove") and a.service in LOCAL:
        sys.exit("A model on this computer needs no key.")
    try:
        if a.command == "set":
            if ask(account(a.service, services)) != "SAVED":
                sys.exit("That does not look like a key. Nothing was saved.")
            print("Saved in Windows Credential Manager.")
        elif a.command == "remove":
            store().delete_password(SERVICE, account(a.service, services))
            print("Removed.")
        else:
            provider = make(a.service, read, services)
            if a.command == "models":
                print("\n".join(provider.models()))
            elif not a.model:
                sys.exit("Name the model to test.")
            else:
                print(json.dumps({"provider": a.service, "model": a.model,
                                  "tested_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                  **provider.probe(a.model)}, indent=1))
    except (NoSafeStore, keyring.errors.KeyringError) as exc:
        sys.exit(f"Could not use the key store: {type(exc).__name__}")
    except ProviderError as exc:
        sys.exit(f"The service could not be used: {exc.kind}")


if __name__ == "__main__":
    main()
