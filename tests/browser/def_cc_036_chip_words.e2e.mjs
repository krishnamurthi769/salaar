// Browser end-to-end test, DEF-CC-036 part 3.4 v0.2 (owner-approved 2026-11-18, SIGN-19): the words a founder reads
// about what a document costs. Each attachment chip says what the document adds to each answer (the server's
// `tokens_per_answer`, never a per-page rate); a long document says it is capped; the usage page says the cap, the
// per-specialist addition and how many such answers the balance covers.
//
// Runs the REAL index.html / usage.html + chat.js / usage.js in headless Chromium against a tiny stub API.
//   node tests/browser/def_cc_036_chip_words.e2e.mjs            (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };

let upload = {};
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    const body = url.pathname === "/v1/attachments" && req.method === "POST" ? upload
      : url.pathname === "/v1/usage" ? { balance: 21000, plan: { name: "Free", code: "free", token_quota: 20000 },
        statement: [], subscription: null }
      : url.pathname === "/v1/billing/plans" ? { plans: [] }
      : url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? []
      : {};
    if (url.pathname === "/v1/attachments" && req.method === "POST") { for await (const _ of req) { /* drain */ } }
    res.writeHead(url.pathname === "/v1/attachments" && req.method === "POST" ? 201 : 200,
      { "Content-Type": "application/json" });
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

async function page(path) {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const p = await context.newPage();
  p.on("pageerror", (err) => pageErrors.push(`${path}: ${err.message}`));
  await p.goto(`${origin}/${path}`);
  return { p, context };
}

async function chipFor(response) {
  upload = { id: "a1", filename: "lease.pdf", content_type: "application/pdf", file_size: 70_000, is_image: false,
    thumbnail_data_uri: "", segments: [], pages: response.pages, readable_pages: response.pages, ...response };
  const { p, context } = await page("index.html");
  await p.waitForSelector("#file-input", { state: "attached" });
  await p.setInputFiles("#file-input", { name: "lease.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") });
  await p.waitForSelector(".attachment.ready .attachment-meta");
  const text = (await p.textContent(".attachment.ready .attachment-meta")).trim();
  await context.close();
  return text;
}

function expect(name, ok, detail) { if (!ok) failures.push(`${name}: ${detail}`); }

try {
  const short = await chipFor({ pages: 2, tokens_per_answer: 1312, tokens_per_answer_capped: false });
  console.log(`2-page chip: ${JSON.stringify(short)}`);
  expect("2-page chip", short.includes("adds about 1,300 tokens to each answer"), `reads ${JSON.stringify(short)}`);
  expect("2-page chip", !short.includes("the most a document adds"), "says capped for a short document");
  expect("2-page chip", !/per page/i.test(short), "shows a per-page rate");

  const long = await chipFor({ pages: 60, tokens_per_answer: 6537, tokens_per_answer_capped: true });
  console.log(`60-page chip: ${JSON.stringify(long)}`);
  expect("60-page chip",
    long.includes("adds about 6,500 tokens to each answer (the most a document adds, however long)"),
    `reads ${JSON.stringify(long)}`);
  expect("60-page chip", !/per page/i.test(long), "shows a per-page rate");

  const { p, context } = await page("usage.html");
  await p.waitForSelector("#doc-cost");
  const line = (await p.textContent("#doc-cost")).trim();
  await context.close();
  console.log(`usage page: ${JSON.stringify(line)}`);
  expect("usage page", line === "A document adds at most about 6,500 tokens to each answer that uses it, however long "
    + "it is. Each specialist on the answer adds up to about 1,500 more. Your balance covers about 2 such answers.",
    `reads ${JSON.stringify(line)}`);
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: the founder reads what a document adds per answer, capped, with no per-page rate.");
