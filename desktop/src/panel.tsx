// Everything from an application is shown as plain text. React never treats it as HTML.
import { useEffect, useRef, useState, type ReactNode } from "react";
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
const OUTCOMES: Record<string, string> = {
  RUNNING: "Working",
  COMPLETE: "Every action was proven. Check that it covers all you asked.",
  PARTIAL: "Only part of this was done. See the steps.",
  BLOCKED: "This could not be done.",
  FAILED: "This failed.",
  UNCERTAIN: "At least one action could not be proven or ruled out. Check it in the application.",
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

function Panel({ v }: { v: View | null }) {
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const busy = v?.task?.status === "RUNNING";
  useEffect(() => { box.current?.focus(); }, []);
  const send = async () => {
    setProblem("");
    const r = await dp.start(text).catch(() => ({ refused: "" } as { refused?: string }));
    if (r.refused === undefined) setText("");
    else setProblem(REFUSED[r.refused] ?? "That did not start. Try again.");
  };
  const stop = async () => {
    if (!await dp.stop()) setProblem("Stop did not get through. Press the shortcut, or quit.");
  };
  return (
    <main className="flex h-full flex-col rounded-xl border border-line bg-card">
      <header className="drag flex items-center gap-2 border-b border-line px-3 py-2">
        <Mark tone="text-pine" busy={false} size={22} />
        <h1 className="flex-1 text-sm font-semibold">DeskPilot</h1>
        <span className="no-drag flex gap-1">
          <Button onClick={() => void dp.quit()}>Quit</Button>
          <Button onClick={() => dp.setOpen(false)}>Close</Button>
        </span>
      </header>
      <div className="flex-1 space-y-3 overflow-y-auto p-3">
        {v?.stopped && (
          <section role="alert" className="rounded-lg border border-red p-3">
            <h2 className="text-[15px] font-semibold text-red">Stopped</h2>
            <p className="mb-2 text-sm">Nothing new can be sent. An action that an application had
              already accepted cannot be called back.</p>
            <Button onClick={() => void dp.clearStop()}>Clear Stop</Button>
          </section>)}
        {v?.waiting.map((a) => <Ask key={a.approval_id} a={a} />)}
        {v?.task ? (
          <section aria-label="Task">
            <p className="line-clamp-3 text-sm select-text">{v.task.request}</p>
            <p className="mt-1 text-xs text-soft" role="status">
              {OUTCOMES[v.task.status] ?? words(v.task.status)}</p>
            <ol className="mt-2 divide-y divide-line">
              {v.task.steps.map((s) => <Row key={s.operation_id} s={s} />)}</ol>
          </section>
        ) : <p className="text-sm text-soft">Tell DeskPilot what to do. It asks before it changes
          anything that matters, and shows what it could prove.</p>}
      </div>
      <footer className="border-t border-line p-3">
        {problem && <p role="alert" className="mb-2 text-sm text-red">{problem}</p>}
        <label htmlFor="task" className="sr-only">What should DeskPilot do?</label>
        <textarea id="task" ref={box} rows={3} value={text} disabled={busy}
          placeholder="What should DeskPilot do?"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault(); void send(); } }}
          className="w-full resize-none rounded-md border border-line bg-well p-2 text-sm
            placeholder:text-soft" />
        <div className="mt-2 flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate text-xs text-soft">
            {v?.shortcut ? `Stop: ${v.shortcut}` : v?.model ?? ""}</span>
          <Button kind="stop" onClick={() => void stop()}>Stop</Button>
          <Button kind="main" disabled={busy || !text.trim()} onClick={() => void send()}>
            Start</Button>
        </div>
      </footer>
    </main>
  );
}

function App() {
  const [v, setView] = useState<View | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { dp.onView(setView); dp.onOpen(setOpen); }, []);
  if (open) return <Panel v={v} />;
  const waiting = v?.waiting.length ?? 0, busy = v?.task?.status === "RUNNING";
  const [tone, label] = v?.stopped ? ["text-red", "DeskPilot is stopped"]
    : waiting ? ["text-amber", "DeskPilot needs your answer"]
    : busy ? ["text-pine", "DeskPilot is working"] : ["text-pine", "Open DeskPilot"];
  return (
    <button type="button" aria-label={label} title={label} onClick={() => dp.setOpen(true)}
      className="relative m-1 grid size-16 place-items-center rounded-full border border-line
        bg-card">
      <Mark tone={tone} busy={busy && !v?.stopped && !waiting} size={46} />
      {waiting > 0 && <span className="absolute right-0 top-0 grid size-6 place-items-center
        rounded-full bg-amber text-xs font-bold text-card">{waiting}</span>}
    </button>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
