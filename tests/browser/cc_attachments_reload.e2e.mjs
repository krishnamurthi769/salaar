// Browser end-to-end test, Command Centre item 6 (owner-approved 2026-11-19, SIGN-30) and DEF-CC-008 / C-008-3 #2, #3:
// after a reload every question shows the files it was sent with; an image's thumbnail is drawn only when it is an
// inline PNG/JPEG/WebP data URI; an edit carries the original question's files to the edited question, live, and the
// reload agrees.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that stores like the server.
//   node tests/browser/cc_attachments_reload.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "f6f6f6f6-6666-6666-6666-666666666666";
const SAFE = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
const UNSAFE = "data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9ImFsZXJ0KDEpIi8+";
const Q1 = "Analyse my shop lease and plan the first 90 days";
const Q1_EDITED = "Analyse my shop lease and plan the first 120 days";
const Q2 = "And the marketing plan?";

let nextId = 1;
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const file = (filename, extra = {}) => ({ id: id(), filename, content_type: "application/pdf", file_size: 1000,
  is_image: false, thumbnail_data_uri: "", ...extra });
const msg = (role, content, extra = {}) => ({ id: id(), role, content, seq: nextId, tokens_in: 0, tokens_out: 0,
  as_of: null, citations: [], claim_evidence: [], edited: false, attachments: [], created_at: "2026-11-19T10:00:00Z", ...extra });
let messages = [
  msg("user", Q1, { attachments: [file("shop_lease.pdf"),
    file("shopfront.png", { content_type: "image/png", is_image: true, thumbnail_data_uri: SAFE }),
    file("trick.svg.png", { content_type: "image/png", is_image: true, thumbnail_data_uri: UNSAFE })] }),
  msg("assistant", "Answer 1: start with one zone."),
  msg("user", Q2),
  msg("assistant", "Answer 2: run three experiments."),
];

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      let raw = "";
      for await (const chunk of req) raw += chunk;
      const body = JSON.parse(raw || "{}");
      const old = messages.find((m) => m.id === body.edit_of);
      const question = msg("user", body.message, { edited: true, attachments: old.attachments });   // the server's move
      messages = messages.slice(0, messages.indexOf(old)).concat([question, msg("assistant", "Answer 3: start with two zones.")]);
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end([
        sse("conversation", { conversation_id: CONV, title: Q1, execution_id: "e" }),
        sse("question", { question_id: question.id, edited: true }),
        sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
        sse("token", { text: "Answer 3: start with two zones.", provisional: false, verified: true, execution_id: "e" }),
        sse("done", { status: "done", verified: true, execution_id: "e", provenance: { evidence: 0 } }),
      ].join(""));
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? [{ id: CONV, title: Q1 }]
      : url.pathname === `/v1/conversations/${CONV}/agent-activity` ? []
      : url.pathname === `/v1/conversations/${CONV}` ? { id: CONV, title: Q1, messages }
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

// Each question, with the files shown on it: a name, and "[image]" where a thumbnail is drawn.
const questions = (page) => page.evaluate(() => [...document.querySelectorAll("#transcript article.msg.user")].map((a) => {
  const row = a.querySelector(".msg-user-attachment-preview");
  const files = row ? [...row.children].map((c) => c.tagName === "IMG" ? `${c.title} [image:${c.src.slice(0, 15)}]` : c.textContent) : [];
  return `${(a.querySelector(".text")?.textContent || "").slice(0, 40)} | ${files.join(", ") || "no files"}`;
}));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

try {
  const context = await browser.newContext();
  await context.addInitScript((conv) => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    sessionStorage.setItem("salaar.conversation", conv);
  }, CONV);
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 4, null, { timeout: 10000 });
  await page.waitForTimeout(300);

  // 1. A reload: each question with its own files; the safe thumbnail drawn, the unsafe one shown as a name only.
  let now = await questions(page);
  expect("restore", same(now, [
    `${Q1.slice(0, 40)} | shop_lease.pdf, shopfront.png [image:data:image/png;], trick.svg.png`,
    `${Q2} | no files`]), JSON.stringify(now));
  const unsafeImg = await page.$$eval("#transcript img", (imgs) => imgs.filter((i) => i.src.startsWith("data:image/svg")).length);
  expect("unsafe thumbnail", unsafeImg === 0, `${unsafeImg} unsafe thumbnail(s) drawn`);

  // 2. Edit the question with files: the edited question shows them live, and the reload agrees.
  await page.click("#transcript article.msg.user [data-edit-msg]");
  await page.fill("#transcript .edit-box textarea", Q1_EDITED);
  await page.click("[data-edit-send]");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  now = await questions(page);
  expect("edit, live", same(now, [`${Q1_EDITED.slice(0, 40)} | shop_lease.pdf, shopfront.png [image:data:image/png;], trick.svg.png`]),
    JSON.stringify(now));
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 2, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const reloaded = await questions(page);
  expect("edit, reload", same(reloaded, now), `screen ${JSON.stringify(now)} reload ${JSON.stringify(reloaded)}`);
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
console.log("PASS: files come back on their questions, only safe thumbnails are drawn, and an edit keeps its files.");
