"""The spoken conversation: what the person said, and what DeskPilot says next.

It exists only between talk.on and talk.off, in memory. Rules: docs/SYSTEM_ARCHITECTURE.md,
section 8. A spoken word can start a task, add to it, stop it, agree to a plan and give a sign-in
code that a website asks for. It can never answer an approval or a payment.
"""

import re
import threading
import time
import unicodedata
import uuid
from typing import Any

from ..languages import ALL, language
from ..setup_voice import has_program
from .privacy.vault import PLACEHOLDER, Vault

PIECE = 160                                       # characters spoken at once, at most
SHORT = 20
LONGEST = 600                                     # characters of one answer or read-back
VOICES = ("supertonic/tts.json", "rasa/tokens.txt")   # the last file of each (setup_voice)
LINES, LINE = 6, 300                              # the talk that is remembered, and shown
SPEAK_LIMIT = 30.0                                # the first time, the voice is loaded too
AT_ONCE = ("ok", "done")                          # answers whose sound is kept ready
LONGEST_HEARD = 1000                              # characters of one sentence from a service
AT_ONCE_TAKES = 5.0                               # after this a model may have taken over
WISH_LIMIT = 60.0                                 # seconds to start what was read back

# What speech services write down when nobody spoke. It was learned from films and means nothing.
PHANTOMS = frozenset({"you", "bye", "thank you", "thanks for watching", "thank you for watching",
                      "please subscribe", "subtitles by the amara org community"})

# None of these sentences was checked by a native speaker yet (docs/PROGRESS.md).
SAY: dict[str, dict[str, str]] = {
    "en": {
        "hello": "Hello, I am listening.", "done": "Done.",
        "said": "You said: {}. I am starting.", "start": "Okay, I am starting.",
        "again": "I did not understand that well. Please say it again.",
        "ok": "Okay.", "dropped": "Okay, I will not start.",
        "screen": "Please answer that on the screen.",
        "code": "{} wants the sign-in code. Please say it, one digit at a time.",
        "is_it": "I heard: {}. Shall I use this code? Say yes or no.",
        "once_more": "Please say the code again, one digit at a time.",
        "needs": "I need your answer. Please look at the screen.",
        "stopped": "Stopped. To go on, press Clear Stop on the screen.",
        "COMPLETE": "Done. Every action was checked.",
        "PARTIAL": "Only a part of it is done.", "BLOCKED": "I could not do this.",
        "FAILED": "This did not work.",
        "UNCERTAIN": "I am not sure that it worked. Please check the application.",
        "answer": "Only an answer:", "pay": "Please check it and pay in the browser yourself.",
        "plan": "This is my plan:", "ask": "Shall I start? Say yes or no.",
        "late": "Your last words came too late. Please say them again.", "hidden": "hidden"},
    "hi": {
        "hello": "नमस्ते, मैं सुन रहा हूँ।", "done": "हो गया।",
        "said": "आपने कहा: {}। मैं शुरू कर रहा हूँ।", "start": "ठीक है, मैं शुरू कर रहा हूँ।",
        "again": "मुझे ठीक से समझ नहीं आया। कृपया फिर से कहिए।",
        "ok": "ठीक है।", "dropped": "ठीक है, मैं शुरू नहीं करूँगा।",
        "screen": "कृपया इसका जवाब स्क्रीन पर दीजिए।",
        "code": "{} साइन-इन कोड माँग रहा है। कृपया एक-एक अंक बोलिए।",
        "is_it": "मैंने सुना: {}। क्या यह कोड इस्तेमाल करूँ? हाँ या नहीं कहिए।",
        "once_more": "कृपया कोड फिर से, एक-एक अंक बोलिए।",
        "needs": "मुझे आपका जवाब चाहिए। कृपया स्क्रीन देखिए।",
        "stopped": "रोक दिया। आगे बढ़ने के लिए स्क्रीन पर Clear Stop दबाइए।",
        "COMPLETE": "काम पूरा हुआ। हर कदम जाँचा गया।",
        "PARTIAL": "काम का सिर्फ़ एक हिस्सा पूरा हुआ।", "BLOCKED": "मैं यह नहीं कर पाया।",
        "FAILED": "यह काम नहीं हुआ।",
        "UNCERTAIN": "मुझे पक्का नहीं पता कि काम हुआ या नहीं। कृपया ऐप में देखिए।",
        "answer": "यह सिर्फ़ जवाब है:", "pay": "कृपया ब्राउज़र में जाँचकर भुगतान खुद कीजिए।",
        "plan": "मेरी योजना यह है:", "ask": "क्या मैं शुरू करूँ? हाँ या नहीं कहिए।",
        "late": "आपकी आख़िरी बात देर से आई। कृपया फिर से कहिए।", "hidden": "छिपी जानकारी"},
    "te": {
        "hello": "నమస్కారం, నేను వింటున్నాను.", "done": "అయింది.",
        "said": "మీరు చెప్పింది: {}. మొదలు పెడుతున్నాను.", "start": "సరే, మొదలు పెడుతున్నాను.",
        "again": "నాకు సరిగ్గా అర్థం కాలేదు. దయచేసి మళ్లీ చెప్పండి.",
        "ok": "సరే.", "dropped": "సరే, మొదలు పెట్టను.",
        "screen": "దయచేసి దీనికి జవాబు స్క్రీన్ మీద ఇవ్వండి.",
        "code": "{} సైన్ ఇన్ కోడ్ అడుగుతోంది. దయచేసి ఒక్కో అంకె చెప్పండి.",
        "is_it": "నేను విన్నది: {}. ఈ కోడ్ వాడనా? అవును లేదా వద్దు అని చెప్పండి.",
        "once_more": "దయచేసి కోడ్‌ను మళ్లీ, ఒక్కో అంకెగా చెప్పండి.",
        "needs": "నాకు మీ జవాబు కావాలి. దయచేసి స్క్రీన్ చూడండి.",
        "stopped": "ఆపేశాను. కొనసాగించడానికి స్క్రీన్ మీద Clear Stop నొక్కండి.",
        "COMPLETE": "పని పూర్తయింది. ప్రతి దశను సరిచూశాను.",
        "PARTIAL": "పని కొంత మాత్రమే పూర్తయింది.", "BLOCKED": "ఈ పని చేయలేకపోయాను.",
        "FAILED": "ఈ పని జరగలేదు.",
        "UNCERTAIN": "పని జరిగిందో లేదో నాకు ఖచ్చితంగా తెలియదు. దయచేసి యాప్‌లో చూడండి.",
        "answer": "ఇది జవాబు మాత్రమే:", "pay": "దయచేసి బ్రౌజర్‌లో చూసి మీరే డబ్బు చెల్లించండి.",
        "plan": "ఇది నా ప్రణాళిక:", "ask": "మొదలు పెట్టనా? అవును లేదా వద్దు అని చెప్పండి.",
        "late": "మీ చివరి మాటలు ఆలస్యంగా వచ్చాయి. దయచేసి మళ్లీ చెప్పండి.",
        "hidden": "దాచిన సమాచారం"},
    "kn": {
        "hello": "ನಮಸ್ಕಾರ, ನಾನು ಕೇಳುತ್ತಿದ್ದೇನೆ.", "done": "ಆಯಿತು.",
        "said": "ನೀವು ಹೇಳಿದ್ದು: {}. ಶುರು ಮಾಡುತ್ತಿದ್ದೇನೆ.", "start": "ಸರಿ, ಶುರು ಮಾಡುತ್ತಿದ್ದೇನೆ.",
        "again": "ನನಗೆ ಸರಿಯಾಗಿ ಅರ್ಥವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಿ.",
        "ok": "ಸರಿ.", "dropped": "ಸರಿ, ಶುರು ಮಾಡುವುದಿಲ್ಲ.",
        "screen": "ದಯವಿಟ್ಟು ಇದಕ್ಕೆ ಉತ್ತರವನ್ನು ಸ್ಕ್ರೀನ್ ಮೇಲೆ ಕೊಡಿ.",
        "code": "{} ಸೈನ್ ಇನ್ ಕೋಡ್ ಕೇಳುತ್ತಿದೆ. ದಯವಿಟ್ಟು ಒಂದೊಂದೇ ಅಂಕಿ ಹೇಳಿ.",
        "is_it": "ನಾನು ಕೇಳಿದ್ದು: {}. ಈ ಕೋಡ್ ಬಳಸಲೇ? ಹೌದು ಅಥವಾ ಬೇಡ ಎಂದು ಹೇಳಿ.",
        "once_more": "ದಯವಿಟ್ಟು ಕೋಡ್ ಅನ್ನು ಮತ್ತೆ, ಒಂದೊಂದೇ ಅಂಕಿಯಾಗಿ ಹೇಳಿ.",
        "needs": "ನನಗೆ ನಿಮ್ಮ ಉತ್ತರ ಬೇಕು. ದಯವಿಟ್ಟು ಸ್ಕ್ರೀನ್ ನೋಡಿ.",
        "stopped": "ನಿಲ್ಲಿಸಿದ್ದೇನೆ. ಮುಂದುವರಿಸಲು ಸ್ಕ್ರೀನ್ ಮೇಲೆ Clear Stop ಒತ್ತಿ.",
        "COMPLETE": "ಕೆಲಸ ಮುಗಿದಿದೆ. ಪ್ರತಿ ಹಂತವನ್ನೂ ಪರಿಶೀಲಿಸಿದ್ದೇನೆ.",
        "PARTIAL": "ಕೆಲಸ ಸ್ವಲ್ಪ ಮಾತ್ರ ಮುಗಿದಿದೆ.", "BLOCKED": "ಈ ಕೆಲಸ ಮಾಡಲು ಆಗಲಿಲ್ಲ.",
        "FAILED": "ಈ ಕೆಲಸ ಆಗಲಿಲ್ಲ.",
        "UNCERTAIN": "ಕೆಲಸ ಆಯಿತೋ ಇಲ್ಲವೋ ನನಗೆ ಖಚಿತವಿಲ್ಲ. ದಯವಿಟ್ಟು ಆ್ಯಪ್‌ನಲ್ಲಿ ನೋಡಿ.",
        "answer": "ಇದು ಉತ್ತರ ಮಾತ್ರ:", "pay": "ದಯವಿಟ್ಟು ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಪರಿಶೀಲಿಸಿ ನೀವೇ ಹಣ ಪಾವತಿಸಿ.",
        "plan": "ಇದು ನನ್ನ ಯೋಜನೆ:", "ask": "ಶುರು ಮಾಡಲೇ? ಹೌದು ಅಥವಾ ಬೇಡ ಎಂದು ಹೇಳಿ.",
        "late": "ನಿಮ್ಮ ಕೊನೆಯ ಮಾತುಗಳು ತಡವಾಗಿ ಬಂದವು. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಿ.",
        "hidden": "ಮರೆಮಾಡಿದ ಮಾಹಿತಿ"},
}

def fixed(lang: str) -> dict[str, str]:
    """English, where nobody has written these sentences yet. The rest is still said in `lang`."""
    return SAY.get(lang, SAY["en"])


# Only when they are all that was said: "do not stop at the first one" stops nothing.
WORDS = {
    "STOP": """stop|stop it|stop now|stop please|please stop|stop that|halt
        |रुको|रुक जाओ|रुकिए|रोको|रोक दो|बंद करो|स्टॉप
        |ఆపు|ఆపండి|ఆపేయ్|ఆపేయండి|ఆగు|ఆగండి|స్టాప్
        |ನಿಲ್ಲಿಸು|ನಿಲ್ಲಿಸಿ|ನಿಲ್ಲು|ನಿಲ್ಲಿ|ಸ್ಟಾಪ್
        |நிறுத்து|நிறுத்துங்கள்|நில்|நில்லுங்கள்|ஸ்டாப்
        |നിർത്തൂ|നിർത്തുക|നിർത്ത്|നിൽക്കൂ|സ്റ്റോപ്പ്
        |थांब|थांबा|थांबवा|बंद करा
        |থামো|থামুন|থাম|বন্ধ করো|বন্ধ করুন|স্টপ
        |રોકો|અટકો|થોભો|બંધ કરો|સ્ટોપ
        |ਰੁਕੋ|ਰੋਕੋ|ਰੁਕ ਜਾਓ|ਬੰਦ ਕਰੋ|ਸਟਾਪ
        |ରୁହ|ରୁହନ୍ତୁ|ବନ୍ଦ କର|ବନ୍ଦ କରନ୍ତୁ|ଷ୍ଟପ୍
        |ৰখাওক|ৰ'ব|বন্ধ কৰক|বন্ধ কৰা
        |रोक|रोक्नुहोस्|बन्द गर|बन्द गर्नुहोस्""",
    "NO": """no|nope|no no|wrong|that is wrong|that's wrong|cancel|cancel it|don't|do not
        |do not start|don't start|not that
        |नहीं|नही|मत करो|गलत|ग़लत|ना|रद्द करो|नो
        |వద్దు|కాదు|తప్పు|లేదు|రద్దు చేయి|నో
        |ಬೇಡ|ಅಲ್ಲ|ಇಲ್ಲ|ತಪ್ಪು|ರದ್ದು ಮಾಡು|ನೋ
        |வேண்டாம்|இல்லை|தவறு
        |വേണ്ട|അല്ല|ഇല്ല|തെറ്റ്
        |नको|नाही|चूक|चुकीचे
        |না|ভুল|দরকার নেই
        |ના|નહીં|ખોટું
        |ਨਹੀਂ|ਨਾ|ਗਲਤ
        |ନା|ନାହିଁ|ଭୁଲ
        |নহয়|নালাগে|ভুল
        |होइन|पर्दैन|गलत""",
    "YES": """yes|yes please|yeah|yep|ok|okay|start|yes start|go ahead|do it
        |हाँ|हां|हा|जी हाँ|जी हां|ठीक है|शुरू करो|यस|ओके
        |అవును|సరే|మొదలు పెట్టు|మొదలుపెట్టు|ఎస్|ఓకే
        |ಹೌದು|ಸರಿ|ಶುರು ಮಾಡು|ಯೆಸ್|ಓಕೆ
        |ஆமாம்|ஆம்|சரி|தொடங்கு
        |അതെ|ശരി|തുടങ്ങൂ
        |हो|होय|ठीक आहे|सुरू करा
        |হ্যাঁ|ঠিক আছে|শুরু করো|শুরু করুন
        |હા|બરાબર|શરૂ કરો
        |ਹਾਂ|ਠੀਕ ਹੈ|ਸ਼ੁਰੂ ਕਰੋ
        |ହଁ|ଠିକ ଅଛି|ଆରମ୍ଭ କର
        |হয়|ঠিক আছে|আৰম্ভ কৰক
        |हजुर|हुन्छ|ठीक छ|सुरु गर""",
}


def plain(text: str) -> str:
    """Small letters, without punctuation, joiners and repeats, for comparing whole answers."""
    t = unicodedata.normalize("NFC", text).casefold().replace("’", "'")
    words = "".join(c if c.isalnum() or c == "'" or unicodedata.category(c)[0] == "M" else
                    "" if c in "\u200b\u200c\u200d" else " " for c in t).split()
    words = [w for w in words if w != "deskpilot"]
    return " ".join(w for i, w in enumerate(words) if i == 0 or w != words[i - 1])


# A sign-in code is said digit by digit. Whole numbers ("forty eight") are asked for again.
DIGITS = [set(x.split()) for x in (
    "0 zero oh शून्य ज़ीरो जीरो సున్నా సున్న జీరో ಸೊನ್ನೆ ಶೂನ್ಯ ಜೀರೋ",
    "1 one एक वन ఒకటి వన్ ಒಂದು ವನ್", "2 two दो टू రెండు టూ ಎರಡು ಟೂ",
    "3 three तीन थ्री మూడు త్రీ ಮೂರು ತ್ರೀ", "4 four चार फोर నాలుగు ఫోర్ ನಾಲ್ಕು ಫೋರ್",
    "5 five पाँच पांच फाइव ఐదు ఫైవ్ ಐದು ಫೈವ್", "6 six छह छः छे सिक्स ఆరు సిక్స్ ಆರು ಸಿಕ್ಸ್",
    "7 seven सात सेवन ఏడు సెవెన్ ಏಳು ಸೆವೆನ್", "8 eight आठ एट ఎనిమిది ఎయిట్ ಎಂಟು ಏಟ್",
    "9 nine नौ नाइन తొమ్మిది నైన్ ಒಂಬತ್ತು ನೈನ್")]
TIMES = {"double": 2, "डबल": 2, "డబుల్": 2, "ಡಬಲ್": 2, "triple": 3, "ट्रिपल": 3, "ట్రిపుల్": 3,
         "ಟ್ರಿಪಲ್": 3}
AROUND = set("""the code is it's my otp o t p sign in number
    कोड है ओटीपी मेरा కోడ్ ఓటీపీ నా ಕೋಡ್ ಒಟಿಪಿ ನನ್ನ""".split())


def spoken_code(text: str) -> str | None:
    """The digits, or None when anything in the sentence is not clearly one."""
    known = {unicodedata.normalize("NFC", w): str(n) for n, ws in enumerate(DIGITS) for w in ws}
    out, times = "", 1
    clean = "".join(" " if unicodedata.category(c)[0] in "PZ" and c != "'" else c
                    for c in unicodedata.normalize("NFC", text).casefold())
    for w in clean.split():
        if w in TIMES:
            times = TIMES[w]
            continue
        if w.isdecimal():
            digits = "".join(str(unicodedata.decimal(c)) for c in w)
        elif w in known:
            digits = known[w]
        elif w in AROUND and not out:
            continue
        else:
            return None
        out, times = out + digits * times, 1
    return out if 3 <= len(out) <= 12 and times == 1 else None


MEANS = {plain(w): what for what, line in WORDS.items() for w in line.split("|")}


def mostly_in(text: str, lang: str) -> bool:
    """Is an answer in this language? Names and a quoted word in other letters do not change it."""
    letters = sum(c.isalpha() for c in text)
    first, last = ALL[lang].letters
    own = sum(first <= c <= last and c.isalpha() for c in text)
    return own >= 0.3 * letters


def cut(text: str, size: int = PIECE) -> list[str]:
    """Pieces of whole sentences if possible, or of whole words."""
    out, text = [], " ".join(text.split())
    while len(text) > size:
        ends = [m.end() for m in re.finditer(r"[.!?:;।](?=\s)", text[:size])]
        at = ends[-1] if ends else text.rfind(" ", 1, size)
        at = at if at > 0 else size
        out.append(text[:at].strip())
        text = text[at:].strip()
    return [*out, text] if text else out


def sentences(text: str) -> list[str]:
    """One sentence at a time, so that the first one is heard soon. Very short ones stay together."""
    out: list[str] = []
    for s in re.split(r"(?<=[.!?;।])\s+", text):
        for piece in cut(s):
            if out and len(out[-1]) < SHORT and len(out[-1]) + len(piece) < PIECE:
                out[-1] += " " + piece
            else:
                out.append(piece)
    return out


def shorter(text: str, size: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= size else (cut(text, size - 1)[0] + "…")


def site_of_code(a: dict[str, Any]) -> str:
    """The website that waits for a sign-in code, by the address that the core knows."""
    v = {x["field"]: x["value"] for x in a["values"]}
    return v.get("site", "") if a["action"] == "web.your_turn" and v.get("what") == "CODE" else ""


class Talk:
    """`program` gives the lock, the ear, the workers and the start of a task. Every method that
    does not say otherwise is called with the lock held."""

    def __init__(self, program: Any) -> None:
        self.p, self.on = program, False
        self.lang = "en"
        self.sounds: dict[tuple[str, str], dict[str, Any]] = {}      # of fixed sentences only
        self._forget()

    def _forget(self) -> None:
        self.lines: list[dict[str, str]] = []
        self.queue: list[dict[str, Any]] = []
        self.out: dict[str, dict[str, Any]] = {}  # given to the panel, for a voice online
        self.delivered: set[str] = set()          # sentences the panel was given as sound
        self.wish: dict[str, Any] | None = None
        self.plan: dict[str, str] | None = None   # the question that was read aloud
        self.code: dict[str, str] | None = None   # a code that was read back, until the yes
        self.so_far: dict[str, Any] | None = None  # the words up to a pause, until the sentence ends
        self.early: str | None = None             # what was started at that pause
        self.short: dict[str, float] = {}         # tasks that began without a read-back, and when
        self.then: str | None = None              # a simple command said while one still ran
        self.told: set[str] = set()               # what the person was already called for
        self.stopped = False
        self.knows: dict[str, list[dict[str, str]]] = {}     # task: the talk before it
        self.turn = getattr(self, "turn", 0) + 1

    # -- on and off -----------------------------------------------------------------------

    def language(self, text: str) -> str:
        return language(text, self.p.spoken)

    def folder(self, what: str):
        return self.p.data.parent / what

    def missing(self) -> str:
        """What is missing for speech on this computer, or nothing."""
        if not (self.folder("speech") / "tokens.txt").exists() \
                or not has_program(self.folder("speech")):
            return "NO_SPEECH_MODEL"
        if not any((self.folder("speech") / v).exists() for v in VOICES):
            return "NO_VOICE_MODEL"
        return ""

    def private_now(self) -> bool:
        """Does a website wait for the person? Then what they say may be a code or a password."""
        return self.p.busy() and any(
            o.state.value == "AWAITING_APPROVAL" and o.tool == "web.your_turn"
            for o in self.p.core.log.tasks[self.p.current].operations.values())

    def where(self) -> str:
        """Where speech is understood now. "SCREEN": nowhere, only the screen counts. What a
        website waits for never goes to a service, so then this computer listens, if it can."""
        if not self.p.speech_online():
            return "LAPTOP"
        return "ONLINE" if not self.private_now() else "SCREEN" if self.missing() else "LAPTOP"

    def switch_on(self) -> dict[str, Any]:
        """Online if the person chose a service for speech, and then no speech model is needed."""
        if not self.p.speech_online() and (missing := self.missing()):
            return {"refused": missing}
        if not self.on:
            self._forget()
            self.stopped = self.p.core.pool.control.stopped       # nothing new to tell
            self.on = True
            self.say("hello")
            self.lines = []                       # not a talk before the first task
            if not self.p.speech_online():        # the models here take a lot of memory
                threading.Thread(target=self._warm, args=(self.turn,), daemon=True).start()
        return {}

    def switch_off(self) -> dict[str, Any]:
        self.on = False
        self._forget()
        return {}

    def view(self) -> dict[str, Any]:
        return {"on": self.on, "waiting": len(self.queue), "lines": self.lines[-LINES:],
                "where": self.where() if self.on else None}

    # -- speaking ---------------------------------------------------------------------------

    def _safe(self, text: str, task_id: str | None = None) -> str:
        """A secret is neither spoken nor shown, and no placeholder is read aloud."""
        vault = self.p.core.vault(task_id) if task_id else Vault()
        text = "".join(c if c.isprintable() or c in "\u200c\u200d" else " " for c in text)
        return PLACEHOLDER.sub(fixed(self.lang)["hidden"], Vault().mask(vault.mask(text)))

    def _say(self, text: str, shown: str | None = None) -> str:
        """Puts it at the end of the queue. The answer is the id of its last piece. With `shown`
        the panel gets that text instead: a code is heard once and never shown."""
        self._line("DESKPILOT", shown or text)
        last = ""
        for piece in sentences(text):
            last = str(uuid.uuid4())
            self.queue.append({"id": last, "text": piece, "lang": self.language(piece)
                               if self.language(piece) != "en" else self.language(text), "starts": False,
                               "shown": shown or piece, "private": shown is not None})
        return last

    def say(self, *names: str) -> str:
        return self._say(" ".join(fixed(self.lang)[n] for n in names))

    def _line(self, who: str, text: str) -> None:
        self.lines = [*self.lines, {"who": who, "text": shorter(text, LINE)}][-LINES:]

    def _quiet(self) -> None:
        self.queue.clear()
        self.out.clear()
        self.turn += 1

    def next(self) -> dict[str, Any] | None:
        """Called WITHOUT the lock, which is not held while the voice works."""
        with self.p.lock:
            if not self.on or not self.queue:
                return None
            item, turn = self.queue.pop(0), self.turn
            if self.where() != "LAPTOP" and not item["private"]:
                self.out = {item["id"]: item, **dict(list(self.out.items())[:1])}
                self._given(item)
                return {"id": item["id"], "text": item["shown"], "lang": item["lang"],
                        "online": bool(self.p.speech_online().get("voice")),
                        "starts": item["starts"]}
        r = self._sound(item["text"], item["lang"])
        with self.p.lock:
            if not self.on or turn != self.turn:  # the person spoke meanwhile
                return None
            if r["outcome"] != "RESPONDED":       # what was never heard can start nothing
                return {"refused": r["detail_code"]}
            self._given(item)
            return {"id": item["id"], "text": item["shown"], "pcm": r["body"]["pcm"],
                    "rate": r["body"]["rate"], "starts": item["starts"]}

    def _given(self, item: dict[str, Any]) -> None:
        self.delivered.add(item["id"])
        if self.wish and self.wish["id"] == item["id"]:
            self.wish["until"] = time.monotonic() + WISH_LIMIT

    def give_out(self, id: str) -> dict[str, Any] | None:
        """For the gateway: the text behind an id that the panel was given, once. `again`: a short
        fixed answer, whose sound may be kept."""
        item = self.out.pop(id, None)
        if not self.on or item is None:
            return None
        text = Vault().mask(item["text"])
        return {"text": text, "lang": item["lang"],
                "again": text in (fixed(item["lang"])[x] for x in AT_ONCE)}

    def _sound(self, text: str, lang: str) -> dict[str, Any]:
        """WITHOUT the lock. Short fixed sentences are made once, so that they come at once."""
        if r := self.sounds.get((lang, text)):
            return r
        r = self.p.core.pool.call("read-speak", {
            "driver": "speak", "text": text, "lang": lang,
            "folder": str(self.folder("speech"))}, SPEAK_LIMIT)
        if r["outcome"] == "RESPONDED" and text in (fixed(lang)[x] for x in AT_ONCE):
            self.sounds[lang, text] = r
        return r

    def _warm(self, turn: int) -> None:
        """WITHOUT the lock, beside the talk: load the ear, and make the short answers."""
        try:
            self.p.core.pool.call("read-voice", {
                "driver": "hear", "load": True, "folder": str(self.folder("speech"))}, SPEAK_LIMIT)
            first = self.lang
            for lang in (first, *(x for x in self.p.spoken if x != first and x in SAY)):
                for name in AT_ONCE:               # this loads both voices too
                    if self.on and self.turn == turn:      # what the person waits for comes first
                        self._sound(fixed(lang)[name], lang)
        except Exception:                          # then they are made when they are needed
            return

    # -- hearing ----------------------------------------------------------------------------

    def pause(self, pcm: str) -> dict[str, Any]:
        """Called WITHOUT the lock. The person made a short pause and may go on. Here only a stop,
        or a whole simple command that opens, looks or scrolls, counts already. The rest waits for
        the end of the sentence, which then need not be recognised again."""
        if not self.on:
            return {"refused": "TALK_IS_OFF"}
        r = self.p.hear(pcm, False, live=True)
        return self._paused(r) if "text" in r else r

    def words(self, text: str, pause: bool) -> dict[str, Any]:
        """Called WITHOUT the lock. What the chosen service wrote down for the panel. `pause`: the
        person may go on. From here it is the same as speech that this computer understood."""
        with self.p.lock:
            if not self.on:
                return {"refused": "TALK_IS_OFF"}
            if self.where() != "ONLINE":          # it may be the code that a website waits for
                return {"refused": "HELD_BACK"}
        if not isinstance(text, str) or not plain(text) or plain(text) in PHANTOMS:
            return {"refused": "NOTHING_HEARD"}
        r = {"text": text[:LONGEST_HEARD], "doubtful": False}
        return self._paused(r) if pause is True else self._whole(r)

    def _paused(self, r: dict[str, Any]) -> dict[str, Any]:
        with self.p.lock:
            if not self.on:
                return {"refused": "TALK_IS_OFF"}
            id, text, busy = str(uuid.uuid4()), r["text"], self.p.busy()
            self.so_far = {"id": id, "text": text, "doubtful": r["doubtful"]}
            if busy and MEANS.get(plain(text)) == "STOP":
                return {"id": id, "stop": True}
            if not r["doubtful"] and self._at_once(text):
                self.early = text
                return {"id": id, "started": True}
            return {"id": id}

    def heard(self, pcm: str, more: bool, same: str | None = None) -> dict[str, Any]:
        """Called WITHOUT the lock. `same`: nothing was said after that pause."""
        if not self.on:
            return {"refused": "TALK_IS_OFF"}
        if same is None:
            r = self.p.hear(pcm, more, live=True)
        else:
            with self.p.lock:
                r = self.so_far
                if r is None or r["id"] != same:
                    return {"refused": "OLD_PAUSE"}
                r = {k: r[k] for k in ("text", "doubtful")}
        return self._whole(r) if "text" in r else r

    def _whole(self, r: dict[str, Any]) -> dict[str, Any]:
        with self.p.lock:
            if not self.on:
                return {"refused": "TALK_IS_OFF"}
            self.so_far = None
            what = self.understood(r["text"], r["doubtful"])
            return {**r, what: True} if what else r

    def _at_once(self, text: str) -> bool:
        """Start a simple command without a read-back. A wrongly heard one opens the wrong window,
        and nothing worse, so the answer is only short."""
        if self.p.busy() or self.p.core.pool.control.stopped or plain(text) in MEANS \
                or not self.p.simple(text) or "refused" in self.p.start_task(text):
            return False
        self.lang, self.wish = self.language(text), None
        self._quiet()
        self._line("YOU", self._safe(text))
        self.short[self.p.current] = time.monotonic()
        self.say("ok")
        return True

    def understood(self, text: str, doubtful: bool) -> str:
        """What the words mean now. "stop": the panel must press the real Stop. "started": a simple
        command runs already."""
        core, means, running = self.p.core, MEANS.get(plain(text)), self.p.busy()
        early, self.early, self.then = self.early, None, None
        if early and plain(early) == plain(text):
            return ""                              # done, or being done
        if running and means != "STOP" and time.monotonic() < \
                self.short.get(self.p.current, 0.0) + AT_ONCE_TAKES:
            running = False                        # a wish of its own, not a word about that command
        if doubtful and means is None:
            self.wish = None
            self._quiet()
            self.say("again")
            return ""
        if means is None or self.language(text) != "en":        # "stop" keeps the language
            self.lang = self.language(text)
        self._quiet()
        if means == "STOP" and running:
            self.wish = None
            return "stop"
        if core.pool.control.stopped:
            self.wish = None
            self.say("stopped")
            return ""
        if running:
            self._while_working(text, means)
            return ""
        if means is None and self._at_once(text):
            return "started"
        if means is None and self.p.busy() and self.p.simple(text):
            self.then = text                       # "scroll down", and again: one after the other
            return ""
        before = list(self.lines)
        self._line("YOU", self._safe(text))
        if means in ("STOP", "NO"):
            if self.wish:
                self.wish = None
                self.say("dropped")
        elif means == "YES":
            if self.wish and self.wish["id"] in self.delivered:
                self._offer(self.wish, "start")
            elif self.wish:
                self._offer(self.wish, "said")
        else:
            self._offer({"text": text, "earlier": before}, "said")
        return ""

    def _offer(self, wish: dict[str, Any], how: str) -> None:
        """Read back what will start. Only the last piece starts it, once it was given out."""
        shown = shorter(self._safe(wish["text"]), LONGEST).rstrip(" .।")
        id = self._say(fixed(self.lang)[how].format(shown))
        self.queue[-1]["starts"] = True
        self.wish = {**wish, "id": id, "until": 0.0}

    def _while_working(self, text: str, means: str | None) -> None:
        task_id, q = self.p.current, self.p.question
        if self.where() == "LAPTOP" and (a := self._code_wanted(task_id)):
            self._about_code(a, text, means)
            return
        self.code = None
        if self._screen_only(task_id):            # not even kept: it may be a code
            self.say("screen")
            return
        self._line("YOU", self._safe(text, task_id))
        if q and (q["task_id"], q["kind"], q["answer"]) == (task_id, "PLAN", "WAIT"):
            heard = self.plan and self.plan["task"] == task_id \
                and self.plan["id"] in self.delivered
            if means == "NO" or means == "YES" and heard:
                self.p.go_on(task_id, "PLAN", means == "YES")
                if means == "YES":
                    self.say("ok")
            else:
                self.plan = {"task": task_id, "id": self.say("ask")}
        elif self.p.core.add_words(task_id, text):
            self.say("ok")
        else:
            self.say("late")

    def _code_wanted(self, task_id: str) -> dict[str, Any] | None:
        """The one thing that waits, if it is a sign-in code for a website."""
        core = self.p.core
        ops = [o for o in core.log.tasks[task_id].operations.values()
               if o.state.value == "AWAITING_APPROVAL"]
        if len(ops) != 1 or ops[0].tool != "web.your_turn":
            return None
        a = core.approval_view(ops[0].operation_id)
        return a if site_of_code(a) else None

    def _about_code(self, a: dict[str, Any], text: str, means: str | None) -> None:
        """Twice on purpose: the digits, and a yes after they were read aloud. So a wrongly heard
        code does not use up a try, and no single sound in the room can give one. The core's own
        door for codes checks everything else. Nothing of this is kept or shown."""
        c, self.code = self.code, None
        same = c and (c["approval"], c["mark"]) == (a["approval_id"], a["fingerprint"])
        if means == "YES" and same and c["id"] in self.delivered:
            r = self.p.core.give_code(c["approval"], c["mark"], c["digits"])
            self.say("once_more" if r.detail in ("BAD_CODE", "APPROVAL_EXPIRED") else "ok")
        elif digits := spoken_code(text):
            how = fixed(self.lang)["is_it"]
            id = self._say(how.format(", ".join(digits)), how.format("•" * len(digits)))
            self.code = {"approval": a["approval_id"], "mark": a["fingerprint"],
                         "digits": digits, "id": id}
        else:
            self.say("once_more")

    def _screen_only(self, task_id: str) -> bool:
        q = self.p.question
        return any(o.state.value == "AWAITING_APPROVAL"
                   for o in self.p.core.log.tasks[task_id].operations.values()) \
            or bool(q and (q["task_id"], q["kind"], q["answer"]) == (task_id, "STUCK", "WAIT"))

    def go(self, id: str) -> dict[str, Any]:
        """The read-back was played and nobody objected."""
        w = self.wish
        if not self.on or w is None or w["id"] != id or id not in self.delivered \
                or time.monotonic() > w["until"]:
            return {"refused": "NOT_WANTED_ANY_MORE"}
        if self.p.busy():                         # the simple beginning of the same sentence
            return {"refused": "BUSY"}
        self.wish = None
        r = self.p.start_task(w["text"], earlier=w["earlier"])
        return {k: v for k, v in r.items() if k == "refused"}

    # -- what happens in the work ----------------------------------------------------------

    def about(self, task_id: str) -> dict[str, Any]:
        """For the planner: does the person listen, and what was said before this task?"""
        if not self.on:
            return {}
        return {"talk": True, "language": ALL[self.lang].name, "earlier": self.p.core.vault(task_id).mask_all(
            self.knows.setdefault(task_id, []))}

    def look(self, waiting: list[dict[str, Any]], question: dict[str, Any] | None) -> None:
        """From each view of the panel: call the person once for each thing on the screen."""
        if not self.on:
            return
        stopped = self.p.core.pool.control.stopped
        if stopped and not self.stopped:
            self._quiet()
            self.wish = None
            self.say("stopped")
        self.stopped = stopped
        if stopped:
            self.then = None
            return
        if self.then and not self.p.busy():
            text, self.then = self.then, None
            self._at_once(text)
        for a in waiting:
            if a["fingerprint"] not in self.told:          # asked again after its time: said once
                self.told.add(a["fingerprint"])
                site = site_of_code(a) if self.where() == "LAPTOP" else ""
                self._say(fixed(self.lang)["code"].format(site)) if site else self.say("needs")
        if question and (key := question["task_id"] + question["kind"]) not in self.told:
            self.told.add(key)
            if question["kind"] != "PLAN":
                self.say("needs")
                return
            lines = [self._safe(x, question["task_id"]) for x in question["lines"]]
            self._say(" ".join([fixed(self.lang)["plan"], *(
                x if x[-1:] in ".!?।" else x + "." for x in lines)]))
            self.plan = {"task": question["task_id"], "id": self.say("ask")}

    def ended(self, task_id: str, outcome: str, gave_up: bool, says: Any) -> None:
        """The evidence decides what is claimed. The model's words come after that."""
        t = self.p.core.log.tasks[task_id]
        if not self.on or t.status == "RUNNING" or self.p.core.pool.control.stopped:
            return
        q = self.p.question
        if q and (q["task_id"], q["answer"]) == (task_id, "NO"):
            self.say("dropped" if q["kind"] == "PLAN" else outcome)
            return
        words = shorter(self._safe(says, task_id), LONGEST) \
            if isinstance(says, str) and task_id in self.knows else ""
        say = fixed(self.lang)
        if outcome == "COMPLETE" and words and not mostly_in(words, self.lang):
            words = f"{say['done']} {words}"     # the model answered in another language
        if outcome == "COMPLETE":
            self._say(words or say["done" if task_id in self.short else "COMPLETE"])
            if self.p.core.your_turn(task_id) == "PAYMENT":
                self.say("pay")
        elif words and not gave_up and not t.operations and not t.refused:
            self._say(f"{say['answer']} {words}")
        else:                                     # only a reason for not doing it is passed on
            self._say(f"{say[outcome]} {words if gave_up else ''}")
        if self.p.core.unread(task_id):
            self.say("late")
