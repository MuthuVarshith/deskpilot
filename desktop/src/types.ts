// What the core sends to the panel. The core's side is core/main.py and approval_view.py.
export type Step = {
  operation_id: string; tool: string; state: string; grade: string | null; detail: string | null;
};
export type Value = { field: string; value: string; came_from?: string; now?: string };
export type Approval = {
  approval_id: string; fingerprint: string; action: string; application: string; record: string;
  values: Value[]; can_be_undone: string; why_asked: string[]; warnings: string[];
};
export type Saved = {
  saved_id: string; name: string; request: string; inputs: string[]; steps: number;
  needs_model: boolean; by_itself: boolean;
};
export type ToolServer = {
  server: string; problem: string;
  tools: { name: string; says: string; hash: string; usable: boolean; allowed: boolean }[];
};
export type Planned = {
  id: string; request: string; at: string; repeat: "ONCE" | "DAILY" | "WEEKDAYS" | "WEEKLY";
  next: string | null; state: "WAITING" | "MISSED" | "DAMAGED";
};
export type Answer = { refused?: string };
export type Heard = Answer & { text?: string; doubtful?: boolean; stop?: boolean;
  started?: boolean; id?: string };
/** One sentence to be spoken. After one that starts a task the person can still object. */
export type Sound = { pcm: string; rate: number };
export type Said = Partial<Sound> & { id: string; text: string; starts: boolean;
  lang?: string; online?: boolean;                // no sound yet: `online` says who can make it
  refused?: undefined };
/** An AI service. `key`: whether one is saved, or null if it needs none. */
export type Service = { name: string; title: string; page: string; key: boolean | null;
  hears: boolean;                                 // it can write down speech
  speaks: string[] };                             // the languages it has a voice for, "": every one
/** `on`: the person speaks it. `voice`: DeskPilot can say something in it. */
export type Language = { code: string; name: string; own: string; voice: boolean; on: boolean };
export type View = {
  stopped: boolean;
  model: string | null;
  browser: string | { user_data: string };
  shortcut: string | null;
  tool_servers: number;
  waiting: Approval[];
  task: { task_id: string; status: string; request: string; steps: Step[]; saved_id: string | null;
    why: string | null;                           // the AI service's reason, if that ended it
    reasons: string[] | null;                     // otherwise codes for why the work stopped, best first
    film?: string | null; declined: boolean; your_turn: "PAYMENT" | null;
    repeats: boolean;                             // steps that DeskPilot found itself
    kept: Saved | null } | null;                  // what was saved by itself after this task
  question: { task_id: string; kind: "PLAN" | "STUCK"; lines: string[] } | null;
  saved: Saved[];
  saves_by_itself: boolean;
  languages: Language[];
  online_speech: { service: string; model: string; voice?: string } | null;      // null: off
  laptop_speech: boolean;                         // the speech models are on this computer
  planned: Planned[];
  talk?: { on: boolean; waiting: number; lines: { who: "YOU" | "DESKPILOT"; text: string }[];
    /** Where speech is understood. SCREEN: nowhere now, because a website waits for a code. */
    where?: "LAPTOP" | "ONLINE" | "SCREEN" | null };
  recent: { task_id: string; request: string; status: string; at: string; proven: number;
    steps: number }[];                            // finished ones, the newest first
  lessons: { lesson_id: string; saved_id: string | null; lesson: string }[];
};
/** A normal window with everything, a small one to write and answer in, or a thin strip. */
export type Shape = "full" | "panel" | "bar";
export type Bridge = {
  onView(f: (v: View | null) => void): void;      // null: the core cannot be reached
  onShape(f: (shape: Shape) => void): void;
  setShape(shape: Shape): void;
  setSize(width: number, height: number): void;
  start(request: string, plan: boolean, film: boolean): Promise<Answer>;
  save(taskId: string, name: string): Promise<Answer>;
  runSaved(savedId: string, values: string[], film: boolean): Promise<Answer>;
  forget(savedId: string): Promise<unknown>;
  saveByItself(on: boolean): Promise<unknown>;    // the switch, also for using them again
  goOn(taskId: string, kind: string, yes: boolean): Promise<unknown>;
  teach(lesson: string, taskId: string | null): Promise<Answer>;
  unteach(lessonId: string): Promise<unknown>;
  tools(): Promise<ToolServer[]>;                 // starts the programs the user put in the settings
  allowTool(server: string, name: string, hash: string): Promise<Answer>;
  blockTool(server: string, name: string): Promise<unknown>;
  listen(on: boolean): Promise<unknown>;          // the microphone is refused at all other times
  hear(pcm: string, more: boolean): Promise<{ text?: string; doubtful?: boolean; refused?: string }>;
  /** Online speech. The sound goes to the service that was chosen, and only while it is on. */
  hearOnline(pcm: string, more: boolean): Promise<Heard>;
  speechModels(service: string, key: string | null): Promise<{ models?: string[]; refused?: string }>;
  /** An empty `model`: DeskPilot takes the best one it knows of this service. */
  useSpeech(service: string, key: string | null, model: string): Promise<Answer>;
  /** Opens the service's own page for keys in the person's browser. False: it could not. */
  keyPage(service: string): Promise<boolean>;
  noSpeech(): Promise<Answer | null>;
  talkOn(): Promise<Answer | null>;
  talkOff(): Promise<unknown>;
  talkHeard(pcm: string, more: boolean, same?: string): Promise<Heard>;
  talkPause(pcm: string): Promise<Heard>;
  /** The same for the service they chose. `pause`: the person may go on. */
  talkOnline(pcm: string, more: boolean, pause: boolean): Promise<Heard>;
  talkSay(id: string): Promise<Sound | { refused: string }>;
  talkNext(): Promise<Said | { refused: string } | null>;
  talkGo(id: string): Promise<Answer | null>;
  decide(approvalId: string, fingerprint: string, approve: boolean): Promise<unknown>;
  /** A sign-in code. It goes to the page, and nothing keeps it. */
  giveCode(approvalId: string, fingerprint: string, code: string):
    Promise<{ state: string; detail: string }>;
  planTask(request: string, at: string, repeat: string): Promise<Answer>;
  services(): Promise<Service[]>;
  models(service: string, address: string | null, key: string | null):
    Promise<{ models?: string[]; fits?: string[]; best?: string | null; refused?: string }>;
  /** Nothing is changed unless the model answers. `fits`: also in the form DeskPilot needs. */
  useModel(service: string, address: string | null, key: string | null, model: string):
    Promise<{ model?: string; fits?: boolean; why?: string; refused?: string }>;
  speakLanguages(codes: string[]): Promise<Answer>;
  unplan(id: string): Promise<Answer>;
  runNow(id: string): Promise<Answer>;
  stop(): Promise<boolean>;
  clearStop(): Promise<unknown>;
  checkAgain(operationId: string): Promise<unknown>;
  quit(): Promise<unknown>;
};
