"""Provider keys in Windows Credential Manager, and a small command to manage them.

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

import keyring

from .gateway import ProviderError
from .providers import PROVIDERS

SERVICE = "DeskPilot"


class NoSafeStore(Exception):
    pass


def store():
    """Only Credential Manager. Never a plain file, whatever else is installed."""
    if sys.platform != "win32":
        raise NoSafeStore("keys can only be saved on Windows")
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


def read(provider: str) -> str:
    key = store().get_password(SERVICE, provider)
    if not key:
        raise ProviderError("NO_KEY")
    return key


def ask(provider: str) -> str:
    """The person types the key. The answer is SAVED, EMPTY or NOT_A_KEY, never the key."""
    if not sys.stdin.isatty():
        sys.exit("Type the key yourself in a terminal. It is not accepted another way.")
    key = getpass.getpass(f"{provider} key (not shown): ").strip()
    if not key:
        return "EMPTY"
    if not key.isascii() or not 20 <= len(key) <= 400 or any(c.isspace() for c in key):
        return "NOT_A_KEY"
    store().set_password(SERVICE, provider, key)
    return "SAVED"


def main() -> None:
    p = argparse.ArgumentParser(description="DeskPilot provider keys")
    p.add_argument("command", choices=("set", "remove", "models", "probe"))
    p.add_argument("provider", choices=sorted(PROVIDERS))
    p.add_argument("model", nargs="?")
    a = p.parse_args()
    try:
        if a.command == "set":
            if ask(a.provider) != "SAVED":
                sys.exit("That does not look like a key. Nothing was saved.")
            print("Saved in Windows Credential Manager.")
        elif a.command == "remove":
            store().delete_password(SERVICE, a.provider)
            print("Removed.")
        else:
            provider = PROVIDERS[a.provider](lambda: read(a.provider))
            if a.command == "models":
                print("\n".join(provider.models()))
            elif not a.model:
                sys.exit("Name the model to test.")
            else:
                print(json.dumps({"provider": a.provider, "model": a.model,
                                  "tested_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                  **provider.probe(a.model)}, indent=1))
    except ProviderError as exc:
        sys.exit(f"The provider call failed: {exc.kind}")
    except (NoSafeStore, keyring.errors.KeyringError) as exc:
        sys.exit(f"Could not use the key store: {type(exc).__name__}")


if __name__ == "__main__":
    main()
