// Finds where a person speaks, by loudness only. No sound is kept but a little before the start.
// Numbers in, numbers out: no page and no microphone, so it can be tested alone.
export const RATE = 16000, FRAME = 320;                     // 20 ms
const MS = (ms: number) => Math.round(ms / 20);             // milliseconds as frames
const BEFORE = MS(300), START = MS(100), QUIET = MS(700), PAUSE = MS(240), SHORTEST = MS(180),
  LONGEST = MS(29_000), SHORT = MS(12_000);
// SHORTEST is short because “stop” is a short word. The core decides whether it was speech at all.
// A voice repeats itself 70 to 400 times a second. A click, a fan or paper does not.
const VOICED = MS(100), LOW = 40, HIGH = 230, ALIKE = 0.6, UNLIKE = 0.3;
const LEAST = 0.008, ABOVE = 3, OVER_US = 2;

export type Found = { kind: "begin" } | { kind: "drop" } 
  /** A short pause: the sentence may be over. Only in the first 12 seconds. */
  | { kind: "pause"; sound: Float32Array; voice: boolean }
  /** `same`: nothing was said after the last pause. */
  | { kind: "end"; sound: Float32Array; same: boolean; voice: boolean };

/** Does this sound repeat itself like a voice? `x` is 40 ms. It must differ from itself in between,
 *  or a slow rumble would count too. */
export function voiced(x: Float32Array): boolean {
  let differed = false;
  for (let lag = 8; lag <= HIGH; lag += 1) {
    let ab = 0, aa = 0, bb = 0;
    for (let i = 0; i + lag < x.length; i += 2) {
      const a = x[i]!, b = x[i + lag]!;
      ab += a * b; aa += a * a; bb += b * b;
    }
    const alike = ab / (Math.sqrt(aa * bb) || 1);
    if (alike < UNLIKE) differed = true;
    if (differed && lag >= LOW && alike > ALIKE) return true;
  }
  return false;
}

export class Finder {
  /** While DeskPilot itself speaks, only a louder voice counts: a little of its sound comes back. */
  overUs = false;
  private floor = LEAST / ABOVE;
  private frames: Float32Array[] = [];
  private run = 0;                                          // loud frames in a row
  private loud = 0;                                         // loud frames in this piece
  private quiet = 0;                                        // quiet frames in a row
  private speaking = false;
  private voices = 0;                                       // loud frames that sound like a voice
  private paused = false;                                   // told, and quiet since then

  /** One frame of 20 ms. */
  hear(frame: Float32Array): Found | null {
    let sum = 0;
    for (const x of frame) sum += x * x;
    const level = Math.sqrt(sum / frame.length);
    const needed = Math.max(LEAST, this.floor * ABOVE) * (this.overUs ? OVER_US : 1);
    // Down fast, up slowly: a fan becomes part of the floor, a sentence does not.
    this.floor += (level - this.floor) * (level < this.floor ? 0.2 : this.speaking ? 0.001 : 0.02);
    this.frames.push(frame);
    if (!this.speaking) {
      this.run = level > needed ? this.run + 1 : 0;
      if (this.run < START) {
        if (this.frames.length >= BEFORE + START) this.frames.shift();
        return null;
      }
      this.speaking = true;
      this.voices = 0;
      this.loud = this.run;
      this.quiet = 0;
      return { kind: "begin" };
    }
    // The end of a word is softer than its start, so staying in needs less.
    if (level > needed * 0.6) {
      this.loud += 1; this.quiet = 0; this.paused = false;
      if (this.voices < VOICED && voiced(this.last())) this.voices += 1;
    }
    else this.quiet += 1;
    const enough = this.loud >= SHORTEST;
    if (this.quiet < QUIET && this.frames.length < LONGEST) {
      if (this.quiet !== PAUSE || !enough || this.frames.length > SHORT) return null;
      this.paused = true;
      return { kind: "pause", sound: this.sound(), voice: this.voices >= VOICED };
    }
    const sound = this.sound(), same = this.paused, voice = this.voices >= VOICED;
    this.reset();
    return enough ? { kind: "end", sound, same, voice } : { kind: "drop" };
  }

  private last(): Float32Array {
    const x = new Float32Array(2 * FRAME);
    this.frames.slice(-2).forEach((f, i) => x.set(f, i * FRAME));
    return x;
  }

  private sound(): Float32Array {
    const sound = new Float32Array(this.frames.length * FRAME);
    this.frames.forEach((f, i) => sound.set(f, i * FRAME));
    return sound;
  }

  /** Forgets everything but the noise of the room. */
  reset(): void {
    this.frames = [];
    this.run = this.loud = this.quiet = 0;
    this.speaking = this.paused = false;
  }
}
