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

// DEF-CC-044 (SIGN-38). The prompt's format list shows each kind on one line ("```table  rows of related values  —
// {...}"), and the model copies it: the tag, a description, then the data, all on the tag line. Such a block is read by
// its tag, and its data starts at the first "{". The description is dropped; the block's own title is shown.
const DESCRIBED_FENCE =
  /(`{3,4})[ \t]*(chart|table|cards|steps|timeline|workflow|diagram|warning|actions?|metrics?|json)\b([^\n{`]*)(\{[\s\S]*?)\r?\n?[ \t]*`{3,4}/gi;
// Data SALAAR asked the model to write for a visual - not code a founder asked for.
const LOOKS_LIKE_VISUAL = /^\s*\{\s*"title"\s*:[\s\S]*"(?:columns|rows|items|series|steps|nodes)"\s*:/;
const VISUAL_NOUN = { chart: "chart", steps: "plan", timeline: "plan", workflow: "plan", diagram: "plan",
  cards: "set of figures", metric: "set of figures", metrics: "set of figures" };

/**
 * DEF-CC-044 (SIGN-38): data the model wrote for a visual that cannot be drawn (broken JSON). It is never shown as raw
 * text in the answer, and never repaired - a repair could put a figure beside the wrong item. A quiet note instead,
 * with the original kept, closed, behind "Show the data".
 */
function undrawnVisual(kind, body, { unfinished = false } = {}) {
  const noun = VISUAL_NOUN[String(kind || "").toLowerCase()] ?? "table";
  const note = unfinished ? `SALAAR started a ${noun} here that it did not finish.`   // DEF-CC-054
    : `SALAAR wrote a ${noun} here that could not be drawn.`;
  return `<figure class="viz viz-undrawn"><p class="viz-undrawn-note">${note}</p>`
    + `<details class="viz-undrawn-data"><summary>Show the data</summary>`
    + `<pre class="md-code"><code>${escapeHtml(String(body).trim())}</code></pre></details></figure>`;
}

/**
 * DEF-CC-049 (SIGN-39): a tag the model sometimes invents for the specialists' work ("[Specialist finding]"), named
 * after the prompt section it was handed. Deliberately narrow: a bracketed "specialist"/"agent" followed by finding(s),
 * note(s), work, analysis or input. Against the owner's 303 saved answers it matched exactly the 2 real tags. Source
 * numbers ("[1]"), the tier tags ("[VERIFIED]", "[ASSUMPTION]", ...) and every other bracketed text stay as written.
 */
const INTERNAL_LABEL = /[ \t]*\[(?:specialists?|agents?)['’]?s?[ \t]+(?:findings?|notes?|work|analysis|input)\]/gi;

/**
 * DEF-CC-057 (SIGN-44): a line made ONLY of a confidence label, which the model sometimes adds after each section
 * ("- This is a cited fact from the lease."), reading "Label the confidence of each part" too literally. The whole line
 * goes, its newline too. A sentence that says something more ("This is a cited fact from the lease that the rent is
 * ₹48,000") is not matched: after the label only "from/in the|your|this|my" plus one or two words may follow.
 */
const FILLER_LINE = /^[ \t]*(?:[-*•+][ \t]+)?(?:\*\*|__|\*|_)?(?:this|that)[ \t]+is[ \t]+(?:a|an|my)[ \t]+(?:cited[ \t]+fact|estimate|reasoning|assumption)(?:[ \t]+(?:from|in)[ \t]+(?:the|your|this|my)[ \t]+[a-z]+(?:[ \t]+[a-z]+)?)?[ \t]*\.?[ \t]*(?:\*\*|__|\*|_)?[ \t]*(?:\r?\n|$)/gim;

/**
 * DEF-CC-049: the answer without the model's internal tags. The page only: the saved answer and the checks' input are
 * unchanged. Copy, Listen and Download PDF read the drawn answer, so drawing it through here covers them too.
 */
export function withoutInternalLabels(text) {
  return String(text ?? "").replace(INTERNAL_LABEL, "").replace(FILLER_LINE, "");
}

/**
 * DEF-CC-054 (SIGN-44): in a FINISHED answer, a data block that opens and never closes runs to the end of the text.
 * Only checked when `final` is set (after `done`, and on reload): while an answer is still arriving, an open block is
 * simply unfinished.
 */
const UNCLOSED_VISUAL =
  /(?:^|\n)[ \t]*`{3,4}[ \t]*(chart|table|cards|steps|timeline|workflow|diagram|warning|actions?|metrics?|json)?\b[^\n{`]*\r?\n?[ \t]*(\{\s*"title"[^`]*)$/i;

/**
 * Render Markdown to HTML. The input is escaped before anything else touches it.
 * `final`: the answer is complete (DEF-CC-054).
 */
export function renderMarkdown(text, { final = false } = {}) {
  if (!text) return "";
  text = withoutInternalLabels(text);   // DEF-CC-049

  // Fenced code is pulled out first, so nothing inside it is transformed.
  // Fenced blocks are pulled out first. A block tagged chart/table/cards/steps is
  // rendered as a visual; anything else stays a code listing. The body is NOT escaped
  // here — the visual renderers escape every value themselves, and JSON needs its quotes.
  const fences = [];
  let source = text.replace(DESCRIBED_FENCE, (_match, _ticks, tag, _description, body) => {
    const kind = tag.toLowerCase();
    fences.push(renderVisualBlock(kind, body.trim()) || undrawnVisual(kind, body));
    return `\n\u0000BLOCK${fences.length - 1}\u0000\n`;   // always on a line of its own (see below)
  });
  source = source.replace(
    /(`{1,4})[ \t]*([a-zA-Z0-9_-]*)[ \t]*\r?\n([\s\S]*?)\r?\n?[ \t]*`{1,4}/g,
    (_match, _ticks, tag, body) => {
      const kind = (tag || "").toLowerCase().trim();
      const visual = renderVisualBlock(kind, body.trim());
      if (visual) {
        fences.push(visual);
      } else if (LOOKS_LIKE_VISUAL.test(body)) {
        fences.push(undrawnVisual(kind, body));
      } else {
        fences.push(`<pre class="md-code"><code>${escapeHtml(body.replace(/\r?\n$/, ""))}</code></pre>`);
      }
      // DEF-CC-044: a block is put on a line of its own. A placeholder that shared a line with text was never swapped
      // back, and the founder saw its marker as text.
      return `\n\u0000BLOCK${fences.length - 1}\u0000\n`;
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

  if (final) {
    // DEF-CC-054: whatever is left of an unclosed data block at the end becomes the note, its data kept closed.
    source = source.replace(UNCLOSED_VISUAL, (match, tag, body) => {
      // Runaway data has no paragraph break; ordinary text after a stray fence is left alone.
      if (/\n[ \t]*\r?\n/.test(body)) return match;
      fences.push(undrawnVisual(tag || "", body, { unfinished: true }));
      return `\n\u0000BLOCK${fences.length - 1}\u0000\n`;
    });
  }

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
