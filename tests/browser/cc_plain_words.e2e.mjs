// Browser end-to-end test, PLAIN-WORDS-01 (owner-approved 2026-11-19, SIGN-31; CC_PLAIN_WORDS_SPEC.md): a founder never
// reads SALAAR's machinery. The checker's codes have plain names (and every code the checkers can emit has one); the
// block card, timeline, status line, model tag and agent rail use plain words; the system strip is not shown.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API.
//   node tests/browser/cc_plain_words.e2e.mjs                  (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const ROOT = fileURLToPath(new URL("../../", import.meta.url));
const FRONTEND = join(ROOT, "frontend/");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const sse = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const CONV = "b1b1b1b1-0000-4000-8000-000000000001";
const FORBIDDEN = [/\b[A-Z]{2,}_[A-Z_]{2,}\b/, /invariant/i, /verification gate/i, /FAIL-CLOSED/, /multi step/i,
  /document qa/i, /orchestration/i, /executable/i, /\bretrieval\b/i, /Classified as/i, /plan · /];
const failures = [];
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

// 1. Every code the money checks can emit has a plain name in the page's code.
const checker = await readFile(join(ROOT, "apps/ops/financial_invariants.py"), "utf-8");
const codes = [...new Set([...checker.matchAll(/rule_id="([A-Z_]+)"/g)].map((m) => m[1]))];
const chat = await readFile(join(FRONTEND, "assets/chat.js"), "utf-8");
const named = new Set([...chat.matchAll(/^\s+([A-Z_]+): "/gm)].map((m) => m[1]));
expect("every code named", codes.length >= 20 && codes.every((c) => named.has(c)),
  `codes with no plain name: ${JSON.stringify(codes.filter((c) => !named.has(c)))} (of ${codes.length})`);

const PLAN = sse("plan", { mode: "answer", tier: "strong", agents: ["retrieval", "analysis"], task_category: "MULTI_STEP_MISSION",
  reason: "You asked for several things or gave a budget, so SALAAR prepared a fuller answer.",
  provider: "sarvam", model: "sarvam-105b", is_simulated: false, estimated_cost_inr: 0.11, estimated_tokens: 1 });
const STEPS = sse("step", { node: "retrieval", status: "done", tools: [{ tool: "market_sizing", status: "ok", ms: 120 }] })
  + sse("step", { node: "analysis", status: "done", tools: [{ tool: "competitor_positioning", status: "ok", ms: 80 }] });
const STREAMS = {
  money: [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }), PLAN, STEPS,
    sse("verification", { stage: "answer", passed: false, status: "BLOCK", execution_id: "e", violations: [
      { rule_id: "UNALLOCATED_BUDGET_GAP", description: "Sum of budget allocations (₹190,000.00) leaves ₹310,000.00 unallocated from total budget (₹500,000.00).", severity: "ERROR" },
      { rule_id: "SOME_FUTURE_CHECK", description: "A new check said something.", severity: "ERROR" }] }),
    sse("warning", { code: "critic_blocked_deliverable", reasons: ["mathematical_contradiction"], execution_id: "e",
      message: "SALAAR blocked this answer because 2 financial check(s) failed: the figures contradict each other." }),
    sse("done", { status: "failed_verification", verified: false, execution_id: "e" }),
  ].join(""),
  delivered: [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }), PLAN, STEPS,
    sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
    sse("token", { text: "Start with one zone and interview ten customers this week.", provisional: false, verified: true, execution_id: "e" }),
    sse("usage", { actual_cost_inr: 0.1245, model: "sarvam-105b", served_providers: ["sarvam"] }),
    sse("done", { status: "done", verified: true, execution_id: "e", provenance: { evidence: 0 } }),
  ].join(""),
};
let stream = "";
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end(stream);
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/engine" ? { tiers: { fast: { provider: "sarvam" }, strong: { model: "sarvam-105b" } },
        capabilities: { retrieval: true, agents: true, verification: true, metering: true, live_sources: 0 } }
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
const pageErrors = [];

async function run(kind) {
  stream = STREAMS[kind];
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const seen = await page.evaluate(() => ({
    text: document.body.innerText,
    card: document.querySelector(".invariant-blocked-card")?.innerText ?? "",
    status: document.getElementById("status")?.textContent ?? "",
    header: [...document.querySelectorAll(".agents.worktimeline")].at(-1)?.querySelector('[data-role="summary"]')?.textContent ?? "",
    pill: document.querySelector(".msg-execution-pill")?.textContent ?? "",
    strip: !!document.getElementById("engine-strip"),
  }));
  await context.close();
  return seen;
}

try {
  const money = await run("money");
  for (const bad of FORBIDDEN) {
    const hit = money.text.match(bad);
    expect("blocked answer: no machinery words", !hit, `"${hit?.[0]}" is on screen`);
  }
  expect("card title", money.card.includes("SALAAR held back this answer") && money.card.includes("Not sent"), JSON.stringify(money.card.slice(0, 120)));
  expect("card names", money.card.includes("Part of your budget isn't assigned:") && money.card.includes("A figure that doesn't add up:"),
    JSON.stringify(money.card));
  expect("checker's numbers kept", money.card.includes("₹310,000.00 unallocated"), "the checker's sentence was lost");
  expect("card heading", money.card.includes("What did not add up:"), JSON.stringify(money.card));
  expect("status", money.status === "Held back by SALAAR's checks", `status reads ${JSON.stringify(money.status)}`);
  expect("timeline", money.text.includes("SALAAR's money check held back the answer") && money.text.includes("Held back"),
    "the timeline's block titles are not the plain ones");
  expect("strip hidden", !money.strip, "the system strip is on the page");

  const done = await run("delivered");
  for (const bad of FORBIDDEN) {
    const hit = done.text.match(bad);
    expect("delivered answer: no machinery words", !hit, `"${hit?.[0]}" is on screen`);
  }
  expect("header", done.header === "Research, Finance", `header reads ${JSON.stringify(done.header)}`);
  expect("tools", done.text.includes("market sizing") && done.text.includes("competitor positioning") && !/\d+ms/.test(done.text),
    "tool chips are not in plain words");
  expect("model tag", /^Sarvam\s·\s₹0\.12$/.test(done.pill.trim()), `model tag reads ${JSON.stringify(done.pill)}`);
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: plain names for every check, plain words on the card, timeline, status and tag; no system strip.");
