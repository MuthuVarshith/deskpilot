// Everything from an application is shown as plain text. React never treats it as HTML.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Approval, Bridge, Step, View } from "./types";

declare global { interface Window { deskpilot: Bridge } }
const dp = window.deskpilot;
const HOLD = 700;     // ms before Allow can be pressed, so a click meant for elsewhere cannot allow

const STATES: Record<string, [string, string]> = {
  VERIFIED: ["Proven", "text-pine"],
  UNCERTAIN: ["Not sure", "text-amber"],
  AWAITING_APPROVAL: ["Needs you", "text-amber"],
  FAILED: ["Failed", "text-red"],
  DENIED: ["Not allowed", "text-red"],
  CANCELLED: ["Not done", "text-soft"],
};
const OUTCOMES: Record<string, [string, string]> = {
  COMPLETE: ["Done, every action proven", "text-pine"],
  PARTIAL: ["Only partly done. See Details", "text-amber"],
  BLOCKED: ["This could not be done", "text-red"],
  FAILED: ["This failed", "text-red"],
  UNCERTAIN: ["Not sure. Check the application", "text-amber"],
};
const REASONS: Record<string, string> = {
  SENDS_OUTSIDE: "It leaves this computer.",
  UNTRUSTED_DESTINATION: "The destination came from a file or page, not from you.",
  MANY_RECORDS: "It affects many records.",
  RESULT_CANNOT_BE_PROVEN: "DeskPilot will not be able to prove the result.",
  DUPLICATE_CANNOT_BE_RULED_OUT: "It may already have been done.",
  CREATED_BEFORE_AND_REMOVED: "It was made before, and then removed.",
  RETRY_LIMIT: "It has already been tried as often as allowed.",
};
const REFUSED: Record<string, string> = {
  STOPPED: "DeskPilot is stopped. Clear Stop first.",
  BUSY: "Another task is still running.",
  NO_MODEL: "No AI model is set up yet.",
  NO_SPEECH_MODEL: "Voice is not set up on this computer yet.",
  NOTHING_HEARD: "Nothing was heard. Try again, a little closer to the microphone.",
  TOO_LONG: "That was longer than 30 seconds. Say it in a shorter way.",
  NO_MICROPHONE: "No microphone could be used. Check the Windows microphone setting.",
  EMPTY_OR_TOO_LONG: "Write between 1 and 10,000 characters.",
};
const WARNINGS: Record<string, string> = {
  HIDDEN_CHARACTERS: "Contains hidden characters, marked like ⟨U+200B⟩.",
  MIXED_ALPHABETS: "Mixes alphabets, which can disguise an address.",
};
const words = (s: string) => {
  const t = (s.split(".").pop() ?? s).replaceAll("_", " ").toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

const ACTIONS: Record<string, string> = {
  "email.send": "Send email", "email.create_draft": "Write email draft",
  "tasks.create": "Create task", "files.read_table": "Read spreadsheet",
  "files.write_report": "Write report",
};
const SOURCES: Record<string, string> = {
  USER: "you", FILE: "a file", APP: "an application", WEB: "a web page", EMAIL: "an email",
  MCP: "a connected tool", MODEL: "the AI model",
};
const action = (tool: string) => ACTIONS[tool] ?? words(tool);

function Mark({ tone, busy, size }: { tone: string; busy: boolean; size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" className={tone} aria-hidden>
      <circle cx="20" cy="20" r="15" fill="none" stroke="currentColor" strokeOpacity=".25"
        strokeWidth="3" />
      <circle cx="20" cy="20" r="15" fill="none" stroke="currentColor" strokeWidth="3"
        strokeLinecap="round" strokeDasharray={busy ? "26 70" : "95 0"}
        className={busy ? "turning" : ""} />
      <path d="M15.5 12.5v14l3.6-3.4 2.3 5 2.8-1.3-2.3-4.9h5z" fill="currentColor" />
    </svg>
  );
}

function Button({ kind = "plain", children, ...rest }:
  { kind?: "main" | "plain" | "stop"; children: ReactNode } & React.ComponentProps<"button">) {
  const look = { main: "bg-pine text-pine-ink", plain: "bg-well text-ink",
    stop: "bg-red text-card" }[kind];
  return <button type="button" {...rest} className={`rounded-md px-3 py-1.5 text-sm font-semibold
    hover:opacity-90 disabled:opacity-45 ${look} ${rest.className ?? ""}`}>{children}</button>;
}

function Ask({ a }: { a: Approval }) {
  const [ready, setReady] = useState(false);
  const [sent, setSent] = useState(false);
  useEffect(() => { const t = setTimeout(() => setReady(true), HOLD); return () => clearTimeout(t); },
    []);
  const say = (yes: boolean) => {
    setSent(true);
    dp.decide(a.approval_id, a.fingerprint, yes).catch(() => setSent(false));
  };
  return (
    <section aria-label="Needs your answer" className="rounded-lg bg-amber-well p-3">
      <h2 className="text-[15px] font-semibold">{action(a.action)} in {a.application}?</h2>
      <p className="text-xs text-soft">
        {a.record === "new" ? "Makes a new record." : `Record: ${a.record}`}{" "}
        {a.can_be_undone}.
      </p>
      <dl className="my-2 grid gap-1.5 text-sm">
        {a.values.map((v) => (
          <div key={v.field}>
            <dt className="text-xs text-soft">
              {words(v.field)}{v.came_from && ` (from ${SOURCES[v.came_from] ?? v.came_from})`}</dt>
            <dd className="max-h-28 overflow-y-auto whitespace-pre-wrap break-words select-text">
              {v.now !== undefined && v.now !== v.value
                && <span className="mr-1 text-soft line-through">{v.now}</span>}{v.value}</dd>
          </div>))}
      </dl>
      {a.why_asked.length > 0 && <p className="mb-2 text-sm">
        {a.why_asked.map((r) => REASONS[r] ?? `${words(r)}.`).join(" ")}</p>}
      {a.warnings.map((w) => (
        <p key={w} className="mb-2 text-sm font-semibold text-red">{WARNINGS[w] ?? words(w)}</p>))}
      <div className="flex gap-2">
        <Button kind="main" disabled={!ready || sent} onClick={() => say(true)}>Allow once</Button>
        <Button disabled={sent} onClick={() => say(false)}>Don’t allow</Button>
      </div>
    </section>
  );
}

function Row({ s }: { s: Step }) {
  const [label, tone] = s.detail === "PERSON_SAID_NO" ? ["You said no", "text-soft"]
    : STATES[s.state] ?? ["Working", "text-soft"];
  return (
    <li className="flex items-baseline gap-2 py-1.5 text-sm">
      <span className="min-w-0 flex-1 truncate">{action(s.tool)}</span>
      {s.state === "UNCERTAIN" && <button type="button" className="text-xs underline"
        onClick={() => void dp.checkAgain(s.operation_id)}>Check again</button>}
      <span className={`text-xs font-semibold ${tone}`}
        title={s.grade ? `Evidence grade ${s.grade}` : s.detail ?? ""}>
        {label}{s.state === "VERIFIED" && s.grade ? ` (${s.grade})` : ""}</span>
    </li>
  );
}

/** One short line: what it is doing now, or how the last task ended. */
function line(v: View | null): [string, string] {
  if (v?.stopped) return ["Stopped", "text-red"];
  if (v?.waiting.length) return ["Needs your answer", "text-amber"];
  if (!v?.task) return ["Ready", "text-soft"];
  if (v.task.status !== "RUNNING") return OUTCOMES[v.task.status] ?? [words(v.task.status), "text-soft"];
  const last = v.task.steps.at(-1);
  return [last && !(last.state in STATES) ? action(last.tool) : "Thinking", "text-pine"];
}

/** Tells the window how large the content is, whenever that changes. */
function Fit({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = box.current!;
    const tell = () => dp.setSize(Math.ceil(el.offsetWidth), Math.ceil(el.offsetHeight));
    const seen = new ResizeObserver(tell);
    seen.observe(el);
    tell();
    return () => seen.disconnect();
  }, []);
  return <div ref={box} className="absolute bottom-0 right-0 w-max">{children}</div>;
}

const stopNow = async (failed: (why: string) => void) => {
  if (!await dp.stop().catch(() => false))
    failed("Stop did not get through. Press the shortcut, or quit.");
};

const LISTEN_LIMIT = 30_000, PIECE = 480_000;             // bytes; one message is limited to 1 MB

/** Records until `stop` is called. The sound stays in this page's memory. */
async function record(): Promise<{ stop: () => Promise<Uint8Array> }> {
  const mic = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
  const parts: Blob[] = [], r = new MediaRecorder(mic);
  r.ondataavailable = (e) => parts.push(e.data);
  const ended = new Promise<void>((done) => { r.onstop = () => done(); });
  r.start();
  return { stop: async () => {
    if (r.state !== "inactive") r.stop();
    await ended;
    mic.getTracks().forEach((t) => t.stop());               // the microphone light goes out here
    const raw = await new Blob(parts).arrayBuffer();
    const sound = (await new OfflineAudioContext(1, 1, 16000).decodeAudioData(raw))
      .getChannelData(0);
    const pcm = new DataView(new ArrayBuffer(sound.length * 2));
    sound.forEach((x, i) => pcm.setInt16(i * 2, Math.max(-1, Math.min(1, x)) * 32767, true));
    return new Uint8Array(pcm.buffer);
  } };
}

const base64 = (b: Uint8Array) => {
  let s = "";
  for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode(...b.subarray(i, i + 8192));
  return btoa(s);
};

async function understand(pcm: Uint8Array): Promise<{ text?: string; refused?: string }> {
  for (let i = 0; ; i += PIECE) {
    const more = i + PIECE < pcm.length;
    const r = await dp.hear(base64(pcm.subarray(i, i + PIECE)), more);
    if (!more || r.refused !== undefined) return r;
  }
}

/** Press, speak, press again. What was heard goes into the line above. It starts nothing. */
function Microphone({ heard, failed }: { heard: (t: string) => void; failed: (w: string) => void }) {
  const [state, setState] = useState<"off" | "on" | "writing">("off");
  const now = useRef<{ stop: () => Promise<Uint8Array> } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const finish = async () => {
    const r = now.current;
    if (!r) return;
    now.current = null;
    clearTimeout(timer.current);
    setState("writing");
    try {
      const pcm = await r.stop();
      await dp.listen(false);
      const a = await understand(pcm);
      if (a.text) heard(a.text); else failed(a.refused ?? "NOTHING_HEARD");
    } catch { failed(""); }
    setState("off");
  };
  useEffect(() => () => {                                    // the panel closed: forget the sound
    clearTimeout(timer.current);
    void now.current?.stop().catch(() => undefined);
    void dp.listen(false);
  }, []);
  const press = async () => {
    if (state === "on") return finish();
    failed("-");
    await dp.listen(true);
    try { now.current = await record(); } catch {
      await dp.listen(false);
      return failed("NO_MICROPHONE");
    }
    setState("on");
    timer.current = window.setTimeout(() => void finish(), LISTEN_LIMIT);
  };
  const label = { off: "Speak", on: "Finish speaking", writing: "Writing it down" }[state];
  return (
    <button type="button" aria-label={label} title={label} aria-pressed={state === "on"}
      disabled={state === "writing"} onClick={() => void press()}
      className={`grid size-9 shrink-0 place-items-center rounded-full disabled:opacity-45 ${
        state === "on" ? "bg-red text-card" : "bg-well text-ink"}`}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="2" strokeLinecap="round" aria-hidden>
        <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" />
        <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" /></svg>
    </button>);
}

function Panel({ v }: { v: View | null }) {
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const [details, setDetails] = useState(false);
  const box = useRef<HTMLInputElement>(null);
  const busy = v?.task?.status === "RUNNING";
  const [status, tone] = line(v);
  useEffect(() => { box.current?.focus(); }, []);
  const send = async () => {
    if (!text.trim()) return;
    setProblem("");
    const r = await dp.start(text).catch(() => ({ refused: "" } as { refused?: string }));
    if (r.refused === undefined) dp.setOpen(false);          // out of the way while it works
    else setProblem(REFUSED[r.refused] ?? "That did not start. Try again.");
  };
  const asks = v?.waiting ?? [];
  return (
    <main className="w-[400px] rounded-xl border border-line bg-card p-2">
      <h1 className="sr-only">DeskPilot</h1>
      {(asks.length > 0 || v?.stopped || details) && (
        <div className="mb-2 max-h-[440px] space-y-3 overflow-y-auto">
          {v?.stopped && (
            <section role="alert" className="p-1">
              <h2 className="text-[15px] font-semibold text-red">Stopped</h2>
              <p className="mb-2 text-sm">Nothing new can be sent. An action that an application had
                already accepted cannot be called back.</p>
              <Button onClick={() => void dp.clearStop()}>Clear Stop</Button>
            </section>)}
          {asks.map((a) => <Ask key={a.approval_id} a={a} />)}
          {details && (
            <section aria-label="Details" className="p-1">
              {v?.task && <>
                <p className="line-clamp-3 text-sm select-text">{v.task.request}</p>
                <ol className="mt-1 divide-y divide-line">
                  {v.task.steps.map((s) => <Row key={s.operation_id} s={s} />)}</ol></>}
              <div className="mt-2 flex items-center gap-2 text-xs text-soft">
                <span className="min-w-0 flex-1 truncate">
                  {v?.shortcut ? `Stop: ${v.shortcut}` : v?.model ?? ""}</span>
                <Button onClick={() => void dp.quit()}>Quit</Button>
              </div>
            </section>)}
        </div>)}
      {problem && <p role="alert" className="mb-1 px-1 text-sm text-red">{problem}</p>}
      {!busy && <div className="flex items-center gap-2">
        <span className="drag"><Mark tone="text-pine" busy={false} size={30} /></span>
        <label htmlFor="task" className="sr-only">What should DeskPilot do?</label>
        <input id="task" ref={box} value={text} placeholder="What should DeskPilot do?"
          autoComplete="off" onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) void send();
            if (e.key === "Escape") dp.setOpen(false); }}
          className="min-w-0 flex-1 bg-transparent py-1.5 text-[15px] outline-none
            placeholder:text-soft" />
        <Microphone heard={(t) => { setText((old) => (old.trim() ? `${old.trim()} ` : "") + t);
            box.current?.focus(); }}
          failed={(w) => setProblem(w === "-" ? "" : REFUSED[w]
            ?? "The voice part did not work. Type it instead.")} />
        <Button kind="main" disabled={!text.trim()} onClick={() => void send()}>Start</Button>
      </div>}
      <div className="flex items-center gap-3 px-1 pt-1 text-xs">
        <span role="status" className={`min-w-0 flex-1 ${tone}`}>{status}</span>
        <button type="button" className="text-soft underline" aria-expanded={details}
          onClick={() => setDetails(!details)}>Details</button>
        <button type="button" className="text-soft underline"
          onClick={() => dp.setOpen(false)}>Close</button>
        {busy && <Button kind="stop" onClick={() => void stopNow(setProblem)}>Stop</Button>}
      </div>
    </main>
  );
}

/** Closed: a round button, or a thin strip while there is something to say. */
function Closed({ v, seen }: { v: View | null; seen: string }) {
  const [problem, setProblem] = useState("");
  const waiting = v?.waiting.length ?? 0, busy = v?.task?.status === "RUNNING";
  const [status, tone] = line(v);
  const label = v?.stopped ? "DeskPilot is stopped" : waiting ? "DeskPilot needs your answer"
    : busy ? "DeskPilot is working" : "Open DeskPilot";
  const strip = v?.stopped || waiting || busy || (v?.task && v.task.task_id !== seen);
  const mark = <Mark tone={v?.stopped || waiting ? tone : "text-pine"}
    busy={busy && !v?.stopped && !waiting} size={strip ? 34 : 46} />;
  if (!strip) return (
    <button type="button" aria-label={label} title={label} onClick={() => dp.setOpen(true)}
      className="m-1 grid size-16 place-items-center rounded-full border border-line bg-card">
      {mark}</button>);
  return (
    <div className="flex w-[300px] items-center gap-2 rounded-full border border-line bg-card p-1.5
      pr-2">
      <button type="button" aria-label={label} title={label} onClick={() => dp.setOpen(true)}
        className="flex min-w-0 flex-1 items-center gap-2 text-left">
        {mark}<span className={`truncate text-sm ${tone}`}>{problem || status}</span></button>
      {busy && !v?.stopped && <Button kind="stop" onClick={() => void stopNow(setProblem)}>
        Stop</Button>}
    </div>
  );
}

function App() {
  const [v, setView] = useState<View | null>(null);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState("");                      // the finished task already looked at
  useEffect(() => { dp.onView(setView); dp.onOpen(setOpen); }, []);
  const ended = v?.task && v.task.status !== "RUNNING" ? v.task.task_id : "";
  useEffect(() => { if (open && ended) setSeen(ended); }, [open, ended]);
  return <Fit>{open ? <Panel v={v} /> : <Closed v={v} seen={seen} />}</Fit>;
}
createRoot(document.getElementById("root")!).render(<App />);
