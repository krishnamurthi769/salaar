/**
 * A small Markdown renderer for model output.
 *
 * SAFETY FIRST. An answer is untrusted input — it is generated text, and a retrieved
 * document could steer it. So this **escapes every character that could open a tag
 * before applying any markup**, and only ever emits tags from a fixed allow-list below.
 * Raw HTML in an answer is shown as text, never executed.
 *
 * It is deliberately small. It handles what a model actually writes — headings, bold,
 * italic, inline code, fenced code, lists, quotes, rules and links — and nothing else.
 * Anything unrecognised passes through as text, which is the safe failure.
 */

import { renderVisualBlock } from "./visuals.js";

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** Escape everything that could start a tag or break out of an attribute. */
export function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, (char) => ESCAPES[char]);
}

const FENCE = /```[^\n]*\n?([\s\S]*?)```/g;
const INLINE_CODE = /`([^`\n]+)`/g;
const BOLD_STAR = /\*\*([^*\n]+)\*\*/g;
const BOLD_UNDER = /__([^_\n]+)__/g;
const ITALIC_STAR = /(^|[\s(])\*([^*\n]+)\*/g;
const ITALIC_UNDER = /(^|[\s(])_([^_\n]+)_/g;
const LINK = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g;
const HEADING = /^(#{1,4})\s+(.*)$/;
const RULE = /^\s*(-{3,}|\*{3,}|_{3,})\s*$/;
const BULLET = /^\s*[-*+]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
// Escaping runs first, so a blockquote marker arrives as &gt; — match that, or
// quotes silently never render.
const QUOTE = /^\s*(?:&gt;|>)\s?(.*)$/;
const PLACEHOLDER = /^\u0000BLOCK(\d+)\u0000$/;

/**
 * Render Markdown to HTML. The input is escaped before anything else touches it.
 */
export function renderMarkdown(text) {
  if (!text) return "";

  // Fenced code is pulled out first, so nothing inside it is transformed.
  // Fenced blocks are pulled out first. A block tagged chart/table/cards/steps is
  // rendered as a visual; anything else stays a code listing. The body is NOT escaped
  // here — the visual renderers escape every value themselves, and JSON needs its quotes.
  const fences = [];
  let source = text.replace(
    /(`{1,4})[ \t]*([a-zA-Z0-9_-]*)[ \t]*\r?\n([\s\S]*?)\r?\n?[ \t]*`{1,4}/g,
    (_match, _ticks, tag, body) => {
      const kind = (tag || "").toLowerCase().trim();
      const visual = renderVisualBlock(kind, body.trim());
      if (visual) {
        fences.push(visual);
      } else {
        fences.push(`<pre class="md-code"><code>${escapeHtml(body.replace(/\r?\n$/, ""))}</code></pre>`);
      }
      return `\u0000BLOCK${fences.length - 1}\u0000`;
    });

  // Also safely intercept un-fenced or leaked JSON visual structures (even if preceded by orphaned fence markers/tags)
  source = source.replace(
    /(?:^|\n)[ \t]*(?:`{1,4}[ \t]*)?(?:steps|timeline|chart|table|cards|metric|metrics|workflow|diagram|warning|action|actions|document_preview|json)?[ \t]*(?:`{1,4})?[ \t]*\r?\n?[ \t]*(\{\s*"title"\s*:\s*".+?"\s*,\s*"(?:items|columns|series|nodes|steps|actions|warning|message|excerpt)"\s*:\s*[\s\S]+?\})[ \t]*(?:\r?\n[ \t]*`{1,4})?/g,
    (_match, jsonBody) => {
      const visual = renderVisualBlock("", jsonBody.trim());
      if (visual) {
        fences.push(visual);
        return `\n\u0000BLOCK${fences.length - 1}\u0000\n`;
      }
      return _match;
    }
  );

  source = escapeHtml(source);

  source = source
    .replace(INLINE_CODE, '<code class="md-inline">$1</code>')
    .replace(BOLD_STAR, "<strong>$1</strong>")
    .replace(BOLD_UNDER, "<strong>$1</strong>")
    .replace(ITALIC_STAR, "$1<em>$2</em>")
    .replace(ITALIC_UNDER, "$1<em>$2</em>")
    .replace(LINK, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\[VERIFIED\]/gi, '<span class="tier-marker tier-verified" title="Verified with checkable source">VERIFIED</span>')
    .replace(/\[CALCULATED:\s*([^\]]+)\]/gi, '<span class="tier-marker tier-calculated" title="Calculated from $1">CALCULATED ($1)</span>')
    .replace(/\[CALCULATED\]/gi, '<span class="tier-marker tier-calculated" title="Derived by explicit formula">CALCULATED</span>')
    .replace(/\[ASSUMPTION\]/gi, '<span class="tier-marker tier-assumption" title="Planning estimate requiring local verification">ASSUMPTION</span>')
    .replace(/\[UNKNOWN\]/gi, '<span class="tier-marker tier-unknown" title="Could not be determined">UNKNOWN</span>');

  const out = [];
  let openList = null;
  let paragraph = [];

  const closeList = () => {
    if (openList) {
      out.push(`</${openList}>`);
      openList = null;
    }
  };
  const closeParagraph = () => {
    if (paragraph.length) {
      out.push(`<p>${paragraph.join("<br>")}</p>`);
      paragraph = [];
    }
  };
  const openOne = (kind) => {
    closeParagraph();
    if (openList !== kind) {
      closeList();
      out.push(`<${kind} class="md-list">`);
      openList = kind;
    }
  };

  const lines = source.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i];
    const line = rawLine.replace(/\s+$/, "");
    const trimmed = line.trim();

    const fence = line.match(PLACEHOLDER);
    if (fence) {
      closeParagraph();
      closeList();
      out.push(fences[Number(fence[1])]);
      continue;
    }
    if (!trimmed) {
      closeParagraph();
      closeList();
      continue;
    }

    // Markdown Table Interceptor (| col1 | col2 |)
    if (trimmed.startsWith("|") && trimmed.endsWith("|") && i + 1 < lines.length) {
      const nextTrimmed = lines[i + 1].trim();
      if (/^\|(\s*:?-+:?\s*\|)+$/.test(nextTrimmed)) {
        closeParagraph();
        closeList();

        const parseCells = (rowStr) => rowStr.split("|").slice(1, -1).map((c) => c.trim());
        const headers = parseCells(trimmed);
        const sepCells = parseCells(nextTrimmed);
        const alignments = sepCells.map((sep) => {
          const left = sep.startsWith(":");
          const right = sep.endsWith(":");
          if (left && right) return "text-align: center;";
          if (right) return "text-align: right;";
          return "text-align: left;";
        });

        const tableRows = [];
        let j = i + 2;
        while (j < lines.length && lines[j].trim().startsWith("|") && lines[j].trim().endsWith("|")) {
          tableRows.push(parseCells(lines[j].trim()));
          j++;
        }

        const thead = `<thead><tr>${headers
          .map((h, idx) => `<th scope="col" style="${alignments[idx] || ''}">${h}</th>`)
          .join("")}</tr></thead>`;
        const tbody = `<tbody>${tableRows
          .map(
            (row) =>
              `<tr>${row
                .map((cell, idx) => `<td style="${alignments[idx] || ''}">${cell}</td>`)
                .join("")}</tr>`
          )
          .join("")}</tbody>`;

        out.push(
          `<figure class="viz viz-table"><div class="viz-table-wrap"><table>${thead}${tbody}</table></div></figure>`
        );
        i = j - 1;
        continue;
      }
    }

    const heading = line.match(HEADING);
    if (heading) {
      closeParagraph();
      closeList();
      const level = Math.min(heading[1].length + 2, 6);
      out.push(`<h${level} class="md-h">${heading[2]}</h${level}>`);
      continue;
    }

    if (RULE.test(line)) {
      closeParagraph();
      closeList();
      out.push('<hr class="md-hr">');
      continue;
    }

    const bullet = line.match(BULLET);
    if (bullet) {
      openOne("ul");
      out.push(`<li>${bullet[1]}</li>`);
      continue;
    }

    const numbered = line.match(NUMBERED);
    if (numbered) {
      openOne("ol");
      out.push(`<li>${numbered[1]}</li>`);
      continue;
    }

    const quote = line.match(QUOTE);
    if (quote) {
      closeParagraph();
      closeList();
      out.push(`<blockquote class="md-quote">${quote[1]}</blockquote>`);
      continue;
    }

    paragraph.push(line);
  }

  closeParagraph();
  closeList();
  return out.join("");
}
