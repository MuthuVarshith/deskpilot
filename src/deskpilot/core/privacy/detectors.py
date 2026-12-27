"""Local detection of sensitive text. It can miss things; see docs/MODEL_GATEWAY.md section 5."""

import base64
import binascii
import math
import re
import unicodedata
import urllib.parse
from collections import Counter
from dataclasses import dataclass

from ..contract.models import Sensitivity as S

INVISIBLE = dict.fromkeys([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD, 0x180E,
                           *range(0x202A, 0x202F), *range(0x2066, 0x206A)])
MAX_SCAN = 200_000
MAX_DEPTH = 3


@dataclass(frozen=True)
class Hit:
    start: int
    end: int
    kind: str
    sensitivity: S


class Unclassifiable(Exception):
    """The text cannot be checked, so it must be treated as UNKNOWN and not sent."""


def normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text.translate(INVISIBLE))


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def luhn(num: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(num)):
        d = int(c)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
      [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
      [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
      [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
      [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
      [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff(num: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def iban(s: str) -> bool:
    s = re.sub(r"[\s-]", "", s).upper()
    if not 15 <= len(s) <= 34:
        return False
    moved = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def entropy(s: str) -> float:
    n = len(s)
    return -sum(v / n * math.log2(v / n) for v in Counter(s).values())


KEY_PATTERNS = [
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    r"\bnvapi-[A-Za-z0-9_-]{20,}", r"\bAIza[A-Za-z0-9_-]{30,}", r"\bsk-[A-Za-z0-9_-]{16,}",
    r"\b(?:gsk_|xai-|hf_)[A-Za-z0-9_-]{20,}",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}", r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
]
LABELLED = re.compile(
    r"(?i)\b(pass(?:word|code|phrase)?|pwd|pin|otp|one[- ]time code|cvv|cvc|secret|"
    r"api[ _-]?key|(?:access|auth|bearer)[ _-]?token|token|"
    r"(?:bank )?(?:account|acct|a/c)(?: ?(?:number|no\.?|num))?|ifsc|sort code|routing number)"
    r"\s*(?:is|was|=|:|-|\u2013)\s*(\S+(?: \d{2,})*)")
# Already hidden, so there is nothing left to hide. Anything beside it is still a secret.
HIDDEN = re.compile(r"\[[A-Z_]+_G?\d{1,4}\][\"',;.)\]}\\]*")
BANK_WORDS = ("account", "acct", "a/c", "ifsc", "sort", "routing", "bank")

SENSITIVE_HEADER = re.compile(
    r"(?i)pass(word|code|phrase)|\b[mt]?pin\b|\botp\b|\bcv[vc]2?\b|secret|token|api[ _-]?key|account|acct|"
    r"iban|ifsc|sort code|routing|card|aadhaar|\bpan\b|ssn|passport|"
    r"(security|verification|sign[- ]?in|log[- ]?in|one[- ]time) (code|number)|"
    # The same words in Telugu, Kannada and Hindi. Joiners are gone after normalise().
    r"పాస్వర్డ్|(?<!\w)పిన్(?!\w)|ఓటీపీ|ఓటిపి|ಪಾಸ್ವರ್ಡ್|(?<!\w)ಪಿನ್(?!\w)|ಒಟಿಪಿ|ಓಟಿಪಿ|"
    r"पासवर्ड|(?<!\w)पिन(?!\w)|ओटीपी")
# "PIN 4711", without a colon. Only digits, because "password rules" is harmless.
SPOKEN = re.compile(r"(?i)\b(?:[mt]?pin|otp|cv[vc]2?|pass(?:code|word)|(?:security|verification|"
                    r"sign[- ]?in|log[- ]?in|one[- ]time) code)\s+(?:is\s+)?(\d(?:[ -]?\d){2,7})(?![\w])")

ENCODED = re.compile(r"[A-Za-z0-9+/_-]{12,}={0,2}|(?:[0-9a-fA-F]{2}[ :]?){8,}|"
                     r"(?:[^\s%]*%[0-9A-Fa-f]{2}[^\s%]*){2,}")


def _direct(t: str) -> list[Hit]:
    hits: list[Hit] = []

    def add(m, kind, sens, group=0):
        hits.append(Hit(m.start(group), m.end(group), kind, sens))

    for p in KEY_PATTERNS:
        for m in re.finditer(p, t, re.S):
            add(m, "API_KEY", S.SECRET)
    for m in LABELLED.finditer(t):
        kind = "BANK_ACCOUNT" if m[1].lower().startswith(BANK_WORDS) else "PASSWORD"
        if HIDDEN.fullmatch(m[2]):
            continue
        if kind == "BANK_ACCOUNT" and not re.search(r"\d{4}", m[2]):
            continue
        add(m, kind, S.SECRET, 2)
    for m in SPOKEN.finditer(t):
        add(m, "PASSWORD", S.SECRET, 1)
    for m in re.finditer(r"(?<![\d.])\d(?:[ .\-]{0,3}\d){10,18}(?![\d])", t):
        d = _digits(m[0])
        if 13 <= len(d) <= 19 and luhn(d):
            add(m, "CARD", S.SECRET)
        elif len(d) == 12 and d[0] in "23456789" and verhoeff(d):
            add(m, "GOV_ID", S.SECRET)
    for m in re.finditer(r"\b[A-Za-z]{2}\d{2}(?:[ -]?[A-Za-z0-9]){11,30}\b", t):
        for end in range(len(m[0]), 14, -1):
            if iban(m[0][:end]) and (end == len(m[0]) or not m[0][end].isalnum()):
                hits.append(Hit(m.start(), m.start() + end, "BANK_ACCOUNT", S.SECRET))
                break
    for m in re.finditer(r"\b[A-Z]{5}\d{4}[A-Z]\b|\b\d{3}-\d{2}-\d{4}\b", t):
        add(m, "GOV_ID", S.SECRET)
    for m in re.finditer(r"[^\s@<>\"',;:()\[\]]+@[^\s@<>\"',;:()\[\]]+\.[A-Za-z]{2,}", t):
        add(m, "EMAIL", S.PERSONAL)
    for m in re.finditer(r"(?<![\w.])\+\d[\d ()-]{8,16}\d(?!\w)|(?<![\w.])[6-9]\d{9}(?!\w)", t):
        add(m, "PHONE", S.PERSONAL)
    # Last resort: long random-looking words with mixed characters.
    for m in re.finditer(r"[A-Za-z0-9_\-+=]{20,}", t):
        w = m[0]
        if (re.search(r"\d", w) and re.search(r"[A-Za-z]", w) and entropy(w) >= 3.9
                and not re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", w)):
            add(m, "TOKEN", S.SECRET)
    return hits


def decodings(word: str) -> list[str]:
    out = []
    if "%" in word:
        out.append(urllib.parse.unquote(word))
    raw = re.sub(r"[ :]", "", word)
    candidates = []
    if re.fullmatch(r"(?:[0-9a-fA-F]{2})+", raw):
        candidates.append(binascii.unhexlify(raw))
    if re.fullmatch(r"[A-Za-z0-9+/_-]+={0,2}", word):
        body = word.rstrip("=").replace("-", "+").replace("_", "/")
        for cut in range(4):                       # misaligned fragments too
            b = body[cut:]
            b = b[:len(b) - (len(b) % 4 == 1)]
            try:
                candidates.append(base64.b64decode(b + "=" * (-len(b) % 4)))
            except (binascii.Error, ValueError):
                pass
    for c in candidates:
        text = c.decode("utf-8", "ignore")
        if len(text) >= 8 and sum(x.isprintable() or x.isspace() for x in text) >= 0.9 * len(c):
            out.append(text)
    return out


def scan(text: str, known: frozenset[str] = frozenset(), user_terms: tuple[str, ...] = (),
         depth: int = 0) -> list[Hit]:
    """Scan already normalised text. `known` holds secrets seen earlier in this task."""
    if len(text) > MAX_SCAN:
        raise Unclassifiable("TOO_LARGE")
    hits = _direct(text)
    low = text.casefold()
    for term in user_terms:
        for m in re.finditer(re.escape(term.casefold()), low):
            hits.append(Hit(m.start(), m.end(), "USER_TERM", S.SECRET))
    for secret in known:
        chars = [re.escape(c) for c in secret if c.isalnum()]
        if len(chars) >= 6:
            for m in re.finditer(r"[\W_]{0,3}".join(chars), text, re.I):
                hits.append(Hit(m.start(), m.end(), "KNOWN_SECRET", S.SECRET))
            for m in re.finditer(r"[\W_]{0,3}".join(reversed(chars)), text, re.I):
                hits.append(Hit(m.start(), m.end(), "KNOWN_SECRET", S.SECRET))
    if depth < MAX_DEPTH:
        for m in ENCODED.finditer(text):
            for decoded in decodings(m[0]):
                inner = scan(normalise(decoded), known, user_terms, depth + 1)
                worst = [h for h in inner if h.sensitivity is S.SECRET] or inner
                if worst:
                    hits.append(Hit(m.start(), m.end(), worst[0].kind, worst[0].sensitivity))
                    break
            else:
                if len(m[0]) >= 200:
                    raise Unclassifiable("ENCODED_DATA")
    elif ENCODED.search(text):
        raise Unclassifiable("NESTED_ENCODING")
    return merge(hits)


def merge(hits: list[Hit]) -> list[Hit]:
    """Join overlapping hits. The most sensitive one names the result."""
    out: list[Hit] = []
    for h in sorted(hits, key=lambda h: (h.start, -h.end)):
        if out and h.start < out[-1].end:
            a = out[-1]
            top = a if a.sensitivity is S.SECRET or h.sensitivity is not S.SECRET else h
            out[-1] = Hit(a.start, max(a.end, h.end), top.kind, top.sensitivity)
        else:
            out.append(h)
    return out


def has_secret(text: str, known: frozenset[str] = frozenset()) -> bool:
    try:
        return any(h.sensitivity is S.SECRET for h in scan(normalise(text), known))
    except Unclassifiable:
        return True
