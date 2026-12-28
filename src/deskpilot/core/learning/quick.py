"""Exact commands that need no model. Rules: docs/SYSTEM_ARCHITECTURE.md, section 9.

The whole request must be one of these sentences. A wrong yes would do the wrong thing, a wrong no
only asks the model. The steps made here are ordinary proposals and pass the same gateway.
"""

import re
import unicodedata
from functools import cache
from typing import Any

from ..privacy.detectors import has_secret
from .saved import QUOTED

# What the core may start by name and address by name. The first program is the one to start.
PROGRAMS = {
    "notepad": ["notepad.exe"], "explorer": ["explorer.exe"],
    "calculator": ["calc.exe", "win32calc.exe", "calculatorapp.exe"],
    "chrome": ["chrome.exe"], "edge": ["msedge.exe"], "firefox": ["firefox.exe"],
    "word": ["winword.exe"], "excel": ["excel.exe"], "powerpoint": ["powerpnt.exe"],
    "paint": ["mspaint.exe"],
}
DESKTOP = ("notepad", "calculator", "explorer")    # opened by desktop.open, if registered
SITES = {                                          # the address, and what its title holds
    "youtube": ("https://www.youtube.com/", "YouTube"),
    "gmail": ("https://mail.google.com/", "Gmail"),
    "google": ("https://www.google.com/", "Google"),
    "google maps": ("https://www.google.com/maps", "Google Maps"),
    "wikipedia": ("https://www.wikipedia.org/", "Wikipedia"),
    "github": ("https://github.com/", "GitHub"),
    "whatsapp": ("https://web.whatsapp.com/", "WhatsApp"),
}
NAMES = {                                         # the third to fifth: what the speech model wrote for it
    "notepad": "notepad|note pad|notebad|notebared|notecad|notyard|नोटपैड|नोट पैड|నోట్‌ప్యాడ్|నోట్ ప్యాడ్|ನೋಟ್‌ಪ್ಯಾಡ್|ನೋಟ್ ಪ್ಯಾಡ್",
    "calculator": "calculator|कैलकुलेटर|కాలిక్యులేటర్|క్యాలిక్యులేటర్|ಕ್ಯಾಲ್ಕುಲೇಟರ್",
    "explorer": "file explorer|explorer|फाइल एक्सप्लोरर|ఫైల్ ఎక్స్‌ప్లోరర్|ಫೈಲ್ ಎಕ್ಸ್‌ಪ್ಲೋರರ್",
    "chrome": "chrome|google chrome|क्रोम|गूगल क्रोम|క్రోమ్|గూగుల్ క్రోమ్|ಕ್ರೋಮ್|ಗೂಗಲ್ ಕ್ರೋಮ್",
    "edge": "edge|microsoft edge|एज|ఎడ్జ్|ಎಡ್ಜ್",
    "firefox": "firefox|फायरफॉक्स|ఫైర్‌ఫాక్స్|ಫೈರ್‌ಫಾಕ್ಸ್",
    "word": "word|microsoft word|वर्ड|వర్డ్|ವರ್ಡ್",
    "excel": "excel|microsoft excel|एक्सेल|ఎక్సెల్|ಎಕ್ಸೆಲ್",
    "powerpoint": "powerpoint|power point|पावरपॉइंट|పవర్‌పాయింట్|ಪವರ್‌ಪಾಯಿಂಟ್",
    "paint": "paint|पेंट|పెయింట్|ಪೇಂಟ್",
    "youtube": "youtube|you tube|यूट्यूब|యూట్యూబ్|ಯೂಟ್ಯೂಬ್",
    "gmail": "gmail|g mail|जीमेल|జీమెయిల్|ಜಿಮೇಲ್",
    "google": "google|गूगल|గూగుల్|ಗೂಗಲ್",
    "google maps": "google maps|गूगल मैप्स|గూగుల్ మ్యాప్స్|ಗೂಗಲ್ ಮ್ಯಾಪ್ಸ್",
    "wikipedia": "wikipedia|विकिपीडिया|వికీపీడియా|ವಿಕಿಪೀಡಿಯ",
    "github": "github|git hub|गिटहब|గిట్‌హబ్|ಗಿಟ್‌ಹಬ್",
    "whatsapp": "whatsapp web|व्हाट्सएप वेब|వాట్సాప్ వెబ్|ವಾಟ್ಸಾಪ್ ವೆಬ್",
}
WRITES = "notepad"                                 # the only one with one field for text
TEXT = "\ue000"                                    # stands for the quoted text

# Hindi, Telugu and Kannada put the verb last. APP is one of the names above.
DO_HI = "करो|कर दो|करें|कीजिए|karo|kar do"
DO_TE = "చేయి|చెయ్యి|చేయండి|చెయ్యండి"
DO_KN = "ಮಾಡು|ಮಾಡಿ"
KO = "(?: को| ko)?"                                # the object marker, in one word or two
NI = " ?(?:ని|ను)?"
ANNU = " ?(?:ಅನ್ನು|ನ್ನು)?"
OPEN = (
    "(?:open|launch|start)(?: up)?(?: the| a| my)? APP(?: app)?",
    f"APP{KO} (?:खोलो|खोलें|खोलिए|खोल दो|ओपन (?:{DO_HI})|kholo|khol do|open (?:{DO_HI}))",
    f"APP{NI} (?:తెరువు|తెరవండి|తెరవు|ఓపెన్ (?:{DO_TE}))",
    f"APP{ANNU} (?:ತೆರೆ|ತೆರೆಯಿರಿ|ಓಪನ್ (?:{DO_KN}))",
)
WRITE = (
    f"open(?: the)? APP(?:,? and(?: then)?|,? then|,) (?:write|type) {TEXT}",
    f"(?:write|type) {TEXT} (?:in|into)(?: the)? APP",
    f"APP{KO} (?:खोलो और|खोलकर|खोल कर) {TEXT} (?:लिखो|लिखें|लिखिए|लिख दो)",
    f"APP{NI} (?:తెరిచి|ఓపెన్ చేసి) {TEXT} (?:అని )?(?:రాయి|రాయండి|టైప్ (?:{DO_TE}))",
    f"APP{ANNU} (?:ತೆರೆದು|ಓಪನ್ ಮಾಡಿ) {TEXT} (?:ಎಂದು |ಅಂತ )?(?:ಬರೆ|ಬರೆಯಿರಿ|ಟೈಪ್ (?:{DO_KN}))",
)
WAY = {"down": ("down", "नीचे|neeche|niche|डाउन", "కిందకి|కిందికి|కిందకు|క్రిందికి|డౌన్", "ಕೆಳಗೆ|ಕೆಳಕ್ಕೆ|ಡೌನ್"),
       "up": ("up", "ऊपर|upar|अप", "పైకి|అప్", "ಮೇಲೆ|ಮೇಲಕ್ಕೆ|ಅಪ್")}
LITTLE = "a little|a bit|slightly"
WINDOW = {                                         # English, Hindi, Telugu, Kannada
    "minimize": ("minimi[sz]e", "मिनिमाइज", "మినిమైజ్", "ಮಿನಿಮೈಜ್"),
    "maximize": ("maximi[sz]e", "मैक्सिमाइज", "మాక్సిమైజ్|మ్యాక్సిమైజ్", "ಮ್ಯಾಕ್ಸಿಮೈಜ್"),
    "restore": ("restore", "रिस्टोर", "రీస్టోర్", "ರಿಸ್ಟೋರ್"),
}
HERE = ("(?:this|the|the current) window", "(?:यह |इस )?विंडो", "(?:ఈ )?విండో", "(?:ಈ )?ವಿಂಡೋ")
SIDE = {"left": ("left", "बाएं|बायीं ओर", "ఎడమవైపు|ఎడమ వైపు|ఎడమవైపుకు", "ಎಡಕ್ಕೆ|ಎಡಗಡೆ"),
        "right": ("right", "दाएं|दायीं ओर", "కుడివైపు|కుడి వైపు|కుడివైపుకు", "ಬಲಕ್ಕೆ|ಬಲಗಡೆ")}
TABS = {
    "new": ("(?:open )?(?:a )?new tab", "(?:नया टैब|naya tab) (?:खोलो|खोलें|खोल दो|kholo)",
            f"కొత్త ట్యాబ్{NI} (?:తెరువు|తెరవండి|ఓపెన్ (?:{DO_TE}))",
            f"ಹೊಸ ಟ್ಯಾಬ್{ANNU} (?:ತೆರೆ|ತೆರೆಯಿರಿ|ಓಪನ್ (?:{DO_KN}))"),
    "next": ("(?:go to (?:the )?|switch to (?:the )?)?next tab", "अगला टैब", "తర్వాతి ట్యాబ్", "ಮುಂದಿನ ಟ್ಯಾಬ್"),
    "previous": ("(?:go to (?:the )?|switch to (?:the )?)?previous tab", "पिछला टैब",
                 "మునుపటి ట్యాబ్", "ಹಿಂದಿನ ಟ್ಯಾಬ್"),
}
SUM = re.compile(r"(?:what is|what's|calculate|work out) (\d{1,6}) ?"
                 r"(\+|-|\*|x|×|/|÷|plus|minus|times|divided by) ?(\d{1,6})")
SIGNS = {"plus": "+", "minus": "-", "times": "*", "x": "*", "×": "*", "÷": "/", "divided by": "/"}


def tidy(line: str) -> str:
    """Joiners are not heard and often not typed, and the Hindi dot below is often left out."""
    line = unicodedata.normalize("NFC", unicodedata.normalize("NFD", line).replace("\u093c", ""))
    return re.sub("[\u200b-\u200d]", "", line)


def one_form(line: str) -> str:
    """The sentence without what does not count. Only the rest is compared, and as a whole. Two
    lines are never one command: the second one may have been said later."""
    if "\n" in line.strip():
        return ""
    line = re.sub(r"\s+", " ", tidy(line).casefold()).strip().rstrip(".!?।").rstrip()
    return re.sub(r"(?:,? (?:please|now|for me))+$", "", re.sub(
        r"^(?:(?:hey|hi|ok|okay),? (?:deskpilot,? )?|deskpilot,? |just |please,? |(?:can|could) you )+",
        "", line))


@cache
def known(form: str, name: str = "") -> re.Pattern:
    return re.compile(tidy(form).replace("APP", f"(?:{tidy(NAMES.get(name, ''))})"))


def match(line: str, forms: tuple[str, ...], names: Any) -> str | None:
    return next((n for n in names if any(known(f, n).fullmatch(line) for f in forms)), None)


def opens(request: str, apps: list[str]) -> str | None:
    """The application, if opening it is all that was asked."""
    return match(one_form(request), OPEN, [a for a in DESKTOP if a in apps])


def way_of(line: str) -> tuple[str, bool] | None:
    for to, (en, hi, te, kn) in WAY.items():
        if m := known(f"scroll {en}(?: ({LITTLE}|(?:some )?more))?|"
                      f"(?:{hi}) (?:स्क्रॉल|scroll) (?:{DO_HI})|(?:स्क्रॉल|scroll) (?:{hi})(?: (?:{DO_HI}))?|"
                      f"(?:{te}) స్క్రోల్ (?:{DO_TE})|స్క్రోల్ (?:{te})(?: (?:{DO_TE}))?|"
                      f"(?:{kn}) ಸ್ಕ್ರೋಲ್ (?:{DO_KN})|ಸ್ಕ್ರೋಲ್ (?:{kn})(?: (?:{DO_KN}))?"
                      ).fullmatch(line):
            return to, m[1] is not None and re.fullmatch(LITTLE, m[1]) is not None
    return None


def window_of(line: str) -> tuple[str, str] | None:
    """What to do and with which application. "": the window in front."""
    def both(forms: str) -> str | None:
        here = [forms.replace("APP", f"(?:{h})") for h in HERE]
        if any(known(f).fullmatch(line) for f in here):
            return ""
        return match(line, (forms,), PROGRAMS)
    for do, (en, hi, te, kn) in WINDOW.items():
        if (app := both(f"(?:{en}) APP|APP{KO} (?:{hi}) (?:{DO_HI})|APP{NI} (?:{te}) (?:{DO_TE})|"
                        f"APP{ANNU} (?:{kn}) (?:{DO_KN})")) is not None:
            return do, app
    for do, (en, hi, te, kn) in SIDE.items():
        if (app := both(f"(?:put|move|snap) APP(?: to| on)?(?: the)? {en}(?: side)?|"
                        f"APP{KO} (?:{hi}) (?:करो|लगाओ|रखो)|APP{NI} (?:{te}) (?:పెట్టు|పెట్టండి)|"
                        f"APP{ANNU} (?:{kn}) (?:ಇಡು|ಇಡಿ)")) is not None:
            return do, app
    return None


def step(action: str, **args: Any) -> dict[str, Any]:
    return {"action": action, "arguments": args, "reason": "A command that needs no model",
            "expected_effect": {}}


def in_front(line: str) -> dict[str, Any] | None:
    """The commands of core/broker/front.py."""
    if found := way_of(line):
        return step("command.scroll", to=found[0], little=found[1])
    if found := window_of(line):
        return step("command.window", do=found[0], app=found[1])
    for do, forms in TABS.items():
        if any(known(f).fullmatch(line) for f in forms):
            return step("command.tab", do=do)
    if app := match(line, OPEN, [a for a in PROGRAMS if a not in DESKTOP]):
        return step("command.start", app=app)
    if site := match(line, OPEN, SITES):
        return step("command.site", site=site)
    return None


def a_sum(line: str) -> list[dict[str, Any]] | None:
    """Two whole numbers. A result with four digits is written in another way in each country, and
    one that stands in the sum already proves nothing. Those go to the model."""
    if (m := SUM.fullmatch(line)) is None:
        return None
    a, b, sign = int(m[1]), int(m[3]), SIGNS.get(m[2], m[2])
    if sign == "/" and (b == 0 or a % b):
        return None
    result = {"+": a + b, "-": a - b, "*": a * b, "/": a // b if b else 0}[sign]
    if not 0 <= result < 1000 or str(result) in str(a) + " " + str(b):
        return None
    return [step("desktop.open", app="calculator"),
            step("desktop.press", app="calculator", keys=[*str(a), sign, *str(b), "Enter"]),
            step("desktop.check", app="calculator", shows=[str(result)])]


def steps(request: str, apps: list[str]) -> list[dict[str, Any]] | None:
    """What to do for this request, or None: ask the model. `apps` are those of desktop.open;
    without any, DeskPilot has no mouse and keyboard here."""
    if len(request) > 2200 or TEXT in request or has_secret(request):
        return None
    line = one_form(request)
    if apps and (one := in_front(line)):
        return [one]
    if app := opens(request, apps):
        return [step("desktop.open", app=app)]
    if "calculator" in apps and (found := a_sum(line)):
        return found
    quoted = list(QUOTED.finditer(request))
    if len(quoted) != 1 or WRITES not in apps:
        return None
    said = next(g for g in quoted[0].groups() if g)
    line = one_form(request[:quoted[0].start()] + TEXT + request[quoted[0].end():])
    if not said.strip() or len(said) > 2000 or re.search(r"[\x00-\x1f]", said) \
            or match(line, WRITE, [WRITES]) is None:
        return None
    return [step("desktop.open", app=WRITES),
            step("desktop.type", app=WRITES, element="TEXT_FIELD", text=said),
            step("desktop.check", app=WRITES, shows=[said], unsaved_is_fine=True)]
