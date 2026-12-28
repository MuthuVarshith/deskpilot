// A conversation: the microphone stays on from one press to the next. It lives beside the page's
// parts, so it goes on while the panel is closed. Only pieces with speech in them leave this file.
import { Finder, RATE } from "./finder";
import type { Bridge, Heard, Said, View } from "./types";
import { pause as pauseWindows, voiceFor } from "./voice";

const PIECE = 480_000;                                      // bytes; one message is limited to 1 MB
const OBJECT = 1200;                                        // ms to object before a task starts
const SILENCE = 180_000;                                    // ms without speech until it ends
const SOON = 3 * RATE;                                      // longer pieces go online only once
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

export type Mood = "off" | "starting" | "listening" | "hearing" | "thinking" | "speaking";

export function pcm16(sound: Float32Array): Uint8Array {
  const pcm = new DataView(new ArrayBuffer(sound.length * 2));
  sound.forEach((x, i) => pcm.setInt16(i * 2, Math.max(-1, Math.min(1, x)) * 32767, true));
  return new Uint8Array(pcm.buffer);
}

const base64 = (b: Uint8Array) => {
  let s = "";
  for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode(...b.subarray(i, i + 8192));
  return btoa(s);
};

/** Sends sound in parts, and gives the answer to the last one. */
export async function inParts<T extends { refused?: string }>(
  pcm: Uint8Array, send: (part: string, more: boolean) => Promise<T>): Promise<T> {
  for (let i = 0; ; i += PIECE) {
    const more = i + PIECE < pcm.length;
    const r = await send(base64(pcm.subarray(i, i + PIECE)), more);
    if (!more || r.refused !== undefined) return r;
  }
}

/** All that belongs to one conversation. Ending it throws all of it away. */
type Session = {
  mic: MediaStream; ears: AudioContext; mouth: AudioContext; finder: Finder;
  hearing: boolean;                                         // the person speaks now
  asked: number;                                            // pieces the core is still working on
  early: Promise<Heard> | null;                             // the words up to the last pause
  begun: number;                                            // how often the person began to speak
  turn: number;                                             // goes up when the rest is not wanted
  playing: { stop: () => void; loud: boolean } | null;
  line: Promise<unknown>;                                   // sound for the service, in its order
  pumping: boolean;
  seen: boolean;                                            // the core has said that it is on
  timer?: number;
};

export class Talk {
  mood: Mood = "off";
  problem = "";
  shown = "";                                               // a sentence that nobody can say aloud
  private s: Session | null = null;
  private tries = 0;                                        // a press during the start ends it too
  private view: View | null = null;
  private listeners = new Set<() => void>();
  private free: (() => void)[] = [];                        // who waits until nobody speaks

  constructor(private dp: Bridge) {}

  subscribe = (f: () => void) => { this.listeners.add(f); return () => { this.listeners.delete(f); }; };
  look = () => `${this.mood} ${this.problem} ${this.shown}`;

  private tell(problem = this.problem): void {
    const s = this.s;
    this.problem = problem;
    if (s) {
      s.finder.overUs = !!s.playing?.loud;
      this.mood = s.hearing ? "hearing" : s.asked ? "thinking" : s.playing ? "speaking" : "listening";
    }
    this.listeners.forEach((f) => f());
  }

  async press(): Promise<void> {
    if (this.mood !== "off") return this.end();
    const mine = ++this.tries;
    this.mood = "starting";
    this.tell("");
    let mic: MediaStream | null = null, why = "";
    try {
      const r = await this.dp.talkOn();
      if (r?.refused !== undefined) why = r.refused;
      else if (mine === this.tries) {
        await this.dp.listen(true);                         // only while the microphone is asked for
        mic = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1,
          echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
          .catch(() => { why = "NO_MICROPHONE"; return null; });
      }
      if (mic && mine === this.tries) await this.begin(mic, mine);
    } catch { why = "TALK"; }
    if (mine === this.tries) await this.dp.listen(false).catch(() => undefined);
    if (this.s && this.s.mic === mic) return;
    mic?.getTracks().forEach((t) => t.stop());
    if (mine !== this.tries) return;                        // ended meanwhile, by the person
    await this.end(why || "TALK");
  }

  private async begin(mic: MediaStream, mine: number): Promise<void> {
    const ears = new AudioContext({ sampleRate: RATE }), mouth = new AudioContext();
    try {
      await ears.audioWorklet.addModule("ears.js");
      if (mine !== this.tries) throw new Error("ended");
    } catch (e) {
      void ears.close();
      void mouth.close();
      throw e;
    }
    const s: Session = { mic, ears, mouth, finder: new Finder(), hearing: false, asked: 0, begun: 0,
      early: null, turn: 0, playing: null, line: Promise.resolve(), pumping: false, seen: false };
    const node = new AudioWorkletNode(ears, "ears", { numberOfOutputs: 0 });
    node.port.onmessage = (e: MessageEvent<Float32Array>) => { if (this.s === s) this.frame(s, e.data); };
    ears.createMediaStreamSource(mic).connect(node);
    mic.getTracks().forEach((t) => { t.onended = () => { if (this.s === s) void this.end("NO_MICROPHONE"); }; });
    this.s = s;
    voiceFor("en");                                         // Windows gives its list a little later
    this.awake(s);
    this.tell();
  }

  private get where() {
    return this.view?.talk?.where ?? (this.view?.online_speech ? "ONLINE" : "LAPTOP");
  }

  /** One after the other, so that neither the parts nor the answers of two pieces mix. */
  private online(s: Session, sound: Float32Array, pause: boolean): Promise<Heard> {
    const r = s.line.then((): Promise<Heard> => this.s !== s || this.where !== "ONLINE"
      ? Promise.resolve({ refused: "HELD_BACK" })
      : inParts(pcm16(sound), (part, more) => this.dp.talkOnline(part, more, pause)));
    s.line = r.catch(() => undefined);
    return r;
  }

  /** The person has seen the problem. */
  forget(): void { this.tell(""); }

  /** The microphone is really off after this, not only unused. */
  async end(problem = ""): Promise<void> {
    this.tries += 1;
    const s = this.s;
    this.s = null;
    this.mood = "off";
    if (s) {
      clearTimeout(s.timer);
      s.mic.getTracks().forEach((t) => { t.onended = null; t.stop(); });
      this.drop(s);
      void s.ears.close();
      void s.mouth.close();
    }
    this.release();
    this.tell(problem);
    await this.dp.listen(false).catch(() => undefined);
    await this.dp.talkOff().catch(() => undefined);
  }

  /** What the core shows. It may have something to say, or have ended the conversation. */
  seen(v: View | null): void {
    const stopped = !!v?.stopped && !this.view?.stopped;
    this.view = v;
    const s = this.s;
    if (!s || !v) return;
    if (v.talk?.on) s.seen = true;
    if (stopped || (s.seen && !v.talk?.on)) return void this.end();
    if (v.talk?.waiting) void this.pump(s);
  }

  private awake(s: Session): void {
    clearTimeout(s.timer);
    s.timer = window.setTimeout(() => { if (this.s === s) void this.end("SILENCE"); }, SILENCE);
  }

  private frame(s: Session, x: Float32Array): void {
    if (this.where === "SCREEN") {                          // what they say now is for nobody
      s.finder.reset();
      if (s.hearing) { s.hearing = false; this.settle(s); }
      return;
    }
    const found = s.finder.hear(x), online = this.where === "ONLINE";
    if (!found) return;
    if (found.kind === "begin") {
      s.hearing = true;
      s.early = null;
      s.begun += 1;
      void s.mouth.suspend();
      pauseWindows(true);
      return this.tell();
    }
    if (found.kind === "pause") {
      if (online) {                                         // each piece is a paid request
        s.early = null;                                     // an older one lacks the last words
        if (!found.voice || found.sound.length > SOON) return;
        s.early = this.online(s, found.sound, true);
        s.early.then((r) => { if (this.s === s) void this.act(s, r); }, () => undefined);
        return;
      }
      // One after the other, so that the parts of two pieces never mix.
      const before = s.early ?? Promise.resolve();
      s.early = before.catch(() => undefined).then(() => this.dp.talkPause(base64(pcm16(found.sound))));
      s.early.then((r) => { if (this.s === s) void this.act(s, r); }, () => undefined);
      return;
    }
    s.hearing = false;
    if (found.kind === "end" && (found.voice || !online)) void this.heard(s, found.sound, found.same);
    else this.settle(s);
  }

  /** What counts at once: a stop, or a simple command that the core has started. */
  private async act(s: Session, r: Heard): Promise<string> {
    if (r.started) this.dp.setShape("bar");                  // out of the way while it works
    if (!r.stop) return "";
    this.drop(s);
    if (await this.dp.stop().catch(() => false)) return "";
    this.tell("STOP");
    return "STOP";
  }

  /** The whole sentence. If nothing came after the last pause, the core knows the words already. */
  private async words(s: Session, sound: Float32Array, same: boolean): Promise<Heard> {
    const early = await s.early?.catch(() => null);
    if (same && early?.refused === "NOTHING_HEARD") return early;
    if (same && early?.id) {
      const r = await this.dp.talkHeard("", false, early.id);
      if (r.refused !== "OLD_PAUSE") return r;
    }
    return this.where === "LAPTOP" ? inParts(pcm16(sound), this.dp.talkHeard)
      : this.online(s, sound, false);
  }

  private async heard(s: Session, sound: Float32Array, same: boolean): Promise<void> {
    s.asked += 1;
    this.tell("");
    let problem = "";
    try {
      const r = await this.words(s, sound, same);
      if (this.s !== s) return;
      problem = await this.act(s, r);
      if (r.stop) { /* done */ } else if (r.refused === undefined) this.drop(s);
      else if (r.refused !== "NOTHING_HEARD")
        problem = r.refused === "HELD_BACK" ? "ON_SCREEN" : r.refused;
      if (r.refused === undefined) this.awake(s);
    } catch { problem = "TALK"; }
    s.asked -= 1;
    if (this.s !== s) return;
    this.settle(s, problem);
    void this.pump(s);
  }

  /** Nobody speaks and nothing is being understood: DeskPilot may speak again. */
  private settle(s: Session, problem = this.problem): void {
    if (!s.hearing && !s.asked) {
      void s.mouth.resume();
      pauseWindows(false);
      this.release();
    }
    this.tell(problem);
  }

  private release(): void { this.free.splice(0).forEach((f) => f()); }

  private quiet(s: Session): Promise<void> | undefined {
    return this.s === s && (s.hearing || s.asked)
      ? new Promise((done) => { this.free.push(done); }) : undefined;
  }

  /** The person said something else: what DeskPilot was saying is not wanted any more. */
  private drop(s: Session): void {
    s.turn += 1;
    s.playing?.stop();
  }

  /** What the core wants to say, with its sound if the chosen service makes one. */
  private async next(): Promise<Said | { refused: string } | null> {
    const x = await this.dp.talkNext();
    if (!x || x.refused !== undefined || !x.online) return x;
    const r = await this.dp.talkSay(x.id).catch(() => null);
    return r && "pcm" in r ? { ...x, ...r } : x;
  }

  /** Without a sound a voice of Windows speaks on this computer. Without that, the text is shown
   *  for as long as it takes to read it. */
  private say(s: Session, x: Said): Promise<void> {
    if (x.pcm !== undefined && x.rate) return this.play(s, x.pcm, x.rate);
    const voice = voiceFor(x.lang ?? "en");
    if (voice) return this.during(s, true, (done) => voice(x.text, done));
    this.shown = x.text;                                    // also in the bar, before work starts
    return this.during(s, false, (done) => {
      const timer = setTimeout(done, 1200 + 45 * x.text.length);
      return () => clearTimeout(timer);
    }).then(() => { this.shown = ""; this.tell(); });
  }

  /** `start` gives back how to stop it, and calls `done` when it ends by itself. */
  private during(s: Session, loud: boolean, start: (done: () => void) => () => void): Promise<void> {
    return new Promise((over) => {
      let ended = false;
      const done = () => {
        if (ended) return;
        ended = true;
        if (s.playing === mine) s.playing = null;
        if (this.s === s) { this.awake(s); this.tell(); }
        over();
      };
      const mine: Session["playing"] = { loud, stop: () => { halt(); done(); } };
      s.playing = mine;
      const halt = start(done);                             // waits while the person speaks
      this.tell();
    });
  }

  private play(s: Session, pcm: string, rate: number): Promise<void> {
    const raw = Uint8Array.from(atob(pcm), (c) => c.charCodeAt(0));
    const sound = new DataView(raw.buffer), n = raw.length >> 1;
    if (!n) return Promise.resolve();
    const b = s.mouth.createBuffer(1, n, rate), to = b.getChannelData(0);
    for (let i = 0; i < n; i++) to[i] = sound.getInt16(i * 2, true) / 32768;
    const p = s.mouth.createBufferSource();
    p.buffer = b;
    p.connect(s.mouth.destination);
    return this.during(s, true, (done) => {
      p.onended = done;
      p.start();
      return () => { p.onended = null; p.stop(); p.disconnect(); };
    });
  }

  /** Says everything that waits. Nothing is fetched while the person speaks, because their words
   *  can make it wrong. */
  private async pump(s: Session): Promise<void> {
    if (s.pumping) return;
    s.pumping = true;
    const next = () => ({ turn: s.turn, x: this.next() });
    let early: ReturnType<typeof next> | null = null;        // made while the last one is heard
    try {
      while (this.s === s) {
        while (s.hearing || s.asked) { await this.quiet(s); if (this.s !== s) return; }
        const { turn, x: coming } = early ?? next(), x = await coming;
        early = null;
        if (this.s !== s) return;
        if (!x) break;
        if (x.refused !== undefined) { this.tell(x.refused); break; }
        if (turn !== s.turn) continue;
        if (!(x as Said).starts) {                          // what starts work is always the last
          early = next();
          early.x.catch(() => undefined);                   // looked at when its turn comes
        }
        await this.say(s, x as Said);
        if (this.s === s && turn === s.turn && (x as Said).starts) await this.go(s, turn, (x as Said).id);
      }
    } catch { if (this.s === s) this.tell("TALK"); } finally { s.pumping = false; }
  }

  private async go(s: Session, turn: number, id: Said["id"]): Promise<void> {
    for (;;) {
      while (s.hearing || s.asked) { await this.quiet(s); if (this.s !== s) return; }
      if (turn !== s.turn) return;
      const begun = s.begun;
      await wait(OBJECT);
      if (this.s !== s || turn !== s.turn) return;
      if (begun === s.begun) break;
    }
    let r = await this.dp.talkGo(id);
    for (let i = 0; i < 40 && r?.refused === "BUSY"; i++) { // the beginning of it still runs
      await wait(250);
      if (this.s !== s || turn !== s.turn) return;
      r = await this.dp.talkGo(id);
    }
    if (this.s !== s) return;
    if (r?.refused !== undefined) this.tell(r.refused);
    else this.dp.setShape("bar");                            // out of the way while it works
  }
}
