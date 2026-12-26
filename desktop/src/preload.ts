// The only functions the page can call. It never receives a key, an address or a credential.
import { contextBridge, ipcRenderer } from "electron";
import type { Bridge } from "./types";

const bridge: Bridge = {
  onView: (f) => { ipcRenderer.on("view", (_e, v) => f(v)); },
  onOpen: (f) => { ipcRenderer.on("open", (_e, open) => f(open)); },
  setOpen: (open) => ipcRenderer.send("open", open),
  setSize: (width, height) => ipcRenderer.send("size", width, height),
  start: (request) => ipcRenderer.invoke("start", request),
  listen: (on) => ipcRenderer.invoke("listen", on),
  hear: (pcm, more) => ipcRenderer.invoke("hear", pcm, more),
  decide: (id, fingerprint, approve) => ipcRenderer.invoke("decide", id, fingerprint, approve),
  stop: () => ipcRenderer.invoke("stop"),
  clearStop: () => ipcRenderer.invoke("clearStop"),
  checkAgain: (id) => ipcRenderer.invoke("checkAgain", id),
  quit: () => ipcRenderer.invoke("quit"),
};
contextBridge.exposeInMainWorld("deskpilot", bridge);
