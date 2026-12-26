// Bundles the shell into dist/. Nothing is fetched when the program runs.
import { build } from "esbuild";
import { execFileSync } from "node:child_process";
import { copyFileSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

const require = createRequire(import.meta.url);
mkdirSync("dist", { recursive: true });
const common = { bundle: true, minify: false, logLevel: "warning", target: "es2023" };
await build({ ...common, entryPoints: ["src/main.ts", "src/preload.ts"], outdir: "dist",
  platform: "node", format: "cjs", external: ["electron"] });
await build({ ...common, entryPoints: ["src/panel.tsx", "src/ears.ts"], outdir: "dist", platform: "browser",
  format: "iife", define: { "process.env.NODE_ENV": '"production"' } });
const cli = join(dirname(require.resolve("@tailwindcss/cli/package.json")), "dist/index.mjs");
execFileSync(process.execPath, [cli, "-i", "src/panel.css", "-o", "dist/panel.css", "--minify"],
  { stdio: ["ignore", "ignore", "inherit"] });
copyFileSync("src/panel.html", "dist/panel.html");
