"""The short film and the pictures for README.md, from what evals/demo.py brought back:

    python -m evals.demo_cut FOLDER docs/media [PART ...]

With names of parts, only those are used.

Nothing is staged here: parts are left out or played faster without sound, and the line below the
picture says how much faster. A part that did not pass is not shown at all, and is named in the
output. Needs ffmpeg and Pillow.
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
         "you are a person": "A CAPTCHA is for the person. DeskPilot never solves it"}


def cuts(marks: list[dict], passed: set[str], length: float) -> list[tuple]:
    """(from, to, speed, words) for every piece of the film."""
    part, now = {}, ""
    for m in marks:
        now = m["part"] if m["what"] == "begin" else now
        part.setdefault(now, []).append(m)

    def at(name: str, what: str) -> float:
        return next(m["at"] for m in part[name] if m["what"] == what)
    out = []
    if "window" in passed:
        go, done, more = (at("window", x) for x in ("started", "done", "settings"))
        out += [(at("window", "begin"), go, 1, "The full window. Press an example, or write a task"),
                (go, done, 2, "While it works, it is only a small bar"),
                (done, more, 1, "Each step says if it is proven or was refused"),
                (more, at("window", "end"), 1, "Settings: your AI model and your languages")]
    if "talk" in passed:
        go, done = at("talk", "started"), at("talk", "done")
        back = at("talk", "read back")
        out += [(at("talk", "begin"), back, 1,
                 "Talk to it: “Open Notepad and write good morning”"),
                (back, go, 1, "It says what it heard, and leaves time to object"),
                (go, done, 2, "A real AI model works with mouse and keyboard"),
                (done, at("talk", "end"), 1, "It reads Notepad again, then answers aloud")]
    if "quick" in passed:
        out.append((at("quick", "begin"), at("quick", "end"), 1,
                    "Short commands start at once, without any AI model"))
    if "others" in passed:
        out.append((at("others", "begin"), at("others", "end"), 1,
                    "The same in Hindi, Telugu and Kannada"))
    if "plan" in passed:
        a, b, yes, done = (at("plan", x) for x in ("model", "shown", "yes", "done"))
        out += [(at("plan", "begin"), a, 1, "Type a task, and ask for the plan first"),
                (a, b, 4, "The AI model makes a plan"),
                (b, yes, 1, "Nothing starts before the yes"),
                (yes, done, 4, "A sum in Calculator"),
                (done, at("plan", "end"), 1, "Every step has its proof")]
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


def sound(got: Path, marks: list[dict], length: float, out: Path) -> None:
    """Everything that was heard, each at its own second. Without any, silence."""
    heard = [m for m in marks if m["what"] == "sound"]
    into = [x for m in heard for x in ("-i", got / m["file"])]
    each = "".join(f"[{i + 1}]aresample=48000,adelay={max(0, round(m['at'] * 1000))}:all=1[a{i}];"
                   for i, m in enumerate(heard))
    names = "".join(f"[a{i}]" for i in range(len(heard)))
    run("-f", "lavfi", "-t", length, "-i", "anullsrc=r=48000:cl=mono", *into, "-filter_complex",
        f"{each}[0]{names}amix={len(heard) + 1}:duration=first:normalize=0", out)


def run(*args: object) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def main() -> int:
    got, out = map(Path, sys.argv[1:3])
    only = set(sys.argv[3:])
    told = json.loads((got / "marks.json").read_text("utf-8"))
    passed = {r["part"] for r in told["results"] if r["result"] == "PASSED"
              and (not only or r["part"] in only)}
    left_out = [r["part"] for r in told["results"] if r["part"] not in passed]
    film = got / "screen.mp4"
    length = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", film],
        check=True, capture_output=True, text=True).stdout)
    pieces = cuts(told["marks"], passed, length)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        folder = Path(t)
        sound(got, told["marks"], length, folder / "all.wav")

        def piece(i: int) -> None:
            a, b, speed, words = pieces[i]
            bar(words, speed, folder / f"{i}.png")
            long = (b - a) / speed
            run("-ss", a, "-t", b - a, "-i", film, "-i", folder / f"{i}.png",
                "-ss", a, "-t", long, "-i", folder / "all.wav", "-filter_complex",
                f"[0]setpts=(PTS-STARTPTS)/{speed},fps={FPS},scale={W}:{H},"
                f"pad={W}:{H + BAR}[v];[v][1]overlay=0:{H}[o];"
                f"[2]volume={int(speed == 1)},apad[s]", "-map", "[o]", "-map", "[s]", "-t", long,
                "-c:a", "aac", "-c:v", "libx264", "-crf", 21,
                "-preset", "slow", "-threads", 2, "-pix_fmt", "yuv420p", folder / f"{i:03}.mp4")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(piece, range(len(pieces))))
        (folder / "list.txt").write_text(
            "".join(f"file '{i:03}.mp4'\n" for i in range(len(pieces))))
        run("-f", "concat", "-i", folder / "list.txt", "-c", "copy", "-movflags", "+faststart",
            out / "demo.mp4")
    for part, name, after in (("plan", "desktop", 1), ("book", "booking", 1)):
        if part in passed:                         # a still of the whole screen
            begun = next(m["at"] for m in told["marks"] if m.get("part") == part)
            at = next(m["at"] for m in told["marks"] if m["what"] == "done" and m["at"] > begun)
            run("-ss", at + after, "-i", film, "-frames:v", 1, out / f"{name}.png")
    # The short moving picture at the top of the page: the first parts, smaller and without sound.
    first = sum((b - a) / s for a, b, s, _ in cuts(
        told["marks"], passed & {"window", "talk"} or passed, length))
    run("-an", "-t", first, "-i", out / "demo.mp4", "-filter_complex",
        "setpts=PTS/1.5,fps=8,scale=800:-1:flags=lanczos,split[a][b];[a]palettegen=128:"
        "stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", out / "demo.gif")
    print("seconds", round(sum((b - a) / s for a, b, s, _ in pieces)), "| left out:",
          left_out or "nothing")
    return bool(left_out)


if __name__ == "__main__":
    sys.exit(main())
