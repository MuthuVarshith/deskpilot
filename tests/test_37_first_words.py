"""What a person says right after pressing Speak must not be lost."""

import base64
import wave

import numpy as np
import pytest

from tests import test_19_panel as panel
from tests.test_19_panel import browser_tool, desk  # noqa: F401

pytestmark = panel.pytestmark
RATE, STEP = 48000, 0.25                          # the pretend microphone plays another tone each step


def tone(k):
    return 300 + 150 * k


@pytest.fixture
def steps(tmp_path_factory, monkeypatch):
    """The file starts when the microphone opens, so a tone tells how much later it was recorded."""
    file = tmp_path_factory.mktemp("sound") / "steps.wav"
    t = np.arange(int(RATE * STEP)) / RATE
    sound = np.concatenate([np.sin(2 * np.pi * tone(k) * t) for k in range(40)]) * 12000
    with wave.open(str(file), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes(sound.astype("<i2").tobytes())
    monkeypatch.setattr(panel, "PANEL", [
        *panel.PANEL, f"--use-file-for-fake-audio-capture={file}%noloop"])


def keep(p):
    real = p.core.pool.call

    def call(kind, req, timeout):
        if kind == "read-voice" and "pcm" in req:
            with open(p.data / "heard.pcm", "ab") as f:
                f.write(base64.b64decode(req["pcm"]))
        return real(kind, req, timeout)
    p.core.pool.call = call


def test_the_first_words_are_recorded(steps, desk):  # noqa: F811
    d = desk(change=keep)
    d.open()
    d.page.get_by_role("button", name="Speak").click()
    done = d.page.get_by_role("button", name="Finish speaking")
    done.wait_for()
    panel.time.sleep(3)
    done.click()
    d.until(d.page.get_by_label("What should DeskPilot do?").input_value)
    x = np.frombuffer((d.e.data / "heard.pcm").read_bytes(), "<i2").astype(float)
    n, found = 1600, []                           # looked at in tenths of a second
    for i in range(0, len(x) - n, n):
        part = x[i:i + n]
        k = (np.argmax(np.abs(np.fft.rfft(part * np.hanning(n)))) * 16000 / n - 300) / 150
        found.append(round(float(k) * STEP, 2) if np.abs(part).max() > 500 else None)
    print("where each tenth of a second comes from:", found)
    first = next((t for t in found if t is not None), None)
    assert first is not None, "only silence"
    assert first <= 0.5 and found.index(first) <= 5, found
    d.quit()
