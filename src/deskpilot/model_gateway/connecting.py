"""Choosing the AI model in the panel. The panel has a channel of its own to this process, so a key
that the person types passes neither the core nor the agent. The agent's channel has none of this.

An answer never holds a key, and never the words of a service."""

import time
from typing import Any

import keyring

from ..core.privacy.detectors import scan
from . import keys
from .addresses import BadAddress, name_for, split
from .gateway import Gateway, ProviderError
from .picking import LONG_ENOUGH, TRIES, fitting
from .providers import LOCAL, PROVIDERS, HttpProvider, make


class Connecting:
    def __init__(self, gateway: Gateway, services: dict[str, Any]):
        self.gateway, self.services = gateway, dict(services)

    def calls(self) -> dict[str, Any]:
        return {"connect.services": self.known, "connect.models": self.models,
                "connect.use": self.use}

    def known(self) -> list[dict[str, Any]]:
        return [{"name": n, "title": p.title, "page": p.page, "key": self._saved(n),
                 "hears": bool(p.hears), "speaks": list(p.voices)}
                for n, p in PROVIDERS.items()] \
            + [{"name": n, "title": p.title, "page": "", "key": None,
                              "hears": False, "speaks": []} for n, p in LOCAL.items()] \
            + [{"name": n, "title": s["address"], "page": "", "key": self._saved(
                keys.account(n, self.services)), "hears": True, "speaks": []}
                for n, s in self.services.items()]

    @staticmethod
    def _saved(account: str) -> bool:
        try:
            return bool(keys.read(account))
        except (ProviderError, keyring.errors.KeyringError):
            return False

    def provider(self, service: str, address: str | None, key: str | None
                  ) -> tuple[str, dict[str, Any], HttpProvider, str | None]:
        """`key`: a new one, which is used from memory until the model has answered."""
        services = self.services
        if address:
            split(address)
            service = name_for(address)
            services = services | {service: {"address": address.strip()}}
        if service not in PROVIDERS and service not in LOCAL and service not in services:
            raise BadAddress
        key = (key or "").strip()
        if key and service not in LOCAL:
            account = keys.account(service, services)
            if not keys.is_key(key, account):
                raise ProviderError("NOT_A_KEY")
            return service, services, make(service, lambda _: key, services), account
        return service, services, make(service, keys.read, services), None

    def attempt(self, what, *args: Any) -> dict[str, Any]:
        try:
            return what(*args)
        except BadAddress:
            return {"refused": "BAD_ADDRESS"}
        except ProviderError as exc:
            return {"refused": exc.kind}
        except keyring.errors.KeyringError:
            return {"refused": "NO_SAFE_STORE"}

    def models(self, service: str, address: str | None = None, key: str | None = None
               ) -> dict[str, Any]:
        def what():
            provider = self.provider(service, address, key)[2]
            if provider.hosted and self.gateway.local_only:
                raise ProviderError("LOCAL_ONLY")
            found = provider.models()
            fits, first = fitting(service, found)
            return {"models": found, "fits": fits, "best": fits[0] if first else None}
        return self.attempt(what)

    @staticmethod
    def first_that_works(provider: HttpProvider, tries: list[str]) -> tuple[str, dict[str, Any]]:
        """Only fixed, invented text is sent. A model that is not open to this key, has no requests
        left or does not answer is passed over. One that answers in another form is the last
        resort, but not one that refuses to take a task."""
        answered, why, begun = None, "NO_MODEL_NAME", time.monotonic()
        for i, name in enumerate(tries):
            if i and time.monotonic() - begun > LONG_ENOUGH:
                break
            found = provider.probe(name)
            if found["text"] and found["structured"]:
                return name, found
            if found["text"] and found.get("error") not in ("REJECTED", "KEY_REFUSED", "NO_CREDIT"):
                answered = answered or (name, found)
            elif i == 0:
                why = found.get("error", "BAD_OUTPUT")
        if not answered:
            raise ProviderError(why)
        return answered

    def use(self, service: str, model: str, address: str | None = None, key: str | None = None
            ) -> dict[str, Any]:
        """Nothing is changed unless the model answers. The key is saved only then. Without a
        name DeskPilot chooses: a suggested model that answers in the form it needs."""
        def what():
            name, services, provider, account = self.provider(service, address, key)
            wanted = model.strip()
            if provider.hosted and self.gateway.local_only:
                raise ProviderError("LOCAL_ONLY")
            if len(wanted) > 200 or any(h.kind == "API_KEY" for h in scan(wanted)):
                raise ProviderError("NO_MODEL_NAME")
            if wanted:
                tries = [wanted]
            else:
                fits, first = fitting(service, provider.models())
                tries = fits[:min(first, TRIES)]
            wanted, found = self.first_that_works(provider, tries)
            if account:
                keys.store().set_password(keys.SERVICE, account, key.strip())
            self.services = services
            self.gateway.providers[name] = make(name, keys.read, services)
            self.gateway.providers[name].learned_from(provider)
            self.gateway.allowed.add(name)
            self.gateway.chosen = wanted
            return {"service": name, "model": wanted, "fits": found["structured"],
                    **({"why": found["error"]} if "error" in found else {})}
        return self.attempt(what)
