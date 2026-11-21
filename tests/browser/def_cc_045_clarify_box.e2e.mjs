// Browser end-to-end test, DEF-CC-045 (owner-approved 2026-11-21, SIGN-36, D2 a): the clarifying question's answer box.
//   - the box starts EMPTY; the suggestion is only the "suggested" mark on its chip;
//   - typing an answer and pressing Enter sends exactly what was typed (it used to be glued to the suggestion:
//     "How to price the courseHow to get the first 50 hostel students to try it");
//   - clicking a chip still sends the chip's own text.
// Runs the REAL index.html + chat.js in headless Chromium against a stub API.
//   node tests/browser/def_cc_045_clarify_box.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "f4f4f4f4-4545-4545-4545-454545454545";
const OPTIONS = ["How to price the work", "How to get the first few clients", "Whether to hire or stay solo",
  "How to keep clients coming back"];
const sent = [];

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      const body = JSON.parse(raw || "{}");
      sent.push(body.message);
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      if (sent.length % 2 === 1) {
        return res.end([
          sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
          sse("clarify", { type: "clarify", message: "Before I answer, one thing I cannot work out from what you wrote.",
            questions: [{ id: "goal", question: "About “a laundry pickup service” — what do you need to work out first?",
              options: OPTIONS, default: OPTIONS[0] }] }),
          sse("done", { status: "clarify" }),
        ].join(""));
      }
      return res.end([
        sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
        sse("token", { text: "Start with one hostel block.", provisional: false }),
        sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
        sse("done", { status: "done", verified: true, execution_id: "e", provenance: { evidence: 0 } }),
      ].join(""));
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
const TYPED = "How to get the first 50 hostel students to try it";

async function ask(page, text) {
  await page.fill("#input", text);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(200);
}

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

  // 1. The box starts empty; the suggestion is the mark on its chip.
  await ask(page, "Help me test a laundry pickup service for students in my hostel");
  const box = page.locator(".clarify-custom-input").last();
  expect("box starts empty", (await box.inputValue()) === "", `pre-filled with ${JSON.stringify(await box.inputValue())}`);
  const marked = await page.$$eval(".clarify .chip", (chips) => chips.filter((c) => c.querySelector(".chip-def")).map((c) => c.textContent.trim()));
  expect("suggested mark stays on its chip", marked.length === 1 && marked[0].startsWith(OPTIONS[0]), JSON.stringify(marked));

  // 2. Typing and Enter sends exactly what was typed.
  await box.click();
  await page.keyboard.type(TYPED);
  await box.press("Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  expect("typed answer sent alone", sent[1] === TYPED, `sent ${JSON.stringify(sent[1])}`);

  // 3. A chip still sends its own text.
  await ask(page, "And for a second hostel?");
  await page.locator(".clarify .chip", { hasText: OPTIONS[1] }).last().click();
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  expect("chip sends its text", sent[3] === OPTIONS[1], `sent ${JSON.stringify(sent[3])}`);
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
console.log("PASS: the clarify box starts empty, a typed answer is sent exactly as typed, and a chip sends its own text.");
