// Browser end-to-end test: pressing Stop mid-run must leave NO stage running and NO spinner.
//
// Condition of the retroactive DEF-CC-004 approval (2026-11-10). Runs the REAL index.html +
// chat.js in headless Chromium (Playwright, already a repo dependency) against a tiny stub
// API served from the same origin. The stub streams SSE events in the shapes the real
// pipeline emits and, for the run under test, holds the stream open so Stop lands mid-run.
// The Django backend is NOT in the loop: this pins the browser's Stop behaviour only.
//
//   node tests/browser/stop_path.e2e.mjs            (exit code 0 = pass, 1 = fail)
//
// If Playwright's pinned browser build is not downloaded, point at an existing Chromium
// instead of downloading one:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
//
// Two scenarios:
//   1. First turn of a fresh conversation: Stop mid-run.
//   2. Second turn, after a completed first turn (so an older agent panel exists): Stop
//      mid-run. This is the case where finalising "the first panel on the page" is wrong.
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };

const sse = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const CONV = "11111111-2222-3333-4444-555555555555";
const opening = [
  sse("conversation", { conversation_id: CONV, title: "Stop test", execution_id: "exec-stop" }),
  sse("engine", { provider: "fake", model: "salaar-fast", tier: "fast", roster: [], active: ["analysis"],
    retrieval: false, capabilities: { agents: true, metering: true, verification: true, sources: 7 } }),
  sse("plan", { mode: "answer", tier: "fast", retrieval: false, agents: ["analysis"], reason: "test",
    provider: "sarvam", model: "sarvam-105b", served_provider: "fake", served_model: "salaar-fast",
    is_simulated: true, estimated_cost_inr: 0, estimated_tokens: 100, is_vision: false }),
  sse("step", { node: "context", status: "done", tokens: 0, tools: [] }),
  sse("step", { node: "analysis", status: "running", tokens: 0, tools: [] }),
];
const closing = [
  sse("step", { node: "analysis", status: "done", tokens: 10, tools: [] }),
  sse("step", { node: "critic", status: "done", tokens: 10, tools: [] }),
  sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "exec-stop" }),
  sse("token", { text: "A complete first answer.", provisional: false, verified: true, execution_id: "exec-stop" }),
  sse("usage", { tokens_in: 1, tokens_out: 1, tokens_agents: 1, total: 3, actual_cost_inr: 0, is_simulated: true }),
  sse("done", { status: "done", verified: true, agent_status: "done", execution_id: "exec-stop",
    provenance: { evidence: 0, basis: "general knowledge" }, citations: [], as_of: null }),
];

let holdNextChat = false;
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      opening.forEach((chunk) => res.write(chunk));
      if (holdNextChat) return;            // keep the run open until the browser aborts it
      closing.forEach((chunk) => res.write(chunk));
      return res.end();
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? []
      : url.pathname.startsWith("/v1/conversations/") ? { id: CONV, title: "Stop test", messages: [] }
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
const pageErrors = [];

async function runScenario(name, { completedTurnFirst }) {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(`${name}: ${err.message}`));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");

  if (completedTurnFirst) {
    holdNextChat = false;
    await page.fill("#input", "First question");
    await page.press("#input", "Enter");
    await page.waitForFunction(() => !document.getElementById("send").disabled
      && document.querySelectorAll(".agents.worktimeline").length >= 1);
  }

  holdNextChat = true;
  await page.fill("#input", "Question to stop");
  await page.press("#input", "Enter");
  // Mid-run: the analysis stage is visibly running and Stop is offered.
  await page.waitForFunction(() => {
    const panels = document.querySelectorAll(".agents.worktimeline");
    const current = panels[panels.length - 1];
    return !document.getElementById("stop").hidden
      && current && current.querySelector(".wt-stage.running, .wt-sub.running");
  });
  await page.click("#stop");
  await page.waitForFunction(() => !document.getElementById("send").disabled);

  const state = await page.evaluate(() => {
    const panels = [...document.querySelectorAll(".agents.worktimeline")];
    const current = panels[panels.length - 1];
    return {
      panels: panels.length,
      runningInCurrent: current.querySelectorAll(".wt-stage.running, .wt-sub.running, .wt-stage.awaiting").length,
      runningAnywhere: document.querySelectorAll(".wt-stage.running, .wt-sub.running").length,
      spinnerVisible: !document.getElementById("thinking").hidden,
      stopVisible: !document.getElementById("stop").hidden,
      stoppedLabelInCurrent: current.textContent.includes("Run stopped by user"),
    };
  });
  const check = (ok, what) => { if (!ok) failures.push(`${name}: ${what} ${JSON.stringify(state)}`); };
  check(state.runningInCurrent === 0, "a stage of the CURRENT run is still running");
  check(state.runningAnywhere === 0, "a stage somewhere on the page is still running");
  check(!state.spinnerVisible, "the thinking spinner is still visible");
  check(!state.stopVisible, "the Stop button is still shown");
  check(state.stoppedLabelInCurrent, "the current run is not marked 'Run stopped by user'");
  console.log(`${name}:`, JSON.stringify(state));
  await context.close();
}

try {
  await runScenario("scenario-1-first-turn", { completedTurnFirst: false });
  await runScenario("scenario-2-after-a-completed-turn", { completedTurnFirst: true });
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: Stop leaves no running stage, no spinner, and marks the current run stopped.");
