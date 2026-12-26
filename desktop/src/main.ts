// The floating button and its panel. It shows what the core says and carries the person's
// answers back. It has no driver, no provider key and no database.
import { app, BrowserWindow, ipcMain, screen, session, type IpcMainEvent,
  type IpcMainInvokeEvent } from "electron";
import { readSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { CoreClient, pressStop } from "./client";
import type { View } from "./types";

const BUTTON = 72, WIDTH = 384, HEIGHT = 560, MARGIN = 16, REFRESH = 400;
const PAGE = pathToFileURL(join(__dirname, "panel.html")).href;
type Config = { core: string; key: string; stop: string; shortcut: string | null; data: string };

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

function place(toOpen: boolean): void {
  const now = win.getBounds();
  const right = now.x + now.width, bottom = now.y + now.height;
  const [w, h] = toOpen ? [WIDTH, HEIGHT] : [BUTTON, BUTTON];
  const area = screen.getDisplayMatching(now).workArea;
  const x = Math.min(Math.max(right - w, area.x), area.x + area.width - w);
  const y = Math.min(Math.max(bottom - h, area.y), area.y + area.height - h);
  open = toOpen;
  win.setFocusable(open);            // the closed button never takes focus from the user's work
  win.setBounds({ x, y, width: w, height: h });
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

async function refresh(): Promise<void> {
  try {
    const v = await core.call("app.view") as View;
    win.webContents.send("view", { ...v, shortcut: config.shortcut });
  } catch { /* the close handler deals with a lost core */ }
  setTimeout(() => void refresh(), REFRESH);
}

async function start(): Promise<void> {
  session.defaultSession.setPermissionRequestHandler((_w, _p, done) => done(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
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
  answer("start", (request) => core.call("task.start", { request }));
  answer("decide", (approval_id, fingerprint, approve) =>
    core.call("approval.decide", { approval_id, fingerprint, approve: approve === true }));
  answer("stop", () => pressStop(config.stop));      // straight to the supervisor
  answer("clearStop", () => core.call("stop.clear"));
  answer("checkAgain", (op_id) => core.call("uncertain.reconcile", { op_id }));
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
