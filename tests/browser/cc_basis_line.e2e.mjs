// Browser end-to-end test, master prompt Phase 1 item 2 (owner-approved 2026-11-18, SIGN-23): the line under an
// answer says what it was based on, in words that are true in every case.
//
// Before (308646a) the line never appeared: renderBasis returned unless a line already existed. Its wording would have
// called official records, public documents and image findings "your documents".
//
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/cc_basis_line.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "b4b4b4b4-2222-3333-4444-555555555555";

function answer({ evidence, unreadable = [], citations = [], blocked = false }) {
  const parts = [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e1" }),
    sse("plan", { mode: "answer", tier: "fast", agents: [], reason: "x", provider: "sarvam", model: "sarvam-105b",
      is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    ...citations.map((c) => sse("citation", c)),
  ];
  if (blocked) {
    parts.push(sse("verification", { stage: "answer", passed: false, status: "BLOCK", violations: [], execution_id: "e1" }));
    parts.push(sse("warning", { code: "critic_blocked_deliverable", reasons: ["unsupported_claims"],
      message: "SALAAR blocked this answer because 1 of its 2 checked claims are not supported by the sources it was given." }));
    parts.push(sse("done", { status: "failed_verification", verified: false, execution_id: "e1",
      provenance: { evidence, basis: "documents", unreadable } }));
  } else {
    parts.push(sse("token", { text: "Your monthly rent is Rs 18,000.", provisional: false }));
    parts.push(sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e1" }));
    parts.push(sse("done", { status: "done", verified: true, execution_id: "e1", citations,
      provenance: { evidence, basis: evidence ? "documents" : "general knowledge", unreadable } }));
  }
  return parts.join("");
}

const CITES = [
  { title: "lease.pdf · page 2", source: "Attachment: lease.pdf", source_ref: "lease.pdf · page 2" },
  { title: "lease.pdf · page 3", source: "Attachment: lease.pdf", source_ref: "lease.pdf · page 3" },
  { title: "RBI: Interest rate notice", source: "RBI (https://rbi.org.in)", source_ref: "RBI" },
];

let stream = "";
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.write(stream);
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
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

async function read(streamText) {
  stream = streamText;
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "What's my monthly rent?");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled);
  await page.waitForTimeout(300);
  const seen = await page.evaluate(() => {
    const answers = document.querySelectorAll("article.msg.assistant");
    const a = answers[answers.length - 1];
    const lines = [...a.querySelectorAll(".basis")].map((p) => p.textContent);
    const basis = a.querySelector(".basis");
    const list = a.querySelector(".citations");
    const above = basis && list ? Boolean(basis.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING) : null;
    return { lines, above };
  });
  await context.close();
  return seen;
}

try {
  {
    const s = await read(answer({ evidence: 3, citations: CITES }));
    expect("grounded", s.lines.length === 1 && s.lines[0] === "Based on 3 passages from 2 files, listed below.",
      `reads ${JSON.stringify(s.lines)}`);
    expect("grounded", s.above === true, "the line is not above the list of sources it points to");
    expect("grounded", !s.lines.join(" ").includes("your documents"), "calls every source \"your documents\"");
  }
  {
    const s = await read(answer({ evidence: 1, citations: CITES.slice(0, 1) }));
    expect("one passage", s.lines[0] === "Based on 1 passage from 1 file, listed below.", `reads ${JSON.stringify(s.lines)}`);
  }
  {
    const s = await read(answer({ evidence: 0 }));
    expect("general knowledge", s.lines.length === 1
      && s.lines[0] === "Answered from general knowledge, not from your documents.", `reads ${JSON.stringify(s.lines)}`);
  }
  {
    const s = await read(answer({ evidence: 2, citations: CITES.slice(0, 2), unreadable: ["scan.pdf"] }));
    expect("unreadable file", s.lines[0] === 'Based on 2 passages from 1 file, listed below. Could not read "scan.pdf": no text in it (a scan or pictures of pages).',
      `reads ${JSON.stringify(s.lines)}`);
  }
  {
    const s = await read(answer({ evidence: 3, citations: CITES, blocked: true }));
    expect("blocked answer", s.lines.length === 0, `a blocked answer has a basis line: ${JSON.stringify(s.lines)}`);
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
console.log("PASS: the basis line appears once, above its sources, in words that are true in every case.");
