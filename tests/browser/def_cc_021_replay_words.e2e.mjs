// Browser end-to-end test, DEF-CC-021 (owner-approved 2026-11-18, SIGN-18): what a founder READS when a request is
// replayed. Assertions are on the visible text and the status line, never on an internal flag.
//
// Before the fix (HEAD 745fe7d, D:/SALAAR_RECOVERY/planning/def_cc_021_evidence/): a blocked answer, retried with the
// same Idempotency-Key, showed the raw "[DELIVERABLE BLOCKED - EXECUTION ...]" text as a normal answer, an empty status
// line and the "Go deeper / Just the risks / Shorter" buttons; an out-of-tokens retry showed the PREVIOUS turn's message.
//
// Runs the REAL index.html + chat.js in headless Chromium against a tiny stub API that serves streams recorded from
// the real Django view (tests/browser/fixtures/def_cc_021/; apps/pipeline/tests/test_def_cc_021_replay.py fails if
// they stop matching what the view produces).
//   node tests/browser/def_cc_021_replay_words.e2e.mjs            (exit code 0 = pass, 1 = fail)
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

let current = "";
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      res.write(current);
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

/** Send the question with `fixture` as the server's stream; return what the founder reads. */
async function read(fixture) {
  current = await readFile(join(FIXTURES, fixture), "utf-8");
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(`${fixture}: ${err.message}`));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", QUESTION);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled);
  await page.waitForTimeout(600);
  const seen = await page.evaluate(() => {
    const answers = document.querySelectorAll("article.msg.assistant");
    const last = answers[answers.length - 1];
    return { text: last ? last.innerText.trim() : "", status: (document.getElementById("status")?.innerText ?? "").trim() };
  });
  await context.close();
  return seen;
}

function expect(name, ok, detail) {
  if (!ok) failures.push(`${name}: ${detail}`);
}
const has = (seen, words) => seen.text.includes(words);
const FINISHED_ANSWER_BUTTONS = ["Go deeper", "Just the risks", "Shorter"];

try {
  // 1. A blocked answer, retried: the founder reads the same block as the first time.
  {
    const first = await read("blocked_first.sse");
    const replay = await read("blocked_replay.sse");
    const reason = "SALAAR blocked this answer because 1 of its 3 checked claims are not supported by the sources it was given.";
    for (const words of ["SALAAR held back this answer", "Not sent", reason]) {   // PLAIN-WORDS-01 (SIGN-31)
      expect("blocked retry", has(replay, words), `does not read "${words}"`);
    }
    expect("blocked retry", replay.status === "Held back by SALAAR's checks", `status line reads "${replay.status}"`);
    for (const words of ["[DELIVERABLE BLOCKED", ...FINISHED_ANSWER_BUTTONS]) {
      expect("blocked retry", !has(replay, words), `reads "${words}"`);
    }
    expect("blocked retry", replay.text === first.text,
      `reads differently from the first time:\n    first:  ${JSON.stringify(first.text)}\n    replay: ${JSON.stringify(replay.text)}`);
    expect("blocked retry", replay.status === first.status, `status "${replay.status}" vs first "${first.status}"`);
    console.log(`blocked retry: ${JSON.stringify(replay.status)} | ${JSON.stringify(replay.text.slice(0, 90))}…`);
  }

  // 2. Out of tokens after an earlier answer, retried: never the earlier turn's message.
  {
    const earlier = await read("limit_earlier_turn.sse");
    const first = await read("limit_first.sse");
    const replay = await read("limit_replay.sse");
    const earlierWords = earlier.text.split("\n").find((l) => l.length > 30)?.slice(0, 40) ?? "";
    expect("out-of-tokens retry", earlierWords.length > 0, "precondition: the earlier answer has text");
    expect("out-of-tokens retry", has(replay, "You have used your token allowance"), "does not read the allowance message");
    expect("out-of-tokens retry", replay.status === "Out of tokens", `status line reads "${replay.status}"`);
    expect("out-of-tokens retry", !has(replay, earlierWords), `reads the earlier turn's "${earlierWords}"`);
    for (const words of FINISHED_ANSWER_BUTTONS) {
      expect("out-of-tokens retry", !has(replay, words), `reads "${words}"`);
    }
    expect("out-of-tokens retry", replay.text === first.text,
      `reads differently from the first time:\n    first:  ${JSON.stringify(first.text)}\n    replay: ${JSON.stringify(replay.text)}`);
    console.log(`out-of-tokens retry: ${JSON.stringify(replay.status)} | ${JSON.stringify(replay.text.slice(0, 90))}…`);
  }

  // 3. A delivered answer, retried: still this run's answer, as a finished answer (unchanged behaviour).
  {
    const replay = await read("delivered_replay.sse");
    expect("delivered retry", has(replay, "Demand for the idea looks real"), "does not read the answer");
    expect("delivered retry", !/fail/i.test(replay.status), `status line reads "${replay.status}"`);
    expect("delivered retry", has(replay, "Go deeper"), "the finished-answer buttons are missing");
    console.log(`delivered retry: ${JSON.stringify(replay.status)} | ${JSON.stringify(replay.text.slice(0, 90))}…`);
  }

  // 4. A record from before the fix: says so, shows nothing old.
  {
    const replay = await read("unrecorded_replay.sse");
    expect("unrecorded retry",
      has(replay, "This request was already handled, but its result wasn't recorded. Ask your question again."),
      `does not read the not-recorded message: ${JSON.stringify(replay.text)}`);
    expect("unrecorded retry", !has(replay, "Demand for the idea"), "reads an earlier answer");
    expect("unrecorded retry", replay.status === "Could not finish", `status line reads "${replay.status}"`);
    for (const words of FINISHED_ANSWER_BUTTONS) {
      expect("unrecorded retry", !has(replay, words), `reads "${words}"`);
    }
    console.log(`unrecorded retry: ${JSON.stringify(replay.status)} | ${JSON.stringify(replay.text.slice(0, 90))}…`);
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
console.log("PASS: a replayed request reads exactly as the run did.");
