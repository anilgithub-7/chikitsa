// Screenshot the running app, with no dependencies at all.
//
// There is no Playwright and no Puppeteer here on purpose: both want a
// browser download of their own, and this machine already has Chrome. Node
// 22+ ships a WebSocket client, which is the only thing standing between a
// terminal and Chrome's DevTools Protocol -- so launching headless Chrome,
// seeding a session, driving the page and capturing a PNG is about eighty
// lines and nothing in package.json.
//
//   CHROME=...        path to chrome.exe   (default: Program Files)
//   BASE=...          app origin           (default: http://localhost:5174)
//   APP_TOKEN=...     seeded into localStorage before any app code runs, so
//                     authenticated routes render instead of bouncing to
//                     sign-in. Mint one in the backend rather than logging in
//                     through the form.
//   THEME=dark        seeded the same way, for the dark palette.
//   PLAN='[{"name":"queue","path":"/","opts":{"w":1440,"h":1100}}]'
//
// opts: w, h, full (capture beyond the viewport), click (click the button or
// link whose text matches exactly, then wait `after` ms).
//
// Example:
//   APP_TOKEN=$TOK PLAN='[{"name":"q","path":"/"}]' node scripts/shot.mjs ./shots

import { spawn } from "node:child_process";
import { writeFileSync, mkdirSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";

const CHROME = process.env.CHROME ||
  "C:/Program Files/Google/Chrome/Application/chrome.exe";
const PORT = 9333;
const OUT = process.argv[2] || "./shots";
const TOKEN = process.env.APP_TOKEN || "";
const BASE = process.env.BASE || "http://localhost:5174";
const process_theme = process.env.THEME || "";

mkdirSync(OUT, { recursive: true });

const chrome = spawn(CHROME, [
  "--headless=new",
  `--remote-debugging-port=${PORT}`,
  "--no-first-run", "--no-default-browser-check",
  "--disable-extensions", "--hide-scrollbars",
  `--user-data-dir=${OUT}/profile`,
  "about:blank",
], { stdio: "ignore" });

let targets = null;
for (let i = 0; i < 40 && !targets; i++) {
  await sleep(300);
  try {
    const r = await fetch(`http://127.0.0.1:${PORT}/json/list`);
    targets = await r.json();
  } catch { /* not up yet */ }
}
if (!targets?.length) { chrome.kill(); throw new Error("Chrome did not start"); }

const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(res => ws.onopen = res);

let id = 0;
const waiting = new Map();
const events = [];
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && waiting.has(msg.id)) { waiting.get(msg.id)(msg); waiting.delete(msg.id); }
  else if (msg.method) events.push(msg.method);
};
const send = (method, params = {}) => new Promise(res => {
  const n = ++id; waiting.set(n, res);
  ws.send(JSON.stringify({ id: n, method, params }));
});

await send("Page.enable");
await send("Runtime.enable");

// Seed the session before any app code runs, so authed routes render.
if (TOKEN) {
  await send("Page.addScriptToEvaluateOnNewDocument", {
    source: `localStorage.setItem("chikitsa.token", ${JSON.stringify(TOKEN)});`
      + (process_theme ? `localStorage.setItem("chikitsa.theme", ${JSON.stringify(process_theme)});` : ""),
  });
}

async function shot(name, path, { w = 1440, h = 1000, theme = null, full = true, click = null, after = 2500 } = {}) {
  await send("Emulation.setDeviceMetricsOverride", {
    width: w, height: h, deviceScaleFactor: 1, mobile: false,
  });
  if (theme) {
    await send("Page.addScriptToEvaluateOnNewDocument", {
      source: `document.documentElement.setAttribute("data-theme", ${JSON.stringify(theme)});`,
    });
  }
  await send("Page.navigate", { url: BASE + path });
  await sleep(6000);
  if (click) {
    await send("Runtime.evaluate", { expression:
      `(()=>{const els=[...document.querySelectorAll('button,a')];
         const el=els.find(e=>e.textContent.trim()===${JSON.stringify(click)});
         if(el){el.click();return 'clicked';} return 'NOT FOUND: '+${JSON.stringify(click)};})()`,
      returnByValue: true });
    await sleep(after);
  }
  const { result } = await send("Runtime.evaluate", {
    expression: `document.body.innerText.slice(0,160)`, returnByValue: true,
  });
  const cap = await send("Page.captureScreenshot", {
    format: "png", captureBeyondViewport: full,
  });
  if (!cap.result?.data) { console.log(`FAIL  ${name}`); return; }
  writeFileSync(`${OUT}/${name}.png`, Buffer.from(cap.result.data, "base64"));
  console.log(`ok  ${name}.png  [${w}x${h}]  text: ${JSON.stringify((result?.value||"").replace(/\s+/g," ").slice(0,90))}`);
}

const plan = JSON.parse(process.env.PLAN || "[]");
for (const p of plan) await shot(p.name, p.path, p.opts || {});

ws.close(); chrome.kill();
