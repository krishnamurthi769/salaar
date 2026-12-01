// Browser end-to-end test, DEF-CC-068 (SIGN-49, found in Phase C QA 2026-12-01): after a reload, a question with no
// saved reply (refused for lack of tokens, or the page closed while it ran) is never left standing alone - the page says
// plainly that no answer was saved. A conversation whose last question has a reply gets no such note.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that serves saved conversations.
//   node tests/browser/def_cc_068_unanswered_on_reload.e2e.mjs      (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const NOTE = "No answer was saved for this question. Ask it again to get one.";
const msg = (seq, role, content) => ({ id: `00000000-0000-0000-0000-${String(seq).padStart(12, "0")}`, role, content,
  seq, tokens_in: 0, tokens_out: 0, as_of: null, citations: [], claim_evidence: [], created_at: "2026-12-01T10:00:00Z" });
const CONVS = {
  "c0c0c0c0-0680-0680-0680-068068068068": [msg(1, "user", "What is a cloud kitchen?"),
    msg(2, "assistant", "A cloud kitchen cooks only for delivery."), msg(3, "user", "And what does one cost to start?")],
  "c0c0c0c0-0681-0681-0681-068168168168": [msg(1, "user", "What is a cloud kitchen?"),
    msg(2, "assistant", "A cloud kitchen cooks only for delivery.")],
};

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    const id = url.pathname.split("/")[3];
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? Object.keys(CONVS).map((c) => ({ id: c, title: "t" }))
      : url.pathname.endsWith("/agent-activity") ? []
      : CONVS[id] ? { id, title: "t", messages: CONVS[id] } : {};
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
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

async function reopen(conv) {
  const context = await browser.newContext();
  await context.addInitScript((c) => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    sessionStorage.setItem("salaar.conversation", c);
  }, conv);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg.user").length >= 1, null, { timeout: 10000 });
  await page.waitForTimeout(400);
  const seen = await page.evaluate(() => ({
    last: [...document.querySelectorAll("#transcript article.msg")].at(-1)?.className ?? "",
    text: document.getElementById("transcript").innerText,
  }));
  await context.close();
  return { ...seen, errors };
}

try {
  const unanswered = await reopen("c0c0c0c0-0680-0680-0680-068068068068");
  expect("unanswered: note", unanswered.text.includes(NOTE), `the transcript reads ${JSON.stringify(unanswered.text.slice(-200))}`);
  expect("unanswered: note is last", /assistant/.test(unanswered.last), `the last message is ${unanswered.last}`);
  const answered = await reopen("c0c0c0c0-0681-0681-0681-068168168168");
  expect("answered: no note", !answered.text.includes("No answer was saved"), "a note was shown under an answered question");
  expect("page errors", unanswered.errors.length + answered.errors.length === 0, [...unanswered.errors, ...answered.errors].join(" | "));
} finally {
  await browser.close();
  server.close();
}
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: after a reload, a question with no saved reply says so; an answered one does not.");
