// Browser end-to-end test, DEF-CC-046 (owner-approved 2026-11-26, SIGN-38, CC_ACTIVITY_AND_TABLES_SPEC.md D1 + D2):
// what a founder READS in the activity line, the small line under it and the status line WHILE an answer is written.
//
// Before the fix (HEAD 7f94de3) the page printed the server's log wording ("Selected model: sarvam/sarvam-105b
// (MULTI_STEP_MISSION)") and the internal key of any step it did not know ("agent_selection", "zzz_step"), and the
// plan line said "Coordinator".
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that streams, event by event:
//   1. a stream recorded from the real Django view (fixtures/def_cc_021/delivered_first.sse), and
//   2. the same stream with every progress stage the server can send, plus the steps legal / operations / product and
//      an unknown step, added before the work starts.
// Every text those three lines ever show is recorded and checked.
//   node tests/browser/def_cc_046_activity_words.e2e.mjs            (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const FIXTURES = fileURLToPath(new URL("./fixtures/def_cc_021/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const QUESTION = "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget and give me a 90 day plan";
const sse = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}`;

// Every progress stage pipeline.py can send, with the server's own (log) wording.
const STAGES = [
  ["PROCESSING_ATTACHMENTS", "completed", "Verified 2 attachment(s) (1 visual)"],
  ["VISION_ANALYSIS", "running", "Analyzing 1 image(s) for visual content (sarvam/sarvam-105b)"],
  ["VISION_ANALYSIS", "completed", "Visual analysis completed (3 findings extracted)"],
  ["PRESENTATION_GENERATION", "running", "Generating structured PowerPoint presentation via python-pptx"],
  ["PRESENTATION_GENERATION", "completed", "Generated 8-slide deck (deck_1234.pptx)"],
  ["IMAGE_GENERATION", "running", "Executing creative visual generation via Creative Studio specialist"],
  ["IMAGE_GENERATION", "completed", "Generated visual asset (image_1234.png)"],
  ["RESPONSE_ASSEMBLY", "running", "Synthesizing final deliverable grounded in visual evidence"],
  ["SOME_FUTURE_STAGE", "running", "Internal: SOME_FUTURE_STAGE via worker_pool"],
];
const EXTRA_STEPS = ["legal", "operations", "product", "zzz_step"];

let events = [];
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      for (const block of events) {          // one event at a time, so every intermediate line is on screen
        res.write(block + "\n\n");
        await new Promise((r) => setTimeout(r, 25));
      }
      return res.end();
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? []
      : url.pathname.startsWith("/v1/conversations/") ? { id: "00000000-0000-0000-0000-000000000000", title: "t", messages: [] }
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

/** Send the question with `blocks` as the stream; return every text the three lines showed, in order. */
async function watch(name, blocks) {
  events = blocks;
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    window.__seen = { line: [], trace: [], status: [] };
    document.addEventListener("DOMContentLoaded", () => {
      const ids = { line: "thinking-text", trace: "activity-trace", status: "status" };
      for (const [key, id] of Object.entries(ids)) {
        const el = document.getElementById(id);
        if (!el) continue;
        const note = () => {
          const t = (el.textContent || "").trim();
          const list = window.__seen[key];
          if (t && list[list.length - 1] !== t) list.push(t);
        };
        new MutationObserver(note).observe(el, { childList: true, characterData: true, subtree: true });
      }
    });
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(`${name}: ${err.message}`));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", QUESTION);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 30000 });
  await page.waitForTimeout(400);
  const seen = await page.evaluate(() => window.__seen);
  await context.close();
  return seen;
}

// Never shown to a founder, on any of the three lines.
const FORBIDDEN = [
  [/sarvam\//i, "a provider/model id"], [/105b/i, "a model id"],
  [/\b[A-Z]{2,}_[A-Z_]{2,}\b/, "an internal stage or category name"],
  [/\b[a-z]+_[a-z_]+\b/, "an internal step key"],
  [/coordinator/i, '"coordinator" (PLAIN-WORDS-01)'],
  [/python-pptx|Creative Studio|Synthesizing|findings extracted|attachment\(s\)|worker_pool/i, "log wording"],
  [/\bVerified \d/, '"Verified" for files (reserved for an answer that passed the checks)'],
];
function check(name, seen) {
  for (const [where, texts] of Object.entries(seen)) {
    for (const text of texts) {
      for (const [pattern, what] of FORBIDDEN) {
        expect(name, !pattern.test(text), `the ${where} line read ${JSON.stringify(text)}: ${what}`);
      }
    }
  }
  for (const text of seen.line) {
    expect(name, !/^[a-z_]+$/.test(text), `the activity line read the bare key ${JSON.stringify(text)}`);
  }
}

try {
  const recorded = (await readFile(join(FIXTURES, "delivered_first.sse"), "utf-8"))
    .split(/\r?\n\r?\n/).map((b) => b.trim()).filter(Boolean);

  // 1. The recorded real stream.
  {
    const precondition = recorded.some((b) => b.includes("Selected model: sarvam/"));
    expect("recorded stream", precondition, "precondition: the fixture carries the server's \"Selected model\" message");
    const seen = await watch("recorded stream", recorded);
    check("recorded stream", seen);
    expect("recorded stream", seen.status.includes("Choosing how to answer"),
      `the status line never read "Choosing how to answer": ${JSON.stringify(seen.status)}`);
    expect("recorded stream", seen.line.includes("Choosing the specialists"),
      `the activity line never read "Choosing the specialists": ${JSON.stringify(seen.line)}`);
    console.log(`recorded stream: line ${JSON.stringify(seen.line)}\n  trace ${JSON.stringify(seen.trace)}\n  status ${JSON.stringify(seen.status)}`);
  }

  // 2. Every stage, plus the steps the line did not know.
  {
    const at = recorded.findIndex((b) => b.includes('"node": "context"'));
    const extra = [
      ...STAGES.map(([stage, status, message]) => sse("lifecycle", { stage, status, message, execution_id: "0" })),
      ...EXTRA_STEPS.map((node) => sse("step", { node, status: "running", tokens: 0, tools: [] })),
    ];
    const seen = await watch("every stage", [...recorded.slice(0, at), ...extra, ...recorded.slice(at)]);
    check("every stage", seen);
    for (const words of ["Your files are ready", "Looking at your pictures", "Making your slides", "Your picture is ready",
      "Putting the answer together"]) {
      expect("every stage", seen.status.includes(words), `the status line never read "${words}": ${JSON.stringify(seen.status)}`);
    }
    for (const words of ["Legal & Compliance is checking the rules", "Operations is planning the day-to-day work",
      "Product is shaping the roadmap", "Splitting the work between specialists"]) {
      expect("every stage", seen.line.includes(words), `the activity line never read "${words}": ${JSON.stringify(seen.line)}`);
    }
    console.log(`every stage: line ${JSON.stringify(seen.line)}\n  status ${JSON.stringify(seen.status)}`);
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
console.log("PASS: while an answer is written, the activity, small and status lines read only plain words.");
