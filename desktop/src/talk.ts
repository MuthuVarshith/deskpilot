// A conversation: the microphone stays on from one press to the next. It lives beside the page's
// parts, so it goes on while the panel is closed. Only pieces with speech in them leave this file.
import { Finder, RATE } from "./finder";
import type { Bridge, Heard, Said, View } from "./types";

const PIECE = 480_000;                                      // bytes; one message is limited to 1 MB
const OBJECT = 1200;                                        // ms to object before a task starts
const SILENCE = 180_000;                                    // ms without speech until it ends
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
  playing: AudioBufferSourceNode | null;
  pumping: boolean;
  seen: boolean;                                            // the core has said that it is on
  timer?: number;
};

export class Talk {
  mood: Mood = "off";
  problem = "";
  private s: Session | null = null;
  private tries = 0;                                        // a press during the start ends it too
  private view: View | null = null;
  private listeners = new Set<() => void>();
  private free: (() => void)[] = [];                        // who waits until nobody speaks

  constructor(private dp: Bridge) {}

  subscribe = (f: () => void) => { this.listeners.add(f); return () => { this.listeners.delete(f); }; };
  look = () => `${this.mood} ${this.problem}`;

  private tell(problem = this.problem): void {
    const s = this.s;
    this.problem = problem;
    if (s) {
      s.finder.overUs = s.playing !== null;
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
      early: null, turn: 0, playing: null, pumping: false, seen: false };
    const node = new AudioWorkletNode(ears, "ears", { numberOfOutputs: 0 });
    node.port.onmessage = (e: MessageEvent<Float32Array>) => { if (this.s === s) this.frame(s, e.data); };
    ears.createMediaStreamSource(mic).connect(node);
    mic.getTracks().forEach((t) => { t.onended = () => { if (this.s === s) void this.end("NO_MICROPHONE"); }; });
    this.s = s;
    this.awake(s);
    this.tell();
  }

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
    const found = s.finder.hear(x);
    if (!found) return;
    if (found.kind === "begin") {
      s.hearing = true;
      s.early = null;
      s.begun += 1;
      void s.mouth.suspend();
      return this.tell();
    }
    if (found.kind === "pause") {
      // One after the other, so that the parts of two pieces never mix.
      const before = s.early ?? Promise.resolve();
      s.early = before.catch(() => undefined).then(() => this.dp.talkPause(base64(pcm16(found.sound))));
      s.early.then((r) => { if (this.s === s) void this.act(s, r); }, () => undefined);
      return;
    }
    s.hearing = false;
    if (found.kind === "end") void this.heard(s, found.sound, found.same);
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
    return inParts(pcm16(sound), this.dp.talkHeard);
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
      else if (r.refused !== "NOTHING_HEARD") problem = r.refused;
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
    s.playing?.disconnect();
    s.playing?.onended?.(new Event("ended"));
  }

  private play(s: Session, x: Said): Promise<void> {
    const raw = Uint8Array.from(atob(x.pcm), (c) => c.charCodeAt(0));
    const sound = new DataView(raw.buffer), n = raw.length >> 1;
    if (!n) return Promise.resolve();
    const b = s.mouth.createBuffer(1, n, x.rate), to = b.getChannelData(0);
    for (let i = 0; i < n; i++) to[i] = sound.getInt16(i * 2, true) / 32768;
    const p = s.mouth.createBufferSource();
    p.buffer = b;
    p.connect(s.mouth.destination);
    return new Promise((done) => {
      p.onended = () => {
        p.onended = null;
        if (s.playing === p) s.playing = null;
        if (this.s === s) { this.awake(s); this.tell(); }
        done();
      };
      s.playing = p;
      p.start();                                            // stays still while the person speaks
      this.tell();
    });
  }

  /** Says everything that waits. Nothing is fetched while the person speaks, because their words
   *  can make it wrong. */
  private async pump(s: Session): Promise<void> {
    if (s.pumping) return;
    s.pumping = true;
    const next = () => ({ turn: s.turn, x: this.dp.talkNext() });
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
        await this.play(s, x as Said);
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
