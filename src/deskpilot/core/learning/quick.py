"""A few exact commands that need no model. Rules: docs/SYSTEM_ARCHITECTURE.md, section 8.

The whole request must be one of these sentences. A wrong yes would do the wrong thing, a wrong no
only asks the model. The steps made here are ordinary proposals and pass the same gateway.
"""

import re
import unicodedata
from typing import Any

from ..privacy.detectors import has_secret
from .saved import QUOTED

NAMES = {
    "notepad": ("notepad", "note pad", "नोटपैड", "नोट पैड", "నోట్ప్యాడ్", "నోట్ ప్యాడ్", "నోట్‌ప్యాడ్",
                "ನೋಟ್ಪ್ಯಾಡ್", "ನೋಟ್ ಪ್ಯಾಡ್", "ನೋಟ್‌ಪ್ಯಾಡ್"),
    "calculator": ("calculator", "कैलकुलेटर", "కాలిక్యులేటర్", "క్యాలిక్యులేటర్", "ಕ್ಯಾಲ್ಕುಲೇಟರ್"),
    "explorer": ("file explorer", "explorer", "फाइल एक्सप्लोरर", "फ़ाइल एक्सप्लोरर",
                 "ఫైల్ ఎక్స్‌ప్లోరర్", "ಫೈಲ್ ಎಕ್ಸ್‌ಪ್ಲೋರರ್"),
}
WRITES = "notepad"                                 # the only one with one field for text
TEXT = "\ue000"                                    # stands for the quoted text
OPEN = (
    r"(?:open|launch|start)(?: up)?(?: the)? APP(?: app)?",
    r"APP(?: को)? (?:खोलो|खोलें|खोलिए|खोल दो|ओपन करो|kholo|khol do|open karo)",
    r"APP ?(?:ని|ను)? (?:తెరువు|తెరవండి|తెరవు|ఓపెన్ చేయి|ఓపెన్ చెయ్యి|ఓపెన్ చేయండి)",
    r"APP ?(?:ಅನ್ನು)? (?:ತೆರೆ|ತೆರೆಯಿರಿ|ಓಪನ್ ಮಾಡು|ಓಪನ್ ಮಾಡಿ)",
)
WRITE = (
    rf"open(?: the)? APP(?:,? and(?: then)?|,? then|,) (?:write|type) {TEXT}",
    rf"(?:write|type) {TEXT} (?:in|into)(?: the)? APP",
    rf"APP(?: को)? (?:खोलो और|खोलकर|खोल कर) {TEXT} (?:लिखो|लिखें|लिखिए|लिख दो)",
    rf"APP ?(?:ని|ను)? (?:తెరిచి|ఓపెన్ చేసి) {TEXT} (?:అని )?(?:రాయి|రాయండి|టైప్ చేయి|టైప్ చేయండి)",
    rf"APP ?(?:ಅನ್ನು)? (?:ತೆರೆದು|ಓಪನ್ ಮಾಡಿ) {TEXT} (?:ಎಂದು |ಅಂತ )?(?:ಬರೆ|ಬರೆಯಿರಿ|ಟೈಪ್ ಮಾಡು|ಟೈಪ್ ಮಾಡಿ)",
)


def one_form(line: str) -> str:
    """Joiners are not heard and often not typed, so they do not count outside the quotes."""
    line = re.sub("[\u200b-\u200d]", "", unicodedata.normalize("NFC", line)).casefold()
    line = re.sub(r"\s+", " ", line).strip().rstrip(".!?।").rstrip()
    return re.sub(r",? please$", "", re.sub(r"^(?:please,? |(?:can|could) you )+", "", line))


def match(line: str, forms: tuple[str, ...], apps: list[str]) -> str | None:
    for app in apps:
        names = "|".join(re.escape(one_form(n)) for n in NAMES.get(app, ()))
        if names and any(re.fullmatch(one_form_of(f).replace("APP", f"(?:{names})"), line)
                         for f in forms):
            return app
    return None


def one_form_of(form: str) -> str:
    return re.sub("[\u200b-\u200d]", "", unicodedata.normalize("NFC", form))


def opens(request: str, apps: list[str]) -> str | None:
    """The application, if opening it is all that was asked."""
    return match(one_form(request), OPEN, apps)


def steps(request: str, apps: list[str]) -> list[dict[str, Any]] | None:
    """What to do for this request, or None: ask the model."""
    def step(name: str, app: str, **args: Any) -> dict[str, Any]:
        return {"action": f"desktop.{name}", "arguments": {"app": app, **args},
                "reason": "A command that needs no model", "expected_effect": {}}
    if TEXT in request or has_secret(request):
        return None
    if app := opens(request, apps):
        return [step("open", app)]
    quoted = list(QUOTED.finditer(request))
    if len(quoted) != 1 or WRITES not in apps:
        return None
    said = next(g for g in quoted[0].groups() if g)
    line = one_form(request[:quoted[0].start()] + TEXT + request[quoted[0].end():])
    if not said.strip() or len(said) > 2000 or re.search(r"[\x00-\x1f]", said) \
            or match(line, WRITE, [WRITES]) is None:
        return None
    return [step("open", WRITES), step("type", WRITES, element="TEXT_FIELD", text=said),
            step("check", WRITES, shows=[said], unsaved_is_fine=True)]
