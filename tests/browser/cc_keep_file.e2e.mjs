// Browser end-to-end test, KEEP-FILE-01 (owner-approved 2026-11-19, SIGN-31; CC_KEEP_FILE_SPEC.md): keeping a chat file
// in your Documents is a choice, per file. Unticked ("Just this chat") keeps nothing; ticking "Also keep in my
// Documents" keeps it; a scan is not offered; under a question's files, "Keep … in Documents" keeps one later; a reload
// shows what is kept; the Documents tab marks a kept file "From a chat".
//
// Runs the REAL pages in headless Chromium against a stub API.
//   node tests/browser/cc_keep_file.e2e.mjs                    (exit code 0 = pass, 1 = fail)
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
const CONV = "c3c3c3c3-3333-4333-8333-333333333333";

let nextId = 1;
const id = () => `00000000-0000-4000-8000-${String(nextId++).padStart(12, "0")}`;
const files = new Map();        // id -> attachment, as the server stores it
const keepCalls = [];
const messages = [];
const notKept = { state: "not_kept", document_id: null, reason: "" };

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  const json = (status, body) => { res.writeHead(status, { "Content-Type": "application/json" }); res.end(JSON.stringify(body)); };
  if (url.pathname.startsWith("/v1/")) {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    if (url.pathname === "/v1/attachments" && req.method === "POST") {
      const name = /filename="([^"]+)"/.exec(raw)?.[1] ?? "file.txt";
      const scan = name.includes("scan");
      const att = { id: id(), filename: name, content_type: "application/pdf", file_size: 2048, is_image: false,
        thumbnail_data_uri: "", segments: [], pages: 1, readable_pages: scan ? 0 : 1, tokens_per_answer: 600,
        tokens_per_answer_capped: false, kept: notKept, created_at: "2026-11-19T10:00:00Z" };
      files.set(att.id, att);
      return json(201, att);
    }
    const keep = /^\/v1\/attachments\/([^/]+)\/keep$/.exec(url.pathname);
    if (keep && req.method === "POST") {
      keepCalls.push(keep[1]);
      const att = files.get(keep[1]);
      const already = att.kept.state === "kept";
      att.kept = { state: "kept", document_id: "d-" + att.id.slice(-4), reason: "" };
      return json(200, { ...att.kept, already });
    }
    const detail = /^\/v1\/attachments\/([^/]+)$/.exec(url.pathname);
    if (detail) return json(200, files.get(detail[1]));
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      const body = JSON.parse(raw || "{}");
      const sent = (body.attachment_ids ?? []).map((fid) => files.get(fid));
      const question = { id: id(), role: "user", content: body.message, seq: messages.length + 1, edited: false,
        citations: [], claim_evidence: [], as_of: null, tokens_in: 0, tokens_out: 0, created_at: "2026-11-19T10:00:00Z",
        get attachments() { return sent.map((f) => ({ ...f })); } };
      messages.push(question, { id: id(), role: "assistant", content: "Answer: start with one zone.", seq: messages.length + 2,
        edited: false, citations: [], claim_evidence: [], as_of: null, tokens_in: 0, tokens_out: 0, attachments: [],
        created_at: "2026-11-19T10:00:00Z" });
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end([
        sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
        sse("question", { question_id: question.id, edited: false }),
        sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
        sse("token", { text: "Answer: start with one zone.", provisional: false, verified: true, execution_id: "e" }),
        sse("done", { status: "done", verified: true, execution_id: "e", provenance: { evidence: 0 } }),
      ].join(""));
    }
    if (url.pathname === "/v1/documents") {
      return json(200, [{ id: "d1", title: "shop_lease.pdf", collection: "general", source: "Command Centre: shop_lease.pdf",
        source_date: null, version: 1, sensitivity: "company_private", status: "indexed", chunk_count: 1, failure_reason: "",
        created_at: "2026-11-19T10:00:00Z", from_chat: true },
        { id: "d2", title: "pitch_deck.pdf", collection: "general", source: "", source_date: null, version: 1,
          sensitivity: "company_private", status: "indexed", chunk_count: 3, failure_reason: "",
          created_at: "2026-11-19T10:00:00Z", from_chat: false }]);
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? (messages.length ? [{ id: CONV, title: "t" }] : [])
      : url.pathname === `/v1/conversations/${CONV}/agent-activity` ? []
      : url.pathname === `/v1/conversations/${CONV}` ? { id: CONV, title: "t", messages: messages.map((m) => ({ ...m, attachments: m.attachments })) }
      : {};
    return json(200, body);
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
const pdf = (name) => ({ name, mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 test") });

try {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  const composer = () => page.$eval("#attachments, .attachments", (e) => e.innerText).catch(() => "");

  // 1. A document attached: the choice, unticked; nothing kept yet.
  await page.setInputFiles("#file-input", pdf("shop_lease.pdf"));
  await page.waitForSelector(".attachment.ready");
  let text = await composer();
  expect("choice offered", text.includes("Also keep in my Documents") && text.includes("Only you can see them"), JSON.stringify(text));
  expect("consent", keepCalls.length === 0, `kept ${keepCalls.length} file(s) before the founder chose`);
  // Ticked: kept at once.
  await page.click("[data-keep-composer]");   // the chip is redrawn at once ("Keeping…"), so click, not check()
  await page.waitForFunction(() => document.body.innerText.includes("Kept in your Documents"), null, { timeout: 5000 });
  expect("kept", keepCalls.length === 1, `${keepCalls.length} keep call(s)`);

  // 2. A scan: not offered.
  await page.setInputFiles("#file-input", pdf("lease_scan.pdf"));
  await page.waitForFunction(() => document.querySelectorAll(".attachment.ready").length === 2, null, { timeout: 5000 });
  text = await composer();
  expect("scan", text.includes("Scans can't be kept yet") && (await page.$$("[data-keep-composer]")).length === 0, JSON.stringify(text));

  // 3. A third document, left as "Just this chat", then sent; under the question, "Keep … in Documents" keeps it later.
  await page.setInputFiles("#file-input", pdf("pitch_notes.pdf"));
  await page.waitForFunction(() => document.querySelectorAll(".attachment.ready").length === 3, null, { timeout: 5000 });
  await page.fill("#input", "Analyse my lease and give me a 90 day plan for the shop in Bengaluru with a 5 lakh budget");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  expect("just this chat", keepCalls.length === 1, `${keepCalls.length} keep call(s): an unticked file was kept`);
  const offered = await page.$$eval("[data-keep-file]", (bs) => bs.map((b) => b.textContent));
  expect("later", offered.includes("Keep pitch_notes.pdf in Documents"), JSON.stringify(offered));
  await page.click('[data-keep-file]:has-text("pitch_notes.pdf")');
  await page.waitForFunction(() => [...document.querySelectorAll(".file-kept")].some((e) => e.textContent.includes("Kept in your Documents")),
    null, { timeout: 5000 });
  expect("later", keepCalls.length === 2, `${keepCalls.length} keep call(s)`);

  // 4. A reload shows what is kept, and still offers what is not.
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 2, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const row = await page.$eval(".msg-file-keep", (e) => e.innerText).catch(() => "");
  expect("reload", row.includes("shop_lease.pdf: Kept in your Documents") && row.includes("pitch_notes.pdf: Kept in your Documents"),
    JSON.stringify(row));

  // 5. The Documents tab: a kept file says where it came from.
  await page.goto(`${origin}/documents.html`);
  await page.waitForFunction(() => document.body.innerText.includes("shop_lease.pdf"), null, { timeout: 10000 });
  const labels = await page.evaluate(() => document.body.innerText);
  expect("documents tab", (labels.match(/From a chat/g) ?? []).length === 1, "the 'From a chat' label is not on exactly the kept file");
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
console.log("PASS: keeping is a choice per file, scans are not offered, a reload shows what is kept, the Documents tab says so.");
