"""GitHub only: move the repository's secrets into this machine's Credential Manager.

A secret pasted with text around it, such as `NAME = "key"`, still works. GitHub hides only the
secret as it was pasted, so the key itself is registered to be hidden before anything uses it.
"""

import os
import re

from deskpilot.model_gateway import keys

for provider, name, form in (("nvidia", "NVIDIA_API_KEY", r"nvapi-[A-Za-z0-9_-]{20,}"),
                             ("gemini", "GEMINI_API_KEY", r"[A-Za-z0-9_.-]{30,}")):
    found = set(re.findall(form, os.environ.get(name, "")))
    if len(found) != 1 and provider == "nvidia":  # the form only, never the text
        after = re.findall(r"nvapi-([A-Za-z0-9_-]*)(.?)", os.environ.get(name, ""), re.S)
        print("different keys:", len(found), "total characters:", len(os.environ.get(name, "")),
              "lines:", os.environ.get(name, "").count("\n") + 1,
              "characters after each nvapi-:", [len(a) for a, _ in after])
    if len(found) == 1:
        key = found.pop()
        print(f"::add-mask::{key}", flush=True)
        keys.store().set_password(keys.SERVICE, provider, key)
    print(provider, "saved" if keys.store().get_password(keys.SERVICE, provider) else "not saved")
