"""Get the speech models, once: `python -m deskpilot.setup_voice`. No account and no key.

First the program that runs the models and the model that listens, then the ones for a conversation: DeskPilot's own voices, and the
check whether anybody speaks. If one of these cannot be had, listening still works without it.

They are fixed versions, and each file is checked against its fingerprint (SHA-256) before
DeskPilot may use it. A broken download continues where it stopped. docs/VOICE.md says why these.
"""

import hashlib
import http.client
import importlib.util
import os
import re
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

NAME = "SraVaani 1.5, by ARTPARK and the Indian Institute of Science, licence MIT"
PLACES = tuple(f"https://huggingface.co/{x}" for x in (     # the same files, by two people
    "SumanthBolle/SraVaani-1.5-sherpa-onnx-int8/resolve/871128932345eabad1e0510a98e61f3cc154f896",
))
FILES = {                                         # name: (bytes, SHA-256)
    "encoder.int8.onnx": (
        476457212, "84ab83dda5fc5ac999635ce9655df38df524b65bd30e594de03e34123943ff6f"),
    "decoder.int8.onnx": (
        13785942, "bef88379ff35cc7c886a71c412b10fe8308e86602711cf6c24381b6727015e3e"),
    "joiner.int8.onnx": (
        11630107, "9ca7d313aff1c9e6c35b441ee71e0ecd9d8ca5b204c7dc5f25cb959de111c63f"),
    "tokens.txt": (                               # the last one: without it nothing is heard
        294083, "c7ec5663275afc974ef21cc412c46e6210befdb42b2a5b54df9fd895451be1a6"),
}
SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


@dataclass(frozen=True)
class More:
    """Another model, in a folder of its own. `archive` is the one file to fetch that holds the
    others: its name, its size and its SHA-256."""
    name: str
    folder: str
    places: tuple[str, ...]
    files: dict[str, tuple[int, str]]
    archive: tuple[str, int, str] | None = None


CONVERSATION = (
    More("Silero VAD, which finds out whether anybody speaks, licence MIT", ".",
         (f"{SHERPA}/asr-models",), {"silero_vad.onnx": (
             643854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6")}),
    More("Supertonic 3, the English and Hindi voice, by Supertone, licence OpenRAIL-M",
         "supertonic", (f"{SHERPA}/tts-models",), {
             "duration_predictor.int8.onnx": (
                 3700147, "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
             "text_encoder.int8.onnx": (
                 36416150, "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
             "vector_estimator.int8.onnx": (
                 78400833, "20cd86fa5c6effedfda0e7cffe5b0569ca401c440a0c3a1d72bf39286c0db3fd"),
             "vocoder.int8.onnx": (
                 25991073, "e923d60f53f95eb1ce235f1dc33ec56d9c057823c96fa6f8acf98f32b0da6152"),
             "unicode_indexer.bin": (
                 262144, "8402ca48e5189a8950138580b0fff64db6f072f24ac07cd54ba8b2fbb9883b30"),
             "voice.bin": (
                 517168, "67d5209b0ee8ce6c74105ffbe12fe6a7628aea3b4ba2fcb308a4a67938a93ce8"),
             "tts.json": (                        # the last one: without it the voice is not used
                 8253, "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09")},
         ("sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2", 128774318,
          "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427")),
    More("vits_rasa_13, the Telugu and Kannada voice, by AI4Bharat, licence CC BY 4.0",
         "rasa", ("https://huggingface.co/MatiasLin/sherpa-onnx-vits-rasa-13/resolve/"
                  "b5afd4e991e3bdd6195528de650e2ed219d47506",), {
             "model.onnx": (
                 123338635, "4473f8d0b6f738196c1626bbf337cda99b34749b638bb7234c4cb8e1992bf804"),
             "tokens.txt": (                      # the last one, as above
                 9556, "32ad56b2533484ccd61f8c783cc32b1f90ae06e65469476548c2f832eb6d3a9c")}),
)
# The program that runs the models. Only somebody who wants to speak needs it, so it is not in the
# installer. The same files as in requirements.lock (a test compares them).
PROGRAM = "program-1"                             # another number when a file below changes
PYPI = "https://files.pythonhosted.org/packages"
WHEELS = {
    "numpy-2.5.5-cp313-cp313-win_amd64.whl": (
        "45/74/bb9161943fb65caf24e4bb04c788f5c7815e6cb78ac595e7f46781033c82", 12573354,
        "e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68"),
    "sherpa_onnx-2.0.4-cp313-cp313-win_amd64.whl": (
        "2a/75/c07ceae87b318f2dd462fb43914a4311ec2b050897a3708b603a390b724e", 2837009,
        "b2ebde323122c5fc999fc12c86c928366345821b919055b6b46e5d172fea17c8"),
    "sherpa_onnx_core-2.0.4-py3-none-win_amd64.whl": (
        "17/1c/c257f40d17c228c627961f7d65fbb2aa4397c7393cb6779b99eeb32f9947", 18346926,
        "c4ae7a06bedc35b52f1278c2dbddd5d33758ae0573a11357bcf87577c8502574"),
}
UNUSED = re.compile(r"\.data/|/tests?/|\.pyi$|\.lib$|/include/|-cxx-api\.")
TRIES, PIECE = 5, 1 << 20


class NotFetched(Exception):
    pass


def right(path: Path, size: int, sha256: str) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == sha256


def fetch(url: str, part: Path, size: int, say: Callable[[str], None]) -> None:
    """Continue `part` up to `size` bytes. It can stop early; the caller checks and tries again."""
    have = part.stat().st_size if part.exists() else 0
    if have >= size:                              # complete, or wrong: the fingerprint decides
        return
    ask = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(ask, timeout=60) as r, \
            part.open("ab" if r.status == 206 else "wb") as f:
        have = f.tell()
        told = have * 10 // size
        while have < size and (piece := r.read(min(PIECE, size - have))):
            f.write(piece)
            have += len(piece)
            if have * 10 // size > told:
                told = have * 10 // size
                say(f"  {told * 10}% of {size / 1e6:.0f} MB")


def download(folder: Path, name: str, size: int, sha256: str, places: tuple[str, ...],
             say: Callable[[str], None]) -> None:
    part = folder / f"{name}.part"
    say(name)
    for i in range(TRIES):
        time.sleep(i)
        try:
            fetch(f"{places[i % len(places)]}/{name}", part, size, say)
        except (urllib.error.URLError, http.client.HTTPException, OSError) as why:
            say(f"  The download stopped ({type(why).__name__}). Trying again.")
            continue
        if right(part, size, sha256):
            os.replace(part, folder / name)
            return
        if part.stat().st_size >= size:           # never used, and never continued
            part.unlink()
            say("  The file is not the expected one. It was deleted. Trying again.")
    raise NotFetched(f"{name} could not be downloaded. Run this again later; it continues "
                     "where it stopped.")


def unpack(archive: Path, folder: Path, files: dict[str, tuple[int, str]]) -> None:
    """Only the files of the list, by their bare names, each checked before it is used."""
    with tarfile.open(archive) as tar:
        for m in tar:
            name = m.name.rsplit("/", 1)[-1]
            if name in files and m.isfile() and m.size == files[name][0]:
                with tar.extractfile(m) as src, (folder / f"{name}.part").open("wb") as f:
                    shutil.copyfileobj(src, f)
    for name, known in files.items():             # in the order of the list, the marker last
        if not right(folder / f"{name}.part", *known):
            raise NotFetched(f"{name} is missing in the download.")
        os.replace(folder / f"{name}.part", folder / name)


def get(folder: Path, say: Callable[[str], None] = print,
        places: tuple[str, ...] = PLACES, files: dict[str, tuple[int, str]] = FILES,
        name: str = NAME, archive: tuple[str, int, str] | None = None) -> bool:
    """True when the model was downloaded, False when it was already there and right."""
    wanted = {n: f for n, f in files.items() if not right(folder / n, *f)}
    if not wanted:
        say("The speech model is already here and right. Nothing to do.")
        return False
    folder.mkdir(parents=True, exist_ok=True)
    fetched = {archive[0]: archive[1:]} if archive else wanted
    left = sum(size for size, _ in fetched.values())
    needed = left + sum(size for size, _ in files.values()) if archive else left
    say(f"Speech model: {name}.\nTo download: {left / 1e6:.0f} MB, into {folder}")
    if shutil.disk_usage(folder).free < needed * 1.2:
        raise NotFetched("There is not enough free space on this disk.")
    for n, (size, sha256) in fetched.items():
        download(folder, n, size, sha256, places, say)
    if archive:
        try:
            unpack(folder / archive[0], folder, files)
        finally:
            (folder / archive[0]).unlink()
    say("The speech model is ready.")
    return True


def use_program(folder: Path) -> bool:
    """Makes the speech program importable in this process. False: it is not here."""
    if (there := folder / PROGRAM).is_dir() and str(there) not in sys.path:
        sys.path.append(str(there))
        importlib.invalidate_caches()
    return all(importlib.util.find_spec(x) for x in ("numpy", "sherpa_onnx"))


def has_program(folder: Path) -> bool:
    return (folder / PROGRAM).is_dir() or all(
        importlib.util.find_spec(x) for x in ("numpy", "sherpa_onnx"))


def get_program(folder: Path, say: Callable[[str], None] = print, place: str = PYPI,
                wheels: dict[str, tuple[str, int, str]] = WHEELS) -> bool:
    """The folder gets its name only when everything in it is right and complete."""
    if has_program(folder):
        return False
    folder.mkdir(parents=True, exist_ok=True)
    say(f"The speech program, to download: {sum(w[1] for w in wheels.values()) / 1e6:.0f} MB")
    new = folder / f"{PROGRAM}.new"
    shutil.rmtree(new, ignore_errors=True)
    for name, (path, size, sha256) in wheels.items():
        download(folder, name, size, sha256, (f"{place}/{path}",), say)
        with zipfile.ZipFile(folder / name) as z:
            for m in z.namelist():
                if not UNUSED.search(m):
                    z.extract(m, new)
        (folder / name).unlink()
    os.replace(new, folder / PROGRAM)
    for old in folder.glob("program-*"):
        if old.name != PROGRAM:
            shutil.rmtree(old, ignore_errors=True)
    return True


def get_all(folder: Path, say: Callable[[str], None] = print) -> bool:
    """False when something for a conversation is missing. Listening does not need it."""
    get_program(folder, say)
    get(folder, say)
    everything = True
    for m in CONVERSATION:
        try:
            get(folder / m.folder, say, m.places, m.files, m.name, m.archive)
        except (NotFetched, OSError, tarfile.TarError) as why:
            everything = False
            say(f"{why if isinstance(why, NotFetched) else type(why).__name__}\n"
                f"Not here yet: {m.name}. Everything else works without it.")
    return everything


def main() -> int:
    from .__main__ import home
    try:
        return 0 if get_all(home() / "speech") else 1
    except NotFetched as why:
        print(why, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
