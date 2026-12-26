"""The short film and the pictures for README.md, from what evals/demo.py brought back:

    python -m evals.demo_cut FOLDER docs/media

Nothing is staged here: parts are left out or played faster, and the line below the picture says how
much faster. A part that did not pass is not shown at all, and is named in the output. Needs ffmpeg
and Pillow.
"""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

W, H, BAR, FPS = 1280, 720, 64, 15
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/segoeui.ttf"]
ASKED = {"sign-in code": "The code from the person's phone is typed in by the person",
         "robot": "A CAPTCHA is for the person. DeskPilot never solves it"}


def cuts(marks: list[dict], passed: set[str], length: float) -> list[tuple]:
    """(from, to, speed, words) for every piece of the film."""
    part, now = {}, ""
    for m in marks:
        now = m["part"] if m["what"] == "begin" else now
        part.setdefault(now, []).append(m)

    def at(name: str, what: str) -> float:
        return next(m["at"] for m in part[name] if m["what"] == what)
    out = []
    if "speak" in passed:
        out.append((at("speak", "begin"), at("speak", "end"), 1,
                    "Say it. A made Telugu voice: “open Notepad and write namaskaram”"))
    if "plan" in passed:
        a, b, c = at("plan", "begin"), at("plan", "model"), at("plan", "shown")
        out += [(a, b, 1, "Ask for the plan first"), (b, c, 4, "A real AI model makes a plan"),
                (c, at("plan", "end"), 1, "Nothing starts before the yes")]
    if "work" in passed:
        done = at("work", "done")
        out += [(at("work", "begin"), done, 2, "It opens Notepad and types, where you can see it"),
                (done, at("work", "end"), 1, "Then it reads Notepad again to prove the result")]
    if "again" in passed:
        out.append((at("again", "begin"), at("again", "end"), 1,
                    "Ask again: the saved steps run without any AI model"))
    if "book" in passed:
        last, done = at("book", "begin"), at("book", "done")
        for m in part["book"]:
            if m["what"] == "asked":
                words = next((w for k, w in ASKED.items() if k in m["text"].lower()),
                             "It asks before a step that matters")
                out += [(last, m["at"], 8, "A bus booking on an invented site"),
                        (m["at"], m["at"] + 2.5, 1, words)]
                last = m["at"] + 2.5
        out += [(last, done, 8, "A bus booking on an invented site"),
                (done, at("book", "end"), 1, "It stops before the payment. Nothing was paid")]
    return [(a, min(b, length), s, w) for a, b, s, w in out if min(b, length) - a > 0.2]


def bar(words: str, speed: int, path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(next(f for f in FONTS if Path(f).exists()), 25)
    p = Image.new("RGB", (W, BAR), "#17594a")
    d = ImageDraw.Draw(p)
    d.text((28, BAR // 2), words, "white", font, anchor="lm")
    if speed > 1:
        d.text((W - 28, BAR // 2), f"{speed}× speed", "#f3bd6a", font, anchor="rm")
    p.save(path)


def run(*args: object) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def main() -> int:
    got, out = map(Path, sys.argv[1:3])
    told = json.loads((got / "marks.json").read_text("utf-8"))
    passed = {r["part"] for r in told["results"] if r["result"] == "PASSED"}
    left_out = [r["part"] for r in told["results"] if r["part"] not in passed]
    film = got / "screen.mp4"
    length = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", film],
        check=True, capture_output=True, text=True).stdout)
    pieces = cuts(told["marks"], passed, length)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        folder = Path(t)

        def piece(i: int) -> None:
            a, b, speed, words = pieces[i]
            bar(words, speed, folder / f"{i}.png")
            run("-ss", a, "-t", b - a, "-i", film, "-i", folder / f"{i}.png", "-filter_complex",
                f"[0]setpts=(PTS-STARTPTS)/{speed},fps={FPS},scale={W}:{H},"
                f"pad={W}:{H + BAR}[v];[v][1]overlay=0:{H}", "-an", "-c:v", "libx264", "-crf", 21,
                "-preset", "slow", "-threads", 2, "-pix_fmt", "yuv420p", folder / f"{i:03}.mp4")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(piece, range(len(pieces))))
        (folder / "list.txt").write_text(
            "".join(f"file '{i:03}.mp4'\n" for i in range(len(pieces))))
        run("-f", "concat", "-i", folder / "list.txt", "-c", "copy", "-movflags", "+faststart",
            out / "demo.mp4")
    # The short moving picture at the top of the page: up to the proof, smaller and without sound.
    first = sum((b - a) / s for a, b, s, w in pieces if "bus booking" not in w and "asks" not in w
                and w not in ASKED.values() and "payment" not in w)
    run("-t", first, "-i", out / "demo.mp4", "-filter_complex",
        "setpts=PTS/1.5,fps=8,scale=800:-1:flags=lanczos,split[a][b];[a]palettegen=128:"
        "stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", out / "demo.gif")
    print("seconds", round(sum((b - a) / s for a, b, s, _ in pieces)), "| left out:",
          left_out or "nothing")
    return bool(left_out)


if __name__ == "__main__":
    sys.exit(main())
