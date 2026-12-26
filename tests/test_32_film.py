"""The film of a whole test machine: it can be played even when its maker is cut off, and it comes
out of a log whole or not at all. No real screen."""

import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from evals.film import Film, receive, send

HERE = Path(__file__).parents[1]


def frames(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return int(r.stdout.strip().strip(",") or 0)


def needs_encoder():
    pytest.importorskip("imageio_ffmpeg", reason="only on the test machines that film")
    if not shutil.which("ffprobe"):
        pytest.skip("no ffprobe")


def test_a_closed_film_has_every_frame_and_a_missing_picture_ends_nothing(tmp_path):
    needs_encoder()
    seen = []

    def grab():
        seen.append(1)
        if len(seen) == 3:
            raise OSError("screen grab failed")
        return Image.new("RGB", (320, 240), (len(seen) * 9 % 255, 80, 90))
    f = Film(tmp_path / "screen.mp4", grab)
    f.start()
    time.sleep(2.5)
    said = f.end(30)
    assert f.missed == 1 and f"{f.frames} frames, 1 missed" in said and said.endswith("closed")
    assert frames(f.path) == f.frames > 5


def test_a_film_that_is_cut_off_in_the_middle_can_be_played(tmp_path):
    needs_encoder()
    import imageio_ffmpeg
    code = """
import sys, time
sys.path.append(sys.argv[3])
from pathlib import Path
from PIL import Image
from evals.film import Film
n = iter(range(10**6))
Film(Path(sys.argv[1]), lambda: Image.new("RGB", (320, 240), (next(n) * 9 % 255, 80, 90))).start()
time.sleep(8)
import os, shutil
shutil.copy(sys.argv[1], sys.argv[2])          # as it is at this moment, nothing was closed
os._exit(1)
"""
    cut = tmp_path / "cut.mp4"
    subprocess.run([sys.executable, "-c", code, str(tmp_path / "a.mp4"), str(cut),
                    str(Path(imageio_ffmpeg.__file__).parents[1])], cwd=HERE, timeout=60)
    assert frames(cut) >= 16


def test_a_film_comes_out_of_an_unclean_log(tmp_path, capsys):
    data = bytes(range(256)) * 300
    (tmp_path / "a film.mp4").write_bytes(data)
    send(tmp_path / "a film.mp4")
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4
    lines[1] = "9Z " + lines[1]                    # this is how two real films lost a piece
    assert receive("\n".join(["PART x", *lines, "end"])) == ({"a_film.mp4": data}, {})
    assert receive("\n".join(lines[:2] + lines[3:])) == ({}, {"a_film.mp4": [3]})
    lines[2] = lines[2][:500] + "\n" + lines[2][500:]
    assert receive("\n".join(lines)) == ({}, {"a_film.mp4": [3]})
