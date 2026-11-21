// Browser end-to-end test, Command Centre item 7 M1 (owner-approved 2026-11-21, SIGN-33): one question, several files.
//   - three documents picked in one go are each uploaded on their own call;
//   - one the server refuses (the 413 "file_too_large" answer of M2) shows "too large" and does not stop the other two;
//   - the question goes out with exactly the two ready files' ids, and the founder is told one was left out;
//   - the sent question shows those two files, and a reload shows the same.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that stores like the server.
//   node tests/browser/cc_multi_file.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "a7a7a7a7-7777-7777-7777-777777777777";
const QUESTION = "Compare my two quotes and tell me which supplier to pick";
const REFUSED = "supplier_catalogue.pdf";

let nextId = 1;
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const uploads = [];          // every upload call the server saw, in order: { filename, status }
const stored = new Map();    // attachment id -> its serialized row
let chatBody = null;
let messages = [];

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    if (url.pathname === "/v1/attachments" && req.method === "POST") {
      const filename = (raw.match(/filename="([^"]+)"/) || [])[1] || "";
      const files = raw.match(/filename="/g)?.length ?? 0;
      if (filename === REFUSED) {
        uploads.push({ filename, files, status: 413 });
        res.writeHead(413, { "Content-Type": "application/json" });
        return res.end(JSON.stringify({ code: "file_too_large", message: "This file is larger than 25 MB." }));
      }
      const row = { id: id(), filename, content_type: "application/pdf", file_size: 2048, is_image: false,
        thumbnail_data_uri: "", pages: 2, readable_pages: 2, kept: false };
      stored.set(row.id, row);
      uploads.push({ filename, files, status: 201 });
      res.writeHead(201, { "Content-Type": "application/json" });
      return res.end(JSON.stringify(row));
    }
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      chatBody = JSON.parse(raw || "{}");
      const files = (chatBody.attachment_ids || []).map((x) => stored.get(x)).filter(Boolean);
      const question = { id: id(), role: "user", content: chatBody.message, seq: 1, tokens_in: 0, tokens_out: 0,
        as_of: null, citations: [], claim_evidence: [], edited: false, attachments: files, created_at: "2026-11-21T10:00:00Z" };
      const answer = { ...question, id: id(), role: "assistant", seq: 2, attachments: [],
        content: "Pick supplier B: the lower total over a year." };
      messages = [question, answer];
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end([
        sse("conversation", { conversation_id: CONV, title: QUESTION, execution_id: "e" }),
        sse("question", { question_id: question.id, edited: false }),
        sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
        sse("token", { text: answer.content, provisional: false, verified: true, execution_id: "e" }),
        sse("done", { status: "done", verified: true, execution_id: "e", provenance: { evidence: 0 } }),
      ].join(""));
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? (messages.length ? [{ id: CONV, title: QUESTION }] : [])
      : url.pathname === `/v1/conversations/${CONV}/agent-activity` ? []
      : url.pathname === `/v1/conversations/${CONV}` ? { id: CONV, title: QUESTION, messages }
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
const pdf = (name) => ({ name, mimeType: "application/pdf", buffer: Buffer.from(`%PDF-1.4 ${name}`) });

// The composer's chips: "name | status | its second line".
const chips = (page) => page.$$eval("#attachments .attachment", (els) => els.map((e) =>
  `${e.querySelector(".attachment-name")?.textContent} | ${[...e.classList].filter((c) => c !== "attachment").join(" ")} | `
  + `${e.querySelector(".attachment-meta")?.textContent ?? ""}`));
// The files shown on the sent question.
const questionFiles = (page) => page.evaluate(() => {
  const row = document.querySelector("#transcript article.msg.user .msg-user-attachment-preview");
  return row ? [...row.children].map((c) => c.textContent).sort() : [];
});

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

  // 1. Three documents in one pick: each is uploaded on its own call; the refused one does not stop the others.
  await page.setInputFiles("#file-input", [pdf("quote_supplier_a.pdf"), pdf(REFUSED), pdf("quote_supplier_b.pdf")]);
  await page.waitForFunction(() => document.querySelectorAll("#attachments .attachment.uploading").length === 0
    && document.querySelectorAll("#attachments .attachment").length === 3, null, { timeout: 10000 });
  const now = await chips(page);
  const ready = now.filter((c) => c.includes("| ready |")).map((c) => c.split(" | ")[0]).sort();
  const refused = now.filter((c) => c.startsWith(REFUSED));
  expect("isolation", same(ready, ["quote_supplier_a.pdf", "quote_supplier_b.pdf"]), JSON.stringify(now));
  expect("refused file says too large", refused.length === 1 && refused[0].includes("| error |") && refused[0].endsWith("too large"),
    JSON.stringify(refused));
  expect("one upload call per file", uploads.length === 3 && uploads.every((u) => u.files === 1),
    JSON.stringify(uploads));

  // 2. Send: exactly the two ready files go with the question, and the founder is told one was left out.
  await page.fill("#input", QUESTION);
  await page.click("#send");
  await page.waitForFunction(() => !document.getElementById("send").disabled
    && document.querySelectorAll("#transcript article.msg").length === 2, null, { timeout: 10000 });
  const sentIds = [...(chatBody?.attachment_ids ?? [])].sort();
  const readyIds = [...stored.keys()].sort();
  expect("ids sent", same(sentIds, readyIds) && sentIds.length === 2, `sent ${JSON.stringify(sentIds)} ready ${JSON.stringify(readyIds)}`);
  const told = await page.evaluate(() => document.body.innerText.includes("1 file(s) weren't ready and were not attached."));
  expect("founder told", told, "no note that one file was left out");
  const composerAfter = await page.$$eval("#attachments .attachment", (els) => els.length);
  expect("composer cleared", composerAfter === 0, `${composerAfter} chip(s) left in the composer`);

  // 3. The sent question shows its two files; a reload shows the same.
  const live = await questionFiles(page);
  expect("question shows its files", same(live, ["quote_supplier_a.pdf", "quote_supplier_b.pdf"]), JSON.stringify(live));
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 2, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const reloaded = await questionFiles(page);
  expect("reload agrees", same(reloaded, live), `screen ${JSON.stringify(live)} reload ${JSON.stringify(reloaded)}`);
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
console.log("PASS: three files in one question upload one per call, a refused one stops nothing, "
  + "exactly the ready ones are sent, and the question keeps them after a reload.");
