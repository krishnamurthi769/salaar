// Browser end-to-end test, Command Centre item 5 (owner-approved 2026-11-19, SIGN-29): Regenerate answers the latest
// question again in place - no second copy of the question - on any kind of latest answer, live and after a reload.
// Edit replaces a question in place, and everything after it; the edited question says "edited". Edit and
// Regenerate are off while an answer is being written. After each, a reload shows exactly what the screen showed.
//
// Runs the REAL index.html + chat.js in headless Chromium against a stub API that keeps a conversation the way the
// server does: stored ids, replaced messages hidden, a `question` event with the stored id.
//   node tests/browser/cc_edit_regenerate.e2e.mjs                (exit code 0 = pass, 1 = fail)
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
const CONV = "e5e5e5e5-5555-5555-5555-555555555555";
const Q1 = "Plan a tiffin service for hostel students in Hyderabad";
const Q1_EDITED = "Plan a tiffin service for hostel students in Pune";
const Q2 = "Please clarify the pricing for me";
const BLOCKED = "SALAAR blocked this answer because 3 of its 3 checked claims are not supported by the sources it was given.";

// ---------------------------------------------------------------- a stub that stores like the server
let messages = [], nextId = 1, answers = 0;
const requests = [];
const id = () => `00000000-0000-0000-0000-${String(nextId++).padStart(12, "0")}`;
const live = () => messages.filter((m) => !m.replaced);
const add = (role, content, extra = {}) => {
  const m = { id: id(), role, content, seq: messages.length + 1, tokens_in: 0, tokens_out: 0, as_of: null, citations: [],
    claim_evidence: [], edited: false, created_at: "2026-11-19T10:00:00Z", ...extra };
  messages.push(m);
  return m;
};

function answerEvents(question) {
  const head = [sse("conversation", { conversation_id: CONV, title: Q1, execution_id: "e" })];
  if (/clarify/i.test(question.content)) {
    const text = "Which city and what budget do you have in mind?";
    add("assistant", text);
    return head.concat([sse("question", { question_id: question.id, edited: question.edited }),
      sse("clarify", { message: text, questions: [text] }), sse("done", { status: "done", execution_id: "e" })]);
  }
  if (/block/i.test(question.content)) {
    add("assistant", `[DELIVERABLE BLOCKED - EXECUTION e]: ${BLOCKED}`);
    return head.concat([sse("question", { question_id: question.id, edited: question.edited }),
      sse("plan", { mode: "answer", tier: "strong", agents: [], reason: "t", provider: "sarvam", model: "sarvam-105b",
        is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
      sse("verification", { stage: "answer", passed: false, status: "BLOCK", violations: [], findings: [], execution_id: "e" }),
      sse("warning", { code: "critic_blocked_deliverable", reason: "unsupported_claims", reasons: ["unsupported_claims"],
        message: BLOCKED, execution_id: "e", violations: [] }),
      sse("done", { status: "failed_verification", verified: false, execution_id: "e" })]);
  }
  answers += 1;
  const text = `Answer ${answers}: start with one zone and interview ten customers this week.`;
  add("assistant", text);
  return head.concat([sse("question", { question_id: question.id, edited: question.edited }),
    sse("plan", { mode: "answer", tier: "fast", agents: [], reason: "This is one clear question, so a focused answer is enough.",
      provider: "sarvam", model: "sarvam-105b", is_simulated: false, estimated_cost_inr: 0, estimated_tokens: 1 }),
    sse("verification", { stage: "answer", passed: true, status: "PASS", execution_id: "e" }),
    sse("token", { text, provisional: false, verified: true, execution_id: "e" }),
    sse("done", { status: "done", verified: true, execution_id: "e", provenance: { evidence: 0 } })]);
}

let slowMs = 0;
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      let raw = "";
      for await (const chunk of req) raw += chunk;
      const body = JSON.parse(raw || "{}");
      requests.push(body);
      let question;
      if (body.regenerate_question) {
        question = live().find((m) => m.id === body.regenerate_question);
        for (const m of live()) if (m.seq > question.seq) m.replaced = true;
      } else if (body.edit_of) {
        const old = live().find((m) => m.id === body.edit_of);
        for (const m of live()) if (m.seq >= old.seq) m.replaced = true;
        question = add("user", body.message, { edited: true });
      } else {
        question = add("user", body.message);
      }
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      const events = answerEvents(question);
      res.write(events[0] + events[1]);
      if (slowMs) await new Promise((r) => setTimeout(r, slowMs));
      return res.end(events.slice(2).join(""));
    }
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? (messages.length ? [{ id: CONV, title: Q1 }] : [])
      : url.pathname === `/v1/conversations/${CONV}/agent-activity` ? []
      : url.pathname === `/v1/conversations/${CONV}` ? { id: CONV, title: Q1, messages: live() }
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

// What the founder sees: each message's role and words, whether it says "edited", and where Regenerate is.
const screen = (page) => page.evaluate(() => [...document.querySelectorAll("#transcript article.msg")].map((a) => {
  const role = a.classList.contains("user") ? "You" : "SALAAR";
  const words = (a.querySelector(".text")?.innerText || a.querySelector(".bubble")?.innerText || "")
    .replace(/\s+/g, " ").replace(/↻ Regenerate/g, "").trim().slice(0, 60);
  const edit = a.querySelector("[data-edit-msg]");
  return `${role}${a.querySelector(".msg-edited") ? " (edited)" : ""}: ${words}`
    + `${a.querySelector("[data-regenerate]") ? " [Regenerate]" : ""}${edit && !edit.hidden ? " [Edit]" : ""}`;
}));
const idle = (page) => page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 10000 });
const ask = async (page, text) => { await page.fill("#input", text); await page.press("#input", "Enter"); await idle(page); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const said = (n) => `SALAAR: ${`Answer ${n}: start with one zone and interview ten customers this week.`.slice(0, 60)} [Regenerate]`;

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

  // 1. One question: Edit on it, Regenerate on its answer.
  await ask(page, Q1);
  let now = await screen(page);
  expect("first answer", same(now, [`You: ${Q1} [Edit]`, said(1)]),
    JSON.stringify(now));

  // 2. Regenerate: the same question answered again in place - no second question, no old answer.
  await page.click("[data-regenerate]");
  await idle(page);
  now = await screen(page);
  expect("regenerate", same(now, [`You: ${Q1} [Edit]`, said(2)]),
    JSON.stringify(now));
  expect("regenerate request", requests.at(-1).regenerate_question === live()[0].id && !requests.at(-1).edit_of,
    JSON.stringify(requests.at(-1)));

  // 3. A clarifying reply is the latest answer: Regenerate moves to it, and only it.
  await ask(page, Q2);
  now = await screen(page);
  expect("clarify", now.length === 4 && now[3].endsWith("[Regenerate]") && now.filter((l) => l.includes("[Regenerate]")).length === 1,
    JSON.stringify(now));

  // 4. Edit the first question: Cancel changes nothing; Send replaces it and everything after it.
  await page.click("#transcript article.msg.user [data-edit-msg]");
  expect("edit box", await page.inputValue("#transcript .edit-box textarea") === Q1, "the edit box does not hold the question");
  const sent = requests.length;
  await page.click("[data-edit-cancel]");
  expect("cancel", same(await screen(page), now) && requests.length === sent, "Cancel changed the conversation");
  const back = await page.evaluate(() => {
    const q = document.querySelector("#transcript article.msg.user");
    return { text: q.querySelector(".text").checkVisibility(), box: !!q.querySelector(".edit-box") };
  });
  expect("cancel", back.text && !back.box, `after Cancel the question is ${JSON.stringify(back)}`);
  await page.click("#transcript article.msg.user [data-edit-msg]");
  await page.fill("#transcript .edit-box textarea", Q1_EDITED);
  await page.click("[data-edit-send]");
  await idle(page);
  now = await screen(page);
  expect("edit", same(now, [`You (edited): ${Q1_EDITED} [Edit]`, said(3)]),
    JSON.stringify(now));
  expect("edit request", requests.at(-1).edit_of && requests.at(-1).message === Q1_EDITED, JSON.stringify(requests.at(-1)));

  // 5. A reload shows exactly what the screen showed - Regenerate and "edited" included.
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 2, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  const reloaded = await screen(page);
  expect("reload", same(reloaded, now), `screen ${JSON.stringify(now)} reload ${JSON.stringify(reloaded)}`);

  // 6. Regenerate after a reload, on a blocked answer, then the reload again.
  await ask(page, "Will this block the release?");
  now = await screen(page);
  expect("blocked", now.length === 4 && /blocked/i.test(now[3]) && now[3].endsWith("[Regenerate]"), JSON.stringify(now));
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll("#transcript article.msg").length === 4, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  await page.click("[data-regenerate]");
  await idle(page);
  now = await screen(page);
  expect("regenerate after reload", now.length === 4 && now.filter((l) => l.startsWith("You")).length === 2
    && now[3].endsWith("[Regenerate]"), JSON.stringify(now));

  // 7. While an answer is being written, Edit and Regenerate are off.
  slowMs = 1500;
  await page.fill("#input", "And the marketing plan?");
  await page.press("#input", "Enter");
  await page.waitForTimeout(500);
  const during = await page.evaluate(() => [...document.querySelectorAll("#transcript [data-edit-msg]:not([hidden]), #transcript [data-regenerate]")]
    .map((b) => b.disabled));
  expect("busy", during.length > 0 && during.every(Boolean), `controls while writing: ${JSON.stringify(during)}`);
  await idle(page);
  slowMs = 0;
  const after = await page.evaluate(() => [...document.querySelectorAll("#transcript [data-edit-msg]:not([hidden]), #transcript [data-regenerate]")]
    .map((b) => b.disabled));
  expect("busy", after.length > 0 && after.every((d) => !d), `controls after: ${JSON.stringify(after)}`);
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
console.log("PASS: Regenerate replaces the latest answer in place, Edit replaces from a question on, and a reload agrees.");
