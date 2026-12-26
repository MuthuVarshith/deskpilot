"""V-1: the speech model is fetched once, checked before use, and continued after a break. The
"download" here is a small invented file from this machine."""

import hashlib
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from deskpilot import setup_voice
from deskpilot.setup_voice import NotFetched, get

GOOD = {"encoder.int8.onnx": os.urandom(3_000_000), "tokens.txt": b"a 1\n"}
FILES = {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in GOOD.items()}


@pytest.fixture
def place(monkeypatch):
    monkeypatch.setattr(setup_voice.time, "sleep", lambda s: None)

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            asked = self.headers.get("Range")
            srv.asked.append((self.path, asked))
            name = self.path.rsplit("/", 1)[1]
            body = srv.files.get(name)
            if body is None:
                return self.send_error(404)
            start = int(asked[6:-1]) if asked and srv.ranges else 0
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(body) - start))
            self.end_headers()
            send = body[start:]
            if srv.breaks:
                srv.breaks -= 1
                send = send[:len(send) // 2]
            self.wfile.write(send)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Answer)
    srv.asked, srv.files, srv.breaks, srv.ranges = [], dict(GOOD), 0, True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.url = f"http://127.0.0.1:{srv.server_port}"
    yield srv
    srv.shutdown()


def run(place, folder, *more):
    said = []
    return get(folder, said.append, (place.url, *more), FILES), "\n".join(said)


def holds(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()} == GOOD


def test_it_is_fetched_once(place, tmp_path):
    folder = tmp_path / "home" / "speech"
    new, said = run(place, folder)
    assert new and holds(folder) and "MIT" in said and "3 MB" in said and "60%" in said
    place.asked.clear()
    new, said = run(place, folder)
    assert not new and not place.asked and "Nothing to do" in said


@pytest.mark.parametrize("ranges", [True, False])
def test_a_broken_download_continues(place, tmp_path, ranges):
    place.breaks, place.ranges = 1, ranges
    assert run(place, tmp_path)[0] and holds(tmp_path)
    assert place.asked[1][1] == "bytes=1500000-"


def test_a_wrong_file_is_never_put_in_place(place, tmp_path):
    place.files["encoder.int8.onnx"] = bytes(3_000_000)
    with pytest.raises(NotFetched):
        run(place, tmp_path)
    assert not list(tmp_path.iterdir())                      # also no tokens.txt: nothing is used


def test_a_damaged_file_is_fetched_again_and_the_right_one_is_not(place, tmp_path):
    run(place, tmp_path)
    (tmp_path / "encoder.int8.onnx").write_bytes(bytes(3_000_000))
    place.asked.clear()
    assert run(place, tmp_path)[0] and holds(tmp_path)
    assert [p for p, _ in place.asked] == ["/encoder.int8.onnx"]


def test_the_second_place_helps_when_the_first_is_gone(place, tmp_path):
    said = []
    assert get(tmp_path, said.append, (f"{place.url}0/none", place.url), FILES)
    assert holds(tmp_path)


def test_the_real_list_is_fixed(tmp_path):
    for place in setup_voice.PLACES:                         # an exact version, not "main"
        assert place.startswith("https://") and len(place.rsplit("/", 1)[1]) == 40
    assert list(setup_voice.FILES)[-1] == "tokens.txt"       # Ear looks for it: last of all
    assert all("/" not in n and len(sha) == 64 for n, (_, sha) in setup_voice.FILES.items())
