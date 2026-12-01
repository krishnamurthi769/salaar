// Browser end-to-end test, DEF-CC-043 (owner-approved 2026-12-01, SIGN-46, CC_FINISH_SPEC.md item 1): while SALAAR
// writes an answer again because its figures failed the checks, the founder reads it in plain words, then the fixed
// answer. The stream is shaped like the pipeline's (apps/pipeline/tests/test_def_cc_043_retry.py).
//   node tests/browser/cc_retry_line.e2e.mjs            (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const sse = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}`;
const CONV = "c5c5c5c5-0431-0431-0431-043104310431";
const FIXING = "SALAAR is fixing figures that didn't add up…";
const ANSWER = "**What the lease says**\n- The monthly rent for the shop is Rs 18,000, due on the 5th [1].\n\n**What to plan for**\n- Set your marketing budget once you know your monthly costs.";
const STEPS = [
  sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
  sse("plan", { mode: "answer", tier: "fast", agents: [], reason: "x", provider: "sarvam", model: "sarvam-105b",
    is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
  sse("lifecycle", { stage: "GENERATION", status: "running", step: "writing", words: 40, message: "Writing your answer — about 40 words so far." }),
  sse("lifecycle", { stage: "VERIFICATION", status: "running", step: "checking", message: "Checking the answer against your sources." }),
  sse("lifecycle", { stage: "VERIFICATION", status: "running", step: "fixing", message: FIXING }),
  sse("lifecycle", { stage: "VERIFICATION", status: "running", step: "fixing", message: FIXING }),
  sse("lifecycle", { stage: "VERIFICATION", status: "running", step: "checking", message: "Checking the answer again." }),
  sse("lifecycle", { stage: "VERIFICATION", status: "completed", step: "checked", claims: 2, message: "Checked 2 claims against your sources." }),
  sse("verification", { stage: "answer", passed: true, status: "PASS_WITH_DISCLOSURES", execution_id: "e" }),
  sse("token", { text: ANSWER, provisional: false, verified: true }),
  sse("done", { status: "done", verified: true, execution_id: "e", retried: true, citations: [],
    provenance: { evidence: 1, basis: "documents", unreadable: [] } }),
];
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      for (const block of STEPS) { res.write(block + "\n\n"); await new Promise((r) => setTimeout(r, 60)); }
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
try {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    window.__status = [];
    document.addEventListener("DOMContentLoaded", () => {
      const el = document.getElementById("status");
      if (el) new MutationObserver(() => { const t = el.textContent.trim(); if (t) window.__status.push(t); })
        .observe(el, { childList: true, characterData: true, subtree: true });
    });
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input", { timeout: 10000 });
  await page.fill("#input", "What does this lease mean for my first month?");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const seen = await page.evaluate(() => ({
    status: window.__status,
    text: document.querySelector("#transcript article.msg.assistant")?.innerText ?? "",
  }));
  const at = (s) => seen.status.indexOf(s);
  expect("progress", at(FIXING) >= 0, `the status line never said it was fixing: ${JSON.stringify(seen.status)}`);
  expect("progress", at("Checking the answer again.") > at(FIXING),
    `"Checking the answer again." did not follow: ${JSON.stringify(seen.status)}`);
  expect("answer", seen.text.includes("Set your marketing budget once you know your monthly costs."), "the fixed answer is missing");
  expect("plain words", !/\bfixing\b|\bretried\b|\b[A-Z]{2,}_[A-Z_]{2,}\b/.test(seen.text), `internal words are visible: ${seen.text}`);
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
console.log("PASS: the founder reads that SALAAR is fixing figures that didn't add up, then the fixed answer.");
