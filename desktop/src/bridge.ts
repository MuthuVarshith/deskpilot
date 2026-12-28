// The only functions the page can call. Each one is a message to shell/bridge.py, which knows the
// same list and drops everything else. The page never receives a saved key or a credential. A key
// that the person types into it goes straight to the model gateway.
import type { Bridge, Shape, View } from "./types";

type Host = { postMessage(m: string): void;
  addEventListener(kind: "message", f: (e: { data: unknown }) => void): void };
type Message = { event: "view"; value: View | null } | { event: "shape"; value: Shape }
  | { event?: undefined; id: number; result?: unknown; error?: string };

const host = (window as unknown as { chrome: { webview: Host } }).chrome.webview;
const waiting = new Map<number, { done: (x: never) => void; fail: (e: Error) => void }>();
const views: ((v: View | null) => void)[] = [], shapes: ((s: Shape) => void)[] = [];
let last = 0;

const tell = (name: string, ...args: unknown[]) => host.postMessage(JSON.stringify({ name, args }));
const ask = (name: string) => (...args: unknown[]) => new Promise<never>((done, fail) => {
  last += 1;
  waiting.set(last, { done, fail });
  host.postMessage(JSON.stringify({ id: last, name, args }));
});

host.addEventListener("message", (e) => {
  const m = e.data as Message;
  if (m.event === "view") return views.forEach((f) => f(m.value));
  if (m.event === "shape") return shapes.forEach((f) => f(m.value));
  const w = waiting.get(m.id);
  waiting.delete(m.id);
  if (m.error !== undefined) w?.fail(new Error(m.error)); else w?.done((m.result ?? null) as never);
});

export const bridge: Bridge = {
  onView: (f) => { views.push(f); },
  onShape: (f) => { shapes.push(f); tell("ready"); },
  setShape: (shape) => tell("shape", shape),
  setSize: (width, height) => tell("size", width, height),
  start: ask("start"), save: ask("save"), runSaved: ask("runSaved"), forget: ask("forget"),
  saveByItself: ask("saveByItself"), goOn: ask("goOn"), teach: ask("teach"),
  unteach: ask("unteach"), tools: ask("tools"), allowTool: ask("allowTool"),
  blockTool: ask("blockTool"), listen: ask("listen"), hear: ask("hear"), talkOn: ask("talkOn"),
  talkOff: ask("talkOff"), talkHeard: ask("talkHeard"), talkPause: ask("talkPause"),
  talkNext: ask("talkNext"), talkGo: ask("talkGo"), decide: ask("decide"),
  giveCode: ask("giveCode"), planTask: ask("planTask"), unplan: ask("unplan"),
  runNow: ask("runNow"), stop: ask("stop"), clearStop: ask("clearStop"),
  checkAgain: ask("checkAgain"), services: ask("services"), models: ask("models"),
  useModel: ask("useModel"), speakLanguages: ask("speakLanguages"),
  hearOnline: ask("hearOnline"), speechModels: ask("speechModels"), useSpeech: ask("useSpeech"),
  noSpeech: ask("noSpeech"), keyPage: ask("keyPage"), talkOnline: ask("talkOnline"), talkSay: ask("talkSay"), quit: ask("quit"),
};
