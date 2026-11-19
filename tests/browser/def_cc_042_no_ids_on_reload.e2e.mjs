// Browser end-to-end test, DEF-CC-042 (owner-approved 2026-11-19, SIGN-29, wording D4): after a reload, a stopped or
// interrupted answer says what happened in plain words, and no internal execution ID or stored marker is on screen.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that serves a saved conversation.
//   node tests/browser/def_cc_042_no_ids_on_reload.e2e.mjs      (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const CONV = "c0c0c0c0-4242-4242-4242-424242424242";
const STOPPED = "You stopped this answer before it was finished.";
const INTERRUPTED = "This answer was interrupted before it was finished.";
const msg = (seq, role, content) => ({ id: `00000000-0000-0000-0000-${String(seq).padStart(12, "0")}`, role, content,
  seq, tokens_in: 0, tokens_out: 0, as_of: null, citations: [], claim_evidence: [], created_at: "2026-11-19T10:00:00Z" });
const MESSAGES = [
  msg(1, "user", "Plan my first month."),
  msg(2, "assistant", "[GENERATION INTERRUPTED - EXECUTION exec-7f3a9c]: Stopped by you."),
  msg(3, "user", "And the second month?"),
  msg(4, "assistant", "[GENERATION INTERRUPTED - EXECUTION 9b1d2e44c0]: The model provider is temporarily unavailable."),
  msg(5, "user", "And the third?"),
  msg(6, "assistant", "[GENERATION INTERRUPTED - EXECUTION exec-55aa]: The model provider timed out."),
];

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? [{ id: CONV, title: "Plan my first month." }]
      : url.pathname === `/v1/conversations/${CONV}/agent-activity` ? []
      : url.pathname === `/v1/conversations/${CONV}` ? { id: CONV, title: "Plan my first month.", messages: MESSAGES }
      : {};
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
  const context = await browser.newContext();
  await context.addInitScript((conv) => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    sessionStorage.setItem("salaar.conversation", conv);
  }, CONV);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg.assistant").length === 3,
    null, { timeout: 10000 });
  const answers = await page.$$eval("#transcript article.msg.assistant .bubble", (els) => els.map((e) => e.innerText));
  const transcript = await page.$eval("#transcript", (e) => e.innerText);

  for (const marker of ["EXECUTION", "exec-", "9b1d2e44c0", "[GENERATION"]) {
    expect("no internal ids", !transcript.includes(marker), `"${marker}" is on screen`);
  }
  expect("stopped", answers[0].includes(STOPPED), `the stopped answer reads ${JSON.stringify(answers[0])}`);
  expect("interrupted", answers[1].includes(INTERRUPTED), `the interrupted answer reads ${JSON.stringify(answers[1])}`);
  expect("stopped is not called an interruption", !answers[0].includes("Interrupted"),
    `the stopped answer reads ${JSON.stringify(answers[0])}`);
  expect("timeout wording kept", /timed out/i.test(answers[2]), `the timed-out answer reads ${JSON.stringify(answers[2])}`);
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
console.log("PASS: a reloaded stopped or interrupted answer says what happened, with no internal ID on screen.");
