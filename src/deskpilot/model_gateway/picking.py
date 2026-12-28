"""Which of a service's models DeskPilot suggests, so that nobody has to read a list of 80 names.

Only names are looked at: families, never one exact version, so a newer one is taken by itself. A
guess from a name proves nothing. That is why a model still has to answer before it is used.
Read December 2026:
https://ai.google.dev/gemini-api/docs/models
https://developers.openai.com/api/docs/models
https://console.groq.com/docs/models
https://docs.mistral.ai/models
https://api-docs.deepseek.com/
"""

import re

TRIES = 6                                         # models asked in one go, at most
LONG_ENOUGH = 100.0                               # seconds after which no further one is asked
EARLY = re.compile(r"preview|\bexp\b|experimental|\bbeta\b", re.I)
# Made for something else than reading a text and answering with one step.
OTHER_WORK = re.compile(
    r"embed|bge-|e5-|gte-|retriev|rerank|reward|guard|safety|moderation|detect|\bpii\b|parse|ocr"
    r"|whisper|transcri|voxtral|parakeet|canary|orpheus|\btts\b|speech|audio|voice|\blive\b|realtime"
    r"|translat|image|imagen|banana|dall-e|flux|diffusion|video|\bveo\b|sora|omni-flash|lyria|music"
    r"|deep-research|antigravity|\baqa\b|robotics|computer-use|customtools|cosmos|bionemo|\bclip\b"
    r"|search|codex|babbage|davinci|-base$", re.I)
# The families to take first, the quick and cheaper ones before the largest.
FIRST = {
    "gemini": (r"^gemini-[\d.]+-flash$", r"^gemini-[\d.]+-flash-lite$",
               r"^gemini-[\d.]+-flash-preview$"),
    "nvidia": (r"nemotron-[\d.]+-super\b", r"/qwen[\d.]+-\d+b", r"nemotron-[\d.]+-lightning\b"),
    "openai": (r"^gpt-[\d.]+-sol$", r"^gpt-[\d.]+-luna$", r"^gpt-[\d.]+(-mini)?$"),
    "anthropic": (r"^claude-sonnet-", r"^claude-haiku-", r"^claude-opus-"),
    "openrouter": (r"^google/gemini-[\d.]+-flash$", r"^anthropic/claude-sonnet-[\d.]+$",
                   r"^openai/gpt-[\d.]+(-sol|-mini)?$"),
    "groq": (r"/gpt-oss-120b$", r"^llama-[\d.]+-70b", r"/gpt-oss-20b$"),
    "mistral": (r"^mistral-[\d.]+-flash$", r"^mistral-large-latest$", r"^mistral-small-latest$"),
    "deepseek": (r"^deepseek-(v[\d.]+-)?flash$", r"^deepseek-chat$", r"^deepseek-v[\d.]+-pro$"),
    "xai": (r"^grok-[\d.]+(-\w+)?$",),
    "together": (r"/gpt-oss-120b$", r"^zai-org/GLM-[\d.]+$", r"^Qwen/Qwen[\d.]+-\d+B"),
}


def newness(name: str) -> list[tuple[int, ...]]:
    """3.5 comes after 3 and before 3.10. A date in a name is not its version."""
    return [tuple(int(x) for x in n.split(".")) for n in re.findall(r"\d+(?:\.\d+)*", name)
            if len(n) < 6]


def fitting(service: str, models: list[str]) -> tuple[list[str], int]:
    """The models that can do DeskPilot's work, the suggested ones first, and how many those are."""
    can = [m for m in models if not OTHER_WORK.search(m)
           and (service != "gemini" or m.startswith(("gemini-", "gemma-")))]
    families = [sorted((m for m in can if re.search(p, m, re.I)), key=newness, reverse=True)
                for p in FIRST.get(service, ())]
    # The newest of each family, then what is left of them: if a whole family is not open to this
    # account, the next try is another one. A preview comes after everything stable.
    first = sorted(dict.fromkeys([f[0] for f in families if f] + [m for f in families for m in f[1:]]),
                   key=lambda m: bool(EARLY.search(m)))
    if not first and len(can) == 1:               # such as a program here that holds one model
        first = can[:]
    return first + [m for m in can if m not in first], len(first)
