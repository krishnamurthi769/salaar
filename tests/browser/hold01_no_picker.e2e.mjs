// Browser end-to-end test, HOLD-01 option D (owner-approved 2026-11-18, SIGN-21): the work timeline is in, the team
// picker is not, and the timeline never claims more than happened.
//
//  1. No picker: with a real roster, the rail has no pick buttons or agent cards and no selected-team strip appears; a
//     send carries `agents` only when the founder typed an @mention (exactly as before).
//  2. The header ends in a finished state, never "working…", after a blocked answer, an error or a stop.
//  3. A Critic WARNING (sent with passed: true) is "Advisory — check these" in the timeline, never "Critic verified".
//  4. DEF-CC-010: a restored conversation whose last answer was blocked never says "Answer delivered earlier".
//
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API (no Django, no model).
//   node tests/browser/hold01_no_picker.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const CONV = "a1a1a1a1-2222-3333-4444-555555555555";
const ROSTER = [
  { name: "retrieval", role: "Research Agent", kind: "specialist", purpose: "Finds evidence.", tools: ["search"] },
  { name: "analysis", role: "Finance Agent", kind: "specialist", purpose: "Numbers.", tools: [] },
  { name: "critic", role: "Critic", kind: "verifier", purpose: "Checks the work.", tools: [] },
];

function run({ verification, warning, done, error }) {
  return [
    sse("conversation", { conversation_id: CONV, title: "t", execution_id: "e1" }),
    sse("plan", { mode: "answer", tier: "strong", agents: ["retrieval"], reason: "The question needs evidence.",
      provider: "sarvam", model: "sarvam-105b", is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    sse("run", { run_id: "r1", workers: ["retrieval"] }),
    sse("step", { node: "retrieval", status: "running", tools: [] }),
    sse("step", { node: "retrieval", status: "done", tools: [] }),
    ...(verification ? verification.map((v) => sse("verification", { execution_id: "e1", ...v })) : []),
    ...(warning ? [sse("warning", warning)] : []),
    ...(error ? [sse("error", error)] : []),
    ...(done ? [sse("done", { execution_id: "e1", ...done })] : []),
  ].join("");
}

let stream = "";
let history = { id: CONV, title: "t", messages: [] };
const posted = [];
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      let body = ""; for await (const c of req) body += c;
      posted.push(JSON.parse(body));
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.write(stream);
      return res.end();
    }
    const body = url.pathname === "/v1/agents" ? { agents: ROSTER, count: ROSTER.length }
      : url.pathname === "/v1/conversations" ? { count: 1, results: [{ id: CONV, title: "t" }] }
      : url.pathname.endsWith("/agent-activity") ? []
      : url.pathname.startsWith("/v1/conversations/") ? history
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

async function open({ restore = false } = {}) {
  const context = await browser.newContext();
  await context.addInitScript((restoreIt) => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    if (restoreIt) sessionStorage.setItem("salaar.conversation", "a1a1a1a1-2222-3333-4444-555555555555");
  }, restore);
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.waitForTimeout(400);
  return { page, context };
}

async function ask(page, text) {
  await page.fill("#input", text);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled);
  await page.waitForTimeout(300);
  return page.evaluate(() => {
    const panels = document.querySelectorAll(".agents.worktimeline");
    const p = panels[panels.length - 1];
    if (!p) return null;
    const stage = (k) => {
      const li = p.querySelector(`[data-stage="${k}"]`);
      return li ? { title: li.querySelector(".wt-title").textContent, state: li.dataset.state } : null;
    };
    return { header: p.querySelector('[data-role="summary"]').textContent,
             verification: stage("verification"), delivered: stage("delivered") };
  });
}

try {
  // 1. No picker.
  {
    stream = run({ verification: [{ stage: "answer", passed: true, status: "PASS" }], done: { status: "done", verified: true } });
    const { page, context } = await open();
    const rail = await page.evaluate(() => ({
      pick: document.querySelectorAll(".agent-pick").length,
      cards: document.querySelectorAll(".agent-card").length,
      strip: !!document.getElementById("selected-agents"),
      mode: document.getElementById("agents")?.dataset?.mode ?? document.querySelector("[data-mode]")?.dataset.mode ?? null,
    }));
    expect("no picker", rail.pick === 0 && rail.cards === 0 && !rail.strip && rail.mode !== "directory",
      `found picker UI: ${JSON.stringify(rail)}`);
    posted.length = 0;
    await ask(page, "What should I check before signing a lease?");
    expect("no picker", posted.length === 1 && !("agents" in posted[0]),
      `a plain send carried agents: ${JSON.stringify(posted[0])}`);
    await context.close();
  }

  // 2. The header ends after a block and after an error.
  {
    stream = run({ verification: [{ stage: "answer", passed: false, status: "BLOCK", violations: [], summary: "x" }],
      warning: { code: "critic_blocked_deliverable", reasons: ["unsupported_claims"], message: "Blocked." },
      done: { status: "failed_verification", verified: false } });
    const { page, context } = await open();
    const blocked = await ask(page, "Analyse the risks in this lease");
    expect("header after a block", blocked && blocked.header !== "working…" && blocked.header === "blocked",
      `header reads ${JSON.stringify(blocked?.header)}`);
    stream = run({ error: { code: "internal_error", message: "Something went wrong.", retryable: true } });
    const failed = await ask(page, "Analyse the risks in this lease again");
    expect("header after an error", failed && failed.header === "failed", `header reads ${JSON.stringify(failed?.header)}`);
    expect("header after an error", failed?.delivered?.state === "failed",
      `last stage ${JSON.stringify(failed?.delivered)}`);
    await context.close();
  }

  // 3. A Critic WARNING is advisory, never "verified", in the timeline.
  {
    stream = run({ verification: [{ stage: "critic_agent", verdict: "WARNING", passed: true },
                                  { stage: "answer", passed: true, status: "PASS_WITH_DISCLOSURES", verdict: "WARNING" }],
      done: { status: "done", verified: true } });
    const { page, context } = await open();
    const advisory = await ask(page, "Give me a 90 day plan");
    expect("critic warning", advisory?.verification?.title === "Advisory — check these",
      `verification stage ${JSON.stringify(advisory?.verification)}`);
    expect("critic warning", advisory?.header === "advisory", `header reads ${JSON.stringify(advisory?.header)}`);
    await context.close();
  }

  // 4. DEF-CC-010: a restored blocked answer is never "delivered".
  {
    history = { id: CONV, title: "t", messages: [
      { id: "m1", role: "user", content: "Analyse my lease", seq: 1, citations: [] },
      { id: "m2", role: "assistant", seq: 2, citations: [],
        content: "[DELIVERABLE BLOCKED - EXECUTION e1]: SALAAR blocked this answer because 1 of its 3 checked claims are not supported by the sources it was given." },
    ] };
    const { page, context } = await open({ restore: true });
    await page.waitForSelector(".agents.worktimeline [data-stage=\"delivered\"]", { timeout: 15000 });
    const last = await page.evaluate(() => {
      const li = document.querySelector('.agents.worktimeline [data-stage="delivered"]');
      return { title: li.querySelector(".wt-title").textContent, state: li.dataset.state };
    });
    expect("restored blocked answer", last.title === "Blocked before delivery (earlier)" && last.state === "failed",
      `last stage ${JSON.stringify(last)}`);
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
console.log("PASS: the timeline is in, the picker is not, and the timeline claims only what happened.");
