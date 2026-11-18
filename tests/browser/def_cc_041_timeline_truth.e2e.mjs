// Browser end-to-end test, DEF-CC-041 Part D (owner-approved 2026-11-17): the timeline shows only what ran.
//
// A narrow document lookup runs no specialists (Part B), yet a passing answer's timeline said "Specialists did the
// work". The critic check (CriticAgent.evaluate, stage "critic_agent") does run whenever the question has business
// context, so "Critic verified the work" is true then, and only then. Display only: no verdict changes.
//
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/def_cc_041_timeline_truth.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "41d41d41-2222-3333-4444-555555555555";
const EXEC = "exec-041d";

const head = (agents) => [
  sse("conversation", { conversation_id: CONV, title: "Timeline truth", execution_id: EXEC }),
  sse("engine", { provider: "sarvam", model: "sarvam-105b", tier: "strong", roster: [], active: agents, retrieval: true,
    capabilities: { agents: true, metering: true, verification: true, sources: 7 } }),
  sse("plan", { mode: "answer", tier: "strong", retrieval: true, agents, task_category: "DOCUMENT_QA",
    reason: agents.length ? "test" : "A narrow question about an attached document: answered from the document, no specialists.",
    provider: "sarvam", model: "sarvam-105b", served_provider: "sarvam", served_model: "sarvam-105b",
    is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 100, is_vision: false }),
];
const critic = (passed = true) => sse("verification", { stage: "critic_agent", verdict: passed ? "PASS" : "FAIL", passed,
  findings_count: 0, findings: [], violations: [], summary: "checks passed", execution_id: EXEC });
const answerPass = sse("verification", { stage: "answer", passed: true, status: "PASS", verdict: "PASS", faithfulness: 1,
  checked: 4, unsupported_count: 0, execution_id: EXEC, violations: [], findings: [] });
const answerBlock = sse("verification", { stage: "answer", passed: false, status: "BLOCK", faithfulness: 0.36, checked: 11,
  unsupported_count: 7, execution_id: EXEC, violations: [], findings: [] });
const tail = (status, agentStatus) => [
  ...(status === "done" ? [sse("token", { text: "Your monthly rent is Rs 18,000.", provisional: false, verified: true, execution_id: EXEC })] : []),
  sse("usage", { tokens_in: 1, tokens_out: 1, tokens_agents: 0, total: 2, actual_cost_inr: 0.06, is_simulated: false }),
  sse("done", { status, verified: status === "done", execution_id: EXEC, agent_status: agentStatus,
    provenance: { evidence: 5, basis: "documents" }, citations: [], as_of: null }),
];
const RUNS = {
  lookupWithCritic: [...head([]), critic(true), answerPass, ...tail("done", "skipped")],
  lookupNoCritic: [...head([]), answerPass, ...tail("done", "skipped")],
  agentRun: [...head(["retrieval"]), sse("step", { node: "context", status: "done", tokens: 0, tools: [] }),
    sse("step", { node: "retrieval", status: "running", tokens: 0, tools: [] }), sse("step", { node: "retrieval", status: "done", tokens: 10, tools: [] }),
    sse("step", { node: "critic", status: "done", tokens: 10, tools: [] }), critic(true), answerPass, ...tail("done", "done")],
  lookupBlocked: [...head([]), critic(true), answerBlock,
    sse("warning", { code: "critic_blocked_deliverable", reason: "unsourced_money", reasons: ["unsourced_money", "unsupported_claims"],
      execution_id: EXEC, message: "SALAAR blocked this answer.", violations: [] }), ...tail("failed_verification", "skipped")],
};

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
      : url.pathname.startsWith("/v1/conversations/") ? { id: CONV, title: "Timeline truth", messages: [] }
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

async function stages(name, run) {
  current = RUNS[run];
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
    && document.querySelector('.agents.worktimeline [data-stage="delivered"], .agents.worktimeline [data-stage="verification"]'));
  await page.waitForTimeout(300);
  const out = await page.evaluate(() => {
    const panels = document.querySelectorAll(".agents.worktimeline");
    const p = panels[panels.length - 1];
    const get = (k) => { const li = p.querySelector(`[data-stage="${k}"]`); return li ? { title: li.querySelector(".wt-title").textContent, state: li.dataset.state } : null; };
    return { specialists: get("specialists"), verification: get("verification"), text: p.textContent };
  });
  await context.close();
  console.log(`${name}: ${JSON.stringify({ specialists: out.specialists, verification: out.verification })}`);
  return out;
}
const check = (name, ok, what, got) => { if (!ok) failures.push(`${name}: ${what} (got ${JSON.stringify(got)})`); };

try {
  let o = await stages("lookup-with-critic", "lookupWithCritic");
  check("lookup-with-critic", !o.text.includes("Specialists did the work"), "must not say specialists did the work", o.specialists);
  check("lookup-with-critic", o.specialists?.title === "No specialists needed" && o.specialists?.state === "skipped", "specialists stage skipped", o.specialists);
  check("lookup-with-critic", o.verification?.title === "Critic verified the work", "the critic did report", o.verification);

  o = await stages("lookup-no-critic", "lookupNoCritic");
  check("lookup-no-critic", !o.text.includes("Specialists did the work"), "must not say specialists did the work", o.specialists);
  check("lookup-no-critic", o.verification?.title === "SALAAR's checker verified the answer", "no critic report: name the checker", o.verification);

  o = await stages("agent-run", "agentRun");
  check("agent-run", o.specialists?.title === "Specialists did the work" && o.specialists?.state === "completed", "specialists did run", o.specialists);
  check("agent-run", o.verification?.title === "Critic verified the work", "the critic did run", o.verification);

  o = await stages("lookup-blocked", "lookupBlocked");
  check("lookup-blocked", !o.text.includes("Specialists did the work"), "must not say specialists did the work", o.specialists);
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: the timeline names only the specialists and checks that actually ran.");
