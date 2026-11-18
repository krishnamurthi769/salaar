// Browser end-to-end test, Command Centre item 3 option A (owner-approved 2026-11-18, SIGN-23): the timeline says
// that SALAAR's planner decided, in plain English, and never credits the Coordinator agent for it.
//
// Before (c1fec8f): "Coordinator's reason: Single, bounded question.", "Coordinator analysed and planned the work",
// "Coordinator selected the specialists" - the rule-based planner decides, not the Coordinator agent.
// The phrases are the list in apps/pipeline/tests/test_cc_item3_plan_reasons.py (ON_SCREEN); keep them in step.
//
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/cc_plan_reason.e2e.mjs            (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const sse = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const CONV = "d3d3d3d3-2222-3333-4444-555555555555";
const ON_SCREEN = [
  "This is one clear question, so a focused answer is enough.",
  "You asked for several things or gave a budget, so SALAAR prepared a fuller answer.",
  "You asked for one detail from your document, so SALAAR read it directly. No specialists were needed.",
  "You named these specialists.",
];

function run({ mode = "answer", reason, agents = ["retrieval"] }) {
  return [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e1" }),
    sse("plan", { mode, tier: "fast", agents, reason, task_category: "GENERAL_STRATEGY", provider: "sarvam",
      model: "sarvam-105b", is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    sse("token", { text: "An answer.", provisional: false }),
    sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e1" }),
    sse("done", { status: "done", verified: true, execution_id: "e1", provenance: { evidence: 0 } }),
  ].join("");
}

let stream = "";
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.write(stream);
      return res.end();
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? []
      : url.pathname.startsWith("/v1/conversations/") ? { id: CONV, title: "t", messages: [] } : {};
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
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

async function timeline(streamText) {
  stream = streamText;
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "A question");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled);
  await page.waitForTimeout(250);
  const seen = await page.evaluate(() => {
    const panels = document.querySelectorAll(".agents.worktimeline");
    const p = panels[panels.length - 1];
    const reason = p.querySelector('[data-role="reason"]');
    return { reason: reason && !reason.hidden ? reason.textContent : null,
             titles: [...p.querySelectorAll(".wt-title")].map((t) => t.textContent), text: p.innerText };
  });
  await context.close();
  return seen;
}

try {
  for (const phrase of ON_SCREEN) {
    const s = await timeline(run({ reason: phrase }));
    expect("reason line", s.reason === `SALAAR's planner: ${phrase}`, `reads ${JSON.stringify(s.reason)}`);
    expect("titles", s.titles.includes("SALAAR planned the work"), `titles ${JSON.stringify(s.titles)}`);
    expect("titles", s.titles.includes("SALAAR chose the specialists"), `titles ${JSON.stringify(s.titles)}`);
    expect("no Coordinator", !/coordinator/i.test(s.text), `the timeline credits the Coordinator: ${JSON.stringify(s.text)}`);
  }
  for (const mode of ["greet", "clarify"]) {
    const s = await timeline(run({ mode, reason: "Intent is missing details the plan depends on." }));
    expect(`${mode} plan`, s.reason === null, `shows a reason line: ${JSON.stringify(s.reason)}`);
    expect(`${mode} plan`, !s.text.includes("Intent is missing"), "shows the internal reason");
  }
  {
    const s = await timeline(run({ reason: ON_SCREEN[2], agents: [] }));
    expect("lookup", !s.titles.includes("SALAAR chose the specialists"), "says specialists were chosen for a lookup");
  }
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: the timeline names SALAAR's planner, in plain English, and never the Coordinator for its decision.");
