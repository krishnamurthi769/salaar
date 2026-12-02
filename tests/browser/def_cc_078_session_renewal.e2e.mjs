// Browser end-to-end test, DEF-CC-078 (SIGN-49, found 2026-12-02 running the project): after the 30-minute access
// token expires, the page renews the session with the refresh token and carries on - it does not sign the person out
// mid-question. When the server refuses the renewal, the person is told the session is over, as before.
//
// Runs the REAL index.html + chat.js + api.js in headless Chromium against a stub API:
// - "old" is an expired access token (every API call answers 401); "new" is valid;
// - /v1/auth/refresh swaps the refresh token "r1" for {access: "new", refresh: "r2"}, and refuses anything else.
//   node tests/browser/def_cc_078_session_renewal.e2e.mjs      (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };
const ANSWER = "A cloud kitchen cooks only for delivery.";
const seen = { refresh: 0, chatAuth: [] };

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    let body = "";
    for await (const chunk of req) body += chunk;
    const json = (code, payload) => { res.writeHead(code, { "Content-Type": "application/json" }); res.end(JSON.stringify(payload)); };
    if (url.pathname === "/v1/auth/refresh") {
      seen.refresh += 1;
      const { refresh } = JSON.parse(body || "{}");
      return refresh === "r1" ? json(200, { access: "new", refresh: "r2" })
        : json(401, { code: "invalid_refresh", message: "This refresh token is no longer valid." });
    }
    const auth = req.headers.authorization || "";
    if (url.pathname === "/v1/chat") seen.chatAuth.push(auth);
    if (auth !== "Bearer new") return json(401, { code: "not_authenticated", message: "Expired." });
    if (url.pathname === "/v1/chat") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.write(`event: token\ndata: ${JSON.stringify({ text: ANSWER })}\n\n`);
      res.write(`event: done\ndata: ${JSON.stringify({ status: "done", conversation_id: "c1" })}\n\n`);
      return res.end();
    }
    const payload = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? [] : {};
    return json(200, payload);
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
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

async function askWith(refreshToken) {
  const context = await browser.newContext();
  await context.addInitScript((r) => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "old");               // expired 30-minute token
    if (r) sessionStorage.setItem("salaar.refresh", r);
  }, refreshToken);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForTimeout(800);
  if (!page.url().includes("login.html")) {
    await page.waitForSelector("#input");
    await page.fill("#input", "What is a cloud kitchen?");
    await page.press("#input", "Enter");
  }
  await page.waitForFunction(() => {
    const a = [...document.querySelectorAll("#transcript article.msg.assistant")].at(-1);
    return a && a.innerText.trim().length > 0 && !document.getElementById("send").disabled;
  }, null, { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(400);
  const seenNow = await page.evaluate(() => ({
    url: location.pathname,
    answer: [...document.querySelectorAll("#transcript article.msg.assistant")].at(-1)?.innerText ?? "",
    access: sessionStorage.getItem("salaar.access"), refresh: sessionStorage.getItem("salaar.refresh"),
  }));
  await context.close();
  return { ...seenNow, errors };
}

try {
  // 1. A refresh token the server accepts: the question is answered; the session is renewed, not ended.
  const renewed = await askWith("r1");
  expect("renewed: answered", renewed.answer.includes(ANSWER), `the answer reads ${JSON.stringify(renewed.answer.slice(0, 160))}`);
  expect("renewed: not signed out", !/session has expired/i.test(renewed.answer), "the page said the session expired");
  expect("renewed: new tokens kept", renewed.access === "new" && renewed.refresh === "r2",
    `access=${renewed.access} refresh=${renewed.refresh}`);
  expect("renewed: chat retried once with the new token",
    seen.chatAuth.filter((a) => a === "Bearer new").length === 1, JSON.stringify(seen.chatAuth));

  // 2. A refresh token the server refuses: the session is over - the person is sent to sign in (or told so), and
  //    both tokens are cleared.
  const refused = await askWith("revoked");
  expect("refused: sent to sign in or told", refused.url.endsWith("login.html") || /session has expired/i.test(refused.answer),
    `url=${refused.url} answer=${JSON.stringify(refused.answer.slice(0, 120))}`);
  expect("refused: tokens cleared", !refused.access && !refused.refresh, `access=${refused.access} refresh=${refused.refresh}`);

  expect("page errors", renewed.errors.length + refused.errors.length === 0, [...renewed.errors, ...refused.errors].join(" | "));
} finally {
  await browser.close();
  server.close();
}
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: an expired 30-minute token is renewed and the question answered; a refused renewal ends the session.");
