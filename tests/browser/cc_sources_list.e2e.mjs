// Browser end-to-end test, DEF-CC-047 / DEF-CC-048 (owner-approved 2026-11-21, SIGN-34): the sources under an answer.
//   - eight passages from two files show as exactly two rows, each with the answer's [n] numbers and where in the file;
//   - no row says "undated"; a source with a date says "as of ...";
//   - the line above reads "Based on 8 passages from 2 files, listed below.";
//   - after a reload the same rows are drawn from the stored citations;
//   - a held-back answer shows no sources.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that stores like the server.
//   node tests/browser/cc_sources_list.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "c4c4c4c4-4747-4848-4949-505050505050";

// One passage of an attached file, shaped like Evidence.citation() for an attachment.
const att = (id, filename, location) => ({
  document_id: id, attachment_id: id, filename, title: `${filename} · ${location.page ? `page ${location.page}` : `slide ${location.slide}`}`,
  source: `Attachment: ${filename}`, source_ref: filename, as_of: null, location, excerpt: "…" });
const A = (page) => att("a1", "Codex_Workshop_Checklist.pdf", { page });
const B = (slide) => att("b2", "Hamamatsu_Pitch_Deck.pptx", { slide });
// Passage order = the answer's [n] numbers.
const TWO_FILES = [A(1), B(3), A(2), B(4), B(7), A(4), B(9), B(3)];
const DATED = [
  { document_id: "d9", title: "Hyderabad rents 2026", source: "Hyderabad rents 2026", source_ref: "Hyderabad rents 2026",
    as_of: "2026-03-12", location: {} },
  { document_id: "d9", title: "Hyderabad rents 2026", source: "Hyderabad rents 2026", source_ref: "Hyderabad rents 2026",
    as_of: "2026-03-12", location: {} },
];

const QUESTIONS = {
  "What are these files?": { citations: TWO_FILES, text: "A checklist [1][3][6] and a pitch deck [2][4][5][7][8]." },
  "What does rent cost?": { citations: DATED, text: "About Rs 18,000 a month [1][2]." },
  "Plan my budget": { citations: [A(1)], blocked: true },
};

let messages = [];
let nextId = 1;
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const stored = (role, content, citations = []) => ({ id: id(), role, content, seq: nextId, tokens_in: 0, tokens_out: 0,
  as_of: null, citations, claim_evidence: [], edited: false, attachments: [], created_at: "2026-11-21T10:00:00Z" });

function stream(question) {
  const q = QUESTIONS[question];
  const userMsg = stored("user", question);
  const parts = [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
    sse("question", { question_id: userMsg.id, edited: false }),
    sse("plan", { mode: "answer", tier: "fast", agents: [], reason: "x", provider: "sarvam", model: "sarvam-105b",
      is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    ...q.citations.map((c) => sse("citation", c)),
  ];
  if (q.blocked) {
    parts.push(sse("verification", { stage: "answer", passed: false, status: "BLOCK", violations: [], execution_id: "e" }));
    parts.push(sse("warning", { code: "critic_blocked_deliverable", reasons: ["unsupported_claims"],
      message: "SALAAR blocked this answer because 1 of its 2 checked claims are not supported by the sources it was given." }));
    parts.push(sse("done", { status: "failed_verification", verified: false, execution_id: "e",
      provenance: { evidence: q.citations.length, basis: "documents", unreadable: [] } }));
    messages.push(userMsg, stored("assistant", "[DELIVERABLE BLOCKED]: SALAAR blocked this answer.", []));
  } else {
    parts.push(sse("token", { text: q.text, provisional: false }));
    parts.push(sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }));
    parts.push(sse("done", { status: "done", verified: true, execution_id: "e", citations: q.citations,
      provenance: { evidence: q.citations.length, basis: "documents", unreadable: [] } }));
    messages.push(userMsg, stored("assistant", q.text, q.citations));
  }
  return parts.join("");
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      const body = JSON.parse(raw || "{}");
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end(stream(body.message));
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
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Each answer's sources as "name | meta" rows, and its basis line.
const answers = (page) => page.$$eval("#transcript article.msg.assistant", (els) => els.map((a) => ({
  rows: [...a.querySelectorAll(".citations li")].map((li) =>
    `${li.querySelector(".cite-title")?.textContent.trim()} | ${li.querySelector(".cite-meta")?.textContent.trim()}`),
  lists: a.querySelectorAll(".citations").length,
  basis: a.querySelector(".basis")?.textContent ?? null,
  blocked: Boolean(a.querySelector(".invariant-blocked-card")),
})));

async function ask(page, question) {
  await page.fill("#input", question);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(250);
}

const ROWS_TWO_FILES = [
  "Codex_Workshop_Checklist.pdf | [1] [3] [6] · pages 1, 2, 4",
  "Hamamatsu_Pitch_Deck.pptx | [2] [4] [5] [7] [8] · slides 3, 4, 7, 9",
];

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

  // 1. Eight passages from two files: two rows, numbers and places, the line above counts files too.
  await ask(page, "What are these files?");
  let seen = await answers(page);
  expect("two rows", seen[0] && same(seen[0].rows, ROWS_TWO_FILES), JSON.stringify(seen[0]));
  expect("one list", seen[0]?.lists === 1, `${seen[0]?.lists} source lists drawn`);
  expect("basis line", seen[0]?.basis === "Based on 8 passages from 2 files, listed below.", JSON.stringify(seen[0]?.basis));

  // 2. A dated source says "as of"; nothing says "undated".
  await ask(page, "What does rent cost?");
  seen = await answers(page);
  const dated = seen[1]?.rows ?? [];
  expect("dated source", dated.length === 1 && /^Hyderabad rents 2026 \| \[1\] \[2\] · as of .*2026/.test(dated[0]), JSON.stringify(dated));
  const undated = await page.evaluate(() => document.querySelector("#transcript").innerText.toLowerCase().includes("undated"));
  expect("no undated", !undated, "a row says \"undated\"");

  // 3. A held-back answer shows no sources.
  await ask(page, "Plan my budget");
  seen = await answers(page);
  expect("blocked, no sources", seen[2]?.blocked && seen[2].lists === 0, JSON.stringify(seen[2]));

  // 4. After a reload: the same rows, drawn from the stored citations; still none on the held-back answer.
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 6, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const reloaded = await answers(page);
  expect("reload, two files", same(reloaded[0]?.rows, ROWS_TWO_FILES), JSON.stringify(reloaded[0]?.rows));
  expect("reload, dated", same(reloaded[1]?.rows, dated), JSON.stringify(reloaded[1]?.rows));
  expect("reload, blocked", reloaded[2]?.lists === 0, JSON.stringify(reloaded[2]));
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
console.log("PASS: one row per file with its numbers and places, no \"undated\", the line counts files, "
  + "the same list after a reload, and none on a held-back answer.");
