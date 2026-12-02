/**
 * Visual blocks for answers.
 *
 * A model writes a fenced block with a language tag and JSON inside it; this renders it
 * as a real chart, table, set of figures or timeline instead of a wall of prose. It works
 * with any provider — Sarvam included — because it is just text the model already knows
 * how to produce, and it streams like everything else.
 *
 *   ```chart
 *   {"title": "...", "series": [{"label": "Rent", "value": 60000}]}
 *   ```
 *
 * SAFETY: every value is escaped before it reaches the DOM, exactly like the rest of the
 * renderer. A model that emits HTML inside a block gets its HTML shown as text.
 */

import { formatCurrency, formatPercentage, formatSemanticValue } from "./formatters.js";

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);
}

function num(value) {
  if (typeof value === "number") return Number.isFinite(value) ? value : 0;
  const s = String(value ?? "").replace(/[$₹%,\s]/g, "");
  const n = Number(s);
  return Number.isFinite(n) ? n : 0;
}

/** A horizontal bar chart, drawn as HTML so it needs no canvas or library. */
export function chartHtml(spec) {
  const series = Array.isArray(spec?.series) ? spec.series : [];
  if (!series.length) return "";
  const max = Math.max(...series.map((d) => Math.abs(num(d.value))), 1);

  // Semantic type detection: check explicit spec or inspect series context
  let isPercentage = spec?.data_type === "percentage" || spec?.semantic_type === "percentage" || spec?.unit === "%";
  if (!isPercentage && spec?.title) {
    const tLower = String(spec.title).toLowerCase();
    if (tLower.includes("cost split") || tLower.includes("margin") || tLower.includes("break-even") || tLower.includes("share") || tLower.includes("split") || tLower.includes("proportion") || tLower.includes("cost")) {
      const sum = series.reduce((acc, d) => acc + num(d?.value), 0);
      if ((sum >= 0.7 && sum <= 1.05) || (sum >= 90 && sum <= 105) || (series.every((d) => num(d?.value) <= 1.0) && sum > 0)) {
        isPercentage = true;
      }
    }
  }

  const rows = series.map((d) => {
    const value = num(d.value);
    const width = Math.max(1.5, Math.round((Math.abs(value) / max) * 100));

    let shown;
    const itemIsPct = isPercentage || d.semantic_type === "percentage" || d.unit === "%" || String(d?.value).endsWith("%");
    const itemIsCurr = !itemIsPct && (d.semantic_type === "currency" || spec?.data_type === "currency");

    // Guard against Western currency leakage on cost splits / ratios
    const rawValStr = String(d.value ?? "");
    const rawDispStr = String(d.display ?? "");
    if ((rawValStr.startsWith("$") || rawDispStr.startsWith("$")) && (itemIsPct || (spec?.title && /cost|split|margin|break-even|share/i.test(spec.title)) || (value > 0 && value <= 1.0))) {
      shown = formatPercentage(value);
    } else if (itemIsPct) {
      // Never allow "$0.30" when the value is a cost split or percentage
      shown = formatPercentage(value);
    } else if (itemIsCurr) {
      shown = formatCurrency(d.value, d.currency || spec?.currency || "INR");
    } else if (d.display) {
      // Validate d.display against Western currency leakage
      if (String(d.display).startsWith("$") && (itemIsPct || (spec?.title && spec.title.toLowerCase().includes("cost")))) {
        shown = formatPercentage(value);
      } else {
        shown = d.display;
      }
    } else {
      shown = formatSemanticValue(d.value, {
        semanticType: d.semantic_type || spec?.data_type,
        unit: d.unit || spec?.unit,
        currency: d.currency || spec?.currency || "INR",
      });
    }

    return `
      <li class="viz-bar-row">
        <span class="viz-bar-label">${esc(d.label)}</span>
        <span class="viz-bar-track"><span class="viz-bar-fill" style="width:${width}%"></span></span>
        <span class="viz-bar-value">${esc(shown)}</span>
      </li>`;
  }).join("");

  return `
    <figure class="viz viz-chart">
      ${spec.title ? `<figcaption>${esc(spec.title)}</figcaption>` : ""}
      <ul class="viz-bars">${rows}</ul>
      ${spec.note ? `<p class="viz-note">${esc(spec.note)}</p>` : ""}
    </figure>`;
}

/** A table with real alignment — the format most business answers actually want. */
export function tableHtml(spec) {
  const columns = Array.isArray(spec?.columns) ? spec.columns : [];
  const rows = Array.isArray(spec?.rows) ? spec.rows : [];
  if (!columns.length || !rows.length) return "";

  return `
    <figure class="viz viz-table">
      ${spec.title ? `<figcaption>${esc(spec.title)}</figcaption>` : ""}
      <div class="viz-scroll">
        <table>
          <thead><tr>${columns.map((c) => `<th scope="col">${esc(c)}</th>`).join("")}</tr></thead>
          <tbody>${rows.map((row) => `
            <tr>${(Array.isArray(row) ? row : [row])
              .map((cell) => `<td>${esc(cell)}</td>`).join("")}</tr>`).join("")}
          </tbody>
        </table>
      </div>
      ${spec.note ? `<p class="viz-note">${esc(spec.note)}</p>` : ""}
    </figure>`;
}

/** The two or three numbers that matter, big enough to read at a glance. */
export function cardsHtml(spec) {
  const items = Array.isArray(spec?.items) ? spec.items : [];
  if (!items.length) return "";
  return `
    <figure class="viz viz-cards">
      ${spec.title ? `<figcaption>${esc(spec.title)}</figcaption>` : ""}
      <ul class="viz-card-grid">
        ${items.map((item) => `
          <li class="viz-card">
            <span class="viz-card-value">${esc(item.value)}</span>
            <span class="viz-card-label">${esc(item.label)}</span>
            ${item.note ? `<span class="viz-card-note">${esc(item.note)}</span>` : ""}
          </li>`).join("")}
      </ul>
    </figure>`;
}

/** A plan: what happens when. A 90-day answer should look like a sequence, not a list. */
export function stepsHtml(spec) {
  const items = Array.isArray(spec?.items) ? spec.items : [];
  if (!items.length) return "";
  return `
    <figure class="viz viz-steps">
      ${spec.title ? `<figcaption>${esc(spec.title)}</figcaption>` : ""}
      <ol class="viz-timeline">
        ${items.map((item) => `
          <li>
            <span class="viz-step-when">${esc(item.when)}</span>
            <span class="viz-step-body">
              <b>${esc(item.what)}</b>
              ${item.detail ? `<span>${esc(item.detail)}</span>` : ""}
            </span>
          </li>`).join("")}
      </ol>
    </figure>`;
}

/** A workflow diagram: sequential nodes with connectors. */
export function workflowHtml(spec) {
  const nodes = Array.isArray(spec?.nodes) ? spec.nodes : (Array.isArray(spec?.steps) ? spec.steps : []);
  if (!nodes.length) return "";
  return `
    <figure class="viz viz-workflow">
      ${spec.title ? `<figcaption>${esc(spec.title)}</figcaption>` : ""}
      <div class="viz-workflow-flow">
        ${nodes.map((node, i) => `
          <div class="viz-wf-node ${node.status ? `status-${esc(node.status)}` : ""}">
            <span class="viz-wf-step">${i + 1}</span>
            <div class="viz-wf-content">
              <b>${esc(node.title || node.label || node.name || node.what)}</b>
              ${node.desc || node.detail ? `<span>${esc(node.desc || node.detail)}</span>` : ""}
            </div>
          </div>
          ${i < nodes.length - 1 ? '<span class="viz-wf-arrow" aria-hidden="true">&rarr;</span>' : ""}
        `).join("")}
      </div>
      ${spec.note ? `<p class="viz-note">${esc(spec.note)}</p>` : ""}
    </figure>`;
}

/** Document preview card for grounded RAG answers. */
export function docPreviewHtml(spec) {
  if (!spec?.title && !spec?.name) return "";
  const title = spec.title || spec.name;
  const excerpt = spec.excerpt || spec.text || spec.snippet || "";
  const date = spec.date || spec.source_date || "";
  const ref = spec.ref || spec.source_ref || "";
  return `
    <figure class="viz viz-doc-preview">
      <div class="viz-doc-header">
        <span class="viz-doc-badge">&#128196; Source Document</span>
        <b>${esc(title)}</b>
        ${date ? `<span class="muted small">${esc(date)}</span>` : ""}
      </div>
      ${excerpt ? `<blockquote class="viz-doc-excerpt">${esc(excerpt)}</blockquote>` : ""}
      ${ref ? `<span class="viz-doc-ref muted small">Section: ${esc(ref)}</span>` : ""}
    </figure>`;
}

/** Action suggestions / next steps buttons. */
export function actionHtml(spec) {
  const actions = Array.isArray(spec?.actions) ? spec.actions : (Array.isArray(spec?.items) ? spec.items : []);
  if (!actions.length) return "";
  return `
    <figure class="viz viz-actions">
      ${spec.title ? `<figcaption>${esc(spec.title)}</figcaption>` : ""}
      <div class="viz-action-chips">
        ${actions.map((act) => {
          const label = typeof act === "string" ? act : (act.label || act.title || act.text);
          const prompt = typeof act === "object" && act.prompt ? act.prompt : label;
          return `<button type="button" class="btn ghost sm viz-action-btn" data-suggest="${esc(prompt)}">${esc(label)} &rarr;</button>`;
        }).join("")}
      </div>
    </figure>`;
}

/** Warning or risk callout box. */
export function warningHtml(spec) {
  const message = spec?.message || spec?.text || spec?.warning || "";
  if (!message) return "";
  return `
    <figure class="viz viz-callout-warning">
      <div class="viz-warn-badge">&#9888; ${esc(spec.title || "Statutory & Risk Advisory")}</div>
      <p class="viz-warn-msg">${esc(message)}</p>
      ${spec.note ? `<span class="viz-note">${esc(spec.note)}</span>` : ""}
    </figure>`;
}

/** Visual image block with caption. */
export function imageHtml(spec) {
  const url = spec?.url || spec?.src || "";
  if (!url) return "";
  return `
    <figure class="viz viz-image">
      <img src="${esc(url)}" alt="${esc(spec.alt || spec.title || "Visual attachment")}" style="max-width:100%; border-radius:var(--r-sm); border:1px solid var(--line-2);">
      ${spec.title || spec.caption ? `<figcaption style="margin-top:6px; font-size:12.5px; color:var(--ink-2);">${esc(spec.title || spec.caption)}</figcaption>` : ""}
    </figure>`;
}

/** File deliverable block (e.g. generated financial models, exports). */
export function fileDeliverableHtml(spec) {
  const filename = spec?.filename || spec?.name || "Deliverable";
  const format = spec?.format || (filename.split(".").pop() || "file").toUpperCase();
  const summary = spec?.summary || spec?.description || "";
  const meta = spec?.meta || (spec?.sheets ? `${spec.sheets} sheets` : (spec?.pages ? `${spec.pages} pages` : ""));
  return `
    <figure class="viz viz-file-deliverable" style="background:#fff; border:1px solid var(--line-2); border-radius:var(--r-sm); padding:14px 16px; margin:14px 0;">
      <div style="display:flex; align-items:center; justify-content:space-between; gap:12px;">
        <div style="display:flex; align-items:center; gap:10px;">
          <span style="background:var(--cream); border:1px solid var(--line); border-radius:4px; padding:4px 8px; font-size:11px; font-weight:700; color:var(--ink);">${esc(format)}</span>
          <div>
            <div style="font-size:14px; font-weight:600; color:var(--ink);">${esc(filename)}</div>
            ${meta ? `<div style="font-size:12px; color:var(--ink-2);">${esc(meta)}</div>` : ""}
          </div>
        </div>
        ${spec.download_url ? `<a href="${esc(spec.download_url)}" download class="btn ghost sm" style="text-decoration:none;">Download &darr;</a>` : ""}
      </div>
      ${summary ? `<p style="margin:10px 0 0; font-size:13px; color:var(--ink-2); line-height:1.5;">${esc(summary)}</p>` : ""}
    </figure>`;
}

export const VISUAL_RENDERERS = {
  chart: chartHtml,
  table: tableHtml,
  cards: cardsHtml,
  metric: cardsHtml,
  metrics: cardsHtml,
  steps: stepsHtml,
  timeline: stepsHtml,
  workflow: workflowHtml,
  diagram: workflowHtml,
  document_preview: docPreviewHtml,
  action: actionHtml,
  actions: actionHtml,
  warning: warningHtml,
  image: imageHtml,
  file_deliverable: fileDeliverableHtml,
  deliverable: fileDeliverableHtml,
};

/**
 * Render one visual block. Returns null when the body is not valid JSON or the kind is
 * unknown — the caller then falls back to showing it as plain code, which is the safe
 * failure: a person sees the model's text rather than an empty gap.
 */
/**
 * DEF-CC-062 (SIGN-49): about 1 in 7 saved visual blocks (18 of 133) did not parse and showed "SALAAR wrote a table
 * here that could not be drawn". Two slips account for most: a stray quote between table rows (`],"[` for `],[`),
 * and brackets that do not balance (a missing final `}`, one `]` too many). This repairs exactly those - it only
 * removes that one quote and adds or drops `]` / `}` outside strings, never touching a word or a figure - and the
 * result is used only if it parses. Anything else (quotes inside text, a row missing its bracket) stays behind the
 * note, as before.
 */
function balanceBrackets(text) {
  const out = [];
  const stack = [];
  const opener = { "]": "[", "}": "{" };
  const closer = { "[": "]", "{": "}" };
  let inString = false;
  let escaped = false;
  for (const ch of text) {
    if (inString) {
      out.push(ch);
      if (escaped) escaped = false;
      else if (ch === "\\") escaped = true;
      else if (ch === '"') inString = false;
      continue;
    }
    if (ch === '"') { inString = true; out.push(ch); continue; }
    if (ch === "[" || ch === "{") { stack.push(ch); out.push(ch); continue; }
    if (ch === "]" || ch === "}") {
      if (!stack.length) continue;                                   // a closer for nothing: drop it
      if (stack[stack.length - 1] === opener[ch]) { stack.pop(); out.push(ch); continue; }
      if (stack.includes(opener[ch])) {                              // close what is still open first
        while (stack.length && stack[stack.length - 1] !== opener[ch]) out.push(closer[stack.pop()]);
        stack.pop(); out.push(ch); continue;
      }
      continue;
    }
    out.push(ch);
  }
  while (stack.length) out.push(closer[stack.pop()]);
  return out.join("");
}

export function parseVisualSpec(body) {
  if (typeof body === "object" && body !== null) return body;
  const text = String(body ?? "");
  try { return JSON.parse(text); } catch { /* try the narrow repairs below */ }
  const unquoted = text.replace(/\]\s*,\s*"\s*\[/g, "],[");
  for (const candidate of [unquoted, balanceBrackets(unquoted)]) {
    try {
      const spec = JSON.parse(candidate);
      // A repaired table is drawn only when every row is as wide as its header: never a shifted or merged table.
      // Owner decision 2026-12-03 (SIGN-49): narrow repair allowed, replacing "no repair" in
      // CC_ACTIVITY_AND_TABLES_SPEC (SIGN-38), whose concern - a figure shown beside the wrong item - this guard keeps.
      if (spec && Array.isArray(spec.rows)
          && !spec.rows.every((row) => Array.isArray(row)
            && (!Array.isArray(spec.columns) || row.length === spec.columns.length))) return null;
      return spec;
    } catch { /* next */ }
  }
  return null;
}

export function renderVisualBlock(kind, body) {
  let tag = String(kind || "").trim().toLowerCase();
  const spec = parseVisualSpec(body);    // DEF-CC-062
  if (!spec || typeof spec !== "object") return null;

  // Auto-detect visual kind if generic, missing, or labeled "json"
  if (!VISUAL_RENDERERS[tag]) {
    if (Array.isArray(spec.nodes) || (Array.isArray(spec.steps) && spec.steps.length && spec.steps[0].label)) {
      tag = "workflow";
    } else if (spec.warning || spec.risk_level) {
      tag = "warning";
    } else if (Array.isArray(spec.actions)) {
      tag = "actions";
    } else if (spec.excerpt || spec.source_ref) {
      tag = "document_preview";
    } else if (Array.isArray(spec.items) && spec.items.length && (spec.items[0].when || spec.items[0].what)) {
      tag = "steps";
    } else if (Array.isArray(spec.columns) && Array.isArray(spec.rows)) {
      tag = "table";
    } else if (Array.isArray(spec.series)) {
      tag = "chart";
    } else if (Array.isArray(spec.items) && spec.items.length && (spec.items[0].label || spec.items[0].value)) {
      tag = "cards";
    }
  }

  const render = VISUAL_RENDERERS[tag];
  if (!render) return null;
  const html = render(spec);
  return html || null;
}
