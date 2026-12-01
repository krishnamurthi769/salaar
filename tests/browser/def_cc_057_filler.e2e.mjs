// Browser end-to-end test, DEF-CC-057 (owner-approved 2026-12-01, SIGN-44, CC_TONIGHT_SPEC.md E): a line made only of a
// confidence label ("This is a cited fact from the lease.") is not shown, on screen, in Copy, or after a reload. A real
// sentence that starts the same way stays. The saved answer and the checks are unchanged (page only, like DEF-CC-049).
//
// The answer is shaped like the demo's take 2 (2026-11-27), where each section ended with that line.
//   node tests/browser/def_cc_057_filler.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "c5c5c5c5-0570-0570-0570-057005700570";
const ANSWER = [
  "**Lock-in terms**",
  "- Both you and the landlord are bound for the first 8 months [3].",
  "- This is a cited fact from the lease.",
  "",
  "**Security deposit**",
  "- You must pay 6 months' rent upfront as a security deposit: ₹2,88,000 [1].",
  "- This is a cited fact from the lease.",
  "This is an estimate.",
  "**This is my reasoning.**",
  "",
  "This is a cited fact from the lease that the rent is ₹48,000 a month [1].",
  "Note: this is an estimate of the fit-out cost, not a quote.",
].join("\n");
const FILLER = /^\s*(?:[-*•]\s*)?(?:\*{1,2}|_)?this is (?:a|an|my) (?:cited fact|estimate|reasoning)(?: from the lease)?\.?(?:\*{1,2}|_)?\s*$/im;
const KEPT = ["Both you and the landlord are bound for the first 8 months [3].",
  "You must pay 6 months' rent upfront as a security deposit: ₹2,88,000 [1].",
  "This is a cited fact from the lease that the rent is ₹48,000 a month [1].",
  "Note: this is an estimate of the fit-out cost, not a quote."];

let messages = [];
let nextId = 1;
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const stored = (role, content) => ({ id: id(), role, content, seq: nextId, tokens_in: 0, tokens_out: 0, as_of: null,
  citations: [], claim_evidence: [], edited: false, attachments: [], created_at: "2026-12-01T10:00:00Z" });
function stream() {
  const userMsg = stored("user", "What does the lease say?");
  messages.push(userMsg, stored("assistant", ANSWER));
  return [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
    sse("question", { question_id: userMsg.id, edited: false }),
    sse("plan", { mode: "answer", tier: "fast", agents: [], reason: "x", provider: "sarvam", model: "sarvam-105b",
      is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    sse("token", { text: ANSWER, provisional: false }),
    sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
    sse("done", { status: "done", verified: true, execution_id: "e", citations: [],
      provenance: { evidence: 0, basis: "general knowledge", unreadable: [] } }),
  ].join("");
}
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end(stream());
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? (messages.length ? [{ id: CONV, title: "t" }] : [])
      : url.pathname === `/v1/conversations/${CONV}/agent-activity` ? []
      : url.pathname === `/v1/conversations/${CONV}` ? { id: CONV, title: "t", messages }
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
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };
function check(name, text) {
  expect(name, !FILLER.test(text), `a filler line is visible: ${JSON.stringify(text)}`);
  for (const k of KEPT) expect(name, text.includes(k), `"${k}" is missing: ${JSON.stringify(text)}`);
}
try {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    window.__copied = [];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (t) => { window.__copied.push(String(t)); } } });
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input", { timeout: 10000 });
  await page.fill("#input", "What does the lease say?");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(250);
  const text = () => page.$eval("#transcript article.msg.assistant .text", (el) => el.innerText);
  check("live", await text());
  await page.click("#transcript article.msg.assistant [data-copy]");
  await page.waitForTimeout(300);
  const copied = await page.evaluate(() => window.__copied);
  expect("copy", copied.length === 1, `Copy put ${copied.length} texts on the clipboard`);
  check("copy", copied[0] ?? "");
  expect("saved", messages[1]?.content === ANSWER, "precondition: the saved answer is unchanged");
  await page.reload();
  await page.waitForSelector("#transcript article.msg.assistant .text", { timeout: 10000 });
  await page.waitForTimeout(300);
  check("after a reload", await text());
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
console.log("PASS: lines made only of a confidence label are not shown; real sentences that start the same way are.");
