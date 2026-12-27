"""The languages that a person can speak to DeskPilot. They tick theirs in the settings, so that
letters of any other one still show that something was misheard. docs/VOICE.md, section 9."""

import unicodedata
from collections.abc import Iterable
from typing import NamedTuple


class Language(NamedTuple):
    name: str
    own: str                                      # as its speakers write it
    letters: tuple[str, str]                      # the part of Unicode with its letters
    voice: bool = True                            # can DeskPilot say something in it?
    marks: str = ""                               # words or letters that its neighbour does not have


# The order counts: of two languages with the same letters, the first one is taken when in doubt.
ALL = {
    "en": Language("English", "English", ("A", "\u024f")),
    "hi": Language("Hindi", "हिन्दी", ("\u0900", "\u097f")),
    "te": Language("Telugu", "తెలుగు", ("\u0c00", "\u0c7f")),
    "kn": Language("Kannada", "ಕನ್ನಡ", ("\u0c80", "\u0cff")),
    "ta": Language("Tamil", "தமிழ்", ("\u0b80", "\u0bff")),
    "ml": Language("Malayalam", "മലയാളം", ("\u0d00", "\u0d7f")),
    "mr": Language("Marathi", "मराठी", ("\u0900", "\u097f"), marks="आहे आहेत आणि करा उघडा मध्ये नाही "
                   "लिहा काय मला थांबा थांब नको होय बंद"),
    "bn": Language("Bengali", "বাংলা", ("\u0980", "\u09ff")),
    "gu": Language("Gujarati", "ગુજરાતી", ("\u0a80", "\u0aff"), voice=False),
    "pa": Language("Punjabi", "ਪੰਜਾਬੀ", ("\u0a00", "\u0a7f")),
    "or": Language("Odia", "ଓଡ଼ିଆ", ("\u0b00", "\u0b7f"), voice=False),
    "as": Language("Assamese", "অসমীয়া", ("\u0980", "\u09ff"), marks="ৰ ৱ"),
    "ne": Language("Nepali", "नेपाली", ("\u0900", "\u097f"), marks="छ छन् गर्नुहोस् खोल्नुहोस् "
                   "लेख्नुहोस् रोक्नुहोस् मलाई हुन्छ होइन"),
}
USUAL = ("en", "hi", "te", "kn")


def chosen(codes: object) -> tuple[str, ...]:
    """In our order. Empty: that is no list of languages."""
    if not isinstance(codes, list | tuple) or not all(isinstance(x, str) and x in ALL for x in codes):
        return ()
    return tuple(x for x in ALL if x in codes)


def of_letter(c: str) -> list[str]:
    return [k for k, x in ALL.items() if x.letters[0] <= c <= x.letters[1]]


def language(text: str, spoken: Iterable[str] = USUAL) -> str:
    """By the letters. English words inside a sentence of another language do not decide."""
    count = {k: sum(x.letters[0] <= c <= x.letters[1] for c in text) for k, x in ALL.items()
             if k != "en"}
    most = max(count.values())
    if not most:
        return "en"
    same = [k for k in count if count[k] == most]
    mine = [k for k in same if k in tuple(spoken)] or same
    words = set(unicodedata.normalize("NFC", text).split())
    for k in mine:
        if any(m in (text if len(m) == 1 and k == "as" else words) for m in ALL[k].marks.split()):
            return k
    return mine[0]


def other_letters(text: str, spoken: Iterable[str] = USUAL) -> bool:
    """Letters that none of the person's languages uses: a sure sign of a mistake. English words are
    said in every one of them."""
    ok = [ALL[k].letters for k in {"en", *spoken}]
    return any(unicodedata.category(c)[0] in "LM" and not (
        c < "\u0250" or "\u0300" <= c < "\u0370" or any(a <= c <= b for a, b in ok)) for c in text)
