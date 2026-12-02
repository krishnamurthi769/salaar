// Test, DEF-CC-062 (SIGN-49, measured 2026-12-02): a table the model writes with one of two common slips is drawn;
// anything else stays behind the "could not be drawn" note.
// Of 133 saved visual blocks, 18 did not parse; the narrow repair draws 13 of them and none is altered: it only drops a
// stray quote between rows and balances ] / } outside strings, and a repaired table is drawn only when every row is
// as wide as its header. Runs the REAL visuals.js in Node (no browser needed).
//   node tests/browser/def_cc_062_table_repair.e2e.mjs      (exit code 0 = pass, 1 = fail)
import { pathToFileURL, fileURLToPath } from "node:url";

const visuals = await import(pathToFileURL(fileURLToPath(new URL("../../frontend/assets/visuals.js", import.meta.url))).href);
const { parseVisualSpec } = visuals;
const failures = [];
const expect = (name, ok, detail = "") => { if (!ok) failures.push(`${name}: ${detail}`); };

// 1. The stray quote between rows (seen in the lease, Telugu, hiring and student answers).
const stray = '{"title":"Upfront cash","columns":["Item","Amount","Note"],"rows":[["Security deposit","2,88,000","6 months\' rent"],"["First month rent","48,000","Due by the 5th"]]}';
const a = parseVisualSpec(stray);
expect("stray quote: drawn", a && a.rows.length === 2, JSON.stringify(a));
expect("stray quote: nothing altered", a && a.rows[1][0] === "First month rent" && a.rows[0][2] === "6 months' rent", JSON.stringify(a?.rows));

// 2. A missing final brace, and one too many.
const missing = '{"title":"Break-even","columns":["Metric","Value"],"rows":[["Orders a month","667"],["Orders a day","22.2"]]';
expect("missing brace: drawn", parseVisualSpec(missing)?.rows?.length === 2, JSON.stringify(parseVisualSpec(missing)));
const extra = '{"title":"Payback","columns":["Metric","Value","How"],"rows":[["Profit","₹16,200","25,200 - 9,000"]]}}';
expect("extra brace: drawn", parseVisualSpec(extra)?.rows?.[0]?.[1] === "₹16,200", JSON.stringify(parseVisualSpec(extra)));

// 3. Never drawn: rows of uneven width after a repair (a shifted table would mislead), quotes inside text, garbage.
const uneven = '{"title":"Daily","columns":["A","B","C"],"rows":[["1","2","3"],"["4","5"]]}';
expect("uneven rows: not drawn", parseVisualSpec(uneven) === null, JSON.stringify(parseVisualSpec(uneven)));
const innerQuotes = '{"title":"Plan","items":[{"when":"Week 1","what":"Offer a "first 50 free" deal"}]}';
expect("quotes inside text: not drawn", parseVisualSpec(innerQuotes) === null);
expect("garbage: not drawn", parseVisualSpec("not a table at all") === null);

// 4. A valid block is untouched.
const valid = { title: "T", columns: ["A"], rows: [["x"]] };
expect("valid: same", JSON.stringify(parseVisualSpec(JSON.stringify(valid))) === JSON.stringify(valid));

if (failures.length) {
  console.error("FAIL\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: the two common table slips are drawn unchanged; uneven or ambiguous blocks stay behind the note.");
