"""Temporary: does blocking other scripts, or silence around the sound, help SraVaani?"""
import json, struct, sys, unicodedata
from pathlib import Path
import numpy as np, onnx, sherpa_onnx
from evals.voice import LANGUAGES, distance, made, plain, samples

d, out = Path(sys.argv[1]), Path("/tmp/joiners"); out.mkdir(exist_ok=True)
raw = (d / "joiner.int8.onnx").read_bytes()
m = onnx.load(d / "joiner.int8.onnx")
print("OUT", [(o.name, [x.dim_value or x.dim_param for x in o.type.tensor_type.shape.dim]) for o in m.graph.output])
for n in m.graph.node[-12:]: print("NODE", n.op_type, list(n.input), list(n.output))
for t in m.graph.initializer: print("INIT", t.name, t.data_type, list(t.dims))
tokens = [l.rsplit(" ", 1) for l in (d / "tokens.txt").read_text("utf-8").split("\n") if l.strip()]
print("TOKENS", len(tokens), tokens[-3:])
KEEP = ("LATIN", "TELUGU", "KANNADA", "DEVANAGARI")
def bad(t):
    if t.startswith("<0x"): return True
    return any(unicodedata.category(c)[0] in "LM" and ord(c) not in (0x200c, 0x200d)
               and not unicodedata.name(c, "?").startswith(KEEP) for c in t if c != "▁")
ids = [int(i) for t, i in tokens if bad(t) and t not in ("<unk>", "<blk>")]
print("BLOCKED", len(ids))
from collections import Counter
print("SCRIPTS", Counter(unicodedata.name(c, "?").split()[0] for t, _ in tokens for c in t if unicodedata.category(c)[0] in "LM"))
size = max(int(i) for _, i in tokens) + 1
patched = None
for t in m.graph.initializer:
    if t.data_type == 1 and len(t.dims) == 1 and t.dims[0] >= size:
        data = t.raw_data or struct.pack(f"<{len(t.float_data)}f", *t.float_data)
        at = raw.find(data); print("BIAS", t.name, list(t.dims), "raw", bool(t.raw_data), "at", at, raw.count(data))
        b = bytearray(raw)
        for i in ids: b[at + 4 * i:at + 4 * i + 4] = struct.pack("<f", -1000.0)
        patched = out / "masked.onnx"; patched.write_bytes(b)
def make(joiner, **kw):
    return sherpa_onnx.OfflineRecognizer.from_transducer(encoder=str(d / "encoder.int8.onnx"),
        decoder=str(d / "decoder.int8.onnx"), joiner=str(joiner), tokens=str(d / "tokens.txt"),
        num_threads=4, model_type="nemo_transducer", feature_dim=128, **kw)
def hear(r, pcm, rate=16000, pad=0.0):
    q = np.zeros(int(rate * pad), np.float32); s = r.create_stream()
    s.accept_waveform(rate, np.concatenate([q, pcm, q]).astype(np.float32)); r.decode_stream(s); return s.result.text
heard = {l: list(samples(c, 30)) for l, c in LANGUAGES.items()}
said = list(made(Path(sys.argv[2])))
programs = {"plain": make(d / "joiner.int8.onnx")}
if patched: programs |= {"masked": make(patched), "masked blank1": make(patched, blank_penalty=1.0), "masked blank2": make(patched, blank_penalty=2.0)}
for name, r in programs.items():
    for pad in (0.0, 0.5):
        for l, v in heard.items():
            w = [0, 0, 0, 0]
            for text, pcm in v:
                a, b = plain(text), plain(hear(r, pcm, pad=pad))
                w = [x + y for x, y in zip(w, (distance(a.split(), b.split()), len(a.split()), distance(a, b), len(a)))]
            print("TRY", name, pad, l, "words", round(100 * w[0] / w[1], 1), "letters", round(100 * w[2] / w[3], 1), flush=True)
        for stem, rate, text, pcm in said: print("SAID", name, pad, stem, "|", text, "|", hear(r, pcm, rate, pad), flush=True)
    for l, v in heard.items():      # near 28 seconds: does it lose sentences?
        text, pcm = "", np.zeros(0, np.float32)
        for t, p in v:
            if len(pcm) + len(p) > 28 * 16000: break
            text, pcm = f"{text} {t}", np.concatenate([pcm, p])
        a, b = plain(text), plain(hear(r, pcm)); print("LONG", name, l, round(len(pcm) / 16000), "letters", round(100 * distance(a, b) / len(a), 1), b[-60:], flush=True)
