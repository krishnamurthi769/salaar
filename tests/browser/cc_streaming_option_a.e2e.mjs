// Browser end-to-end test, Command Centre item 4 option A (owner-approved 2026-11-19, SIGN-24/25/27): while SALAAR
// writes, the founder reads honest progress and never a word of the answer; then the real number of claims checked;
// then the whole verified answer at once. After about 8 seconds without an answer, an honest message. Stop reads
// "Stopped by you". Assertions are on the words on screen, sampled while the stream is still open.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that sends its events over time.
//   node tests/browser/cc_streaming_option_a.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "a0a0a0a0-2222-3333-4444-555555555555";
const ANSWER = "Validate demand with ten hostel students this week, then price the tiffin at what they will pay.";
const SLOW = "This one is taking longer than usual. SALAAR is still writing and checking it; nothing is shown until it has been checked.";
const writing = (w) => sse("lifecycle", { stage: "GENERATION", status: "running", step: "writing", words: w,
  message: `Writing your answer — about ${w} words so far.` });

/** [delay ms, chunk] pairs; `hold` keeps the stream open without finishing (for Stop). */
function script({ slow = false, hold = false } = {}) {
  const head = [[0, sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e1" })],
    [50, sse("plan", { mode: "answer", tier: "fast", agents: [], reason: "This is one clear question, so a focused answer is enough.",
      provider: "sarvam", model: "sarvam-105b", is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 })],
    [300, writing(6)], [500, writing(11)], [500, writing(17)]];
  if (hold) return head.concat([[500, writing(22)], [500, writing(30)], [60000, ""]]);
  const tail = [[slow ? 8500 : 300, sse("lifecycle", { stage: "VERIFICATION", status: "running", step: "checking",
      message: "Checking the answer against your sources." })],
    [100, sse("lifecycle", { stage: "VERIFICATION", status: "completed", step: "checked", claims: 3,
      message: "Checked 3 claims against your sources." })],
    [50, sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e1" })],
    [50, sse("token", { text: ANSWER, provisional: false, verified: true, execution_id: "e1" })],
    [50, sse("done", { status: "done", verified: true, execution_id: "e1", provenance: { evidence: 0 },
      timing: { first_progress_ms: 350, generation_ms: 1300, checking_ms: 12, total_ms: 1700 } })]];
  return head.concat(tail);
}

let current = [];
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      let closed = false;
      req.on("close", () => { closed = true; });
      for (const [delay, chunk] of current) {
        await new Promise((r) => setTimeout(r, delay));
        if (closed) return;
        if (chunk) res.write(chunk);
      }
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

async function open(steps) {
  current = steps;
  const context = await browser.newContext();
  await context.addInitScript((full) => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    // Record every status-line text, and everything in the answer's card, as it happens - until the whole
    // answer is on screen. Anything recorded before that is what the founder saw while SALAAR was still working.
    window.__seen = { status: [], answer: [], released: false };
    new MutationObserver(() => {
      const s = document.getElementById("status")?.textContent;
      if (s) window.__seen.status.push(s);
      const answers = document.querySelectorAll("article.msg.assistant");
      const a = answers[answers.length - 1]?.textContent;
      if (!a || window.__seen.released) return;
      if (a.includes(full)) window.__seen.released = true;
      else window.__seen.answer.push(a);
    }).observe(document, { subtree: true, childList: true, characterData: true });
  }, ANSWER);
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "Is a tiffin service for hostel students worth starting?");
  await page.press("#input", "Enter");
  return { page, context };
}

const stageText = (page, key) => page.evaluate((k) => {
  const panels = document.querySelectorAll(".agents.worktimeline");
  const li = panels[panels.length - 1]?.querySelector(`[data-stage="${k}"]`);
  return li ? { title: li.querySelector(".wt-title").textContent, detail: li.querySelector(".wt-detail").textContent,
    state: li.dataset.state } : null;
}, key);

try {
  // 1. A normal answer: progress while writing, never a word of the answer before release; the claim count; one whole answer.
  {
    const { page, context } = await open(script());
    await page.waitForFunction(() => document.body.innerText.includes("about 11 words so far"), null, { timeout: 5000 });
    const during = await stageText(page, "writing");
    expect("progress", during && during.title === "SALAAR is writing the answer" && during.detail.includes("about 11 words"),
      `writing stage ${JSON.stringify(during)}`);
    await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
    await page.waitForTimeout(200);
    const seen = await page.evaluate(() => window.__seen);
    expect("no partial text", seen.answer.length > 0 && seen.answer.every((a) => !a.includes("Validate") && !a.includes("tiffin")),
      `partial answer text was shown: ${JSON.stringify(seen.answer.filter((a) => a.includes("Validate")).slice(0, 2))}`);
    const verification = await stageText(page, "verification");
    expect("claim count", verification && verification.detail === "Checked 3 claims against your sources.",
      `verification stage ${JSON.stringify(verification)}`);
    const answerText = await page.evaluate(() => {
      const a = document.querySelectorAll("article.msg.assistant .text"); return a[a.length - 1].innerText;
    });
    expect("whole answer", answerText.includes(ANSWER), `answer reads ${JSON.stringify(answerText)}`);
    expect("fast answer", !seen.status.includes(SLOW), "the slow message appeared on a fast answer");
    await context.close();
  }

  // 2. A slow answer: the honest message at about 8 seconds, then the answer replaces it.
  {
    const { page, context } = await open(script({ slow: true }));
    await page.waitForTimeout(8700);
    const status = await page.textContent("#status");
    expect("slow answer", status === SLOW, `status at 8.7 s reads ${JSON.stringify(status)}`);
    await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 15000 });
    await page.waitForTimeout(200);
    const after = await page.textContent("#status");
    expect("slow answer", after !== SLOW, "the slow message stayed after the answer arrived");
    await context.close();
  }

  // 3. Stop: "Stopped by you", and no answer text.
  {
    const { page, context } = await open(script({ hold: true }));
    await page.waitForFunction(() => document.body.innerText.includes("words so far"), null, { timeout: 5000 });
    await page.click("#stop");
    await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 5000 });
    const delivered = await stageText(page, "delivered");
    expect("stop", delivered && delivered.title === "Stopped by you" && delivered.state === "failed",
      `last stage ${JSON.stringify(delivered)}`);
    // Stop replaces the answer's bubble, so read the whole answer article.
    const answerText = await page.evaluate(() => {
      const a = document.querySelectorAll("article.msg.assistant"); return a[a.length - 1]?.innerText ?? "";
    });
    expect("stop", answerText.includes("Stopped."), `the answer reads ${JSON.stringify(answerText)}`);
    const seen = await page.evaluate(() => window.__seen);
    expect("stop", !answerText.includes("Validate") && seen.answer.every((a) => !a.includes("Validate")),
      "answer text was shown before or after Stop");
    await context.close();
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
console.log("PASS: honest progress, no partial text, the real claim count, one whole answer, the 8 s message, Stopped by you.");
