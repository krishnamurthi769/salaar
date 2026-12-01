// Browser end-to-end test, DEF-CC-054 (owner-approved 2026-12-01, SIGN-44, CC_TONIGHT_SPEC.md C): a data block the
// model opens and never closes is not shown as raw text in a finished answer, live or after a reload. While the answer
// is still arriving nothing changes: a half-written table is unfinished, not broken.
//
// The case is shaped like the one saved answer that showed it (2026-11-03): a table whose data runs on, empty cell after
// empty cell, and never closes. Before the fix (HEAD 0717964) its raw data was shown in the answer.
//   node tests/browser/def_cc_054_unfinished.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "c5c5c5c5-0540-0540-0540-054005400540";
const F = "```";
const RUNAWAY = `{"title":"Budget and Metrics at a Glance","columns":["Item","Amount","Note"],"rows":[["Total Budget","₹5,00,000","Cash in hand",${'"",'.repeat(60)}""`;
const ANSWER = `Here is the plan in short.\n\n**Key Numbers to Track**\n\n${F}table\n${RUNAWAY}`;
let DONE_ANSWER = `${ANSWER}`;       // the model stopped inside the table
// A stray fence followed by ordinary paragraphs (as in the 6 Nov copies of the format list): the text stays text.
const STRAY = `Use a block like this:

${F}cards    key figures — {"title","items":[{"label","value"}]}

The rent is due on the 5th of each month.

Keep the deposit receipt safe.`;

let messages = [];
let nextId = 1;
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const stored = (role, content) => ({ id: id(), role, content, seq: nextId, tokens_in: 0, tokens_out: 0, as_of: null,
  citations: [], claim_evidence: [], edited: false, attachments: [], created_at: "2026-12-01T10:00:00Z" });
let mode = "done";

function stream() {
  const userMsg = stored("user", "Give me the key numbers");
  const parts = [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
    sse("question", { question_id: userMsg.id, edited: false }),
    sse("plan", { mode: "answer", tier: "fast", agents: [], reason: "x", provider: "sarvam", model: "sarvam-105b",
      is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    sse("token", { text: DONE_ANSWER, provisional: false }),
    sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
  ];
  if (mode === "done") {
    parts.push(sse("done", { status: "done", verified: true, execution_id: "e", citations: [],
      provenance: { evidence: 0, basis: "general knowledge", unreadable: [] } }));
    messages.push(userMsg, stored("assistant", DONE_ANSWER));
  }
  return parts.join("");
}

let hold = null;   // for the "still arriving" case the stream is left open
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.write(stream());
      if (mode === "arriving") { hold = res; return; }
      return res.end();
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
const read = (page) => page.$eval("#transcript article.msg.assistant .text", (el) => ({
  text: el.innerText, notes: [...el.querySelectorAll(".viz-undrawn-note")].map((n) => n.textContent.trim()),
  closed: [...el.querySelectorAll("details.viz-undrawn-data")].every((d) => !d.open),
  kept: [...el.querySelectorAll("details.viz-undrawn-data pre")].map((p) => p.textContent) }));
const RAW = /"(title|columns|rows)"\s*:|```/;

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

  // 1. A finished answer: the note, the data kept closed, no raw text.
  await page.fill("#input", "Give me the key numbers");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  let seen = await read(page);
  expect("finished", !RAW.test(seen.text), `raw data is visible: ${JSON.stringify(seen.text.slice(0, 200))}`);
  expect("finished", seen.notes.length === 1 && seen.notes[0] === "SALAAR started a table here that it did not finish.",
    `the note reads ${JSON.stringify(seen.notes)}`);
  expect("finished", seen.closed && seen.kept[0]?.includes("Budget and Metrics"), "the data is not kept, closed");
  expect("finished", seen.text.includes("Here is the plan in short."), "the text before the table is missing");

  // 2. After a reload: the same.
  await page.reload();
  await page.waitForSelector("#transcript article.msg.assistant .text", { timeout: 10000 });
  await page.waitForTimeout(300);
  seen = await read(page);
  expect("reload", !RAW.test(seen.text) && seen.notes.length === 1, `after a reload: ${JSON.stringify(seen)}`.slice(0, 300));
  await context.close();

  // 3. While the answer is still arriving, an open table is not called unfinished.
  mode = "arriving"; messages = [];
  const live = await browser.newContext();
  await live.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const p2 = await live.newPage();
  await p2.goto(`${origin}/index.html`);
  await p2.waitForSelector("#input", { timeout: 10000 });
  await p2.fill("#input", "Give me the key numbers");
  await p2.press("#input", "Enter");
  await p2.waitForSelector("#transcript article.msg.assistant .text", { timeout: 10000 });
  await p2.waitForTimeout(600);
  const arriving = await read(p2);
  expect("arriving", arriving.notes.length === 0, `an answer still arriving was given the note: ${JSON.stringify(arriving.notes)}`);
  hold?.end();
  await live.close();

  // 4. A stray fence and ordinary paragraphs after it: the paragraphs stay readable, no note.
  mode = "done"; messages = []; DONE_ANSWER = STRAY;
  const c4 = await browser.newContext();
  await c4.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const p4 = await c4.newPage();
  await p4.goto(`${origin}/index.html`);
  await p4.waitForSelector("#input", { timeout: 10000 });
  await p4.fill("#input", "Give me the key numbers");
  await p4.press("#input", "Enter");
  await p4.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await p4.waitForTimeout(300);
  const stray = await read(p4);
  expect("stray fence", stray.notes.length === 0, `ordinary text was turned into a note: ${JSON.stringify(stray.notes)}`);
  expect("stray fence", stray.text.includes("The rent is due on the 5th of each month.") && stray.text.includes("Keep the deposit receipt safe."),
    `the paragraphs after the fence are missing: ${JSON.stringify(stray.text.slice(0, 200))}`);
  await c4.close();
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: a table the model never finished shows a note in a finished answer, and nothing changes while it arrives.");
