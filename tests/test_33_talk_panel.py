"""The panel's side of a conversation: one press starts it, and speaking interrupts DeskPilot.

The core's side is a stand-in here. A tone in the page takes the place of the person's voice, so
echo and real rooms are NOT TESTED here.
"""

import base64
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from deskpilot.core.talk import SAY
from test_19_panel import DESKTOP, browser_tool, desk, pytestmark  # noqa: F401

NODE = shutil.which("node")


# -- the speech finder alone ---------------------------------------------------------

def find(js):
    """`js` uses say(ms, loud) and gives back `out`: when things happened, and how long a piece is."""
    code = """import { Finder } from %s;
      const f = new Finder(), out = [], pauses = []; let at = 0;
      const say = (ms, loud) => { for (let i = 0; i < ms / 20; i++) {
        const r = f.hear(new Float32Array(320).map((_, k) => loud * (k %% 2 ? 1 : -1)));
        at += 20;
        if (r) (r.kind === "pause" ? pauses : out).push(
          [r.kind, at, r.sound ? r.sound.length / 16 : 0, r.same]); } };
      %s; console.log(JSON.stringify(out));""" % (
        json.dumps((DESKTOP / "src" / "finder.ts").as_uri()), js)
    r = subprocess.run([NODE, "--no-warnings", "--experimental-strip-types", "--input-type=module",
                        "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_speech_is_found_with_a_little_before_and_after():
    (a, begun, _, _), (b, ended, ms, _) = find("say(2000, .001); say(1000, .1); say(2000, .001)")
    assert (a, b) == ("begin", "end")
    assert begun == 2100 and ended == 3700
    assert ms == 300 + 1000 + 700


def test_a_pause_inside_a_sentence_does_not_end_it():
    got = find("say(500, .001); say(600, .1); say(500, .001); say(600, .1); say(900, .001)")
    assert [x[0] for x in got] == ["begin", "end"]


def test_a_pause_is_told_once_and_known_at_the_end():
    got = find("say(500, .001); say(600, .1); say(500, .001); say(600, .1); say(900, .001); "
               "out.push(...pauses)")
    assert got[1][0] == "end" and got[1][3] is True       # the last pause had all the words
    assert [x[:2] for x in got[2:]] == [["pause", 1340], ["pause", 2440]]
    assert find("say(500, .001); say(600, .1); say(300, .001); say(100, .1); say(900, .001); "
                "out.push(...pauses)")[2:][0][1] == 1340
    # cut because it is too long: the last words are not in any pause
    assert find("say(500, .001); say(600, .1); say(300, .001); say(29000, .1)")[1][3] is False
    assert find("say(500, .001); say(140, .5); say(2000, .001); out.push(...pauses)")[-1][0] == "drop"
    assert find("say(500, .001); say(13000, .1); say(300, .001); out = pauses".replace(
        "out = pauses", "out.length = 0; out.push(...pauses)")) == []


def test_a_click_is_nothing_and_a_knock_is_dropped():
    assert find("say(500, .001); say(60, .5); say(2000, .001)") == []
    assert [x[0] for x in find("say(500, .001); say(160, .5); say(2000, .001)")] == ["begin", "drop"]


def test_speech_never_gets_longer_than_the_core_takes():
    got = [x for x in find("say(500, .001); for (let i = 0; i < 40; i++) { say(900, .1); "
                           "say(100, .001); }") if x[0] == "end"]
    assert got[0][2] == 29_000 and all(x[2] <= 29_000 for x in got)


def test_a_fan_becomes_part_of_the_room():
    """The first sound of it may count as speech. After that only a voice above it does."""
    got = find("say(500, .001); say(60000, .03); out.length = 0; say(3000, .03); say(1000, .3); "
               "say(1000, .03)")
    assert [x[0] for x in got] == ["begin", "end"]


def test_while_deskpilot_speaks_only_a_louder_voice_counts():
    assert find("say(500, .001); f.overUs = true; say(1000, .012); say(1000, .001)") == []
    assert find("say(500, .001); f.overUs = true; say(1000, .1)")[0][0] == "begin"


def test_a_voice_repeats_itself_and_noise_does_not():
    """Only then a piece of sound may go to a service on the internet."""
    code = """import { voiced } from %s;
      const at = (f) => Float32Array.from({ length: 640 }, (_, i) => f(i / 16000));
      const sin = (hz) => (t) => Math.sin(2 * Math.PI * hz * t);
      let seed = 1; const noise = () => { seed = seed * 16807 %% 2147483647; return seed / 1073741824 - 1; };
      const vowel = (hz) => (t) => [1, 2, 3, 4, 5, 6].reduce((s, n) => s + sin(hz * n)(t) / n, 0)
        + 0.3 * noise();
      let low = 0; const rumble = () => (low = low * 0.99 + noise() * 0.01);
      console.log(JSON.stringify([[90, 120, 180, 240, 330].map((hz) => voiced(at(vowel(hz)))),
        [voiced(at(noise)), voiced(at(sin(50))), voiced(at(() => 0)), voiced(at((t) => t * 900 %% 1
          < 0.02 && t < 0.002 ? 1 : noise() * 0.01))]]));""" % json.dumps(
        (DESKTOP / "src" / "finder.ts").as_uri())
    r = subprocess.run([NODE, "--no-warnings", "--experimental-strip-types", "--input-type=module",
                        "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [[True] * 5, [False] * 4]


# -- in the real panel ------------------------------------------------------------------

def tone(seconds, rate=22050):
    return base64.b64encode(b"\x00\x10\x00\xf0" * int(seconds * rate / 2)).decode()


def pretend(p):
    """In place of the core's talk calls. The test writes what is heard and what is said."""
    folder, calls, view = p.data, p.shell_calls, p.view
    state = {"on": False, "bytes": 0, "lines": []}

    def note(what, **more):
        with (folder / "talk.jsonl").open("a") as f:
            f.write(json.dumps([time.time(), what, more]) + "\n")

    def take(name, otherwise):
        try:
            all_ = json.loads((folder / name).read_text())
        except OSError:
            return otherwise
        if not all_:
            return otherwise
        (folder / f"{name}.new").write_text(json.dumps(all_[1:]))
        os.replace(folder / f"{name}.new", folder / name)
        return all_[0]

    def switch(on):
        state["on"] = on
        note("on" if on else "off")
        r = take("refuse", None) if on else None
        if r:
            state["on"] = False
        return r

    def heard(pcm, more):
        state["bytes"] += len(base64.b64decode(pcm))
        if more:
            return {}
        r = take("answers", {"text": "hello"})
        time.sleep(r.pop("after", 0))
        note("heard", seconds=state["bytes"] / 32000, **r)
        state["bytes"] = 0
        if "text" in r:
            state["lines"].append({"who": "YOU", "text": r["text"]})
        return r

    def heard_all(pcm, more, same=None):
        if same is None:
            return heard(pcm, more)
        note("same", id=same)
        return heard("", False)

    def pause(pcm):
        """Nothing, unless the test says what counts already."""
        r = take("pauses", {"refused": "SPEECH_PROGRAM_FAILED"})
        note("pause", seconds=len(base64.b64decode(pcm)) / 32000, **r)
        return r

    def following():
        x = take("says", None)
        if x:
            note("next", id=x["id"])
            state["lines"].append({"who": "DESKPILOT", "text": x["text"]})
            x = {**x, "pcm": tone(x.pop("seconds")), "rate": 22050}
        return x

    def waiting():
        try:
            return len(json.loads((folder / "says").read_text()))
        except OSError:
            return 0

    p.shell_calls = lambda: {
        **calls(), "talk.on": lambda: switch(True), "talk.off": lambda: switch(False),
        "talk.heard": heard_all, "talk.pause": pause, "talk.next": following, "talk.go": lambda id: note("go", id=id) or take("busy", None)}
    p.view = lambda: {**view(), "talk": {"on": state["on"], "waiting": waiting(),
                                         "lines": state["lines"][-6:]}}


VOICE = """() => {
  const c = new AudioContext(), o = c.createOscillator(), g = c.createGain();
  g.gain.value = 0;
  const media = navigator.mediaDevices;
  window.voice = (loud) => { g.gain.value = loud; };
  window.tracks = [];
  o.connect(g); o.start();
  const none = c.createConstantSource(); none.offset.value = 0; none.start();
  media.getUserMedia = async () => {
    const to = c.createMediaStreamDestination();
    g.connect(to); none.connect(to);
    window.tracks.push(...to.stream.getTracks());
    return to.stream;
  };
}"""


class Talking:
    def __init__(self, d):
        self.d, self.page, self.data = d, d.page, d.e.data
        self.page.evaluate(VOICE)

    def put(self, name, what):
        (self.data / f"{name}.t").write_text(json.dumps(what))
        os.replace(self.data / f"{name}.t", self.data / name)

    def log(self, what=None):
        try:
            rows = [json.loads(x) for x in (self.data / "talk.jsonl").read_text().splitlines()]
        except OSError:
            rows = []
        return [r for r in rows if what in (None, r[1])]

    def say(self, seconds=0.6, loud=0.3):
        self.page.evaluate(f"voice({loud})")
        time.sleep(seconds)
        self.page.evaluate("voice(0)")

    def start(self):
        self.d.open()
        self.page.get_by_role("button", name="Talk with DeskPilot").click()
        self.state("Listening")

    def state(self, word, limit=10):
        self.page.get_by_label("Talk", exact=True).get_by_text(word, exact=True).wait_for(
            timeout=limit * 1000)

    def closed(self, word, limit=10):
        self.page.get_by_role("button", name=f"The microphone is on. {word}").wait_for(
            timeout=limit * 1000)

    def shot(self, name):
        if not (folder := os.environ.get("DESKPILOT_SHOTS")):
            return
        w, h = self.page.evaluate("[innerWidth, innerHeight]")
        r = self.page.context.new_cdp_session(self.page).send("Page.captureScreenshot", {
            "clip": {"x": 0, "y": 0, "width": w, "height": h, "scale": 2}})
        (Path(folder) / f"{name}.png").write_bytes(base64.b64decode(r["data"]))

    def live(self):
        return self.page.evaluate("tracks.filter((t) => t.readyState === 'live').length")

    def count(self, what, n, limit=10):
        self.d.until(lambda: len(self.log(what)) >= n, limit)
        return self.log(what)


@pytest.fixture
def talk(desk):  # noqa: F811
    return lambda **kw: Talking(desk(agent=kw.pop("agent", "none"), change=pretend, **kw))


def test_the_real_way_to_the_microphone(desk):  # noqa: F811
    """The browser's own pretend microphone, through the gate that refuses it at other times."""
    d = desk(agent="none", change=pretend)
    ask = """navigator.mediaDevices.getUserMedia({audio: true}).then((m) => {
        m.getTracks().forEach((t) => t.stop()); return 'open'; }, (e) => e.name)"""
    assert d.page.evaluate(ask) == "NotAllowedError"
    d.page.evaluate("""() => { const m = navigator.mediaDevices, real = m.getUserMedia.bind(m);
        window.tracks = []; window.asked = [];
        m.getUserMedia = async (x) => { asked.push(x); const s = await real(x);
          tracks.push(...s.getTracks()); return s; }; }""")
    t = Talking.__new__(Talking)
    t.d, t.page, t.data = d, d.page, d.e.data
    d.open()
    d.page.get_by_role("button", name="Talk with DeskPilot").click()
    d.page.get_by_role("button", name="End the talk").wait_for()
    d.until(lambda: t.live() == 1)
    assert d.page.evaluate("asked[0].audio.echoCancellation") is True
    assert d.page.get_by_role("button", name="Speak").is_disabled()          # one at a time
    d.until(lambda: d.page.evaluate(ask) == "NotAllowedError")               # closed right after
    d.page.get_by_role("button", name="End the talk").click()
    d.until(lambda: t.live() == 0)
    d.until(lambda: t.log("off"))
    assert d.page.get_by_role("button", name="Speak").is_enabled()
    d.quit()


def test_a_talk_goes_on_while_the_panel_is_closed(talk):
    t = talk()
    t.put("answers", [{"text": "open notepad"}])
    t.start()
    t.shot("talk-listening")
    t.page.evaluate("voice(.3)")
    t.state("Hearing you")
    t.shot("talk-hearing")
    time.sleep(0.4)
    t.page.evaluate("voice(0)")
    assert 0.3 < t.count("heard", 1)[0][2]["seconds"] < 6
    t.page.get_by_text("open notepad").wait_for()
    t.page.get_by_role("button", name="Close").click()
    t.closed("Listening")
    time.sleep(0.3)
    t.shot("talk-closed-listening")
    t.page.evaluate("voice(.3)")
    t.closed("Hearing you")
    t.shot("talk-closed-hearing")
    time.sleep(0.4)
    t.page.evaluate("voice(0)")
    t.count("heard", 2)
    t.put("says", [{"id": "a", "text": "I opened it.", "seconds": 1.5, "starts": False}])
    t.closed("Speaking")
    t.shot("talk-closed-speaking")
    t.d.open()
    t.state("Speaking")
    t.shot("talk-speaking")
    t.page.get_by_role("button", name="End the talk").click()
    t.d.until(lambda: t.live() == 0)
    n = len(t.log("heard"))
    t.say()
    time.sleep(1.2)
    assert len(t.log("heard")) == n                       # nothing listens any more
    t.d.quit()


PLAYED = """() => {                                       // the page's own clock, in seconds
  const now = () => performance.now() / 1000, start = AudioBufferSourceNode.prototype.start;
  window.played = []; window.stills = [];
  AudioBufferSourceNode.prototype.start = function (...x) {
    const p = { from: now(), to: null, sound: this.buffer.duration };
    played.push(p);
    this.addEventListener('ended', () => { p.to = now(); });
    if (played.length === 1) this.context.addEventListener('statechange', () => {
      if (this.context.state === 'suspended') stills.push({ from: now(), to: null });
      else if (stills.length) stills.at(-1).to ??= now(); });
    return start.apply(this, x); };
}"""


def test_speaking_over_it_pauses_and_a_noise_lets_it_go_on(talk):
    """Measured in the page. This process can see “Speaking” so late that its own clock is wrong."""
    t = talk()
    t.page.evaluate(PLAYED)
    t.put("answers", [{"refused": "NOTHING_HEARD"}])
    t.start()                                             # first, or “Listening” may be over at once
    t.put("says", [{"id": "a", "text": "A long answer", "seconds": 3, "starts": False},
                   {"id": "b", "text": "and its end", "seconds": 0.3, "starts": False}])
    t.state("Speaking")
    t.say(0.5)
    t.count("heard", 1)
    t.state("Speaking")                                   # it goes on where it was
    t.count("next", 2)
    t.state("Listening")
    (a, b), (still,) = t.page.evaluate("[played, stills]")
    silent = still["to"] - still["from"]
    print(a, b, still)
    assert a["from"] < still["from"] and still["to"] < a["to"]        # in the middle of the answer
    assert silent > 0.8                                   # while the person spoke, and 0.7 s more
    assert a["to"] - a["from"] > a["sound"] + silent - 0.1            # and nothing of it was lost
    assert b["from"] >= a["to"] - 0.01 and b["to"] - b["from"] > b["sound"] - 0.1
    t.d.quit()


def test_real_words_drop_the_rest(talk):
    t = talk()
    t.put("answers", [{"text": "no, the other file"}])
    t.start()
    t.put("says", [{"id": "a", "text": "A very long answer", "seconds": 8, "starts": True}])
    t.state("Speaking")
    begun = time.time()
    t.say(0.5)
    t.count("heard", 1)
    t.state("Listening")
    assert time.time() - begun < 6
    time.sleep(2)
    assert not t.log("go")                                # what it had offered to start is off
    t.d.quit()


def test_a_task_starts_only_when_the_person_does_not_object(talk):
    t = talk()
    t.put("says", [{"id": "a", "text": "You want: notepad.", "seconds": 0.3, "starts": True}])
    t.start()
    (at, _, said), (went, _, go) = t.count("next", 1)[0], t.count("go", 1)[0]
    assert said["id"] == go["id"] == "a" and went - at > 0.3 + 1.1
    t.d.until(lambda: t.page.evaluate("innerHeight") < 60)       # out of the way

    t.page.evaluate("""() => { const real = window.setTimeout;        // a slow test needs longer
        window.setTimeout = (f, ms, ...x) => real(f, ms === 1200 ? 4000 : ms, ...x); }""")
    t.put("answers", [{"refused": "NOTHING_HEARD", "after": 0.5}, {"text": "wait"}])
    t.put("says", [{"id": "b", "text": "You want: paint.", "seconds": 1, "starts": True}])
    t.closed("Speaking")
    t.closed("Listening")
    t.say(0.4)                                            # a noise: the wait begins again
    noise = t.count("heard", 1)[0][0]
    assert t.count("go", 2)[1][0] - noise > 3.9

    t.put("says", [{"id": "c", "text": "You want: chess.", "seconds": 1, "starts": True}])
    t.closed("Speaking")
    t.closed("Listening")
    t.say(0.4)
    t.count("heard", 2)
    time.sleep(4.5)
    assert [x[2]["id"] for x in t.log("go")] == ["a", "b"]
    t.d.open()
    t.d.quit()


def test_a_spoken_stop_is_the_real_stop(talk):
    t = talk(agent="send")
    t.d.ask_open()
    t.page.get_by_label("Needs your answer").wait_for(timeout=30_000)
    t.put("answers", [{"text": "stop", "stop": True}])
    t.page.get_by_role("button", name="Talk with DeskPilot").click()
    t.state("Listening")
    t.shot("talk-busy")
    t.say()
    t.page.get_by_role("heading", name="Stopped").wait_for()
    t.d.until(lambda: t.live() == 0)                      # and the talk is over
    t.d.until(lambda: t.log("off"))
    t.d.quit()


def test_a_simple_command_and_a_stop_count_at_the_first_pause(talk):
    t = talk()
    t.put("pauses", [{"id": "p1", "started": True}])
    t.put("answers", [{"text": "open notepad"}])
    t.start()
    t.say(0.5)
    at = t.count("pause", 1)[0][0]
    t.d.until(lambda: t.page.evaluate("innerHeight") < 60)       # out of the way at once
    t.count("heard", 1)
    (same_at, _, same), = t.log("same")                   # not recognised a second time
    assert same["id"] == "p1" and same_at - at > 0.3

    t.put("pauses", [{"refused": "NOTHING_HEARD"}])       # a noise is a noise at the end too
    t.say(0.5)
    t.count("pause", 2)
    time.sleep(1)
    assert len(t.log("heard")) == 1

    t.put("pauses", [{"id": "p3", "stop": True}])
    t.page.evaluate("voice(.3)")
    time.sleep(0.5)
    t.page.evaluate("voice(0)")
    t.count("pause", 3)
    t.d.until(lambda: t.live() == 0)                      # stopped, so the talk is over
    t.d.until(lambda: t.log("off"))
    t.d.open()
    t.d.quit()


def test_what_starts_waits_for_the_simple_beginning_of_the_sentence(talk):
    t = talk()
    t.put("busy", [{"refused": "BUSY"}, {"refused": "BUSY"}])
    t.put("says", [{"id": "a", "text": "You want: more.", "seconds": 0.3, "starts": True}])
    t.start()
    assert [x[2]["id"] for x in t.count("go", 3)] == ["a", "a", "a"]
    time.sleep(0.6)
    assert len(t.log("go")) == 3
    t.d.open()
    t.d.quit()


def test_what_is_missing_is_said_and_the_microphone_stays_off(talk):
    t = talk()
    t.put("refuse", [{"refused": "NO_VOICE_MODEL"}, {"refused": "NO_SPEECH_MODEL"}])
    t.d.open()
    for _ in range(2):                                    # not a message but the way out of it
        t.page.get_by_role("button", name="Talk with DeskPilot").click()
        t.page.get_by_role("heading", name="Set up voice with Google Gemini").wait_for()
        t.page.get_by_role("button", name="Not now").click()
        t.page.get_by_role("heading", name="Set up voice").wait_for(state="detached")
    assert t.live() == 0 and not t.page.evaluate("tracks.length")
    t.page.evaluate("""() => {
        navigator.mediaDevices.getUserMedia = async () => { throw new Error('x') } }""")
    t.page.get_by_role("button", name="Talk with DeskPilot").click()
    t.page.get_by_text("No microphone could be used").wait_for()
    assert t.page.get_by_role("button", name="Talk with DeskPilot").is_enabled()
    t.d.quit()


def test_it_ends_by_itself_when_nobody_speaks(talk):
    t = talk()
    t.page.evaluate("""() => { const real = window.setTimeout;
        window.setTimeout = (f, ms, ...x) => real(f, ms === 180000 ? 1500 : ms, ...x); }""")
    t.start()
    t.page.get_by_text("nobody spoke for 3 minutes").wait_for()
    t.d.until(lambda: t.live() == 0)
    t.d.quit()


def test_a_long_piece_goes_in_parts(talk):
    """More than one message may hold. The core gets all of it."""
    t = talk()
    t.start()
    for _ in range(17):
        t.say(0.9)
        time.sleep(0.1)
    assert 16.5 < t.count("heard", 1)[0][2]["seconds"] < 24
    t.d.quit()


# -- the panel, the real conversation in the core and the real agent process ----------------

def only_the_models(p):
    """Everything is real but the speech models: the sound is loud or not, and the words are in
    a file."""
    real, sizes = p.core.pool.call, []
    speech = p.data.parent / "speech"
    (speech / "rasa").mkdir(parents=True, exist_ok=True)
    (speech / "tokens.txt").write_text("x")
    (speech / "rasa" / "tokens.txt").write_text("x")

    def call(kind, req, timeout):
        if kind == "read-voice" and req.get("load"):
            return {"outcome": "RESPONDED", "detail_code": "OK", "body": None}
        if kind == "read-voice":
            assert req["live"] is True
            sizes.append(len(req["pcm"]))
            if req["more"]:
                return {"outcome": "RESPONDED", "detail_code": "OK", "body": None}
            words = json.loads((p.data / "words").read_text())
            (p.data / "words").write_text(json.dumps(words[1:]))
            return {"outcome": "RESPONDED", "detail_code": "OK",
                    "body": {"text": words[0], "doubtful": False}} if words[0] else {
                        "outcome": "NOT_SENT", "detail_code": "NOTHING_HEARD"}
        if kind == "read-speak":
            with (p.data / "spoken").open("a", encoding="utf-8") as f:
                f.write(json.dumps([req["lang"], req["text"]]) + "\n")
            return {"outcome": "RESPONDED", "detail_code": "OK",
                    "body": {"pcm": tone(0.6), "rate": 22050}}
        return real(kind, req, timeout)
    p.core.pool.call = call


def test_a_spoken_wish_is_corrected_done_and_answered_aloud(desk):  # noqa: F811
    def says(action, reason, arguments=None):
        return {"text": json.dumps({"action": action, "arguments": arguments or {},
                                    "reason": reason, "expected_effect": {}}),
                "wants_action": True}
    d = desk(agent="model", change=only_the_models, script=[
        says("finish", "నేను సిద్ధంగా ఉన్నాను.")])
    t = Talking(d)
    t.put("words", ["నోట్‌ప్యాడ్ తెరిచి పాట రాయి", "", "కాదు, నువ్వు సిద్ధమా"])
    ready = [SAY[x][y] for x in SAY for y in ("hello", "ok", "done")]        # made beforehand
    spoken = lambda: [json.loads(x) for x in (  # noqa: E731
        d.e.data / "spoken").read_text("utf-8").splitlines() if json.loads(x)[1] not in ready] \
        if (d.e.data / "spoken").exists() else []
    t.start()
    t.say()
    d.until(lambda: spoken(), 10)
    assert spoken()[0][0] == "te" and "నోట్‌ప్యాడ్ తెరిచి పాట రాయి" in spoken()[0][1]
    left = lambda: len(json.loads((d.e.data / "words").read_text()))  # noqa: E731
    t.say()                                               # a noise while it reads back
    d.until(lambda: left() == 1)
    t.say()                                               # and then other words
    d.until(lambda: any("సిద్ధమా" in x for _, x in spoken()), 10)
    d.until(lambda: any("నేను సిద్ధంగా ఉన్నాను" in x for _, x in spoken()), 30)
    sent = (d.e.data.parent / "sent.jsonl").read_text("utf-8")
    assert "సిద్ధమా" in json.dumps(json.loads(sent.splitlines()[0]), ensure_ascii=False)
    assert "తెరిచి" not in sent.splitlines()[0].split("earlier_talk")[0]   # never became a task
    t.closed("Listening")                                 # the panel went out of the way
    d.open()
    d.page.get_by_text("Nothing was done").wait_for()
    t.shot("talk-answered")
    d.page.get_by_role("button", name="End the talk").click()
    d.until(lambda: t.live() == 0)
    d.quit()
