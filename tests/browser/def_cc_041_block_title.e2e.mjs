// Browser end-to-end test, DEF-CC-041 Part C (owner-approved 2026-11-17): the timeline names the real blocker.
//
// In the recording of 17 Nov the critic PASSED, but the answer-stage check blocked a made-up money figure. The
// timeline still said "Critic blocked the result". The real causes already arrive on the wire (DEF-CC-030: the
// `critic_blocked_deliverable` warning carries `reasons`). Display only: no verdict changes.
//
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/def_cc_041_block_title.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "41414141-2222-3333-4444-555555555555";
const EXEC = "exec-041";

// One blocked run. `criticPassed` and `reasons` vary per scenario.
function blockedRun({ criticPassed, reasons }) {
  return [
    sse("conversation", { conversation_id: CONV, title: "Block title test", execution_id: EXEC }),
    sse("engine", { provider: "sarvam", model: "sarvam-105b", tier: "strong", roster: [], active: ["retrieval"],
      retrieval: true, capabilities: { agents: true, metering: true, verification: true, sources: 7 } }),
    sse("plan", { mode: "answer", tier: "strong", retrieval: true, agents: ["retrieval"], reason: "test",
      provider: "sarvam", model: "sarvam-105b", served_provider: "sarvam", served_model: "sarvam-105b",
      is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 100, is_vision: false }),
    sse("step", { node: "context", status: "done", tokens: 0, tools: [] }),
    sse("step", { node: "retrieval", status: "running", tokens: 0, tools: [] }),
    sse("step", { node: "retrieval", status: "done", tokens: 10, tools: [] }),
    sse("step", { node: "critic", status: "done", tokens: 10, tools: [] }),
    sse("verification", { stage: "critic_agent", verdict: criticPassed ? "PASS" : "FAIL", passed: criticPassed,
      findings_count: criticPassed ? 0 : 1, findings: [], violations: [], summary: "test", execution_id: EXEC }),
    sse("verification", { stage: "answer", passed: false, status: "BLOCK", faithfulness: 0.36, checked: 11,
      unsupported_count: 7, execution_id: EXEC, violations: [], findings: [], summary: "test" }),
    sse("warning", { code: "critic_blocked_deliverable", reason: reasons[0], reasons, execution_id: EXEC,
      message: "SALAAR blocked this answer.", violations: [] }),
    sse("usage", { tokens_in: 1, tokens_out: 1, tokens_agents: 1, total: 3, actual_cost_inr: 0, is_simulated: false }),
    sse("done", { status: "failed_verification", verified: false, execution_id: EXEC, agent_status: "done",
      provenance: { evidence: 2, basis: "documents" }, citations: [], as_of: null }),
  ];
}

let current = [];
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      current.forEach((chunk) => res.write(chunk));
      return res.end();
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? []
      : url.pathname.startsWith("/v1/conversations/") ? { id: CONV, title: "Block title test", messages: [] }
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

async function scenario(name, run, expectTitle) {
  current = blockedRun(run);
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(`${name}: ${err.message}`));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "What's my monthly rent?");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled
    && document.querySelector('.agents.worktimeline [data-stage="verification"]'));
  await page.waitForTimeout(300);
  const title = await page.evaluate(() => {
    const panels = document.querySelectorAll(".agents.worktimeline");
    const stage = panels[panels.length - 1].querySelector('[data-stage="verification"] .wt-title');
    return stage ? stage.textContent : null;
  });
  if (title !== expectTitle) failures.push(`${name}: expected "${expectTitle}", got "${title}"`);
  console.log(`${name}: ${JSON.stringify(title)}`);
  await context.close();
}

try {
  // The recording's case: the critic passed; the answer check held back a money figure (and unsupported claims).
  await scenario("money-held-back", { criticPassed: true, reasons: ["unsourced_money", "unsupported_claims"] },
    "SALAAR's checker held back a figure it could not find in your documents");
  await scenario("claims-unsupported", { criticPassed: true, reasons: ["unsupported_claims"] },
    "SALAAR's checker found claims your documents do not support");
  // Only when the critic itself failed does the timeline still say so.
  await scenario("critic-failed", { criticPassed: false, reasons: ["invariant_violation"] },
    "The Critic held back the answer");   // PLAIN-WORDS-01 (SIGN-31)
  await scenario("financial-contradiction", { criticPassed: false, reasons: ["mathematical_contradiction"] },
    "SALAAR's money check held back the answer");
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: the timeline names the stage that actually blocked.");
