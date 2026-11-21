// Browser end-to-end test, DEF-CC-052 (owner-approved 2026-11-21, SIGN-35): the links on a file SALAAR made for the
// founder (a deck to download, an image) use the page's own configured address.
//   - deployed (apiBase ""): the links stay on the page's own address ("/v1/..."), never "localhost";
//   - an absolute apiBase (a local API, as on a developer's machine): the links go to that API, as before;
//   - an absolute URL is left as it is.
// Runs the REAL index.html + chat.js in headless Chromium against a stub API.
//   node tests/browser/def_cc_052_deliverable_link.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "d5d5d5d5-5252-5252-5252-525252525252";
const STREAM = [
  sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e" }),
  sse("deliverable", { kind: "presentation", title: "Pitch deck", outline: ["Problem", "Solution"],
    download_url: "/v1/deliverables/deck-1/download", filename: "pitch_deck.pptx" }),
  sse("deliverable", { kind: "image", title: "Poster", url: "/v1/deliverables/img-1/download", filename: "poster.png" }),
  sse("deliverable", { kind: "image", title: "Hosted", url: "https://cdn.example.test/poster.png", filename: "hosted.png" }),
  sse("token", { text: "Here is your deck.", provisional: false }),
  sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
  sse("done", { status: "done", verified: true, execution_id: "e", provenance: { evidence: 0 } }),
].join("");

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      return res.end(STREAM);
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

async function links(apiBase) {
  const context = await browser.newContext();
  await context.addInitScript((base) => {
    window.SALAAR_CONFIG = { apiBase: base, demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  }, apiBase);
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "Make me a pitch deck");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const found = await page.$$eval(".deliverable-card a[download]", (as) => as.map((a) => a.getAttribute("href")));
  await context.close();
  return found;
}

try {
  const deployed = await links("");
  expect("deployed: links found", deployed.length === 3, JSON.stringify(deployed));
  expect("deployed: links stay on the page's own address",
    deployed[0] === "/v1/deliverables/deck-1/download" && deployed[1] === "/v1/deliverables/img-1/download",
    JSON.stringify(deployed));
  expect("deployed: never localhost", !deployed.some((h) => /localhost/.test(h)), JSON.stringify(deployed));
  expect("deployed: an absolute URL is untouched", deployed[2] === "https://cdn.example.test/poster.png", JSON.stringify(deployed));
  const local = await links(origin);
  expect("absolute apiBase: links go to that API",
    local[0] === `${origin}/v1/deliverables/deck-1/download` && local[1] === `${origin}/v1/deliverables/img-1/download`,
    JSON.stringify(local));
} finally {
  await browser.close();
  server.close();
}
if (pageErrors.length) failures.push(...pageErrors.map((e) => `page error: ${e}`));
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: a made file's links use the page's own address when deployed, the local API locally, and leave absolute URLs alone.");
