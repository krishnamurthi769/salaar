// Browser end-to-end test, DEF-CC-030 reopened (owner-approved 2026-11-18, SIGN-22): the block card states the real
// cause first, never a cause the checker did not find, and never shows the internal Execution ID.
//
// Before (6fa76ee): a block for unsupported claims read "Deliverable Blocked — Verification Invariant Violation",
// "…critical policy, geographic, or statutory invariant violations", "Critical invariants were violated.", then
// "Execution ID: …"; the true cause sat below the card in grey.
//
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/def_cc_030b_block_card.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "c0c0c0c0-2222-3333-4444-555555555555";
const EXEC = "9f3c2a77e1b04d6f8a5b1c2d3e4f5a6b";
const UNSUPPORTED = "SALAAR blocked this answer because 3 of its 3 checked claims are not supported by the sources it was given.";
const FINANCIAL = "SALAAR blocked this answer because 1 financial check(s) failed: the figures contradict each other.";

function blocked({ violations = [], reasons, message }) {
  return [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: EXEC }),
    sse("plan", { mode: "answer", tier: "strong", agents: [], reason: "test", provider: "sarvam", model: "sarvam-105b",
      is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    sse("verification", { stage: "critic_agent", verdict: reasons.includes("mathematical_contradiction") ? "BLOCK" : "PASS",
      passed: !reasons.includes("mathematical_contradiction"), findings: [], violations: [], execution_id: EXEC }),
    sse("verification", { stage: "answer", passed: false, status: "BLOCK", violations, findings: [], execution_id: EXEC }),
    sse("warning", { code: "critic_blocked_deliverable", reason: reasons[0], reasons, message, execution_id: EXEC,
      violations }),
    sse("done", { status: "failed_verification", verified: false, execution_id: EXEC }),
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

async function card(streamText) {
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
  await page.fill("#input", "Analyse the risks in this lease");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled);
  await page.waitForTimeout(300);
  const seen = await page.evaluate(() => {
    const answers = document.querySelectorAll("article.msg.assistant");
    const a = answers[answers.length - 1];
    const c = a.querySelector(".invariant-blocked-card");
    const ps = c ? [...c.querySelectorAll("p")].map((p) => p.innerText.trim()).filter(Boolean) : [];
    return { card: c ? c.innerText : "", firstSentence: ps[0] ?? "", article: a.innerText,
             page: document.body.innerText, dataExec: a.dataset.executionId ?? "" };
  });
  await context.close();
  return seen;
}

const count = (hay, needle) => hay.split(needle).length - 1;

try {
  // 1. Unsupported claims: the cause first, once; nothing about invariants, policy, geography or statute; no ID.
  {
    const s = await card(blocked({ reasons: ["unsupported_claims"], message: UNSUPPORTED }));
    console.log(`unsupported claims card: ${JSON.stringify(s.card)}`);
    // PLAIN-WORDS-01 (SIGN-31): every block card has one plain title; the cause sentence says which kind it was.
    expect("unsupported", s.card.includes("SALAAR held back this answer"), "title is not 'SALAAR held back this answer'");
    expect("unsupported", s.firstSentence === UNSUPPORTED, `first sentence is ${JSON.stringify(s.firstSentence)}`);
    for (const word of ["invariant", "policy", "statutory", "geographic"]) {
      expect("unsupported", !new RegExp(word, "i").test(s.card), `the card says "${word}"`);
    }
    expect("unsupported", count(s.article, UNSUPPORTED) === 1, `the cause appears ${count(s.article, UNSUPPORTED)} times`);
    expect("unsupported", !s.page.includes("Execution ID") && !s.page.includes(EXEC), "the Execution ID is on screen");
    expect("unsupported", s.dataExec === EXEC, "the execution id is no longer kept on the element for support");
  }

  // 2. A financial contradiction: the financial title, the cause first, the findings listed.
  {
    const s = await card(blocked({ reasons: ["mathematical_contradiction"], message: FINANCIAL,
      violations: [{ rule_id: "BUDGET_TOTAL_MISMATCH", severity: "ERROR", description: "Allocations do not add up to the budget." }] }));
    console.log(`financial card: ${JSON.stringify(s.card)}`);
    expect("financial", s.card.includes("SALAAR held back this answer"), "title is not 'SALAAR held back this answer'");
    expect("financial", s.firstSentence === FINANCIAL, `first sentence is ${JSON.stringify(s.firstSentence)}`);
    // PLAIN-WORDS-01: a money finding is listed under "What did not add up:" with a plain name, never its code.
    expect("financial", s.card.includes("What did not add up:") && s.card.includes("A figure that doesn't add up:")
      && s.card.includes("Allocations do not add up to the budget.") && !s.card.includes("BUDGET_TOTAL_MISMATCH"),
      "the checker's finding is not listed in plain words");
    expect("financial", !s.page.includes("Execution ID"), "the Execution ID is on screen");
  }

  // 2b. Financial by the recorded cause alone (no findings in the frame): still the financial title.
  {
    const s = await card(blocked({ reasons: ["mathematical_contradiction"], message: FINANCIAL }));
    expect("financial by cause", s.card.includes("SALAAR held back this answer") && s.firstSentence === FINANCIAL,
      `title reads ${JSON.stringify(s.card.split("\n")[0])}`);
  }

  // 3. Unsupported claims with a finding that has no rule id: never labelled "INVARIANT".
  {
    const s = await card(blocked({ reasons: ["unsupported_claims"], message: UNSUPPORTED,
      violations: [{ severity: "WARNING", description: "No budget section was found." }] }));
    for (const word of ["invariant", "policy", "statutory"]) {
      expect("finding without a rule id", !new RegExp(word, "i").test(s.card), `the card says "${word}"`);
    }
    expect("finding without a rule id", s.card.includes("No budget section was found."), "the finding is not listed");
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
console.log("PASS: the block card states the real cause first, nothing the checker did not find, and no Execution ID.");
