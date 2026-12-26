"""Made sentences for the voice check, so that nobody's own voice is needed: the free program Piper
reads evals/voice_sentences.tsv aloud into FOLDER (name.wav and name.txt).

    pip install piper-tts && python -m evals.say FOLDER

Only for tests: neither Piper nor its voices are part of DeskPilot.
"""

import subprocess
import sys
from pathlib import Path


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    lines = Path(__file__).with_name("voice_sentences.tsv").read_text("utf-8").splitlines()
    for name, voices, text in (x.split("\t") for x in lines):
        for voice in voices.split():
            file = out / f"{name}-{voice.split('-')[1]}"
            subprocess.run([sys.executable, "-m", "piper.download_voices", "--data-dir", str(out),
                            voice], check=True)
            subprocess.run([sys.executable, "-m", "piper", "--data-dir", str(out), "-m", voice,
                            "-f", f"{file}.wav", "--", text], check=True)
            Path(f"{file}.txt").write_text(text, "utf-8")


if __name__ == "__main__":
    main()
