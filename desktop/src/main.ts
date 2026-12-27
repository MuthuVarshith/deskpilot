// The floating button and its panel. It shows what the core says and carries the person's
// answers back. It has no driver, no provider key and no database.
import { app, BrowserWindow, ipcMain, screen, session, type IpcMainEvent,
  type IpcMainInvokeEvent } from "electron";
import { readSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { CoreClient, pressStop } from "./client";
import type { View } from "./types";

const BUTTON = 72, WIDTH = 400, HEIGHT = 560, MARGIN = 16, REFRESH = 400;
const PAGE = pathToFileURL(join(__dirname, "panel.html")).href;
type Config = { core: string; key: string; gateway: string; gateway_key: string; stop: string; shortcut: string | null; data: string };

/** One line on standard input, from the supervisor. Never an argument or the environment. */
function readConfig(): Config {
  const parts: Buffer[] = [], chunk = Buffer.alloc(4096);
  for (;;) {
    let n = 0;
    try { n = readSync(0, chunk); } catch (e) {
      if ((e as NodeJS.ErrnoException).code === "EAGAIN") continue;
      if ((e as NodeJS.ErrnoException).code !== "EOF") throw e;
    }
    if (n === 0) break;
    parts.push(Buffer.from(chunk.subarray(0, n)));
    if (chunk.subarray(0, n).includes(10)) break;
  }
  return JSON.parse(Buffer.concat(parts).toString("utf8")) as Config;
}

const config = readConfig();
app.setPath("userData", config.data);
app.setAppUserModelId("DeskPilot");
// Only the Linux test lab passes this switch, because it runs as root. __main__.py never does.
if (!app.commandLine.hasSwitch("no-sandbox")) app.enableSandbox();
let win: BrowserWindow;
let core: CoreClient;
let open = false;
let listening = false;               // true only after the person pressed the microphone or Talk
const LISTEN_LIMIT = 30_000;
const MODEL_LIMIT = 660_000;         // a model on this computer may take minutes for its first words

/** The page is as large as what it shows. The bottom right corner stays where it is. */
function resize(width: unknown, height: unknown): void {
  if (!Number.isInteger(width) || !Number.isInteger(height)) return;
  const now = win.getBounds();
  const right = now.x + now.width, bottom = now.y + now.height;
  const w = Math.min(Math.max(width as number, BUTTON), WIDTH);
  const h = Math.min(Math.max(height as number, 48), HEIGHT);
  if (w === now.width && h === now.height) return;
  const area = screen.getDisplayMatching(now).workArea;
  const x = Math.min(Math.max(right - w, area.x), area.x + area.width - w);
  const y = Math.min(Math.max(bottom - h, area.y), area.y + area.height - h);
  win.setBounds({ x, y, width: w, height: h });
}

function place(toOpen: boolean): void {
  open = toOpen;
  win.setFocusable(open);            // when closed it never takes focus from the user's work
  win.webContents.send("open", open);
  if (open) win.focus();             // only ever after the person's own click
}

function ours(e: IpcMainEvent | IpcMainInvokeEvent): boolean {
  return e.senderFrame !== null && e.senderFrame === win.webContents.mainFrame
    && e.senderFrame.url === PAGE;
}

function answer(name: string, f: (...args: unknown[]) => Promise<unknown>): void {
  ipcMain.handle(name, (e, ...args: unknown[]) => {
    if (!ours(e)) throw new Error("refused");
    return f(...args);
  });
}

/** The model gateway, for connecting an AI model. A key goes there directly, not to the core. */
async function gateway(method: string, params: Record<string, unknown> = {}): Promise<unknown> {
  const g = await CoreClient.open(config.gateway, config.gateway_key, () => undefined,
    "SHELL_TO_GATEWAY", MODEL_LIMIT);
  try { return await g.call(method, params); } finally { g.close(); }
}

async function refresh(): Promise<void> {
  try {
    const v = await core.call("app.view") as View;
    win.webContents.send("view", { ...v, shortcut: config.shortcut });
  } catch { /* the close handler deals with a lost core */ }
  setTimeout(() => void refresh(), REFRESH);
}

async function start(): Promise<void> {
  // Only sound, only for our own page, and only while the person has the microphone switched on.
  session.defaultSession.setPermissionRequestHandler((w, permission, done, details) => {
    const kinds = (details as { mediaTypes?: string[] }).mediaTypes ?? [];
    done(listening && w === win.webContents && w.getURL() === PAGE && permission === "media"
      && kinds.length === 1 && kinds[0] === "audio");
  });
  session.defaultSession.setPermissionCheckHandler((w, permission, _origin, details) =>
    listening && w === win.webContents && permission === "media" && details.mediaType === "audio");
  app.on("web-contents-created", (_e, c) => {
    c.on("will-navigate", (e) => e.preventDefault());
    c.on("will-attach-webview", (e) => e.preventDefault());
    c.setWindowOpenHandler(() => ({ action: "deny" }));
  });
  const area = screen.getPrimaryDisplay().workArea;
  win = new BrowserWindow({
    width: BUTTON, height: BUTTON,
    x: area.x + area.width - BUTTON - MARGIN, y: area.y + area.height - BUTTON - MARGIN,
    frame: false, transparent: true, hasShadow: false, resizable: false, maximizable: false,
    minimizable: false, fullscreenable: false, skipTaskbar: true, alwaysOnTop: true,
    focusable: false, show: false, title: "DeskPilot",
    webPreferences: { preload: join(__dirname, "preload.js"), sandbox: true,
      contextIsolation: true, nodeIntegration: false, devTools: false, spellcheck: false },
  });
  win.setAlwaysOnTop(true, "screen-saver");
  win.setContentProtection(true);    // the panel stays out of screenshots, ours included
  win.on("closed", () => app.quit());

  ipcMain.on("open", (e, wanted: unknown) => { if (ours(e)) place(wanted === true); });
  ipcMain.on("size", (e, w: unknown, h: unknown) => { if (ours(e)) resize(w, h); });
  answer("start", (request, plan, film) =>
    core.call("task.start", { request, plan: plan === true, film: film === true }));
  answer("save", (task_id, name) => core.call("saved.save", { task_id, name }));
  answer("runSaved", (saved_id, values, film) =>
    core.call("saved.run", { saved_id, values, film: film === true }));
  answer("forget", (saved_id) => core.call("saved.forget", { saved_id }));
  answer("saveByItself", (on) => core.call("saved.by_itself", { on: on === true }));
  answer("goOn", (task_id, kind, yes) =>
    core.call("saved.go_on", { task_id, kind, yes: yes === true }));
  answer("teach", (lesson, task_id) => core.call("lesson.add", { lesson, task_id }));
  answer("unteach", (lesson_id) => core.call("lesson.forget", { lesson_id }));
  answer("tools", () => core.call("tools.view"));
  answer("allowTool", (server, name, schema_hash) =>
    core.call("tools.allow", { server, name, schema_hash }));
  answer("blockTool", (server, name) => core.call("tools.block", { server, name }));
  let limit: NodeJS.Timeout | undefined;
  answer("listen", async (on) => {
    listening = on === true;
    clearTimeout(limit);
    if (listening) limit = setTimeout(() => { listening = false; }, LISTEN_LIMIT + 2000);
  });
  answer("hear", (pcm, more) => core.call("voice.hear", { pcm, more: more === true }));
  answer("talkOn", () => core.call("talk.on"));
  answer("talkOff", () => core.call("talk.off"));
  answer("talkHeard", (pcm, more, same) => core.call("talk.heard", { pcm, more: more === true,
    ...(typeof same === "string" ? { same } : {}) }));
  answer("talkPause", (pcm) => core.call("talk.pause", { pcm }));
  answer("talkNext", () => core.call("talk.next"));
  answer("talkGo", (id) => core.call("talk.go", { id }));
  answer("decide", (approval_id, fingerprint, approve) =>
    core.call("approval.decide", { approval_id, fingerprint, approve: approve === true }));
  answer("giveCode", (approval_id, fingerprint, code) =>
    core.call("code.give", { approval_id, fingerprint, code }));
  answer("planTask", (request, at, repeat) => core.call("schedule.add", { request, at, repeat }));
  answer("unplan", (id) => core.call("schedule.forget", { id }));
  answer("runNow", (id) => core.call("schedule.run_now", { id }));
  answer("stop", () => pressStop(config.stop));      // straight to the supervisor
  answer("clearStop", () => core.call("stop.clear"));
  answer("checkAgain", (op_id) => core.call("uncertain.reconcile", { op_id }));
  answer("services", () => gateway("connect.services"));
  answer("models", (service, address, key) =>
    gateway("connect.models", { service, address, key }));
  answer("useModel", async (service, address, key, model) => {
    const r = await gateway("connect.use", { service, address, key, model }) as Record<string, unknown>;
    if (r["refused"] !== undefined) return r;
    const kept = await core.call("model.use",
      { service: r["service"], model: r["model"], address }) as Record<string, unknown>;
    return { ...r, ...kept };
  });
  answer("quit", () => core.call("app.quit"));

  core = await CoreClient.open(config.core, config.key, () => app.exit(0));
  await win.loadURL(PAGE);
  win.showInactive();
  void refresh();
}

app.whenReady().then(start).catch((e: Error) => {
  console.error("shell did not start:", e.message);
  app.exit(1);
});
