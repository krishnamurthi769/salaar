// Browser end-to-end test, DEF-CC-044 (owner-approved 2026-11-26, SIGN-38, CC_ACTIVITY_AND_TABLES_SPEC.md T1 + T2):
// a table, chart or set of figures the model writes as data is drawn, or, when its data is broken, replaced by a quiet
// note with the data kept closed behind "Show the data". Raw data text never shows in the answer.
//
// The cases are the shapes found in the owner's saved answers (read-only replay, 2026-11-26: 28 of 99 blocks shown raw
// on HEAD 7f94de3), rewritten with neutral figures:
//   A    the tag, a description and the data on one line, as SALAAR's own prompt shows it ("```table  rows ... — {...}")
//   A+B  the same, with a stray quote between rows - drawn since the owner allowed the narrow repair (2026-12-03,
//        SIGN-49, DEF-CC-062), each figure beside its own item
//   B    a normal block with a stray quote and an unbalanced bracket - drawn, likewise
//   Bx   a row missing its "[" - still not drawn: it stays behind the note (the original T2 case)
//   AA   two described blocks in a row: HEAD showed its internal placeholder ("\u0000BLOCK0\u0000steps ...") as text
//   tail a normal block whose closing fence has text after it: HEAD showed its placeholder as text
//   ok   a normal block, drawn on HEAD too
//   code ordinary JSON a founder asked for: stays a code listing
// Runs the REAL index.html + chat.js + markdown.js in headless Chromium against a stub API that streams the answer.
//   node tests/browser/def_cc_044_tables.e2e.mjs            (exit code 0 = pass, 1 = fail)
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
const F = "```";

const CASES = {
  A: `Here is the split.\n\n${F}table    rows of related values  — {"title":"Startup budget","columns":["Item","Amount"],"rows":[["Rent","₹20,000"],["Stock","₹30,000"]]}\n${F}\n\nKeep the rent low.`,
  A_chart: `Shares:\n\n${F}chart   Market share — {"title":"Market share (est.)","series":[{"label":"Shop A","value":"35%"},{"label":"Shop B","value":"30%"}]}\n${F}\n\nThe field is thin.`,
  AB: `The money:\n\n${F}table   Budget allocation — {"title":"Budget","columns":["Category","Amount"],"rows":[["App","1,50,000"],"["Marketing","2,00,000"]]}\n${F}\n\nStart small.`,
  B: `Margin:\n\n${F}table\n{"title":"Gross margin","columns":["Item","Amount"],"rows":[["Average order","₹320"],"["Food cost","₹102"]}\n${F}\n\nThat is healthy.`,
  Bx: `Budget:\n\n${F}table\n{"title":"Budget","columns":["Category","Amount"],"rows":[["App","1,50,000"],"Marketing","2,00,000"]]}\n${F}\n\nStart small.`,
  AA: `Figures and a plan.\n\n${F}cards    key figures at a glance — {"title":"Key figures","items":[{"label":"Budget","value":"₹1,00,000","note":"cash in hand"}]}\n${F}\n\n${F}steps    a plan over time        — {"title":"90-day plan","items":[{"when":"Days 1-30","what":"Find a kitchen","detail":"Shared space first."}]}\n${F}\n\nDo this next.`,
  tail: `Key figures:

${F}cards
{"title":"Key figures","items":[{"label":"Rent","value":"₹24,000","note":"a month"}]}
${F} That is the monthly cost.`,
  ok: `Key figures:\n\n${F}cards\n{"title":"Key figures","items":[{"label":"Budget","value":"₹5,00,000","note":"total"}]}\n${F}\n\nThat is all.`,
  code: `Use this config:\n\n${F}json\n{"name": "shop", "version": 2}\n${F}\n\nSave it as shop.json.`,
};

let current = "";
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname.startsWith("/v1/")) {
    if (url.pathname === "/v1/chat" && req.method === "POST") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      res.write(sse("conversation", { conversation_id: "00000000-0000-0000-0000-000000000000", title: "t" }));
      res.write(sse("token", { text: current }));
      res.write(sse("verification", { stage: "answer", passed: true, status: "PASS", checked: 0 }));
      res.write(sse("done", { status: "done", verified: true }));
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

/** Ask, with `answer` as the model's text; return what the founder sees in the answer. */
async function read(name, answer) {
  current = answer;
  const context = await browser.newContext();
  await context.addInitScript(() => {
    window.SALAAR_CONFIG = { apiBase: "", demo: false };
    sessionStorage.setItem("salaar.access", "test-token");
  });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(`${name}: ${err.message}`));
  await page.goto(`${origin}/index.html`);
  await page.waitForSelector("#input");
  await page.fill("#input", "Give me the numbers for a small cloud kitchen");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => !document.getElementById("send").disabled, null, { timeout: 30000 });
  await page.waitForTimeout(300);
  const seen = await page.evaluate(() => {
    const answers = document.querySelectorAll("article.msg.assistant");
    const a = answers[answers.length - 1];
    if (!a) return null;
    return {
      text: a.innerText,                                    // what is on screen: a closed <details> keeps its data out
      content: a.textContent,                               // the words, before CSS capitals (figcaptions are upper-cased)
      html: a.innerHTML,
      tables: a.querySelectorAll("figure.viz table").length,
      rows: [...a.querySelectorAll("figure.viz table tbody tr")].map((tr) => [...tr.cells].map((c) => c.textContent.trim())),
      drawn: a.querySelectorAll("figure.viz:not(.viz-undrawn)").length,
      notes: [...a.querySelectorAll(".viz-undrawn-note")].map((n) => n.textContent.trim()),
      closed: [...a.querySelectorAll("details.viz-undrawn-data")].every((d) => !d.open),
      kept: [...a.querySelectorAll("details.viz-undrawn-data pre")].map((p) => p.textContent),
      summary: [...a.querySelectorAll("details.viz-undrawn-data summary")].map((s) => s.textContent.trim()),
      code: [...a.querySelectorAll("pre.md-code")].filter((p) => !p.closest("details")).map((p) => p.textContent),
    };
  });
  await context.close();
  return seen;
}

const RAW = /"(title|columns|rows|series|items)"\s*:|\{\s*"title"/;
function noRaw(name, seen) {
  expect(name, seen, "no answer was shown");
  if (!seen) return false;
  expect(name, !RAW.test(seen.text), `raw data is visible in the answer: ${JSON.stringify(seen.text.slice(0, 200))}`);
  expect(name, !seen.html.includes("\u0000") && !/BLOCK\d/.test(seen.text), "an internal placeholder is visible");
  return true;
}

try {
  {
    const seen = await read("A", CASES.A);
    if (noRaw("A (description on the tag line)", seen)) {
      expect("A", seen.tables === 1, `expected the table drawn, found ${seen.tables} tables`);
      expect("A", seen.content.includes("Startup budget") && seen.content.includes("₹20,000"), "the table's title or figures are missing");
      expect("A", !seen.content.includes("rows of related values"), "the copied prompt description is shown");
    }
  }
  {
    const seen = await read("A_chart", CASES.A_chart);
    if (noRaw("A (chart)", seen)) {
      expect("A (chart)", seen.drawn === 1 && seen.notes.length === 0, `expected one drawn chart, found ${seen.drawn} drawn / ${seen.notes.length} notes`);
      expect("A (chart)", seen.content.includes("Shop A"), "the chart's labels are missing");
    }
  }
  // DEF-CC-062 (owner decision 2026-12-03): the stray-quote slips are drawn, each figure beside its own item.
  for (const [key, label, item, figure] of [["AB", "A+B (stray quote)", "Marketing", "2,00,000"],
                                            ["B", "B (stray quote, bracket)", "Food cost", "₹102"]]) {
    const seen = await read(key, CASES[key]);
    if (noRaw(label, seen)) {
      expect(label, seen.tables === 1 && seen.notes.length === 0,
        `expected the table drawn, found ${seen.tables} tables / ${JSON.stringify(seen.notes)}`);
      expect(label, seen.rows.some((r) => r[0] === item && r[1] === figure), `${figure} is not beside ${item}: ${JSON.stringify(seen.rows)}`);
    }
  }
  for (const [key, label, figure] of [["Bx", "Bx (a row missing its [)", "2,00,000"]]) {
    const seen = await read(key, CASES[key]);
    if (noRaw(label, seen)) {
      expect(label, seen.notes.length === 1 && seen.notes[0] === "SALAAR wrote a table here that could not be drawn.",
        `expected the note, found ${JSON.stringify(seen.notes)}`);
      expect(label, seen.closed, "the kept data is open");
      expect(label, seen.summary[0] === "Show the data", `the disclosure reads ${JSON.stringify(seen.summary)}`);
      expect(label, seen.kept.length === 1 && seen.kept[0].includes(figure), "the original data is not kept, or was changed");
      expect(label, seen.tables === 0, "broken data was drawn (a repair?)");
    }
  }
  {
    const seen = await read("AA", CASES.AA);
    if (noRaw("AA (two described blocks)", seen)) {
      expect("AA", seen.drawn === 2, `expected both blocks drawn, found ${seen.drawn}`);
      expect("AA", seen.content.includes("90-day plan") && seen.content.includes("Find a kitchen"), "the plan is missing");
    }
  }
  {
    const seen = await read("tail", CASES.tail);
    if (noRaw("tail (text after the closing fence)", seen)) {
      expect("tail", seen.drawn === 1, `expected one drawn block, found ${seen.drawn}`);
      expect("tail", seen.content.includes("That is the monthly cost."), "the sentence after the block is missing");
    }
  }
  {
    const seen = await read("ok", CASES.ok);
    if (noRaw("ok (normal block)", seen)) expect("ok", seen.drawn === 1, `expected one drawn block, found ${seen.drawn}`);
  }
  {
    const seen = await read("code", CASES.code);
    expect("code", seen && seen.code.length === 1 && seen.code[0].includes('"name": "shop"'),
      `ordinary JSON is no longer a code listing: ${JSON.stringify(seen?.code)}`);
    expect("code", seen && seen.notes.length === 0, "ordinary JSON was called a table that could not be drawn");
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
console.log("PASS: data the model writes for a visual is drawn, or kept behind a note; never shown raw.");
