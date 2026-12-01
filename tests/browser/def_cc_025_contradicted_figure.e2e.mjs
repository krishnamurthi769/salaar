// Browser end-to-end test, DEF-CC-025 (SIGN-49, CC_OPEN_LIST_2026-12-01.md): an answer held back because a figure
// in it differs from what the founder's documents state for the same thing says so in plain words, with no answer
// text, no counts of internal checks and no technical words.
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model). The stream is
// shaped like the pipeline's (apps/guardrails/tests/test_def_cc_025_contradicted_figures.py).
//   node tests/browser/def_cc_025_contradicted_figure.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "25252525-0250-0250-0250-025025025025";
const EXEC = "exec-025";
const PLAIN = "SALAAR blocked this answer because 1 figure(s) in it differ from what your documents state for the same thing.";
const STREAM = [
  sse("conversation", { conversation_id: CONV, title: "Plan", execution_id: EXEC }),
  sse("engine", { provider: "sarvam", model: "sarvam-105b", tier: "strong", roster: [], active: ["finance"], retrieval: true,
    capabilities: { agents: true, metering: true, verification: true, sources: 7 } }),
  sse("plan", { mode: "answer", tier: "strong", retrieval: true, agents: ["finance"], task_category: "DOCUMENT_QA",
    reason: "test", provider: "sarvam", model: "sarvam-105b", served_provider: "sarvam", served_model: "sarvam-105b",
    is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 100, is_vision: false }),
  sse("verification", { stage: "answer", passed: false, status: "BLOCK", faithfulness: 1, checked: 1, unsupported_count: 0,
    unsupported: [], unsourced_money: [], unsourced_money_count: 0, contradicted_count: 1,
    notes: ["1 sentence(s) state a money figure that the sources give for something else."], execution_id: EXEC }),
  sse("warning", { code: "critic_blocked_deliverable", reason: "contradicted_figure", reasons: ["contradicted_figure"],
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
  await page.fill("#input", "What is my monthly rent?");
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
  expect("no answer text", !/96,000/.test(seen.card), `the held-back answer's figure is visible: ${seen.card}`);
  expect("plain words", !/JSON|MALFORMED|\b[A-Z]{2,}_[A-Z_]{2,}\b/.test(seen.card), `technical words are visible: ${seen.card}`);
  expect("stage", seen.stage === "SALAAR's checker found a figure that differs from your documents", `the stage reads ${JSON.stringify(seen.stage)}`);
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
console.log("PASS: an answer with a figure that differs from the documents is held back with that reason, in plain words.");
