// Browser end-to-end test, DEF-CC-012 (SIGN-49, CC_OPEN_LIST_2026-12-01.md): "Try again" is offered only when trying
// again can help. Before: every error but one showed it, even when the server said retrying would not help (a file
// with no readable text, a request too large for the plan), so the founder was invited to repeat a dead end.
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/def_cc_012_try_again.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "12121212-0120-0120-0120-012012012012";
const EXEC = "exec-012";
const stream = (error) => [
  sse("conversation", { conversation_id: CONV, title: "t", execution_id: EXEC }),
  sse("error", { execution_id: EXEC, ...error }),
  sse("done", { status: "failed", execution_id: EXEC }),
];
const CASES = {
  unreadable: { error: { code: "document_unreadable", retryable: false,
    message: "I can't read 'scan.pdf': it has no text in it (a scan or pictures of pages)." }, retry: false },
  tooLarge: { error: { code: "request_too_large", retryable: false, message: "This request is too large for your plan." },
    retry: false },
  provider: { error: { code: "provider_timeout", retryable: true, message: "The model took too long to answer." },
    retry: true },
  older: { error: { code: "provider_error", message: "Something went wrong at the model." }, retry: true },
  changed: { error: { code: "conversation_changed", retryable: false, message: "This conversation changed." }, retry: false },
};
let current = [];
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      current.forEach((chunk) => res.write(chunk));
      return res.end();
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
try {
  for (const [name, { error, retry }] of Object.entries(CASES)) {
    current = stream(error);
    const context = await browser.newContext();
    await context.addInitScript(() => {
      window.SALAAR_CONFIG = { apiBase: "", demo: false };
      sessionStorage.setItem("salaar.access", "test-token");
    });
    const page = await context.newPage();
    page.on("pageerror", (err) => pageErrors.push(`${name}: ${err.message}`));
    await page.goto(`${origin}/index.html`);
    await page.waitForSelector("#input");
    await page.fill("#input", "What does my lease say?");
    await page.press("#input", "Enter");
    await page.waitForFunction(() => document.querySelector("#transcript .failure"), null, { timeout: 10000 });
    const seen = await page.evaluate(() => ({
      text: document.querySelector("#transcript .failure")?.innerText ?? "",
      retry: Boolean(document.querySelector('#transcript .failure [data-role="retry"]')),
    }));
    if (!seen.text.includes(error.message)) failures.push(`${name}: the message is missing: ${seen.text}`);
    if (seen.retry !== retry) failures.push(`${name}: "Try again" ${seen.retry ? "is shown" : "is missing"} (expected ${retry ? "shown" : "hidden"})`);
    await context.close();
  }
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: \"Try again\" appears only when trying again can help.");
