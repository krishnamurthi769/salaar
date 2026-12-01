// Browser end-to-end test, DEF-009-B part 1 (SIGN-49, CC_OPEN_LIST_2026-12-01.md): a plan answer has no empty card
// under it. The server sends the plan as a "business_blueprint" deliverable; the page had no way to draw that kind and
// showed an empty bordered box. The plan is already in the answer itself. A slide deck still gets its card.
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/def_cc_020_no_empty_plan_card.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "20202020-0200-0200-0200-020020020020";
const EXEC = "exec-020";
const ANSWER = "**Your 90-day plan**\n- Month 1: register with FSSAI and set up the kitchen.\n\n**Do this next:** book the FSSAI application this week.";
const stream = (deliverable) => [
  sse("conversation", { conversation_id: CONV, title: "t", execution_id: EXEC }),
  sse("verification", { stage: "answer", passed: true, status: "PASS_WITH_DISCLOSURES", execution_id: EXEC }),
  sse("token", { text: ANSWER, provisional: false, verified: true, execution_id: EXEC }),
  sse("deliverable", deliverable),
  sse("done", { status: "done", verified: true, execution_id: EXEC, citations: [], provenance: { evidence: 0, basis: "general knowledge" } }),
];
const CASES = {
  plan: { deliverable: { kind: "business_blueprint", title: "90-Day Launch Blueprint", filename: "blueprint_e.md",
    execution_id: EXEC, budget: 500000, summary: "x", content: "## Plan" }, card: false },
  deck: { deliverable: { kind: "presentation", title: "Pitch deck", filename: "deck.pptx", slide_count: 5,
    outline: ["One", "Two"], download_url: "/v1/files/deck.pptx" }, card: true },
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
  for (const [name, { deliverable, card }] of Object.entries(CASES)) {
    current = stream(deliverable);
    const context = await browser.newContext();
    await context.addInitScript(() => {
      window.SALAAR_CONFIG = { apiBase: "", demo: false };
      sessionStorage.setItem("salaar.access", "test-token");
    });
    const page = await context.newPage();
    page.on("pageerror", (err) => pageErrors.push(`${name}: ${err.message}`));
    await page.goto(`${origin}/index.html`);
    await page.waitForSelector("#input");
    await page.fill("#input", "Give me a 90 day plan");
    await page.press("#input", "Enter");
    await page.waitForFunction(() => !document.getElementById("send").disabled
      && document.querySelector("#transcript article.msg.assistant")?.innerText.includes("Your 90-day plan"), null, { timeout: 10000 });
    await page.waitForTimeout(300);
    const cards = await page.evaluate(() => [...document.querySelectorAll("#transcript .deliverable-card")]
      .map((c) => c.innerText.trim()));
    if (card && !(cards.length === 1 && cards[0].includes("Pitch deck"))) failures.push(`${name}: the deck card is missing: ${JSON.stringify(cards)}`);
    if (!card && cards.length) failures.push(`${name}: a card was drawn: ${JSON.stringify(cards)}`);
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
console.log("PASS: no empty card under a plan answer; a slide deck still gets its card.");
