// Browser end-to-end test, DEF-CC-050 (owner-approved 2026-11-21, SIGN-35): a scan is never offered for keeping.
//   - under a sent question, a text file gets "Keep notes.txt in Documents"; a scan (no readable text) gets
//     "scanned_lease.pdf: Scans can't be kept yet" and no button;
//   - after a reload, from the server's "keepable" flag, the same.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that stores like the server.
//   node tests/browser/def_cc_050_scan_keep.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "e5e5e5e5-5050-5050-5050-505050505050";
const QUESTION = "What do these say?";
let nextId = 1;
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const stored = new Map();
let messages = [];

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    if (url.pathname === "/v1/attachments" && req.method === "POST") {
      const filename = (raw.match(/filename="([^"]+)"/) || [])[1] || "";
      const scan = /scanned/.test(filename);
      const row = { id: id(), filename, content_type: "application/pdf", file_size: 2048, is_image: false,
        thumbnail_data_uri: "", pages: 1, readable_pages: scan ? 0 : 1, kept: { state: "not_kept" } };
      stored.set(row.id, { ...row, keepable: !scan });
      res.writeHead(201, { "Content-Type": "application/json" });
      return res.end(JSON.stringify(row));
    }
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      const body = JSON.parse(raw || "{}");
      const files = (body.attachment_ids || []).map((x) => stored.get(x)).filter(Boolean)
        .map(({ id, filename, content_type, file_size, is_image, thumbnail_data_uri, kept, keepable }) =>
          ({ id, filename, content_type, file_size, is_image, thumbnail_data_uri, kept, keepable }));
      const q = { id: id(), role: "user", content: body.message, seq: 1, tokens_in: 0, tokens_out: 0, as_of: null,
        citations: [], claim_evidence: [], edited: false, attachments: files, created_at: "2026-11-21T10:00:00Z" };
      const a = { ...q, id: id(), role: "assistant", seq: 2, attachments: [], content: "Opening hours, and a scanned lease." };
      messages = [q, a];
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end([
        sse("conversation", { conversation_id: CONV, title: QUESTION, execution_id: "e" }),
        sse("question", { question_id: q.id, edited: false }),
        sse("token", { text: a.content, provisional: false }),
        sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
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
const keepRow = (page) => page.evaluate(() => {
  const row = [...document.querySelectorAll("#transcript article.msg.user")].at(-1)?.querySelector(".msg-file-keep");
  return row ? [...row.children].map((c) => `${c.tagName === "BUTTON" ? "button" : "text"}: ${c.textContent.trim()}`) : [];
});
const EXPECTED = ["button: Keep notes.pdf in Documents", "text: scanned_lease.pdf: Scans can't be kept yet"];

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
  await page.waitForTimeout(500);
  await page.setInputFiles("#file-input", [pdf("notes.pdf"), pdf("scanned_lease.pdf")]);
  await page.waitForFunction(() => document.querySelectorAll("#attachments .attachment.ready").length === 2, null, { timeout: 10000 });
  await page.fill("#input", QUESTION);
  await page.click("#send");
  await page.waitForFunction(() => !document.getElementById("send").disabled
    && document.querySelectorAll("#transcript article.msg").length === 2, null, { timeout: 10000 });
  const live = await keepRow(page);
  expect("live: scan not offered, text file offered", same(live, EXPECTED), JSON.stringify(live));
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 2, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const reloaded = await keepRow(page);
  expect("reload: the same, from the server's keepable flag", same(reloaded, EXPECTED), JSON.stringify(reloaded));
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
console.log("PASS: a scan is never offered for keeping, live or after a reload; a text file still is.");
