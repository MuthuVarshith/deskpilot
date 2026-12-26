// Runs in the sound thread of the panel and hands the microphone on in frames of 20 ms.
declare class AudioWorkletProcessor { readonly port: MessagePort }
declare function registerProcessor(name: string, p: unknown): void;
const FRAME = 320;                                          // as in finder.ts

registerProcessor("ears", class extends AudioWorkletProcessor {
  frame = new Float32Array(FRAME);
  at = 0;
  process(inputs: Float32Array[][]): boolean {
    for (const x of inputs[0]?.[0] ?? []) {
      this.frame[this.at++] = x;
      if (this.at < FRAME) continue;
      this.port.postMessage(this.frame, [this.frame.buffer]);
      this.frame = new Float32Array(FRAME);
      this.at = 0;
    }
    return true;
  }
});
