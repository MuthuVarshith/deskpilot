"""GitHub only: move the repository's secrets into this machine's Credential Manager.

A secret pasted with text around it, or with several keys, still works: the first key is used and
the others are not. GitHub hides only the secret as it was pasted, so every key in it is
registered to be hidden before anything uses one.
"""

import os
import re

from deskpilot.model_gateway import keys

for provider, name, form in (("nvidia", "NVIDIA_API_KEY", r"nvapi-[A-Za-z0-9_-]{20,}"),
                             ("gemini", "GEMINI_API_KEY", r"[A-Za-z0-9_.-]{30,}")):
    found = re.findall(form, os.environ.get(name, ""))
    for key in found:
        print(f"::add-mask::{key}", flush=True)
    if found:
        keys.store().set_password(keys.SERVICE, provider, found[0])
    print(provider, f"saved the first of {len(found)}" if found else "not saved")
