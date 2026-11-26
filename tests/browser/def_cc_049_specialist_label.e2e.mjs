// Browser end-to-end test, DEF-CC-049 (owner-approved 2026-11-26, SIGN-39, CC_SPECIALIST_LABEL_GUARD_SPEC.md G1):
// the tag the model sometimes invents for the specialists' work ("[Specialist finding]") never reaches the founder:
// not in the answer (live or after a reload), not in what Copy puts on the clipboard, not in the text Listen reads,
// not in the markdown sent for the PDF. Every other bracketed text stays exactly as written.
//
// The first line of the answer is the real one from the owner's screenshot (21 Nov). Before the fix (HEAD 102d9da)
// the tag showed at its end.
// Runs the REAL index.html + chat.js + markdown.js in headless Chromium against a stub API.
//   node tests/browser/def_cc_049_specialist_label.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "c9c9c9c9-4949-4949-4949-494949494949";
const QUESTION = "What is still missing from my plan?";

// The tag in four places: the end of a bullet (as in the real answer), mid-sentence, a line of its own, lower case.
const ANSWER = [
  "**What is still missing**",
  "- Market demand, customer segments, competitor pricing, or revenue models. [Specialist finding]",
  "- Rent is about Rs 18,000 a month [1] [VERIFIED].",
  "- The fit-out is an estimate [ASSUMPTION], and the rest is [General Knowledge].",
  "- The specialists [specialist findings] agree the pilot comes first.",
  "[Specialist finding]",
  "",
  "See [the licence guide](https://example.com/guide) before you sign.",
  "",
  "| Item | Note |",
  "|---|---|",
  "| [Rent] | monthly |",
].join("\n");
const TAG = /specialist finding|\[specialist/i;
// Present after the guard, exactly as written (the tier tags are drawn as their word).
const KEPT = ["Market demand, customer segments, competitor pricing, or revenue models.", "[1]", "VERIFIED",
  "ASSUMPTION", "[General Knowledge]", "The specialists agree the pilot comes first.", "the licence guide", "[Rent]"];

let messages = [];
let nextId = 1;
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const stored = (role, content) => ({ id: id(), role, content, seq: nextId, tokens_in: 0, tokens_out: 0, as_of: null,
  citations: [], claim_evidence: [], edited: false, attachments: [], created_at: "2026-11-26T10:00:00Z" });
const sent = { speak: [], pdf: [] };

function stream() {
  const userMsg = stored("user", QUESTION);
  messages.push(userMsg, stored("assistant", ANSWER));      // saved exactly as the model wrote it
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
    let raw = "";
    for await (const chunk of req) raw += chunk;
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end(stream());
    }
    if (url.pathname === "/v1/speak") {
      sent.speak.push(JSON.parse(raw || "{}").text ?? "");
      res.writeHead(200, { "Content-Type": "application/json" });
      return res.end(JSON.stringify({ audio: [] }));          // no audio: the page falls back to the browser's voice
    }
    if (url.pathname === "/v1/export/pdf") {
      sent.pdf.push(JSON.parse(raw || "{}").markdown ?? "");
      res.writeHead(200, { "Content-Type": "application/pdf" });
      return res.end("%PDF-1.4\n%%EOF");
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

const answerText = (page) => page.$eval("#transcript article.msg.assistant .text", (el) => el.innerText);
function checkText(name, text) {
  expect(name, !TAG.test(text), `the tag is there: ${JSON.stringify(text)}`);
  for (const words of KEPT) expect(name, text.includes(words), `"${words}" is missing: ${JSON.stringify(text)}`);
}

try {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    // What Copy and the browser's voice receive, recorded instead of touching the real clipboard or speakers.
    window.__copied = [];
    window.__spoken = [];
    Object.defineProperty(navigator, "clipboard", {
      configurable: true, value: { writeText: async (t) => { window.__copied.push(String(t)); } } });
    if (window.speechSynthesis) {
      window.speechSynthesis.speak = (u) => { window.__spoken.push(String(u.text)); };
      window.speechSynthesis.cancel = () => {};
    }
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input", { timeout: 10000 });
  await page.fill("#input", QUESTION);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(250);

  // 1. Live.
  checkText("live answer", await answerText(page));

  // 2. Copy, Listen, PDF.
  await page.click("#transcript article.msg.assistant [data-copy]");
  await page.click("#transcript article.msg.assistant [data-listen]");
  await page.click("#transcript article.msg.assistant [data-pdf]");
  await page.waitForTimeout(800);
  const copied = await page.evaluate(() => window.__copied);
  const spoken = await page.evaluate(() => window.__spoken);
  expect("copy", copied.length === 1, `Copy put ${copied.length} texts on the clipboard`);
  for (const text of copied) expect("copy", !TAG.test(text), `the clipboard has the tag: ${JSON.stringify(text)}`);
  expect("copy", copied[0]?.includes("[General Knowledge]"), "the clipboard lost other bracketed text");
  expect("listen", sent.speak.length === 1, `Listen sent ${sent.speak.length} texts for speech`);
  for (const text of [...sent.speak, ...spoken]) expect("listen", !/specialist finding/i.test(text), `Listen reads the tag: ${JSON.stringify(text)}`);
  expect("listen", spoken.length === 1, `the browser's voice was given ${spoken.length} texts`);
  expect("pdf", sent.pdf.length === 1, `the PDF was asked for ${sent.pdf.length} times`);
  for (const text of sent.pdf) expect("pdf", !TAG.test(text), `the PDF's markdown has the tag: ${JSON.stringify(text)}`);
  expect("pdf", sent.pdf[0]?.includes("[General Knowledge]"), "the PDF lost other bracketed text");

  // 3. After a reload, from the saved answer, which still holds exactly what the model wrote.
  expect("saved answer", messages[1]?.content === ANSWER, "precondition: the saved answer is unchanged");
  await page.reload();
  await page.waitForSelector("#transcript article.msg.assistant .text", { timeout: 10000 });
  await page.waitForTimeout(300);
  checkText("after a reload", await answerText(page));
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
console.log("PASS: the model's specialist tag never reaches the founder; every other bracketed text is kept.");
