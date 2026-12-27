// The only functions the page can call. It never receives a saved key or a credential. A key that
// the person types into it goes straight to the model gateway.
import { contextBridge, ipcRenderer } from "electron";
import type { Bridge } from "./types";

const bridge: Bridge = {
  onView: (f) => { ipcRenderer.on("view", (_e, v) => f(v)); },
  onOpen: (f) => { ipcRenderer.on("open", (_e, open) => f(open)); },
  setOpen: (open) => ipcRenderer.send("open", open),
  setSize: (width, height) => ipcRenderer.send("size", width, height),
  start: (request, plan, film) => ipcRenderer.invoke("start", request, plan, film),
  save: (taskId, name) => ipcRenderer.invoke("save", taskId, name),
  runSaved: (id, values, film) => ipcRenderer.invoke("runSaved", id, values, film),
  forget: (id) => ipcRenderer.invoke("forget", id),
  saveByItself: (on) => ipcRenderer.invoke("saveByItself", on),
  goOn: (taskId, kind, yes) => ipcRenderer.invoke("goOn", taskId, kind, yes),
  teach: (lesson, taskId) => ipcRenderer.invoke("teach", lesson, taskId),
  unteach: (id) => ipcRenderer.invoke("unteach", id),
  tools: () => ipcRenderer.invoke("tools"),
  allowTool: (server, name, hash) => ipcRenderer.invoke("allowTool", server, name, hash),
  blockTool: (server, name) => ipcRenderer.invoke("blockTool", server, name),
  listen: (on) => ipcRenderer.invoke("listen", on),
  hear: (pcm, more) => ipcRenderer.invoke("hear", pcm, more),
  talkOn: () => ipcRenderer.invoke("talkOn"),
  talkOff: () => ipcRenderer.invoke("talkOff"),
  talkHeard: (pcm, more, same) => ipcRenderer.invoke("talkHeard", pcm, more, same),
  talkPause: (pcm) => ipcRenderer.invoke("talkPause", pcm),
  talkNext: () => ipcRenderer.invoke("talkNext"),
  talkGo: (id) => ipcRenderer.invoke("talkGo", id),
  decide: (id, fingerprint, approve) => ipcRenderer.invoke("decide", id, fingerprint, approve),
  giveCode: (id, fingerprint, code) => ipcRenderer.invoke("giveCode", id, fingerprint, code),
  planTask: (request, at, repeat) => ipcRenderer.invoke("planTask", request, at, repeat),
  unplan: (id) => ipcRenderer.invoke("unplan", id),
  runNow: (id) => ipcRenderer.invoke("runNow", id),
  stop: () => ipcRenderer.invoke("stop"),
  clearStop: () => ipcRenderer.invoke("clearStop"),
  checkAgain: (id) => ipcRenderer.invoke("checkAgain", id),
  services: () => ipcRenderer.invoke("services"),
  models: (service, address, key) => ipcRenderer.invoke("models", service, address, key),
  useModel: (service, address, key, model) =>
    ipcRenderer.invoke("useModel", service, address, key, model),
  quit: () => ipcRenderer.invoke("quit"),
};
contextBridge.exposeInMainWorld("deskpilot", bridge);
