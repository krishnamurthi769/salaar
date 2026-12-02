// Browser end-to-end test, DEF-CC-063 + DEF-CC-064 (SIGN-49, found in Phase C QA): plain words in two places.
// 1. Before any question the agents read "idle", not "waiting" (which reads as waiting on something).
// 2. When SALAAR cannot be reached, the message says what the person can do - no "Check the API" - and offers
//    Try again.
//
// Runs the REAL index.html in headless Chromium against a stub API whose /v1/chat drops the connection.
//   node tests/browser/def_cc_063_064_plain_words.e2e.mjs      (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const AGENTS = ["Coordinator", "Research Agent", "Finance Agent", "Critic"].map((name, i) => ({
  id: `a${i}`, name, role: name, description: `${name} does its part.`, status: "idle", tools: [] }));

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname === "/v1/chat") { req.socket.destroy(); return; }      // the connection drops
  if (url.pathname.startsWith("/v1/")) {
    const body = url.pathname === "/v1/agents" ? { agents: AGENTS, count: AGENTS.length }
      : url.pathname === "/v1/engine" ? { agents: AGENTS }
      : url.pathname === "/v1/conversations" ? [] : {};
    res.writeHead(200, { "Content-Type": "application/json" });
    return res.end(JSON.stringify(body));
  }
  const path = normalize(join(FRONTEND, url.pathname === "/" ? "index.html" : url.pathname));
  if (!path.startsWith(normalize(FRONTEND))) { res.writeHead(403); return res.end(); }
  try {
    const data = await readFile(path);
    res.writeHead(200, { "Content-Type": TYPES[extname(path)] ?? "application/octet-stream" });
    res.end(data);
  } catch { res.writeHead(404); res.end(); }
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const origin = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch(
  process.env.SALAAR_E2E_CHROMIUM ? { executablePath: process.env.SALAAR_E2E_CHROMIUM } : {});
const failures = [];
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForFunction(() => document.querySelectorAll("#agents-rail .agent-state").length > 0, null, { timeout: 10000 });
  const states = await page.$$eval("#agents-rail .agent-state", (els) => els.map((e) => e.textContent.trim().toLowerCase()));
  expect("idle agents read idle", states.length > 0 && states.every((s) => s === "idle"), JSON.stringify(states));

  await page.fill("#input", "What is a cloud kitchen?");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => /could not be reached|unreachable/i.test(
    [...document.querySelectorAll("#transcript article.msg.assistant")].at(-1)?.innerText ?? ""), null, { timeout: 15000 })
    .catch(() => {});
  const answer = await page.evaluate(() => [...document.querySelectorAll("#transcript article.msg.assistant")].at(-1)?.innerText ?? "");
  expect("offline: plain words", /internet connection/i.test(answer) && !/\bAPI\b/.test(answer), JSON.stringify(answer.slice(0, 200)));
  expect("offline: Try again", /Try again/.test(answer), JSON.stringify(answer.slice(0, 200)));
  expect("page errors", errors.length === 0, errors.join(" | "));
  await context.close();
} finally {
  await browser.close();
  server.close();
}
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: idle agents read idle, and an unreachable SALAAR says what to do in plain words.");
