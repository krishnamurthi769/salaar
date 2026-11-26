// Browser end-to-end test, DEF-CC-053 (owner-approved 2026-11-26, SIGN-40, CC_INSTRUCTION_ECHO_SPEC.md E1): when an
// answer is held back because it repeated SALAAR's own instructions, the founder reads that, in plain words.
//
// The stream is shaped like the pipeline's for the 6 Nov leak: the money check also failed on the copied text, so the
// warning carries both reasons, the copy first. Before the fix (HEAD fa0c025) the work timeline said "SALAAR's money
// check held back the answer" and the card listed the money check's findings, which were about the copy.
// The sentence below must match apps/pipeline/pipeline.py _block_causes exactly:
// apps/pipeline/tests/test_def_cc_053_instruction_echo.py fails if it does not.
// Runs the REAL index.html + chat.js in headless Chromium against a stub API.
//   node tests/browser/def_cc_053_echo_card.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "c5c5c5c5-5353-5353-5353-535353535353";
export const ECHO_SENTENCE = "SALAAR blocked this answer because it repeated SALAAR's own working instructions instead of answering. Ask again.";
const MONEY_SENTENCE = "SALAAR blocked this answer because 1 financial check(s) failed: the figures contradict each other.";
// PLAIN-WORDS-01 (as tests/browser/cc_plain_words.e2e.mjs), plus the instruction text a copy would carry.
const FORBIDDEN = [/\b[A-Z]{2,}_[A-Z_]{2,}\b/, /invariant/i, /verification gate/i, /FAIL-CLOSED/, /orchestration/i,
  /--- [A-Z]/, /one-sentence answer in plain words/i, /instructions_echoed/];

const STREAM = [
  sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
  sse("plan", { mode: "answer", tier: "strong", agents: ["analysis"], reason: "You gave a budget.", provider: "sarvam",
    model: "sarvam-105b", is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
  sse("step", { node: "analysis", status: "done", tokens: 10, tools: [] }),
  sse("verification", { stage: "critic_agent", verdict: "BLOCK", passed: false, findings_count: 1,
    violations: [{ rule_id: "MALFORMED_JSON_TABLE", severity: "ERROR", description: "A table in the answer could not be read." }] }),
  sse("verification", { stage: "answer", passed: false, status: "BLOCK", execution_id: "e", violations: [] }),
  sse("warning", { code: "critic_blocked_deliverable", reasons: ["instructions_echoed", "mathematical_contradiction"],
    message: `${ECHO_SENTENCE} ${MONEY_SENTENCE}`, retryable: false }),
  sse("done", { status: "failed_verification", verified: false, execution_id: "e",
    provenance: { evidence: 0, basis: "general knowledge", unreadable: [] } }),
].join("");

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end(STREAM);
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

const failures = [];
const pageErrors = [];
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch(
    process.env.SALAAR_E2E_CHROMIUM ? { executablePath: process.env.SALAAR_E2E_CHROMIUM } : {});
  try {
    const context = await browser.newContext();
    await context.addInitScript(() => {
      window.SALAAR_CONFIG = { apiBase: "", demo: false };
      sessionStorage.setItem("salaar.access", "test-token");
    });
    const page = await context.newPage();
    page.on("pageerror", (err) => pageErrors.push(err.message));
    await page.goto(`${origin}/index.html`);
    await page.waitForSelector("#input", { timeout: 10000 });
    await page.fill("#input", "I want to start a tea stall in Nizamabad with a budget of Rs 90,000. Give me a 90-day plan.");
    await page.press("#input", "Enter");
    await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
    await page.waitForTimeout(300);
    const seen = await page.evaluate(() => {
      const a = [...document.querySelectorAll("#transcript article.msg.assistant")].pop();
      const card = a?.querySelector(".invariant-blocked-card");
      const stage = document.querySelector('#transcript [data-stage="verification"]');
      return {
        card: Boolean(card),
        cause: card?.querySelector('[data-role="cause"]')?.textContent.trim() ?? "",
        findings: card ? card.querySelectorAll("li").length : -1,
        cardText: card?.innerText ?? "",
        stage: stage?.innerText ?? "",
        page: document.querySelector("#transcript")?.innerText ?? "",
      };
    });
    expect("card", seen.card, "no held-back card");
    expect("card", seen.cause.startsWith(ECHO_SENTENCE), `the card's reason reads ${JSON.stringify(seen.cause)}`);
    expect("card", seen.findings === 0, `the card lists ${seen.findings} findings about the copy`);
    expect("card", !/What did not add up/.test(seen.cardText), "the card calls it a money problem");
    expect("timeline", /SALAAR's checks held back the answer/.test(seen.stage), `the stage reads ${JSON.stringify(seen.stage)}`);
    expect("timeline", /repeated SALAAR's own instructions/.test(seen.stage), `the stage reads ${JSON.stringify(seen.stage)}`);
    expect("timeline", !/money check/i.test(seen.stage), `the stage blames the money check: ${JSON.stringify(seen.stage)}`);
    for (const pattern of FORBIDDEN) expect("plain words", !pattern.test(seen.page), `the page shows ${pattern}`);
    console.log(`card: ${JSON.stringify(seen.cause.slice(0, 120))}\n  stage: ${JSON.stringify(seen.stage.slice(0, 160))}`);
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
  console.log("PASS: an answer held back for repeating SALAAR's instructions says so, in plain words.");
}
