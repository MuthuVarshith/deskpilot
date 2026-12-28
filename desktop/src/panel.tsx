// Everything from an application is shown as plain text. React never treats it as HTML.
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode }
  from "react";
import { createRoot } from "react-dom/client";
import { bridge } from "./bridge";
import { inParts, pcm16, Talk, type Mood } from "./talk";
import type { Answer, Approval, Bridge, Heard, Language, Planned, Saved, Service, Shape, Step, ToolServer, View } from "./types";

declare global { interface Window { deskpilot: Bridge } }
const dp = window.deskpilot = bridge;
const talk = new Talk(dp);                                  // goes on while the panel is closed
const useTalk = () => { useSyncExternalStore(talk.subscribe, talk.look); return talk; };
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
  NEW_SITE: "You did not name this website.",
  MAY_NOT_BE_UNDONE: "It may not be possible to undo this.",
  NO_NAME: "This button has no name.",
  AMOUNT_ON_THE_PAGE: "The page shows an amount to pay.",
  DISGUISED_NAME: "The button may be made to look like something else.",
  STARTS_BY_ITSELF_LATER: "It starts by itself then, if this computer is on and DeskPilot runs.",
};
const REFUSED: Record<string, string> = {
  STOPPED: "DeskPilot is stopped. Clear Stop first.",
  BUSY: "Another task is still running.",
  NO_MODEL: "No AI model is connected yet. Connect one here.",
  NO_SPEECH_MODEL: "Voice is not set up yet. Switch on online speech in the settings: it uses your AI "
    + "service, and there is nothing to download.",
  NO_VOICE_MODEL: "DeskPilot has no voice on this computer yet. Switch on online speech in the "
    + "settings, or open “Set up DeskPilot”.",
  ON_SCREEN: "Please answer that on the screen. What you say is not sent now.",
  SILENCE: "The talk ended, because nobody spoke for 3 minutes.",
  STOP: "Stop did not get through. Press the shortcut, or quit.",
  TALK: "The voice part did not work. Type it instead.",
  DOUBTFUL: "Some words were not understood well. Correct them, or speak again.",
  NOTHING_HEARD: "Nothing was heard. Try again, a little closer to the microphone.",
  TOO_LONG: "That was longer than 30 seconds. Say it in a shorter way.",
  NO_MICROPHONE: "No microphone could be used. Check the Windows microphone setting.",
  NOT_PROVEN: "Only a task with every action proven can be saved.",
  KNOWN_ALREADY: "DeskPilot knows this command already.",
  HOLDS_A_SECRET: "It holds a secret, such as a card number, so it is not kept.",
  LESSON_LENGTH: "Write between 1 and 300 characters.",
  INPUTS: "Fill in every field.",
  TOO_MANY: "The list is full. Forget something first.",
  TIME_IS_PAST: "That time is over. Choose a later one.",
  NOT_A_TIME_OR_TASK: "Choose a date and a time.",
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
  "files.write_report": "Write report", "schedule.create": "Plan this task",
  "web.open": "Open website", "web.look": "Read the page", "web.click": "Press",
  "web.type": "Fill in", "web.choose": "Choose", "web.back": "Go back",
  "web.accept_site": "Continue on this website", "web.your_turn": "Your turn",
  "web.check": "Check the page", "command.scroll": "Scroll", "command.window": "Move the window",
  "command.tab": "Change the tab", "command.start": "Open", "command.site": "Open website",
};
const SOURCES: Record<string, string> = {
  USER: "you", FILE: "a file", APP: "an application", WEB: "a web page", EMAIL: "an email",
  MCP: "a connected tool", MODEL: "the AI model",
};
const action = (tool: string) => ACTIONS[tool] ?? words(tool);

const MOODS: Record<Mood, string> = { off: "", starting: "Getting ready", listening: "Listening",
  hearing: "Hearing you", thinking: "Understanding", speaking: "Speaking" };

/** In place of the pointer while the microphone is on, so that this can always be seen. */
function TalkMark({ mood, size }: { mood: Mood; size: number }) {
  const full = mood === "hearing" || mood === "speaking";
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden
      className={mood === "speaking" ? "text-pine" : "text-red"}>
      {full && <circle cx="20" cy="20" r="19" fill="currentColor" fillOpacity=".3"
        className="beating" />}
      <circle cx="20" cy="20" r="15" fill={full ? "currentColor" : "none"} stroke="currentColor"
        strokeWidth="3" strokeDasharray={mood === "thinking" || mood === "starting" ? "26 70" : "95 0"}
        className={mood === "thinking" || mood === "starting" ? "turning" : ""} />
      <g fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"
        className={full ? "text-card" : ""}>
        {mood === "speaking" ? <path d="M13 17.5v5M17.7 14v12M22.3 11.5v17M27 16v8" />
          : <><rect x="17" y="11.5" width="6" height="10" rx="3" fill="currentColor" stroke="none" />
            <path d="M14 19.5a6 6 0 0 0 12 0M20 25.5v3" /></>}</g>
    </svg>
  );
}

/** One press starts a conversation, the next one ends it. */
const NOT_SET_UP = { NO_SPEECH_MODEL: 1, NO_VOICE_MODEL: 1 };

function TalkButton({ off, shape }: { off: boolean; shape?: Shape }) {
  const t = useTalk(), on = t.mood !== "off", label = on ? "End the talk" : "Talk with DeskPilot";
  return (
    <button type="button" aria-label={label} title={label} aria-pressed={on} disabled={off && !on}
      onClick={() => void t.press().then(() => {              // the bar has no room for the settings
        if (shape === "bar" && t.problem in NOT_SET_UP) dp.setShape("full"); })} className={`grid size-9 shrink-0 place-items-center rounded-full
        disabled:opacity-45 ${on ? "bg-red text-card" : "bg-well text-ink"}`}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="2.2" strokeLinecap="round" aria-hidden>
        {on ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4" />}
      </svg>
    </button>);
}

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
      <h2 className="text-[.9375rem] font-semibold">{action(a.action)} in {a.application}?</h2>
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

const STUCK: Record<string, string> = {
  STEP_NOT_PROVEN: "A saved step did not give the same result this time.",
  SCREEN_LOOKS_DIFFERENT: "The application looks different from last time.",
  NEEDS_A_DECISION: "The next step depends on what was found this time.",
};

const TURNS: Record<string, [string, string]> = {
  SIGN_IN: ["Please sign in", "Do it in the browser tab that DeskPilot opened. DeskPilot does not look at the tab until you say you are done."],
  CAPTCHA: ["Please prove you are a person", "Solve the check in the browser tab that DeskPilot opened. Then DeskPilot carries on."],
  CODE: ["Enter the sign-in code", "It goes only to this website. DeskPilot does not keep it or show it to the AI model."],
};

/** Something only the person can do. The code lives in this field and is cleared when sent. */
function YourTurn({ a }: { a: Approval }) {
  const get = (f: string) => a.values.find((v) => v.field === f)?.value ?? "";
  const what = get("what"), wantsCode = what === "CODE";
  const [title, text] = TURNS[what] ?? ["Your turn", "Continue in the browser tab."];
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [problem, setProblem] = useState("");
  const done = async () => {
    setSent(true);
    setProblem("");
    try {
      if (!wantsCode) return void await dp.decide(a.approval_id, a.fingerprint, true);
      const r = await dp.giveCode(a.approval_id, a.fingerprint, code);
      if (r.detail === "BAD_CODE") setProblem("A code has 3 to 12 letters or digits.");
      else if (r.detail === "APPROVAL_EXPIRED") setProblem("That took too long. Send it again.");
      else return setCode("");
    } catch { setProblem("That did not work. Try again."); }
    setSent(false);
  };
  return (
    <section aria-label="Needs your answer" className="rounded-lg bg-amber-well p-3">
      <h2 className="text-[.9375rem] font-semibold">{title}</h2>
      <p className="mt-1 break-words text-sm font-semibold">{get("site")}</p>
      <p className="my-1 text-sm">{text}</p>
      <form onSubmit={(e) => { e.preventDefault(); void done(); }}>
        {wantsCode && <div className="my-2 flex items-center gap-2">
          <input value={code} aria-label="Sign-in code" autoComplete="off" autoFocus
            className={`${FIELD} min-w-0 flex-1 tracking-widest`}
            onChange={(e) => setCode(e.target.value)} />
          <Microphone heard={setCode} failed={(w) => setProblem(w === "-" ? "" : REFUSED[w]
            ?? "The voice part did not work. Type it instead.")} /></div>}
        {problem && <p role="alert" className="mb-2 text-sm text-red">{problem}</p>}
        <div className="flex gap-2">
          <button type="submit" disabled={sent || (wantsCode && !code.trim())}
            className="rounded-md bg-pine px-3 py-1.5 text-sm font-semibold text-pine-ink
              hover:opacity-90 disabled:opacity-45">{wantsCode ? "Send code" : "I’ve done it"}</button>
          <Button disabled={sent} onClick={() => { setSent(true);
            dp.decide(a.approval_id, a.fingerprint, false).catch(() => setSent(false)); }}>
            Skip this</Button>
        </div>
      </form>
    </section>
  );
}

const REPEATS: Record<Planned["repeat"], string> = {
  ONCE: "Once", DAILY: "Every day", WEEKDAYS: "Monday to Friday", WEEKLY: "Every week" };
const when = (s: string) => new Date(s).toLocaleString(undefined,
  { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

function PlannedTask({ p, failed }: { p: Planned; failed: (why: string) => void }) {
  const run = async () => {
    const r = await dp.runNow(p.id).catch((): Answer => ({ refused: "" }));
    if (r.refused === undefined) dp.setShape("bar"); else failed(r.refused);
  };
  return (
    <li className="flex items-start gap-2 py-1.5 text-sm">
      <span className="min-w-0 flex-1 break-words">
        {p.state === "DAMAGED" ? "A planned task that can no longer be read" : p.request}
        {p.state !== "DAMAGED" && <span className={`block text-xs ${
          p.state === "MISSED" ? "text-amber" : "text-soft"}`}>
          {p.state === "MISSED" ? "Missed. " : ""}{p.next && `${when(p.next)}. `}
          {REPEATS[p.repeat]}</span>}</span>
      {p.state === "MISSED" && <Button onClick={() => void run()}>Run now</Button>}
      <button type="button" className="py-1.5 text-xs underline"
        aria-label={`Remove ${p.request || "damaged task"}`}
        onClick={() => void dp.unplan(p.id)}>Remove</button>
    </li>);
}

/** The agent waits for this. A yes starts or continues work; it allows no single action. */
function Question({ q }: { q: NonNullable<View["question"]> }) {
  const [ready, setReady] = useState(false);
  const [sent, setSent] = useState(false);
  useEffect(() => { const t = setTimeout(() => setReady(true), HOLD); return () => clearTimeout(t); },
    []);
  const plan = q.kind === "PLAN";
  const say = (yes: boolean) => {
    setSent(true);
    dp.goOn(q.task_id, q.kind, yes).catch(() => setSent(false));
    if (yes) dp.setShape("bar");
  };
  return (
    <section aria-label="Needs your answer" className="rounded-lg bg-amber-well p-3">
      <h2 className="text-[.9375rem] font-semibold">
        {plan ? "Start with this plan?" : "The saved steps no longer fit"}</h2>
      {plan ? <ol className="my-2 list-decimal space-y-1 pl-5 text-sm select-text">
        {q.lines.map((x, i) => <li key={i}>{x}</li>)}</ol>
        : <p className="my-2 text-sm">{STUCK[q.lines[0] ?? ""] ?? "Something is different."} May the
          AI model finish it?</p>}
      <div className="flex gap-2">
        <Button kind="main" disabled={!ready || sent} onClick={() => say(true)}>
          {plan ? "Start" : "Use the model"}</Button>
        <Button disabled={sent} onClick={() => say(false)}>
          {plan ? "Don’t start" : "Stop here"}</Button>
      </div>
    </section>
  );
}

/** Tools of outside programs. Off until allowed here, and every use is still asked about. */
function Tools({ failed }: { failed: (why: string) => void }) {
  const [found, setFound] = useState<ToolServer[] | null>(null);
  const look = () => dp.tools().then(setFound).catch(() => { setFound([]); failed(""); });
  useEffect(() => { void look(); }, []);
  if (!found) return <p className="mt-3 text-sm text-soft">Looking for connected tools</p>;
  return <>{found.map((s) => (
    <div key={s.server} className="mt-3">
      <h2 className="text-xs font-semibold text-soft">Connected program: {s.server}</h2>
      {s.problem && <p className="text-sm text-red">
        {s.problem === "PROGRAM_NOT_FOUND" ? "The program was not found, or it is not allowed."
          : "The program does not answer."} <button type="button" className="underline"
          onClick={() => { setFound(null); void look(); }}>Look again</button></p>}
      <ul className="divide-y divide-line">{s.tools.map((t) => (
        <li key={t.name} className="flex items-start gap-2 py-1.5 text-sm">
          <span className="min-w-0 flex-1">{words(t.name)}
            <span className="block break-words text-xs text-soft">It says: {t.says || "nothing"}
            </span></span>
          {!t.usable ? <span className="text-xs text-soft">Cannot be used yet</span>
            : <Button aria-label={`${t.allowed ? "Block" : "Allow"} ${words(t.name)}`}
              onClick={async () => {
                const r = t.allowed ? await dp.blockTool(s.server, t.name)
                  : await dp.allowTool(s.server, t.name, t.hash);
                if ((r as Answer | null)?.refused) failed((r as Answer).refused!);
                void look();
              }}>{t.allowed ? "Block" : "Allow"}</Button>}
        </li>))}</ul>
    </div>))}</>;
}

const OWN = "-";                                              // another service, by its address
const NOT_CONNECTED: Record<string, string> = {
  NOT_A_KEY: "That does not look like a key.",
  NO_KEY: "This service needs a key.",
  KEY_REFUSED: "The service refused the key.",
  NO_CREDIT: "Your account at the service has no credit left.",
  REJECTED: "The service refused this. Check the model name, and whether your account may use it.",
  RATE_LIMITED: "The service says there were too many requests. With a free key that can also mean "
    + "that this model is not open to you. Try another model, or try again later.",
  TIMEOUT: "The answer took too long.",
  UNAVAILABLE: "It could not be reached. For a model on this computer, start its program first.",
  NOT_ON_THIS_COMPUTER: "Ollama runs this model in its cloud, not on this computer.",
  LOCAL_ONLY: "Your settings allow only models on this computer.",
  BAD_ADDRESS: "Write the address like https://api.example.com/v1",
  NO_MODEL_NAME: "Choose a model, or type its exact name.",
  NO_SAFE_STORE: "The key could not be saved in Windows Credential Manager.",
  BAD_OUTPUT: "The model answered, but not as expected. Another one may do better.",
  HELD_BACK: "DeskPilot did not send the question, because its privacy rules forbid it.",
  NOT_SAVED: "The settings could not be saved.",
  CANNOT_HEAR: "This service does not write down speech.",
  ONLINE_IS_OFF: "Online speech is switched off. Switch it on again in the settings.",
};

/** Why the work stopped before it was done. A code that is not here is not shown. */
const NOT_DONE: Record<string, string> = {
  ANOTHER_WINDOW_IS_IN_FRONT: "Another window stayed in front, so I did not type.",
  SOMETHING_COVERS_IT: "Something covered the place where I wanted to click.",
  USER_MOVED_THE_MOUSE: "You moved the mouse, so I let go of it.",
  ANOTHER_WINDOW: "A question or a message came up in the program.",
  FIELD_IS_NOT_EMPTY: "The window opened with text in it, and I did not want to change that.",
  ELEMENT_NOT_FOUND: "I did not find the place to write in the window.",
  SCREEN_NOT_READ: "I could not read the window.",
  STEP_NOT_PROVEN: "I could not prove that the last step worked.",
  NOTHING_CHANGED: "I could not prove that the last step worked.",
  NOT_SHOWN: "What I expected at the end did not show.",
  NOT_USED: "Some details you gave were not entered anywhere.",
  NOT_SENT: "The form is filled in, but not sent.",
  PERSON_IS_NEEDED: "The page still waits for something that only you can do.",
  GIVE_UP: "The AI model did not see how to go on.",
  REPEATS_ITSELF: "The AI model tried the same thing again and again.",
  TOO_MANY_STEPS: "It took too many steps.",
  MODEL_NOT_REACHED: "The connection to the AI model broke inside DeskPilot, and nothing was sent. "
    + "Try again. If it happens again, close DeskPilot and open it.",
};

/** Why none of several models worked, from the answer of the one that fits best. */
const WHY: Record<string, string> = {
  RATE_LIMITED: "The service says there were too many requests, or your account has no free requests "
    + "for them. Wait a minute and try again, or look at your plan and limits at the service.",
  REJECTED: "The service refused them. Your account may not be allowed to use them.",
  BAD_OUTPUT: "They answered, but not as expected.",
};
const NONE = new Set(Object.keys(WHY));

/** Which languages the person speaks. More than they need makes mistakes harder to notice. */
function Languages({ all, failed }: { all: Language[]; failed: (why: string) => void }) {
  const [now, setNow] = useState<string[] | null>(null);    // until the core has answered
  const on = now ?? all.filter((x) => x.on).map((x) => x.code);
  const set = async (code: string, yes: boolean) => {
    const next = yes ? [...on, code] : on.filter((x) => x !== code);
    if (!next.length) return;
    setNow(next);
    const r = await dp.speakLanguages(next).catch((): Answer => ({ refused: "" }));
    if (r.refused !== undefined) failed("The languages could not be saved.");
    setTimeout(() => setNow(null), 600);
  };
  return (
    <fieldset className="mt-3">
      <legend className="text-xs font-semibold text-soft">Languages I speak</legend>
      <div className="mt-1 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
        {all.map((x) => <Tick key={x.code} on={on.includes(x.code)}
          set={(yes) => void set(x.code, yes)}>{x.name}{x.code !== "en" && `, ${x.own}`}</Tick>)}
      </div>
      <p className="mt-1 text-xs text-soft">Tick only yours, so that DeskPilot notices better when it
        heard something wrong. On this computer it does not speak {all.filter((x) => !x.voice).map((x) => x.name)
          .join(" and ")} yet, and shows its answers instead.</p>
    </fieldset>);
}

const SPOKEN: Record<string, string> = { en: "English", hi: "Hindi" };
let known: Promise<Service[]> | null = null;                 // read once, only for its names
/** A service as a person knows it, not by its name in the settings. */
function useTitle(name: string | undefined): string {
  const [title, setTitle] = useState("");
  useEffect(() => {
    if (!name) return;
    known ??= dp.services().catch(() => { known = null; return []; });
    void known.then((all) => setTitle(all.find((x) => x.name === name)?.title.split(" (")[0] ?? ""));
  }, [name]);
  return title || name || "";
}

const canHear = (s: Service[]) => s.filter((x) => x.hears);
/** The service that needs the least of them: a key that is saved already, and a voice. */
const easiest = (s: Service[]) => { const can = canHear(s);
  return can.find((x) => x.key && x.speaks.length) ?? can.find((x) => x.key)
    ?? can.find((x) => x.speaks.includes("")) ?? can[0]; };

/** Opens where they pressed a voice button and no voice is set up. With a saved key it takes one
 *  press, without one a key. Nothing is sent before that press. */
function VoiceSetup({ then, done, other, away }: { then: "talk" | "speak" | "offer";
  done: () => void; other: () => void; away: () => void }) {
  const [s, setS] = useState<Service | null>(null);
  const [key, setKey] = useState("");
  const [doing, setDoing] = useState(false);
  const [problem, setProblem] = useState("");
  const [again, setAgain] = useState(false);                 // the saved key did not work
  useEffect(() => {
    dp.services().then((x) => setS(easiest(x) ?? null))
      .catch(() => setProblem("The list of services could not be read."));
  }, []);
  const seen = useRef<HTMLElement>(null);                    // it may open while they are further down
  useEffect(() => { void seen.current?.scrollIntoView({ block: "nearest" }); }, [!s]);
  if (!s) return problem ? <p role="alert" className="p-1 text-sm text-red">{problem}</p> : null;
  const title = s.title.split(" (")[0], asks = !s.key || again;
  const use = async () => {
    setProblem("");
    setDoing(true);
    const r = await dp.useSpeech(s.name, key.trim() || null, "").catch((): Answer => ({ refused: "" }));
    setDoing(false);
    if (r.refused === undefined) { setKey(""); return done(); }
    if (r.refused === "KEY_REFUSED" || r.refused === "NO_KEY") setAgain(true);
    setProblem(NONE.has(r.refused) ? `DeskPilot tried the speech models of ${title}, and none of them `
      + `worked with this key. ${WHY[r.refused]}` : NOT_CONNECTED[r.refused] ?? "That did not work. Try again.");
  };
  const page = () => void dp.keyPage(s.name).then((ok) => { if (!ok) throw new Error(); })
    .catch(() => setProblem(`The page could not be opened. Go to ${s.page}`));
  return (
    <section aria-label="Set up voice" ref={seen} className="rounded-xl border-2 border-pine p-3 text-sm">
      <h2 className="text-base font-semibold">{asks ? `Set up voice with ${title}`
        : `Use ${title} for your voice too?`}</h2>
      <p className="mt-1">{asks ? "It needs a key from there. " : "Your key for it is saved already. "}
        Nothing has to be downloaded.</p>
      <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); if (!doing) void use(); }}>
        {asks && <div className="flex gap-2">
          <input type="password" aria-label="Voice key" value={key} autoComplete="off" className={FIELD}
            placeholder="Paste your key here" onChange={(e) => setKey(e.target.value)} />
          {s.page && <Button className="shrink-0" onClick={page}>Get a key</Button>}</div>}
        <p className="text-xs text-soft">Your voice, and what DeskPilot says to you, then go to {title}.
          A voice cannot be masked. The service may charge you, and may keep it{s.name === "gemini"
            ? ". With a free key Google also uses it to improve its products" : ""}. You can switch it
          off in the settings.</p>
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" disabled={doing || (asks && !key.trim())} className="rounded-md bg-pine
            px-3 py-1.5 text-sm font-semibold text-pine-ink hover:opacity-90 disabled:opacity-45">
            {doing ? "Trying it …" : then === "talk" ? "Switch on and talk" : "Switch on"}</button>
          <button type="button" className="text-xs text-soft underline" onClick={other}>
            Another service, or this computer only</button>
          <button type="button" className="text-xs text-soft underline" onClick={away}>Not now</button>
        </div>
      </form>
      {problem && <p role="alert" className="mt-2 text-red">{problem}</p>}
    </section>);
}

/** Speech through the person's own AI service. It is offered first, because there is nothing to
 *  download, but it is off until they switch it on here. */
function OnlineSpeech({ now, model, laptop, wanted }: {
  now: View["online_speech"]; model: string | null; laptop: boolean;
  wanted: boolean }) {                                       // they pressed a voice button before
  const [open, setOpen] = useState(!now && !laptop && (!!model || wanted));
  useEffect(() => { if (wanted && !now) setOpen(true); }, [wanted]);
  const [all, setAll] = useState<Service[]>([]);
  const [service, setService] = useState("");
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const [found, setFound] = useState<string[]>([]);
  const [doing, setDoing] = useState("");
  const [problem, setProblem] = useState("");
  const bad = (why?: string) => setProblem(NOT_CONNECTED[why ?? ""] ?? "That did not work. Try again.");
  useEffect(() => {
    dp.services().then((s) => {
      setAll(canHear(s));
      setService((old) => old || easiest(s)?.name || "");
    }).catch(() => bad());
  }, [open, model]);
  const s = all.find((x) => x.name === service);
  const title = all.find((x) => x.name === now?.service)?.title ?? now?.service;
  const list = async () => {
    setProblem("");
    setDoing("Reading the list of models");
    const r = await dp.speechModels(service, key || null).catch(() => ({ refused: "", models: undefined }));
    setDoing("");
    if (!r.models) return bad(r.refused);
    setFound(r.models);
    if (r.models.length) setName((old) => old || r.models![0]!);
    else setProblem("This service lists no model for speech. Type its exact name if you know one.");
  };
  const use = async () => {
    setProblem("");
    setDoing("Trying the service with a made tone and one word");
    const r = await dp.useSpeech(service, key || null, name).catch((): Answer => ({ refused: "" }));
    setDoing("");
    if (r.refused !== undefined) return bad(r.refused);
    setKey("");
    setOpen(false);
  };
  const off = () => {
    setProblem("");
    dp.noSpeech().then((r) => { if (r?.refused !== undefined) bad(r.refused); }).catch(() => bad());
  };
  return (
    <section aria-label="Online speech" className="mt-3 text-xs">
      <h3 className="mb-1 font-semibold text-soft">Voice</h3>
      <Tick on={!!now} set={() => { if (now) off(); else setOpen(!open); }}>Online speech, about 100 languages</Tick>
      <p className="mt-1 text-soft">{now
        ? <>Your voice goes to <b className="font-semibold">{title}</b> ({now.model}), from the
          microphone button and while you talk with DeskPilot. {now.voice
            ? <>It answers with a voice made there ({now.voice}).</>
            : "This service has no voice that DeskPilot can use, so Windows speaks, or the answer is shown."}
          {" "}Switch it off to keep your voice on this computer.</>
        : <>Off: your voice stays on this computer. On: there is nothing to download. Your voice, and
          what DeskPilot says to you, go to the AI service you choose. A voice cannot be masked, and the
          service may charge you and keep it.</>}
        {" "}While a website waits for a sign-in code, nothing you say is sent.</p>
      {!now && <p className="mt-1 text-soft">{laptop ? "Speech on this computer is set up and is used now."
        : "To speak without any service, open “Set up DeskPilot” and download the speech models, about 790 MB."}</p>}
      {open && !now && <form className="mt-2 space-y-2 text-sm"
        onSubmit={(e) => { e.preventDefault(); if (!doing) void use(); }}>
        <select aria-label="Speech service" value={service} className={FIELD}
          onChange={(e) => { setService(e.target.value); setKey(""); setName(""); setFound([]);
            setProblem(""); }}>
          {all.map((x) => <option key={x.name} value={x.name}>{x.title}</option>)}</select>
        <input type="password" aria-label="Speech key" value={key} autoComplete="off" className={FIELD}
          placeholder={s?.key ? "Your key is saved. Leave this empty to keep it" : "Your key"}
          onChange={(e) => setKey(e.target.value)} />
        {s && <p className="text-xs text-soft">{s.speaks.includes("") ? "It can listen and speak in all languages here."
          : s.speaks.length ? `It listens in many languages and speaks ${s.speaks.map((c) => SPOKEN[c] ?? c).join(" and ")}. `
            + "In others Windows speaks, or the answer is shown."
          : "It can listen. For the answers Windows speaks, or they are shown."}</p>}
        {s?.page && <p className="text-xs text-soft">You can make a key at{" "}
          <b className="font-semibold select-text">{s.page}</b>.</p>}
        <div className="flex gap-2">
          <input aria-label="Speech model" value={name} autoComplete="off" className={FIELD}
            placeholder="Model, or leave it to DeskPilot" onChange={(e) => setName(e.target.value)} />
          <Button disabled={!!doing} className="shrink-0" onClick={() => void list()}>
            Show models</Button></div>
        {found.length > 1 && <ul aria-label="Speech models" className="space-y-0.5">
          {found.slice(0, 8).map((m) => <li key={m}><button type="button" aria-pressed={m === name}
            className={`w-full break-all rounded px-2 py-1 text-left text-xs hover:bg-well ${
              m === name ? "font-semibold" : ""}`} onClick={() => setName(m)}>{m}</button></li>)}</ul>}
        <button type="submit" disabled={!!doing} className="rounded-md bg-pine px-3
          py-1.5 text-sm font-semibold text-pine-ink hover:opacity-90 disabled:opacity-45">
          Switch on</button>
        {doing && <p role="status" className="text-xs text-soft">{doing} …</p>}
      </form>}
      {problem && <p role="alert" className="mt-1 text-red">{problem}</p>}
    </section>);
}

/** Connects any AI model. The key is kept only in this form until it is sent, and then cleared. */
function Model({ now, connected }: { now: string | null; connected: (s: Service | undefined) => void }) {
  const [open, setOpen] = useState(!now);
  const [all, setAll] = useState<Service[]>([]);
  const [service, setService] = useState("");
  const [address, setAddress] = useState("");
  const [key, setKey] = useState("");
  const [model, setModel] = useState("");
  const [found, setFound] = useState<{ all: string[]; fits: string[] } | null>(null);
  const [mine, setMine] = useState(false);                   // they choose the model themselves
  const [every, setEvery] = useState(false);                 // also those made for other work
  const [doing, setDoing] = useState("");
  const [says, setSays] = useState<{ good: boolean; text: string } | null>(null);
  const load = () => dp.services().then((s) => { setAll(s); setService((old) => old || s[0]!.name); })
    .catch(() => setSays({ good: false, text: "The list of services could not be read." }));
  useEffect(() => { if (open) void load(); }, [open]);
  const s = all.find((x) => x.name === service);
  const where = [service, service === OWN ? address : null, key || null] as const;
  const other = () => { setFound(null); setModel(""); setSays(null); setEvery(false); };
  const bad = (why?: string) =>
    setSays({ good: false, text: NOT_CONNECTED[why ?? ""] ?? "That did not work. Try again." });
  const list = async () => {
    setSays(null);
    setMine(true);
    setDoing("Reading the list of models");
    const r = await dp.models(...where).catch((): Awaited<ReturnType<typeof dp.models>> => ({ refused: "" }));
    setDoing("");
    if (!r.models) return bad(r.refused);
    setFound({ all: r.models, fits: r.fits ?? r.models });
    setModel((old) => old || r.best || "");
  };
  const page = () => void dp.keyPage(service).then((ok) => { if (!ok) throw new Error(); })
    .catch(() => setSays({ good: false, text: `The page could not be opened. Go to ${s?.page}` }));
  const use = async () => {
    setSays(null);
    setDoing(model.trim() ? "Asking the model for one word" : "Finding a model that fits");
    const r = await dp.useModel(...where, model)
      .catch((): Awaited<ReturnType<typeof dp.useModel>> => ({ refused: "" }));
    setDoing("");
    if (r.refused !== undefined) {
      if (r.refused === "NO_MODEL_NAME" && !mine) void list();  // it could not choose by itself
      if (!model.trim() && NONE.has(r.refused)) return setSays({ good: false, text: `DeskPilot tried `
        + `the models that fit, and none of them worked with this key. ${WHY[r.refused]}` });
      return bad(r.refused);
    }
    setKey("");
    setMine(false);
    other();
    setSays({ good: !!r.fits, text: r.fits ? `Connected. The next task uses ${r.model}.`
      : r.why ? `Connected with ${r.model}, but it could not be tried fully. ${NOT_CONNECTED[r.why] ?? ""}`
      : `Connected with ${r.model}, but it did not answer in the form DeskPilot needs. Another model may do better.` });
    connected(s);
    void load();
  };
  const word = found?.all.includes(model) ? "" : model.trim().toLowerCase();   // a choice is no search
  const having = (l: string[]) => l.filter((m) => m.toLowerCase().includes(word));
  const near = having(found?.fits ?? []);
  const hits = found && (every || (word && !near.length)) ? having(found.all) : near;
  const more = found ? found.all.length - found.fits.length : 0;
  const lacking = !!s && s.key === false && !key.trim() && service !== OWN;
  return (
    <section aria-label="AI model" className="mt-3">
      <div className="flex items-center gap-2 text-sm">
        <span className="min-w-0 flex-1 break-words">
          <span className="block text-xs font-semibold text-soft">AI model</span>
          {now ?? "None yet"}</span>
        <Button aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide" : now ? "Change" : "Connect"}</Button></div>
      {open && <form className="mt-2 space-y-2 text-sm"
        onSubmit={(e) => { e.preventDefault(); if (!doing) void use(); }}>
        <select aria-label="Service" value={service} className={FIELD}
          onChange={(e) => { setService(e.target.value); setKey(""); other(); }}>
          {all.map((x) => <option key={x.name} value={x.name}>{x.title}</option>)}
          <option value={OWN}>Another service, by its address</option></select>
        {service === OWN && <input aria-label="Address" value={address} autoComplete="off"
          placeholder="https://api.example.com/v1" className={FIELD}
          onChange={(e) => { setAddress(e.target.value); other(); }} />}
        {(service === OWN || (s && s.key !== null)) && <>
          <div className="flex gap-2">
            <input type="password" aria-label="Key" value={key} autoComplete="off" className={FIELD}
              placeholder={s?.key ? "Your key is saved. Leave this empty to keep it" : "Paste your key here"}
              onChange={(e) => setKey(e.target.value)} />
            {s?.page && <Button className="shrink-0" onClick={page}>Get a key</Button>}</div>
          <p className="text-xs text-soft">{s?.page && <>You can make a key at{" "}
            <b className="font-semibold select-text">{s.page}</b>. </>}
            It is kept in Windows Credential Manager. The service may charge your account.</p></>}
        {mine && <><div className="flex gap-2">
          <input aria-label="Model" value={model} autoComplete="off" className={FIELD}
            placeholder={found ? "Search, or type its exact name" : "Model name"}
            onChange={(e) => setModel(e.target.value)} />
          <Button disabled={!!doing} className="shrink-0" onClick={() => void list()}>
            Show models</Button></div>
        {found && hits.length > 0 && <ul aria-label="Models" className="max-h-56 space-y-0.5 overflow-y-auto">
          {hits.map((m) => <li key={m}><button type="button" aria-pressed={m === model}
            className={`w-full break-all rounded px-2 py-1 text-left text-xs hover:bg-well ${
              m === model ? "bg-well font-semibold" : ""}`}
            onClick={() => setModel(m)}>{m}</button></li>)}</ul>}
        {found && more > 0 && <Tick on={every} set={setEvery}><span className="text-xs">Also show {more}{" "}
          made for other work, such as pictures or sound</span></Tick>}</>}
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" disabled={!!doing || lacking || (mine && !model.trim())}
            className="rounded-md bg-pine px-3 py-1.5 text-sm font-semibold text-pine-ink
              hover:opacity-90 disabled:opacity-45">Connect</button>
          <button type="button" className="text-xs text-soft underline" disabled={!!doing}
            onClick={() => { if (mine) { setMine(false); other(); } else void list(); }}>
            {mine ? "Let DeskPilot choose the model" : "Choose the model myself"}</button></div>
        {doing && <p role="status" className="text-xs text-soft">{doing} …</p>}
        {says && <p role={says.good ? "status" : "alert"}
          className={`text-sm ${says.good ? "text-pine" : "text-red"}`}>{says.text}</p>}
      </form>}
    </section>
  );
}

const SLOT = /\ue000(\d+)\ue001/;
const FIELD = "w-full rounded-md bg-well px-2 py-1.5 text-sm outline-none focus:ring-2 ring-pine";

function SavedTask({ s, film, failed }:
  { s: Saved; film: boolean; failed: (why: string) => void }) {
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState(s.inputs);
  const run = async () => {
    const r = await dp.runSaved(s.saved_id, values, film).catch((): Answer => ({ refused: "" }));
    if (r.refused === undefined) dp.setShape("bar"); else failed(r.refused);
  };
  const parts = s.request.split(SLOT);                       // text, number, text, number ...
  return (
    <li className="py-1.5">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="flex w-full items-baseline gap-2 text-left text-sm">
        <span className="min-w-0 flex-1 truncate">{s.name}</span>
        <span className="text-xs text-soft">
          {s.needs_model ? "Uses the AI model" : "No AI model"}</span></button>
      {open && <form className="mt-2 space-y-2"
        onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <p className="text-sm text-soft">{parts.map((p, i) =>
          i % 2 ? <b key={i} className="font-semibold text-ink">{values[Number(p)]}</b> : p)}</p>
        {values.map((x, i) => <input key={i} value={x} aria-label={`Value ${i + 1}`}
          autoComplete="off" className={FIELD}
          onChange={(e) => setValues(values.with(i, e.target.value))} />)}
        <div className="flex gap-2">
          <button type="submit" className="rounded-md bg-pine px-3 py-1.5 text-sm font-semibold
            text-pine-ink hover:opacity-90">Run</button>
          <Button onClick={() => void dp.forget(s.saved_id)}>Forget</Button></div>
      </form>}
    </li>
  );
}

function Tick({ on, set, children }:
  { on: boolean; set: (on: boolean) => void; children: ReactNode }) {
  return <label className="flex items-center gap-1.5">
    <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)}
      className="accent-pine" />{children}</label>;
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
  if (v?.waiting.length || v?.question) return ["Needs your answer", "text-amber"];
  if (!v?.task) return ["Ready", "text-soft"];
  if (v.task.status !== "RUNNING" && v.task.declined) return ["Stopped, as you said", "text-soft"];
  if (v.task.status === "COMPLETE" && v.task.your_turn)
    return ["Filled in. Check it and pay in the browser", "text-pine"];
  if (v.talk?.on && v.task.status === "BLOCKED" && !v.task.steps.length)
    return ["Nothing was done", "text-soft"];                 // often only a question was answered
  if (v.task.status === "COMPLETE" && v.task.steps.some((s) => s.state !== "VERIFIED"))
    return ["Done, and the result is proven", "text-pine"];   // an earlier try did not work
  if (v.task.status !== "RUNNING") return OUTCOMES[v.task.status] ?? [words(v.task.status), "text-soft"];
  if (v.task.repeats) return ["Repeating steps I learned", "text-pine"];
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

const LISTEN_LIMIT = 30_000;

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
    return pcm16(sound);
  } };
}

/** Press, speak, press again. What was heard goes into the line above. It starts nothing. */
function Microphone({ heard, failed, using, online, noVoice, ready }: { noVoice?: () => void; ready?: boolean;
  heard: (t: string) => void; failed: (w: string) => void; using?: (on: boolean) => void;
  online?: boolean }) {                                      // the person switched that on
  const talking = useTalk().mood !== "off";                  // one microphone for one thing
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
      const a = await inParts<Heard>(pcm, online ? dp.hearOnline : dp.hear);
      if (a.text) heard(a.text);
      else if ((a.refused ?? "") in NOT_SET_UP) noVoice ? noVoice() : failed(a.refused!);
      else failed(a.refused ?? "NOTHING_HEARD");
      if (a.text && a.doubtful) failed("DOUBTFUL");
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
    if (noVoice && ready === false) return noVoice();        // before they speak for nothing
    await dp.listen(true);
    try { now.current = await record(); } catch {
      await dp.listen(false);
      return failed("NO_MICROPHONE");
    }
    setState("on");
    timer.current = window.setTimeout(() => void finish(), LISTEN_LIMIT);
  };
  useEffect(() => using?.(state !== "off"), [state]);
  const label = { off: online ? "Speak, online" : "Speak", on: "Finish speaking", writing: "Writing it down" }[state];
  return (
    <button type="button" aria-label={label} title={label} aria-pressed={state === "on"}
      disabled={state === "writing" || talking} onClick={() => void press()}
      className={`grid size-9 shrink-0 place-items-center rounded-full disabled:opacity-45 ${
        state === "on" ? "bg-red text-card" : "bg-well text-ink"}`}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="2" strokeLinecap="round" aria-hidden>
        <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" />
        <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" /></svg>
    </button>);
}

type Place = "" | "details" | "saved" | "planned";

/** `full`: the normal window. Otherwise the small one, which opens above the bar. */
function Panel({ v, full }: { v: View | null; full: boolean }) {
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const [shown, setShown] = useState<Place>("");
  const details = shown === "details";
  const [teaching, setTeaching] = useState(false);           // the line takes a correction now
  const [plan, setPlan] = useState(() => localStorage.getItem("plan") === "yes");
  const [film, setFilm] = useState(false);                   // only ever for one run
  const [later, setLater] = useState(false);
  const [at, setAt] = useState("");
  const [repeat, setRepeat] = useState<Planned["repeat"]>("ONCE");
  const [note, setNote] = useState("");
  const [dictating, setDictating] = useState(false);
  const t = useTalk();
  const [saves, setSaves] = useState<boolean | null>(null);  // until the core has answered
  const ended = v?.task && v.task.status !== "RUNNING" ? v.task : null;
  const reason = ended?.reasons?.find((r) => r in NOT_DONE);
  const box = useRef<HTMLInputElement>(null);
  const busy = v?.task?.status === "RUNNING";
  const [status, tone] = line(v);
  const [voice, setVoice] = useState<"" | "talk" | "speak" | "offer">("");   // its set-up is open
  const [wantsVoice, setWantsVoice] = useState(false);       // and all its choices, in the settings
  const online = !!v?.online_speech, onScreen = v?.talk?.where === "SCREEN";
  const goesTo = useTitle(v?.online_speech?.service);
  useEffect(() => { box.current?.focus(); }, []);
  useEffect(() => { if (t.problem in NOT_SET_UP) { setVoice("talk"); setShown(""); } }, [t.problem]);
  useEffect(() => { if (v?.online_speech) setVoice(""); }, [!!v?.online_speech]);
  const send = async () => {
    if (!text.trim()) return;
    setProblem("");
    setNote("");
    if (teaching) {
      const r = await dp.teach(text, ended?.task_id ?? null).catch((): Answer => ({ refused: "" }));
      if (r.refused !== undefined) return failed(r.refused);
      setText("");
      setTeaching(false);
      return setNote("It will do that next time.");
    }
    if (later) {
      const r = await dp.planTask(text, at, repeat).catch((): Answer => ({ refused: "" }));
      if (r.refused !== undefined) return failed(r.refused);
      setText("");
      setLater(false);
      return setNote("Planned. You can see it under Saved.");
    }
    const r = await dp.start(text, plan, film).catch((): Answer => ({ refused: "" }));
    if (r.refused === undefined) return dp.setShape("bar");   // out of the way while it works
    failed(r.refused);
    if (r.refused === "NO_MODEL") setShown("details");
  };
  const failed = (why: string) => setProblem(REFUSED[why] ?? "That did not work. Try again.");
  const save = async () => {
    const r = await dp.save(ended!.task_id, ended!.request).catch((): Answer => ({ refused: "" }));
    if (r.refused !== undefined) return failed(r.refused);
    setNote("Saved. You can run it again from Saved.");
  };
  const forget = async (id: string) => {
    if (await dp.forget(id).then(() => true, () => false)) setNote("Forgotten."); else failed("");
  };
  const asks = v?.waiting ?? [];
  const noBrowser = !!ended?.steps.some((s) => s.detail === "BROWSER_NOT_REACHABLE");
  const browser = v?.browser === "msedge" ? "Edge" : "Chrome";
  const planned = v?.planned ?? [];
  const missed = planned.some((p) => p.state === "MISSED");
  const urgent = <>
    {v?.stopped && (
            <section role="alert" className="p-1">
              <h2 className="text-[.9375rem] font-semibold text-red">Stopped</h2>
              <p className="mb-2 text-sm">Nothing new can be sent. An action that an application had
                already accepted cannot be called back.</p>
              <Button onClick={() => void dp.clearStop()}>Clear Stop</Button>
            </section>)}
    {v?.question && <Question key={v.question.task_id + v.question.kind} q={v.question} />}
    {asks.map((a) => a.action === "web.your_turn" ? <YourTurn key={a.fingerprint} a={a} />
            : <Ask key={a.approval_id} a={a} />)}
    {noBrowser && <section role="alert" className="p-1 text-sm">
            <h2 className="text-[.9375rem] font-semibold">{browser} could not be reached</h2>
            <p>Open {browser} and go to{" "}
              <b className="select-text">{browser.toLowerCase()}://inspect/#remote-debugging</b>.
              Switch on remote debugging, start the task again, and press Allow when {browser} asks.</p>
          </section>}</>;
  const settings = <>
    {!busy && v && <Model now={v.model} connected={(s) => {
      if (s?.hears && !v.online_speech && !v.laptop_speech) setVoice("offer"); }} />}
    {!busy && !!v?.tool_servers && <Tools failed={failed} />}
    <div className="mt-2 text-xs">
      <Tick on={saves ?? !!v?.saves_by_itself} set={(on) => { setSaves(on);
                  dp.saveByItself(on).catch(() => { setSaves(null); failed(""); }); }}>
                  Save finished tasks and use them again</Tick></div>
    {!!v && <OnlineSpeech now={v.online_speech} model={v.model}
      laptop={v.laptop_speech} wanted={wantsVoice} />}
    {!!v && <Languages all={v.languages} failed={setProblem} />}</>;
  const keys = !v ? "" : v.shortcut ? `Stop: ${v.shortcut}`
                  : "The keys for Stop are used by another program. Use the Stop button.";
  const savedTasks = <>
    <ul className="divide-y divide-line">{v?.saved.map((s) =>
                <SavedTask key={s.saved_id} s={s} film={film} failed={failed} />)}</ul>
    {!!v?.lessons.length && <>
                <h2 className="mt-3 text-xs font-semibold text-soft">What you taught it</h2>
                <ul>{v.lessons.map((x) => <li key={x.lesson_id} className="flex gap-2 py-1 text-sm">
                  <span className="min-w-0 flex-1 break-words">{x.lesson}</span>
                  <button type="button" className="text-xs underline"
                    onClick={() => void dp.unteach(x.lesson_id)}>Forget</button></li>)}</ul></>}</>;
  const plannedTasks = <ul className="mb-3 divide-y divide-line">{planned.map((p) =>
                  <PlannedTask key={p.id} p={p} failed={failed} />)}</ul>;
  const talking = t.mood !== "off" && (
        <section aria-label="Talk" className="mb-1.5 px-1 text-sm">
          {v?.talk?.lines.slice(-3).map((x, i) => (
            <p key={i} className={`line-clamp-3 break-words select-text ${
              x.who === "YOU" ? "text-soft" : ""}`}>
              <span className="sr-only">{x.who === "YOU" ? "You: " : "DeskPilot: "}</span>{x.text}</p>))}
          <p className={`text-xs font-semibold ${t.mood === "speaking" ? "text-pine" : "text-red"}`}>
            {onScreen ? "Not listening. Answer on the screen" : MOODS[t.mood]}</p>
          {online && <p className="text-xs text-amber">{onScreen
            ? "Nothing you say is sent while a website waits for you."
            : `Online: your voice goes to ${goesTo}.`}</p>}
        </section>);
  const said = problem || (t.problem in NOT_SET_UP && !busy ? "" : t.problem && (REFUSED[t.problem] ?? REFUSED["TALK"]));
  const away = () => { setVoice(""); t.forget(); };
  const trouble = <>
    {said && <p role="alert" className="mb-1 px-1 text-sm text-red">{said}</p>}
    {voice && !busy && <div className="mb-2"><VoiceSetup then={voice} away={away}
      other={() => { away(); setWantsVoice(true); setShown("details"); }}
      done={() => { away(); if (voice === "talk") void t.press();
        else setNote("Voice is on. Press the microphone and speak."); }} /></div>}</>;
  const write = <>
    {!busy && <div className="flex items-center gap-2">
        {!full && <span className="drag"><Mark tone="text-pine" busy={false} size={30} /></span>}
        <label htmlFor="task" className="sr-only">
          {teaching ? "What should it do differently next time?" : "What should DeskPilot do?"}</label>
        <input id="task" ref={box} value={text}
          placeholder={teaching ? "What should be different next time?" : "What should DeskPilot do?"}
          autoComplete="off" onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) void send();
            if (e.key === "Escape" && !full) dp.setShape("bar"); }}
          className="min-w-0 flex-1 bg-transparent py-1.5 text-[.9375rem] outline-none
            placeholder:text-soft" />
        <Microphone ready={!v || !!v.online_speech || v.laptop_speech} noVoice={() => { setProblem(""); setVoice("speak"); setShown(""); }} heard={(t) => { setText((old) => (old.trim() ? `${old.trim()} ` : "") + t);
            box.current?.focus(); }}
          online={!!v?.online_speech}
          failed={(w) => setProblem(w === "-" ? "" : REFUSED[w] ?? NOT_CONNECTED[w]
            ?? "The voice part did not work. Type it instead.")} using={setDictating} />
        <TalkButton off={dictating} />
        <Button kind="main" disabled={!text.trim()} onClick={() => void send()}>
          {teaching ? "Remember" : later ? "Plan" : "Start"}</Button>
      </div>}
    {!busy && !teaching && text.trim() && (
        <div className="flex gap-4 px-1 pt-1.5 text-xs">
          {!later && <><Tick on={plan} set={(on) => { setPlan(on);
            localStorage.setItem("plan", on ? "yes" : "no"); }}>Show me the plan first</Tick>
          <Tick on={film} set={setFilm}>Record this run</Tick></>}
          <Tick on={later} set={setLater}>At a set time</Tick></div>)}
      {!busy && !teaching && text.trim() && later && (
        <div className="flex gap-2 px-1 pt-1.5">
          <input type="datetime-local" value={at} aria-label="Date and time" className={FIELD}
            onChange={(e) => setAt(e.target.value)} />
          <select value={repeat} aria-label="How often" className={FIELD}
            onChange={(e) => setRepeat(e.target.value as Planned["repeat"])}>
            {Object.entries(REPEATS).map(([k, t]) => <option key={k} value={k}>{t}</option>)}
          </select></div>)}</>;
  const after = <>
    {ended?.why && !note && !text.trim() && (
        <p className="px-1 pt-1.5 text-sm text-red">The AI model did not go on.{" "}
          {ended.why === "REJECTED" ? "The service did not accept this question. Say it again, or "
            + "choose another model." : NOT_CONNECTED[ended.why] ?? "Its service gave no answer."}</p>)}
    {reason && !note && !text.trim() && (
        <p className="px-1 pt-1.5 text-sm text-red">{NOT_DONE[reason]}
          {!v?.model && " With an AI model connected, I could look for another way."}</p>)}
    {ended?.kept && !note && !text.trim() && !teaching && (
        <p className="px-1 pt-1.5 text-xs">
          Saved. Next time I repeat these steps {ended.kept.needs_model
            ? "and ask the AI model only where it is needed." : "without the AI model."}
          {ended.kept.by_itself && <>{" "}<button type="button" className="text-soft underline"
            aria-label="Forget these steps" onClick={() => void forget(ended.kept!.saved_id)}>
            Forget</button></>}</p>)}
    {ended && !text.trim() && (
        <div className="flex gap-4 px-1 pt-1.5 text-xs">
          {ended.status === "COMPLETE" && !note && !ended.kept && !ended.repeats && <button type="button"
            className="font-semibold text-pine underline" onClick={() => void save()}>
            Save this task</button>}
          <button type="button" className="text-soft underline"
            onClick={() => { setTeaching(!teaching); setNote(""); box.current?.focus(); }}>
            {teaching ? "Back" : "Correct it"}</button></div>)}</>;
  if (full) return (
    <Large v={v} shown={shown} go={setShown} note={note} missed={missed} pick={(x) => {
        setShown(""); setText(x); box.current?.focus(); }}
      parts={{ urgent, settings, keys, savedTasks, plannedTasks, talking, trouble, write, after }}
      film={<Tick on={film} set={setFilm}>Record the run</Tick>}
      stop={() => void stopNow(setProblem)} />);
  return (
    <main className="w-[400px] bg-card p-2">
      <h1 className="sr-only">DeskPilot</h1>
      {(asks.length > 0 || v?.stopped || v?.question || shown || noBrowser) && (
        <div className="mb-2 max-h-[440px] space-y-3 overflow-y-auto">
          {urgent}
          {details && (
            <section aria-label="Details" className="p-1">
              {v?.task && <>
                <p className="line-clamp-3 text-sm select-text">{v.task.request}</p>
                <ol className="mt-1 divide-y divide-line">
                  {v.task.steps.map((s) => <Row key={s.operation_id} s={s} />)}</ol>
                {v.task.film && <p className="mt-1 break-all text-xs text-soft select-text">
                  Recording: {v.task.film}</p>}
                {v.task.film === "" && <p className="mt-1 text-xs text-soft">
                  Nothing could be recorded in this run.</p>}</>}
              {settings}
              <div className="mt-2 flex items-center gap-2 text-xs text-soft">
                <span className="min-w-0 flex-1">{keys}</span>
                <Button onClick={() => void dp.quit()}>Quit</Button>
              </div>
            </section>)}
          {shown === "saved" && (
            <section aria-label="Saved" className="p-1">
              {planned.length > 0 && <>
                <h2 className="text-xs font-semibold text-soft">At a set time</h2>
                {plannedTasks}</>}
              {savedTasks}
              <div className="mt-2 text-xs"><Tick on={film} set={setFilm}>Record the run</Tick></div>
            </section>)}
        </div>)}
      {talking}
      {trouble}
      {write}
      {after}
      <div className="flex items-center gap-3 px-1 pt-1 text-xs">
        <span role="status" className={`min-w-0 flex-1 ${note ? "text-pine" : tone}`}>
          {note || status}</span>
        {!busy && (!!v?.saved.length || !!v?.lessons.length || planned.length > 0) && <button type="button"
          className={`underline ${missed ? "font-semibold text-amber" : "text-soft"}`}
          aria-expanded={shown === "saved"}
          onClick={() => setShown(shown === "saved" ? "" : "saved")}>
          {missed ? "Missed a task" : "Saved"}</button>}
        <button type="button" className="text-soft underline" aria-expanded={details}
          onClick={() => setShown(details ? "" : "details")}>Details</button>
        <button type="button" className="text-soft underline"
          onClick={() => dp.setShape("full")}>Full window</button>
        <button type="button" className="text-soft underline"
          onClick={() => dp.setShape("bar")}>Close</button>
        {busy && <TalkButton off={false} />}
        {busy && <Button kind="stop" onClick={() => void stopNow(setProblem)}>Stop</Button>}
      </div>
    </main>
  );
}

const SMALLER = "M9 4v5H4M15 20v-5h5M9 9 4 4M15 15l5 5", LARGER = "M14 4h6v6M10 20H4v-6M20 4l-6 6M4 20l6-6";

function Icon({ d, size = 18 }: { d: string; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={d} /></svg>;
}

/** What was done, in its order. A full mark means that the result was read back and is proven. */
function Trail({ steps }: { steps: Step[] }) {
  return (
    <ol aria-label="Steps" className="mt-4">
      {steps.map((s, i) => {
        const [label, tone] = s.detail === "PERSON_SAID_NO" ? ["You said no", "text-soft"]
          : STATES[s.state] ?? ["Working", "text-pine"];
        const proven = s.state === "VERIFIED", working = !(s.state in STATES);
        return (
          <li key={s.operation_id} className="relative flex items-start gap-4 pb-4">
            {i < steps.length - 1 && <span aria-hidden className={`absolute bottom-0 left-[.6875rem]
              top-6 w-0.5 ${proven ? "bg-pine" : "bg-line"}`} />}
            <svg viewBox="0 0 24 24" aria-hidden className={`size-6 shrink-0 ${tone} ${
              working ? "turning" : ""}`}>
              <circle cx="12" cy="12" r="9" fill={proven ? "currentColor" : "none"}
                stroke="currentColor" strokeWidth="2.5"
                strokeDasharray={working ? "16 42" : undefined} />
              {proven && <path d="M8 12.4l2.7 2.7L16 9.6" fill="none" className="stroke-card"
                strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />}</svg>
            <span className="min-w-0 flex-1 text-base">{action(s.tool)}
              <span className={`block text-sm ${tone}`}
                title={s.grade ? `Evidence grade ${s.grade}` : s.detail ?? ""}>{label}
                {proven && s.grade ? ` (${s.grade})` : ""}
                {s.state === "UNCERTAIN" && <button type="button" className="ml-3 underline"
                  onClick={() => void dp.checkAgain(s.operation_id)}>Check again</button>}
              </span></span>
          </li>);
      })}
    </ol>);
}

const EXAMPLES = ["What is 47 plus 38 in Calculator?", 'Open Notepad and write "Hello"',
  "Make a list of the files in my DeskPilot folder"];
type Parts = Record<"urgent" | "settings" | "keys" | "savedTasks" | "plannedTasks" | "talking"
  | "trouble" | "write" | "after", ReactNode>;

function Large({ v, shown, go, note, missed, pick, parts, film, stop }: { v: View | null;
  shown: Place; go: (to: Place) => void; note: string; missed: boolean;
  pick: (text: string) => void; parts: Parts; film: ReactNode; stop: () => void }) {
  const [status, tone] = line(v), task = v?.task ?? null, busy = task?.status === "RUNNING";
  const earlier = (v?.recent ?? []).filter((x) => x.task_id !== task?.task_id);
  const nav = (to: Place, name: string, d: string, mark = 0) => (
    <button type="button" aria-current={shown === to ? "page" : undefined} onClick={() => go(to)}
      className={`flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-base ${
        shown === to ? "bg-pine font-semibold text-pine-ink" : "hover:bg-line"}`}>
      <Icon d={d} size={20} /><span className="flex-1">{name}</span>
      {mark > 0 && <span className="text-sm">{mark}</span>}</button>);
  const page = "mx-auto w-full max-w-[46rem] px-8 py-8";
  return (
    <div className="flex h-full bg-card">
      <nav aria-label="Main" className="flex w-60 shrink-0 flex-col gap-1 bg-well p-4">
        <div className="mb-6 flex items-center gap-2 px-1">
          <Mark tone="text-pine" busy={busy && !v?.stopped} size={38} />
          <h1 className="text-xl font-semibold">DeskPilot</h1></div>
        {nav("", "Work", "M4 5h16M4 12h16M4 19h9")}
        {nav("saved", "Saved tasks", "M6 4h12v16l-6-4-6 4z", v?.saved.length)}
        {nav("planned", missed ? "Planned, one missed" : "Planned",
          "M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18", v?.planned.length)}
        {nav("details", "Settings", "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4")}
        <div className="mt-auto space-y-3">
          <button type="button" onClick={() => dp.setShape("bar")} className="flex w-full items-center
            gap-3 rounded-md border border-line px-3 py-2 text-left text-base hover:bg-line">
            <Icon d={SMALLER} size={20} />Make small</button>
          <p className="px-1 text-xs text-soft">{parts.keys}</p></div>
      </nav>
      <main className="min-w-0 flex-1 overflow-y-auto">
        {shown === "" && <div className={page}>
          <div className="mb-5 flex items-center gap-4">
            <p role="status" className={`min-w-0 flex-1 text-3xl font-semibold ${
              note ? "text-pine" : tone === "text-soft" ? "text-ink" : tone}`}>
              {note || (status === "Ready" ? "What should I do?" : status)}</p>
            {busy && <TalkButton off={false} />}
            {busy && <Button kind="stop" className="px-5 py-2.5 text-base" onClick={stop}>
              Stop</Button>}</div>
          {!busy && <div className="mb-4 rounded-xl border-2 border-line bg-card px-3 py-2
            focus-within:border-pine">{parts.write}</div>}
          {parts.trouble}
          {parts.talking}
          <div className="space-y-4">{parts.urgent}</div>
          {task && <section aria-label="This task" className="mt-6">
            <p className="line-clamp-4 break-words text-lg select-text">{task.request}</p>
            <div className="-mx-1">{parts.after}</div>
            <Trail steps={task.steps} />
            {task.film && <p className="break-all text-sm text-soft select-text">
              Recording: {task.film}</p>}
            {task.film === "" && <p className="text-sm text-soft">
              Nothing could be recorded in this run.</p>}
          </section>}
          {!task && !earlier.length && <section aria-label="Examples" className="mt-6">
            <h2 className="mb-2 text-base text-soft">Some things to try</h2>
            <ul className="space-y-1">{EXAMPLES.map((x) => <li key={x}>
              <button type="button" onClick={() => pick(x)} className="text-left text-lg underline
                decoration-line underline-offset-4 hover:decoration-pine">{x}</button></li>)}</ul>
          </section>}
          {earlier.length > 0 && <section aria-label="Earlier" className="mt-8">
            <h2 className="mb-1 text-base font-semibold">Earlier</h2>
            <ul className="divide-y divide-line">{earlier.map((x) => {
              const [how, color] = OUTCOMES[x.status] ?? [words(x.status), "text-soft"];
              return <li key={x.task_id} className="flex items-baseline gap-4 py-2">
                <button type="button" title="Write this again" onClick={() => pick(x.request)}
                  className="min-w-0 flex-1 truncate text-left text-base hover:underline">
                  {x.request}</button>
                <span className={`text-sm ${color}`} title={how}>
                  {x.steps ? `${x.proven} of ${x.steps} proven` : "Nothing done"}</span>
                <time className="w-36 text-right text-sm text-soft">{when(x.at)}</time></li>;
            })}</ul></section>}
        </div>}
        {shown === "saved" && <section aria-label="Saved" className={page}>
          <h2 className="mb-1 text-3xl font-semibold">Saved tasks</h2>
          <p className="mb-5 text-base text-soft">DeskPilot repeats these with the steps it learned.
          </p>{parts.trouble}
          {v?.saved.length || v?.lessons.length ? <>{parts.savedTasks}
            <div className="mt-4 text-sm">{film}</div></>
            : <p className="text-base">Nothing yet. A task is saved here when every action in it was
              proven.</p>}
        </section>}
        {shown === "planned" && <section aria-label="Planned" className={page}>
          <h2 className="mb-1 text-3xl font-semibold">Planned</h2>
          <p className="mb-5 text-base text-soft">These start by themselves while DeskPilot is open.
          </p>{parts.trouble}
          {v?.planned.length ? parts.plannedTasks : <p className="text-base">Nothing yet. Write a
            task under Work and tick “At a set time”.</p>}
        </section>}
        {shown === "details" && <section aria-label="Settings" className={page}>
          <h2 className="mb-5 text-3xl font-semibold">Settings</h2>
          {parts.trouble}
          {busy && <p className="text-base text-soft">The AI model can be changed when this task has
            ended.</p>}
          {parts.settings}
          <div className="mt-8 flex items-center gap-4 border-t border-line pt-4">
            <p className="flex-1 text-sm text-soft">Closing the window only makes DeskPilot small.
              Quit ends it, and planned tasks do not start.</p>
            <Button onClick={() => void dp.quit()}>Quit DeskPilot</Button></div>
        </section>}
      </main>
    </div>);
}

/** The bar: what it does now, Stop, and the ways to open it. */
function Bar({ v }: { v: View | null }) {
  const [problem, setProblem] = useState("");
  const waiting = (v?.waiting.length ?? 0) + (v?.question ? 1 : 0), busy = v?.task?.status === "RUNNING";
  const [status, tone] = line(v), { mood, shown } = useTalk();
  const says = v?.stopped ? "DeskPilot is stopped" : waiting ? "DeskPilot needs your answer"
    : busy ? "DeskPilot is working" : "Open DeskPilot";
  const title = useTitle(v?.online_speech?.service);
  const sent = mood === "off" || !v?.online_speech ? ""
    : v.talk?.where === "SCREEN" ? "Not listening. Answer on the screen" : `Voice goes to ${title}`;
  const label = mood === "off" ? says
    : `${says}. The microphone is on. ${sent ? `${sent}. ` : ""}${MOODS[mood]}`;
  const mark = mood !== "off" ? <TalkMark mood={mood} size={34} /> : <Mark
    tone={v?.stopped || waiting ? tone : "text-pine"} busy={busy && !v?.stopped && !waiting}
    size={34} />;
  return (
    <div className="flex w-[340px] items-center gap-2 bg-card p-1.5 pr-2">
      <span className="drag" title="Move">{mark}</span>
      <button type="button" aria-label={label} title={label} onClick={() => dp.setShape("panel")}
        className="flex min-w-0 flex-1 items-center self-stretch text-left">
        <span className="min-w-0">
          {shown ? <span className="block text-sm">{shown}</span>
            : <span className={`block truncate text-sm ${tone}`}>{problem || status}</span>}
          {sent && <span className="block truncate text-xs text-amber">{sent}</span>}</span></button>
      {busy && !v?.stopped && <Button kind="stop" onClick={() => void stopNow(setProblem)}>
        Stop</Button>}
      {(!busy || mood !== "off") && <TalkButton off={false} shape="bar" />}
      <button type="button" aria-label="Full window" title="Full window"
        onClick={() => dp.setShape("full")} className="grid size-9 shrink-0 place-items-center
          rounded-full bg-well"><Icon d={LARGER} /></button>
    </div>
  );
}

function App() {
  const [v, setView] = useState<View | null>(null);
  const [shape, setShape] = useState<Shape | null>(null);
  useEffect(() => {
    dp.onView((x) => { setView(x); talk.seen(x); });
    dp.onShape(setShape);
  }, []);
  useLayoutEffect(() => {
    document.documentElement.classList.toggle("large", shape === "full");
  }, [shape]);
  if (!shape) return null;
  if (shape === "full") return <Panel v={v} full />;
  return <Fit key={shape}>{shape === "panel" ? <Panel v={v} full={false} /> : <Bar v={v} />}</Fit>;
}
createRoot(document.getElementById("root")!).render(<App />);
