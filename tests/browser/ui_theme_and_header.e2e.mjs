// Browser end-to-end test, UI-THEME-01 + UI-HEADER-01 (SIGN-49, owner 2026-12-02 "check the UI, it also changed from
// before"):
// 1. SALAAR opens in its warm cream light theme on a first visit, even on a computer set to dark mode; a theme the
//    person chose with the button is kept.
// 2. The header fits at every width: nothing runs off the screen, "Command Centre" never wraps, and Sign out is always
//    reachable (in the header, or in the menu where the links collapse). At 1024px it used to be pushed off-screen.
//
// Runs the REAL index.html in headless Chromium against a stub API (signed in, empty account).
//   node tests/browser/ui_theme_and_header.e2e.mjs      (exit code 0 = pass, 1 = fail)
// Without Playwright's pinned browser:  SALAAR_E2E_CHROMIUM=<path to chrome.exe> node tests/browser/...
import http from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const FRONTEND = fileURLToPath(new URL("../../frontend/", import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".json": "application/json" };

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    const body = url.pathname === "/v1/agents" ? { agents: [], count: 0 }
      : url.pathname === "/v1/conversations" ? []
      : url.pathname === "/v1/usage" ? { balance: 13700, plan: "free", plan_name: "Free" } : {};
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
const expect = (name, ok, detail) => { if (!ok) failures.push(`${name}: ${detail}`); };

async function open({ width = 1280, height = 800, colorScheme = "light", storedTheme = null } = {}) {
  const context = await browser.newContext({ viewport: { width, height }, colorScheme });
  await context.addInitScript((stored) => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
    if (stored) localStorage.setItem("salaar.theme", stored);
  }, storedTheme);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("header");
  await page.waitForTimeout(300);
  return { context, page, errors };
}

try {
  // 1. The theme.
  for (const [scheme, stored, want] of [["dark", null, "light"], ["light", null, "light"], ["dark", "dark", "dark"],
                                        ["light", "dark", "dark"]]) {
    const { context, page, errors } = await open({ colorScheme: scheme, storedTheme: stored });
    const theme = await page.evaluate(() => document.documentElement.dataset.theme);
    expect(`theme: computer ${scheme}, chosen ${stored ?? "nothing"}`, theme === want, `opened ${theme}, expected ${want}`);
    expect("page errors", errors.length === 0, errors.join(" | "));
    await context.close();
  }

  // 2. The header at each width.
  for (const width of [375, 768, 1024, 1101, 1180, 1280, 1366]) {
    const { context, page, errors } = await open({ width });
    const seen = await page.evaluate(() => {
      const header = document.querySelector("header");
      const visible = (el) => el && el.getBoundingClientRect().width > 0 && getComputedStyle(el).display !== "none";
      const signOutInHeader = [...header.querySelectorAll("button, a")].find((e) => /Sign out/.test(e.innerText) && visible(e));
      const menu = document.querySelector(".nav-toggle");
      const drawerSignOut = [...document.querySelectorAll("#nav-drawer button")].some((e) => /Sign out/.test(e.innerText));
      const cc = [...header.querySelectorAll(".nav-top a")].find((e) => /Command/.test(e.innerText));
      return {
        overflow: header.scrollWidth > window.innerWidth + 1 || document.documentElement.scrollWidth > window.innerWidth + 1,
        signOutReachable: Boolean(signOutInHeader && signOutInHeader.getBoundingClientRect().right <= window.innerWidth)
          || (visible(menu) && drawerSignOut),
        commandCentreWraps: Boolean(visible(cc) && cc.getBoundingClientRect().height > 40),
        titleWraps: document.querySelector(".chat-head h1").getBoundingClientRect().height > 40,
      };
    });
    expect(`header ${width}px: nothing off-screen`, !seen.overflow, "the page is wider than the window");
    expect(`header ${width}px: Sign out reachable`, seen.signOutReachable, "Sign out is neither in the header nor the menu");
    expect(`header ${width}px: Command Centre on one line`, !seen.commandCentreWraps, "it wraps onto two lines");
    expect(`header ${width}px: Ask Salaar on one line`, !seen.titleWraps, "the title wraps");
    expect("page errors", errors.length === 0, errors.join(" | "));
    await context.close();
  }
} finally {
  await browser.close();
  server.close();
}
if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: SALAAR opens light unless the person chose dark, and the header fits at every width.");
