// Only for a film of the panel (evals/demo.py), loaded with Electron's -r before the real program.
// DeskPilot keeps its panel out of every screenshot (desktop/src/main.ts). Here that is left out.
const { BrowserWindow } = require("electron");
BrowserWindow.prototype.setContentProtection = () => console.error("PANEL IS SHOWN IN PICTURES");
