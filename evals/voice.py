"""V-1: which free speech program understands English, Telugu, Kannada and Hindi best on a normal
processor? Uses the public FLEURS test recordings (Google, CC BY 4.0), read by many people.

    python -m evals.voice MODELS_FOLDER --count 30 [--made FOLDER]

Prints one VOICE line for each program and language: word errors, letter errors, seconds of work for
each second of speech, and memory. Read sentences are easier than daily speech, so this only
compares. FOLDER holds made sentences (n.wav by a speaking program, and n.txt): one MADE line each.
"""

import argparse
import io
import json
import multiprocessing
import tarfile
import time
import unicodedata
import urllib.request
import wave
from pathlib import Path

LANGUAGES = {"en": "en_us", "te": "te_in", "kn": "kn_in", "hi": "hi_in"}
BASE = "https://huggingface.co/datasets/google/fleurs/resolve/main/data"


def plain(text: str) -> str:
    t = unicodedata.normalize("NFC", text).lower()
    t = "".join(c for c in t if c not in "\u200b\u200c\u200d")
    return " ".join("".join(" " if unicodedata.category(c)[0] in "PS" else c for c in t).split())


def distance(a, b) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def samples(code: str, count: int):
    import numpy as np
    with urllib.request.urlopen(f"{BASE}/{code}/test.tsv", timeout=60) as r:
        said = {c[1]: c[3] for c in (x.split("\t") for x in r.read().decode().splitlines())}
    seen: set[str] = set()
    with urllib.request.urlopen(f"{BASE}/{code}/audio/test.tar.gz", timeout=60) as r, \
            tarfile.open(fileobj=r, mode="r|gz") as tar:
        for m in tar:
            text = said.get(Path(m.name).name)
            if not m.isfile() or text is None or text in seen:
                continue
            seen.add(text)
            raw = tar.extractfile(m).read()
            try:
                with wave.open(io.BytesIO(raw)) as w:
                    assert w.getframerate() == 16000 and w.getnchannels() == 1
                    data = w.readframes(w.getnframes())
                    pcm = np.frombuffer(data, np.int16).astype(np.float32) / 32768
            except wave.Error:                    # stored as 32-bit floating numbers
                i = raw.index(b"data")
                pcm = np.frombuffer(raw[i + 8:], np.float32)
            yield text, pcm
            if len(seen) == count:
                return


def made(folder: Path):
    import numpy as np
    for f in sorted(folder.glob("*.wav")):
        with wave.open(str(f)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
            yield f.stem, w.getframerate(), f.with_suffix(".txt").read_text("utf-8").strip(), pcm


def memory(line: str) -> int:
    """Megabytes, from Linux itself: VmRSS is now, VmHWM the highest so far."""
    status = Path("/proc/self/status").read_text()
    return int(status.split(line + ":")[1].split()[0]) // 1024


def program(d: Path):
    """Its size, its languages, and how to make it for a language."""
    import sherpa_onnx
    R = sherpa_onnx.OfflineRecognizer
    models = {p.name: str(p) for p in d.glob("*.onnx")}
    size = sum(p.stat().st_size for p in d.glob("*.onnx"))
    also = {"tokens": str(next(d.glob("*tokens.txt"))), "num_threads": 2}
    if "whisper" in d.name:
        enc, dec = (next(v for k, v in models.items() if x in k and "int8" in k)
                    for x in ("encoder", "decoder"))
        return size, LANGUAGES, lambda lang: R.from_whisper(
            encoder=enc, decoder=dec, language=lang, **also)
    if "sravaani" in d.name:
        one = R.from_transducer(
            **{p: str(d / f"{p}.int8.onnx") for p in ("encoder", "decoder", "joiner")},
            model_type="nemo_transducer", feature_dim=128, **also)
    elif "omnilingual" in d.name:
        one = R.from_omnilingual_asr_ctc(model=next(iter(models.values())), **also)
    else:                                         # indicconformer-te: one model, one language
        one = R.from_nemo_ctc(model=next(iter(models.values())), **also)
    return size, [d.name.rsplit("-", 1)[1]] if "indic" in d.name else LANGUAGES, lambda lang: one


def try_one(folder: Path, heard, sentences) -> None:
    """In a process of its own, so that the memory is this program's alone."""
    before, name = memory("VmRSS"), folder.name
    size, languages, make = program(folder)
    for lang in languages:
        r, words, letters, all_words, all_letters, spent, show = make(lang), 0, 0, 0, 0, 0.0, []
        for text, pcm in heard[lang]:
            s = r.create_stream()
            s.accept_waveform(16000, pcm)
            t = time.perf_counter()
            r.decode_stream(s)
            spent += time.perf_counter() - t
            want, got = plain(text), plain(s.result.text)
            words += distance(want.split(), got.split())
            letters += distance(want, got)
            all_words += len(want.split())
            all_letters += len(want)
            show.append([want, s.result.text])
        sound = sum(len(p) for _, p in heard[lang]) / 16000
        print("VOICE", json.dumps({
            "program": name, "mb": round(size / 1e6), "language": lang,
            "word_errors": round(100 * words / all_words, 1),
            "letter_errors": round(100 * letters / all_letters, 1),
            "work_per_second": round(spent / sound, 2), "memory_mb": memory("VmHWM") - before,
            "examples": show[:3]}, ensure_ascii=False), flush=True)
    for stem, rate, text, pcm in sentences:
        if (lang := stem[:2]) in languages:
            r = make(lang)
            s = r.create_stream()
            s.accept_waveform(rate, pcm)
            r.decode_stream(s)
            print("MADE", json.dumps({"program": name, "sentence": stem, "said": text,
                                      "heard": s.result.text}, ensure_ascii=False), flush=True)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("folder", type=Path)
    a.add_argument("--count", type=int, default=30)
    a.add_argument("--made", type=Path)
    a = a.parse_args()
    heard = {lang: list(samples(code, a.count)) for lang, code in LANGUAGES.items()}
    print({k: (len(v), round(sum(len(p) for _, p in v) / 16000)) for k, v in heard.items()})
    sentences = list(made(a.made)) if a.made else []
    for folder in sorted(a.folder.iterdir()):
        p = multiprocessing.get_context("fork").Process(target=try_one,
                                                        args=(folder, heard, sentences))
        p.start()
        p.join()


if __name__ == "__main__":
    main()
