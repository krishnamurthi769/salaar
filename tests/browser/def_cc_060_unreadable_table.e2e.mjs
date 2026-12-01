// Browser end-to-end test, DEF-CC-060 (owner-approved 2026-12-01, SIGN-47, CC_TABLE_CHECK_SPEC.md T3): a plan held
// back only because a budget table could not be read says so in plain words. It does not say the figures "did not add
// up" (nothing was compared), and it shows no technical words ("JSON", rule names).
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model). The stream is
// shaped like the pipeline's (apps/pipeline/tests/test_def_cc_060_unreadable_table_reason.py).
//   node tests/browser/def_cc_060_unreadable_table.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "60606060-0600-0600-0600-060606060606";
const EXEC = "exec-060";
const PLAIN = "SALAAR held this answer back because a budget table in it could not be read, so its figures could not be checked.";
const STREAM = [
  sse("conversation", { conversation_id: CONV, title: "Plan", execution_id: EXEC }),
  sse("engine", { provider: "sarvam", model: "sarvam-105b", tier: "strong", roster: [], active: ["finance"], retrieval: true,
    capabilities: { agents: true, metering: true, verification: true, sources: 7 } }),
  sse("plan", { mode: "answer", tier: "strong", retrieval: true, agents: ["finance"], task_category: "BUSINESS_PLAN",
    reason: "test", provider: "sarvam", model: "sarvam-105b", served_provider: "sarvam", served_model: "sarvam-105b",
    is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 100, is_vision: false }),
  sse("verification", { stage: "critic_agent", verdict: "BLOCK", passed: false, findings_count: 1,
    violations: [{ rule_id: "MALFORMED_JSON_TABLE", description: "Malformed JSON visual table block detected in model output.",
      severity: "ERROR" }], summary: "Critic blocked response: 1 critical violation(s) detected.", execution_id: EXEC }),
  sse("verification", { stage: "answer", passed: false, status: "BLOCK", faithfulness: 1, checked: 6, unsupported_count: 0,
    execution_id: EXEC }),
  sse("warning", { code: "critic_blocked_deliverable", reason: "unreadable_table", reasons: ["unreadable_table"],
    message: PLAIN, execution_id: EXEC }),
  sse("usage", { tokens_in: 1, tokens_out: 1, tokens_agents: 0, total: 2, actual_cost_inr: 0.2, is_simulated: false }),
  sse("done", { status: "failed_verification", verified: false, execution_id: EXEC, agent_status: "done",
    provenance: { evidence: 3, basis: "documents", unreadable: [] }, citations: [], as_of: null, violations_count: 1 }),
];
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      STREAM.forEach((chunk) => res.write(chunk));
      return res.end();
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? []
      : url.pathname.startsWith("/v1/conversations/") ? { id: CONV, title: "Plan", messages: [] } : {};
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
try {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "Give me a 90 day plan for a food delivery startup with a 5 lakh budget");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled
    && document.querySelector("#transcript .invariant-blocked-card"), null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const seen = await page.evaluate(() => {
    const card = document.querySelector("#transcript .invariant-blocked-card");
    const panels = document.querySelectorAll(".agents.worktimeline");
    const p = panels[panels.length - 1];
    const stage = p?.querySelector('[data-stage="verification"] .wt-title')?.textContent ?? null;
    return { card: card?.innerText ?? "", stage };
  });
  expect("cause", seen.card.includes(PLAIN), `the card does not give the plain reason: ${seen.card}`);
  expect("not arithmetic", !/did not add up|contradict/i.test(seen.card), `the card says the figures did not add up: ${seen.card}`);
  expect("plain words", !/JSON|MALFORMED|\b[A-Z]{2,}_[A-Z_]{2,}\b/.test(seen.card), `technical words are visible: ${seen.card}`);
  expect("stage", seen.stage === "SALAAR's money check could not read a budget table", `the stage reads ${JSON.stringify(seen.stage)}`);
  await context.close();
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: a plan held back over an unreadable table says so plainly, with no technical words.");
