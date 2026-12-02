/**
 * The chat interface.
 *
 * Rendering is driven entirely by the event stream, in arrival order: the answer
 * grows token by token, agent steps appear as they finish, citations and the
 * freshness label attach to the finished message. The client never re-orders or
 * re-derives any of it — ordering and `as_of` come from the server.
 */
import {
  ApiError, agentActivity, agents as fetchAgents, chatStream, conversation, conversations,
  decideApproval, deleteConversation,
  dismissFinding, exportConversation, exportPdf, isSignedIn, newIdempotencyKey,
  renameConversation, routine as fetchRoutine,
  setRoutine, shareConversation, speak, themes as fetchThemes,
  uploadAttachment, deleteAttachment, keepAttachment, attachmentDetail,
} from "./api.js";
import {
  loadEngine, loadSources, renderAgentsRail, renderEngineStrip, resetAgents,
  setAgentState,
} from "./engine.js";
import { barChart, escapeHtml, formatDate, refreshMeter, requireSignIn, toast } from "./ui.js";
import { renderMarkdown } from "./markdown.js";
import { listenLive, liveSupported, record, voiceSupported } from "./voice.js";

/* Naming a specialist overrides the planner: "@research find the market size" runs the
   Research Agent and nothing else. The planner's keyword guess is right by default and
   wrong when you already know who you want. */
const AGENT_ALIASES = {
  coordinator: null, research: "retrieval", retrieval: "retrieval",
  finance: "analysis", analysis: "analysis", strategy: "strategy",
  marketing: "marketing", critic: null,
};

//: What you can type after "@", and what each one does. Shown as you type so nobody has
//: to guess a name or spell it exactly.
const AGENT_CHOICES = [
  { key: "research", worker: "retrieval", label: "Research Agent", hint: "market and competitor evidence" },
  { key: "finance", worker: "analysis", label: "Finance Agent", hint: "costs, budget, unit economics" },
  { key: "strategy", worker: "strategy", label: "Strategy Agent", hint: "positioning and milestones" },
  { key: "marketing", worker: "marketing", label: "Marketing Agent", hint: "go-to-market and customers" },
];

/**
 * Every agent you can assign, built from what exists rather than a fixed list.
 *
 * A built-in maps to its worker. An agent you made on the Wall has no worker of its own
 * yet, so it runs through the general reasoning specialist — which is honest: it does
 * work, under your agent's name, rather than silently doing nothing.
 */
function agentChoices() {
  // Defensive on purpose: this runs inside the composer's input handler, so anything
  // thrown here stops the person from typing. A menu is a nicety; the input is the product.
  const known = Array.isArray(state.customAgents) ? state.customAgents : [];
  const slug = (text) => (text ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  // The wall seeds an agent per built-in worker, so those would appear twice. Show the
  // built-in once and only add agents that are genuinely the person's own.
  const builtInKeys = new Set(AGENT_CHOICES.map((a) => a.key));
  const builtInWorkers = new Set(AGENT_CHOICES.map((a) => a.worker));
  // The wall seeds one agent per built-in, named "Research Agent" — not "research". Match
  // on the label too, or every built-in appears twice.
  const represented = new Set([
    ...AGENT_CHOICES.map((a) => slug(a.label)),
    ...AGENT_CHOICES.map((a) => slug(a.worker)),
  ]);

  const custom = known.map((agent) => {
    const key = slug(agent.name);
    return {
      key,
      worker: builtInWorkers.has(slug(agent.role)) ? slug(agent.role) : "strategy",
      label: agent.role && agent.role !== agent.name
        ? `${agent.role} — ${agent.name}` : agent.name,
      hint: "your agent",
      custom: true,
    };
  }).filter((a) => a.key
      && !builtInKeys.has(a.key)
      && !represented.has(a.key)
      && !represented.has(slug(a.label)));

  return [...AGENT_CHOICES, ...custom];
}

export function parseAssignment(text, choices = null) {
  const known = new Map(
    (choices ?? AGENT_CHOICES).map((a) => [a.key.toLowerCase(), a.worker]));
  const names = [];
  // Longest key first, so "@research" is not matched as "@res" plus junk.
  const keys = [...known.keys(), ...Object.keys(AGENT_ALIASES)]
    .sort((a, b) => b.length - a.length)
    .map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));

  const stripped = String(text ?? "").replace(
    new RegExp(`(^|\\s)@(${keys.join("|")})(?=\\s|$)`, "gi"),
    (match, lead, word) => {
      const key = word.toLowerCase();
      const worker = known.get(key) ?? AGENT_ALIASES[key];
      if (worker && !names.includes(worker)) names.push(worker);
      return worker === undefined && !(key in AGENT_ALIASES) ? match : lead;
    });
  return { text: stripped.replace(/\s{2,}/g, " ").trim(), agents: names };
}

const state = {
  conversationId: null,
  customAgents: null,
  lastQuestion: null,
  lastAssigned: null,
  lastExecution: null,
  cachedConversations: [],
  recentLoaded: false,     // the recent list loaded this session
  recentComplete: false,   // ...and it is the whole list, not one page of it
  controller: null,
  streaming: false,
  pending: null,
  attachments: [],   // files picked for the NEXT message: {localId,name,size,file,status,attachmentId,isImage,thumb,error}
};

const els = {};

/* The session lives in sessionStorage so that opening another tab — Usage, the Wall —
   and coming back does not throw away the conversation or what you were typing. */
const SESSION_KEY = "salaar.conversation";
const DRAFT_KEY = "salaar.draft";

function rememberConversation(id) {
  state.conversationId = id;
  try {
    if (id) sessionStorage.setItem(SESSION_KEY, id);
    else sessionStorage.removeItem(SESSION_KEY);
  } catch { /* private mode: the session simply does not persist */ }
}

function recallConversation() {
  try { return sessionStorage.getItem(SESSION_KEY); } catch { return null; }
}

function rememberDraft(text) {
  try {
    if (text) sessionStorage.setItem(DRAFT_KEY, text);
    else sessionStorage.removeItem(DRAFT_KEY);
  } catch { /* ignore */ }
}

function recallDraft() {
  try { return sessionStorage.getItem(DRAFT_KEY) ?? ""; } catch { return ""; }
}

function cache() {
  els.transcript = document.getElementById("transcript");
  els.form = document.getElementById("composer");
  els.input = document.getElementById("input");
  els.send = document.getElementById("send");
  els.stop = document.getElementById("stop");
  els.status = document.getElementById("status");
  els.history = document.getElementById("history");
  els.recent = document.getElementById("recent");
  els.thinking = document.getElementById("thinking");
  els.mentions = document.getElementById("mention-menu");
  els.mic = document.getElementById("mic");
  els.listening = document.getElementById("listening");
  els.wave = document.getElementById("wave");
  els.listenStop = document.getElementById("listen-stop");
  els.listeningText = document.getElementById("listening-text");
  els.thinkingText = document.getElementById("thinking-text");
  els.activityTrace = document.getElementById("activity-trace");
  els.language = document.getElementById("language");
  els.theme = document.getElementById("theme");
  els.shareChat = document.getElementById("share-chat");
  const checkInToggle = document.getElementById("check-ins-toggle");
  if (checkInToggle) {
    checkInToggle.addEventListener("click", async () => {
      const on = checkInToggle.textContent === "on";
      try {
        await setRoutine(!on);
        toast(!on
          ? "Check-ins are on. I will tell you about a date that matters, before it costs you money."
          : "Check-ins are off.");
        loadCheckIns();
      } catch {
        toast("Could not change that setting.", "error");
      }
    });
  }
  els.exportChat = document.getElementById("export-chat");
  els.watermark = document.getElementById("chat-watermark");
  els.rail = document.getElementById("agents-rail");
  els.strip = document.getElementById("engine-strip");
  if (els.strip && !window.SALAAR_CONFIG?.showEngineStrip) {   // PLAIN-WORDS-01 D1 (a)
    els.strip.remove();
    els.strip = null;
  }
  els.attach = document.getElementById("attach");
  els.file = document.getElementById("file-input");
  els.attachments = document.getElementById("attachments");
}

/* ------------------------------------------------------------------ render */

function scrollToEnd() {
  els.transcript.scrollTop = els.transcript.scrollHeight;
}

function addMessage(role) {
  const article = document.createElement("article");
  article.className = `msg ${role}`;
  article.innerHTML = `
    <div class="who">${role === "user" ? "You" : "Salaar"}</div>
    <div class="bubble" data-role="body">
      <div class="text" data-role="text"></div>
      ${role === "user" ? '<div class="msg-user-actions"><button type="button" class="user-edit-btn" data-edit-msg title="Edit message" hidden>&#9998; Edit</button></div>' : ''}
    </div>`;
  if (role === "user") {
    // Item 5 (SIGN-29): Edit replaces this question in place (it used to copy the text into the message box).
    article.querySelector("[data-edit-msg]")?.addEventListener("click", () => startEdit(article));
  }
  els.transcript.appendChild(article);
  return article;
}

function bubble(article) {
  return article.querySelector('[data-role="body"]');
}

/* ---------------------------------------------------- item 5: edit a question, regenerate an answer (SIGN-29) */

/** The stored id of a question, once the server has said it; Edit is offered only then. */
function setQuestionId(article, id, edited = false) {
  if (!article || !id) return;
  article.dataset.messageId = id;
  const button = article.querySelector("[data-edit-msg]");
  if (button) {
    button.hidden = false;
    button.disabled = state.streaming;      // it can appear while its own answer is still being written
  }
  if (edited && !article.querySelector(".msg-edited")) {
    article.querySelector(".who")?.insertAdjacentHTML("beforeend",
      ' <span class="msg-edited" style="font-weight:400; opacity:0.7;">· edited</span>');
  }
}

/** Take a message and everything after it off the screen (its answer, its timeline, later turns). */
function removeFrom(node) {
  while (node) {
    const next = node.nextElementSibling;
    node.remove();
    node = next;
  }
}

/** Edit and Regenerate are not offered while an answer is being written. */
function setReplaceControls(disabled) {
  els.transcript?.querySelectorAll("[data-edit-msg], [data-regenerate], [data-edit-send]")
    .forEach((button) => { button.disabled = disabled; });
}

function startEdit(article) {
  if (state.streaming || !article.dataset.messageId || article.querySelector(".edit-box")) return;
  const text = textNode(article);
  const actions = article.querySelector(".msg-user-actions");
  const box = document.createElement("div");
  box.className = "edit-box";
  box.innerHTML = `
    <textarea class="edit-input" rows="3" aria-label="Edit your question"
      style="width:100%; min-width:18rem; font:inherit; padding:0.5rem; border-radius:6px; border:1px solid #ccc;"></textarea>
    <p class="edit-note" style="margin:0.4rem 0; font-size:0.8rem; opacity:0.75;">Sending replaces this question and everything after it.</p>
    <div class="edit-actions" style="display:flex; gap:0.5rem; justify-content:flex-end;">
      <button type="button" class="btn ghost sm" data-edit-cancel>Cancel</button>
      <button type="button" class="btn sm" data-edit-send>Send</button>
    </div>`;
  const input = box.querySelector("textarea");
  input.value = text.textContent;
  text.hidden = true;
  if (actions) actions.hidden = true;
  bubble(article).appendChild(box);
  input.focus();
  box.querySelector("[data-edit-cancel]").addEventListener("click", () => {
    box.remove();
    text.hidden = false;
    if (actions) actions.hidden = false;
  });
  box.querySelector("[data-edit-send]").addEventListener("click", () => {
    const edited = input.value.trim();
    if (!edited || state.streaming) return;
    const id = article.dataset.messageId;
    removeFrom(article);
    send(edited, [], null, null, { editOf: id, files: article._files || [] });
  });
}

/** Regenerate sits on the latest answer only - live and after a reload, whatever kind of answer it is. */
function placeRegenerate() {
  els.transcript?.querySelectorAll(".answer-actions").forEach((row) => row.remove());
  const articles = [...(els.transcript?.querySelectorAll("article.msg") ?? [])];
  const answer = articles[articles.length - 1];
  const question = articles[articles.length - 2];
  if (!answer?.classList.contains("assistant") || !question?.classList.contains("user")
      || !question.dataset.messageId) return;
  const row = document.createElement("div");
  row.className = "answer-actions";
  row.style.marginTop = "0.5rem";
  row.innerHTML = '<button class="chip sm" type="button" data-regenerate '
    + 'title="Answer this question again, in place of this answer">&#8635; Regenerate</button>';
  bubble(answer).appendChild(row);
  row.querySelector("[data-regenerate]").addEventListener("click", () => {
    if (state.streaming) return;
    removeFrom(question.nextElementSibling);
    send(textNode(question).textContent, [], null, null,
      { regenerateQuestion: question.dataset.messageId, questionArticle: question });
  });
}

/** The streamed prose. Kept separate so block content (charts, cards) is not
 *  affected by the `pre-wrap` the prose needs. */
let paintTimer = null;
let pendingPaintText = null;
let pendingPaintArticle = null;

/**
 * Representation-independent financial pattern matcher.
 * Matches currency amounts, scale quantities, table syntax, and accounting metrics.
 */
const FINANCIAL_PATTERNS = [
  /(?:₹|\brs\.?|\binr)\s*[\d,]+(?:\.\d+)?|₹/i,
  /\b[\d,]+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|thousands?|k)\b/i,
  /\b[\d,]+(?:\.\d+)?\s*(?:\/-|(?:rs\.?|inr)\b)/i,
  /\|\s*[^|\n]+\s*\|\s*[^|\n]+/i,
  /\|\s*[^|\n]+\s*\|/i,
  /\b(?:budget|allocation|capex|opex|working\s*capital|runway|burn\s*rate|fixed\s*burn|break-?even|monthly\s+(?:expenses|burn|outflows?|costs?)|unit\s*economics|fixed\s*costs?|variable\s*costs?)\b/i
];

function hasFinancialContent(text) {
  if (!text) return false;
  return FINANCIAL_PATTERNS.some((re) => re.test(text));
}

/**
 * Representation-independent financial quarantine.
 * Holds all financial figures, budget allocations, markdown table fragments, and
 * unit economics behind the security guard until mathematical verification succeeds.
 */
function quarantineProvisionalContent(rawText) {
  if (!rawText) return "";
  const guardHtml = `
    <div class="provisional-financial-guard" style="border: 2px dashed #D97706; background: #FFFBEB; padding: 1.2rem; border-radius: 8px; margin: 0.75rem 0;">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 0.4rem;">
        <span style="font-weight: 700; color: #92400E; font-size: 0.95rem;">&#128274; Critical Financial Model Under Verification</span>
        <span style="background: #FEF3C7; color: #B45309; padding: 2px 8px; border-radius: 10px; font-size: 0.75rem; font-weight: 700;">HELD / PROVISIONAL</span>
      </div>
      <p style="margin: 0; font-size: 0.85rem; color: #78350F; line-height: 1.4;">
        Detailed budget allocations, working capital burn rates, and unit economics are held until mathematically verified by SALAAR's invariant engine. Unverified figures are never released.
      </p>
    </div>
  `;

  const lines = rawText.split(/\r?\n/);
  const safeLines = [];
  let isQuarantined = false;

  for (const line of lines) {
    if (isQuarantined) continue;
    if (hasFinancialContent(line)) {
      isQuarantined = true;
      continue;
    }
    safeLines.push(line);
  }

  let safeText = safeLines.join("\n").trim();
  let renderedHtml = safeText ? renderMarkdown(safeText) : "";
  if (isQuarantined) {
    renderedHtml = renderedHtml ? (renderedHtml + guardHtml) : guardHtml;
  }
  if (renderedHtml.includes("<table")) {
    renderedHtml = renderedHtml.replace(/<table[\s\S]*?<\/table>/gi, guardHtml);
  }
  return renderedHtml;
}

function paintAnswer(article, text, immediate = false, final = false) {
  const node = textNode(article);
  if (!node) return;

  // DEF-CC-054: `final` only once the answer is complete (after `done`, and on reload).
  const paint = (targetText) => {
    const isProvisional = article && article.dataset.provisional === "true" && article.dataset.verificationStatus !== "verified";
    let html = isProvisional ? quarantineProvisionalContent(targetText) : renderMarkdown(targetText, { final });
    node.innerHTML = html;
  };

  if (immediate) {
    if (paintTimer) {
      clearTimeout(paintTimer);
      paintTimer = null;
    }
    pendingPaintText = null;
    pendingPaintArticle = null;
    paint(text);
    return;
  }

  pendingPaintText = text;
  pendingPaintArticle = article;
  if (paintTimer) return;
  paintTimer = setTimeout(() => {
    paintTimer = null;
    if (pendingPaintText !== null && pendingPaintArticle) {
      const latestText = pendingPaintText;
      const latestArticle = pendingPaintArticle;
      pendingPaintText = null;
      pendingPaintArticle = null;
      paintAnswer(latestArticle, latestText, true);
    }
  }, 80);
}

function textNode(article) {
  let node = article.querySelector('[data-role="text"]');
  if (!node) {
    node = document.createElement("p");
    node.className = "text";
    node.dataset.role = "text";
    bubble(article).appendChild(node);
  }
  return node;
}

function addAgentPanel({ historical = false } = {}) {
  const panel = document.createElement("section");
  panel.className = "agents";
  panel.setAttribute("aria-label", "Agent activity");
  panel.className = "agents worktimeline";
  panel.setAttribute("aria-label", "How SALAAR worked on this");
  panel.innerHTML = `
    <div class="agents-head">
      <span class="tag signal">how this was done</span>
      <span class="agents-summary" data-role="summary">working…</span>
    </div>
    <p class="agents-reason" data-role="reason" hidden></p>
    <ol class="wt-stages" data-role="stages"></ol>
    <ol class="agents-list" data-role="list" hidden></ol>`;
  els.transcript.appendChild(panel);
  // We genuinely have the request, so stage one is real and complete from the outset.
  wtStage(panel, "received", { state: "completed", title: "SALAAR received your request" });
  // A live run opens with the coordinator analysing; a restored (historical) panel never
  // shows anything as running, so it can't be mistaken for a task happening now.
  if (!historical) {
    wtStage(panel, "analyzing", { state: "running", title: "SALAAR is planning the work" });
  }
  return panel;
}

/**
 * What each stage actually does, said the way a person would say it.
 *
 * A stage is not a status code. "Searching your documents" tells someone why there is a
 * pause; "retrieval: running" does not.
 */
const ACTIVITY = {
  reading:   { text: "Reading your question", trace: "read" },
  screening: { text: "Checking this is something I can help with", trace: "screened" },
  planning:  { text: "Working out what this needs", trace: "planned" },
  searching: { text: "Searching your documents", trace: "searched" },
  writing:   { text: "Writing your answer", trace: "writing" },
  // DEF-CC-046 (SIGN-38): every step the team announces has a plain line; none says "Coordinator" (PLAIN-WORDS-01).
  context:   { text: "Remembering what you told SALAAR before", trace: "remembered" },
  intent:    { text: "Working out what you want back", trace: "understood" },
  plan:      { text: "Splitting the work between specialists", trace: "planned" },
  agent_selection: { text: "Choosing the specialists", trace: "team chosen" },
  retrieval: { text: "Research Agent is gathering evidence", trace: "research" },
  analysis:  { text: "Finance Agent is working through the numbers", trace: "finance" },
  strategy:  { text: "Strategy Agent is sequencing the steps", trace: "strategy" },
  marketing: { text: "Marketing Agent is drafting experiments", trace: "marketing" },
  legal:      { text: "Legal & Compliance is checking the rules", trace: "legal" },
  operations: { text: "Operations is planning the day-to-day work", trace: "operations" },
  product:    { text: "Product is shaping the roadmap", trace: "product" },
  critic:    { text: "Checking the work", trace: "checked" },
  finalize:  { text: "Putting the answer together", trace: "assembled" },
};

const NODE_LABEL = {
  plan: "Coordinator planned the work",
  retrieval: "Research agent gathered market evidence",
  analysis: "Finance agent reasoned about cost",
  strategy: "Strategy agent sequenced the milestones",
  marketing: "Marketing agent proposed experiments",
  critic: "Critic verified the results",
  finalize: "Deliverable assembled",
  run: "Run finished",
};

/** The tools a step actually ran, as small chips: name, duration, and the safe label on
 *  hover. Empty string when nothing ran, so the panel never shows a decorative list. */
/** PLAIN-WORDS-01: an agent's plain name ("Research"), never its internal key ("retrieval"). */
function agentName(key) {
  const known = AGENT_CHOICES.find((a) => a.worker === key || a.key === key);
  if (known) return known.label.replace(/ Agent$/, "");
  return String(key).replace(/_/g, " ").replace(/^./, (ch) => ch.toUpperCase());
}

function toolChips(tools) {
  const list = Array.isArray(tools) ? tools.filter((t) => t && t.tool) : [];
  if (!list.length) return "";
  return `<span class="agents-tools">${list.map((t) => {
    const title = t.label ? ` title="${escapeHtml(t.label)}"` : "";
    // PLAIN-WORDS-01: the tool's words, not its code name, and no timings.
    return `<span class="tool ${escapeHtml(t.status || "")}"${title}>${escapeHtml(String(t.tool).replace(/_/g, " "))}</span>`;
  }).join("")}</span>`;
}

function renderStep(panel, data) {
  const list = panel.querySelector('[data-role="list"]');
  const existing = list.querySelector(`[data-node="${CSS.escape(String(data.node))}"]`);
  const status = data.status === "done" ? "done" : data.status === "failed" ? "failed" : "running";
  const label = NODE_LABEL[data.node] ?? data.node;
  // Keep tools already shown for this node if a later event arrives without them.
  const prevTools = existing?.querySelector(".agents-tools")?.outerHTML ?? "";
  const tools = toolChips(data.tools) || prevTools;
  const html = `
    <span class="agents-dot ${status}" aria-hidden="true"></span>
    <span class="agents-node">${escapeHtml(label)}</span>
    <span class="agents-state">${escapeHtml(status)}</span>
    ${status === "failed" && data.error
      ? `<span class="agents-error">${escapeHtml(String(data.error).slice(0, 300))}</span>`
      : ""}
    ${tools}`;
  if (existing) {
    existing.innerHTML = html;
    existing.className = `agents-item ${status}`;
  } else {
    const item = document.createElement("li");
    item.className = `agents-item ${status}`;
    item.dataset.node = data.node;
    item.innerHTML = html;
    list.appendChild(item);
  }
  const failed = list.querySelectorAll(".agents-item.failed").length;
  panel.querySelector('[data-role="summary"]').textContent = failed
    ? `${failed} step${failed > 1 ? "s" : ""} failed`
    : "working…";
}

/* ---- The work-story timeline (Phase 2C) ------------------------------------
   Tells the story of a run in the user's terms — who took responsibility, what each
   specialist did, whether it was verified — mapped strictly to real backend events.
   A stage is only shown once its event arrives; nothing here invents progress. */

const WT_ORDER = ["received", "analyzing", "selected", "delegated", "specialists",
                  "writing", "verification", "delivered"];

/** Option A (SIGN-25): said once if no answer or block has arrived about 8 seconds after sending. */
const SLOW_ANSWER_MS = 8000;
const SLOW_ANSWER_TEXT = "This one is taking longer than usual. SALAAR is still writing and checking it; "
  + "nothing is shown until it has been checked.";

const WT_STATE = {
  planned:   { label: "planned", cls: "planned" },
  running:   { label: "working", cls: "running" },
  completed: { label: "done", cls: "completed" },
  failed:    { label: "failed", cls: "failed" },
  skipped:   { label: "skipped", cls: "skipped" },
  awaiting:  { label: "awaiting approval", cls: "awaiting" },
};

/** Who each worker is and what they do, in a founder's words (not node ids). */
const WORKER_STORY = {
  retrieval: "Research Agent gathered market evidence",
  analysis: "Finance Agent worked through the numbers",
  strategy: "Strategy Agent sequenced the plan",
  marketing: "Marketing Agent proposed experiments",
  legal: "Legal & Compliance Agent checked the rules",
  operations: "Operations Agent planned delivery",
  product: "Product Agent shaped the roadmap",
  critic: "Critic reviewed the work",
};

function wtGroup(agent) {
  const kind = agent === "critic" ? "verify" : "specialist";
  return kind;
}

/**
 * DEF-CC-041 Part C: the title of a blocked verification stage, from the causes the server already sends
 * (DEF-CC-030: `reasons` on the `critic_blocked_deliverable` warning). The critic is named only when the critic
 * failed; a money figure or claims held back by the answer check are named as such. Display only: it never decides
 * a block. Returns null for other causes, which keep the title already shown.
 */
function blockStageTitle(reasons) {
  const r = new Set(Array.isArray(reasons) ? reasons : []);
  if (r.has("instructions_echoed")) {
    // DEF-CC-053 (SIGN-40): the copy is what happened; a money check that then failed on the copy is not the story.
    return { title: "SALAAR's checks held back the answer",
             detail: "It repeated SALAAR's own instructions instead of answering. Nothing was sent to you." };
  }
  if (r.has("unreadable_table")) {
    // DEF-CC-060 (SIGN-47): a table that could not be read; nothing was compared, so nothing "did not add up".
    return { title: "SALAAR's money check could not read a budget table",
             detail: "Nothing was sent to you." };
  }
  if (r.has("mathematical_contradiction")) {
    return { title: "SALAAR's money check held back the answer",
             detail: "Nothing was sent to you." };
  }
  if (r.has("invariant_violation")) {
    return { title: "The Critic held back the answer", detail: "Nothing was sent to you." };
  }
  if (r.has("contradicted_figure")) {
    // DEF-CC-025 (SIGN-49): the documents give that amount for something else.
    return { title: "SALAAR's checker found a figure that differs from your documents",
             detail: "Nothing was sent to you." };
  }
  if (r.has("unsourced_money")) {
    return { title: "SALAAR's checker held back a figure it could not find in your documents",
             detail: "Nothing was sent to you." };
  }
  if (r.has("unsupported_claims")) {
    return { title: "SALAAR's checker found claims your documents do not support", detail: "Nothing was sent to you." };
  }
  return null;
}

/**
 * DEF-CC-041 Part D: settle the specialists stage from what actually ran. "Specialists did the work" only after a
 * specialist reported; "No specialists needed" when the plan named none (a narrow document lookup); otherwise left
 * as it is.
 */
function settleSpecialists(panel, ranSpecialist, plannedAgents) {
  if (ranSpecialist) wtStage(panel, "specialists", { state: "completed", title: "Specialists did the work" });
  else if (Array.isArray(plannedAgents) && plannedAgents.length === 0) {
    wtStage(panel, "specialists", { state: "skipped", title: "No specialists needed",
      detail: "This answer needed no specialist agents." });
  }
}

/** Upsert one stage of the story. `state` is one of WT_STATE; detail is optional prose. */
function wtStage(panel, key, { state = "planned", title, detail } = {}) {
  const host = panel?.querySelector('[data-role="stages"]');
  if (!host) return null;
  const st = WT_STATE[state] ?? WT_STATE.planned;
  let li = host.querySelector(`[data-stage="${CSS.escape(key)}"]`);
  if (!li) {
    li = document.createElement("li");
    li.className = "wt-stage";
    li.dataset.stage = key;
    li.innerHTML = `
      <span class="wt-dot" aria-hidden="true"></span>
      <span class="wt-body">
        <b class="wt-title"></b>
        <span class="wt-detail" hidden></span>
        <ol class="wt-subs" data-role="subs" hidden></ol>
      </span>
      <span class="wt-state" data-role="state"></span>`;
    // Insert in canonical order so the story always reads top-to-bottom.
    const pos = WT_ORDER.indexOf(key);
    const after = [...host.children].find((c) => WT_ORDER.indexOf(c.dataset.stage) > pos);
    host.insertBefore(li, after ?? null);
  }
  li.dataset.state = st.cls;
  li.className = `wt-stage ${st.cls}`;
  if (title !== undefined) li.querySelector(".wt-title").textContent = title;
  const detailEl = li.querySelector(".wt-detail");
  if (detail !== undefined) {
    detailEl.textContent = detail;
    detailEl.hidden = !detail;
  }
  li.querySelector('[data-role="state"]').textContent = st.label;
  return li;
}

/** Upsert one specialist's row under the "specialists" stage — this is both "execution
 *  started" (running) and "results received" (completed, with the tools that ran). */
function wtSub(panel, node, { state = "running", tools } = {}) {
  const stage = wtStage(panel, "specialists");
  if (!stage) return;
  const subs = stage.querySelector('[data-role="subs"]');
  subs.hidden = false;
  const st = WT_STATE[state] ?? WT_STATE.running;
  let li = subs.querySelector(`[data-node="${CSS.escape(String(node))}"]`);
  const prevTools = li?.querySelector(".agents-tools")?.outerHTML ?? "";
  const toolHtml = (tools && toolChips(tools)) || prevTools;
  const story = WORKER_STORY[node] ?? `${node} worked`;
  if (!li) {
    li = document.createElement("li");
    li.dataset.node = node;
    subs.appendChild(li);
  }
  li.className = `wt-sub ${st.cls}`;
  li.innerHTML = `
    <span class="wt-dot sm" aria-hidden="true"></span>
    <span class="wt-sub-body"><span class="wt-sub-title">${escapeHtml(story)}</span>${toolHtml}</span>
    <span class="wt-sub-state">${escapeHtml(st.label)}</span>`;
}

/** Flip any still-running stage/substep to a terminal state (skipped). */
function wtFinalizeOpen(panel, state) {
  panel?.querySelectorAll('.wt-stage.running, .wt-stage.awaiting').forEach((li) => {
    const st = WT_STATE[state] ?? WT_STATE.skipped;
    li.dataset.state = st.cls; li.className = `wt-stage ${st.cls}`;
    li.querySelector('[data-role="state"]').textContent = st.label;
  });
  panel?.querySelectorAll('.wt-sub.running, .wt-sub.awaiting').forEach((li) => {
    const st = WT_STATE[state] ?? WT_STATE.skipped;
    li.className = `wt-sub ${st.cls}`;
    const s = li.querySelector(".wt-sub-state"); if (s) s.textContent = st.label;
  });
}

/* DEF-CC-047 / DEF-CC-048 (SIGN-34): the sources under an answer are one row per file, never one row per passage.
   Each row names the file, the answer's [n] numbers that point at it (n = the passage's place in the list, as the
   model was given them) and where in the file; a date only when the source has one, never "undated". The list is
   redrawn, never appended, and is drawn again after a reload from the stored citations. */
const CITE_SPLIT = " · ";   // " · ": an attachment's title is "<file> · <where>"

function citationName(c) {
  return c.filename || String(c.title || c.source || "Source").split(CITE_SPLIT)[0];
}

function citationKey(c) {
  return c.attachment_id || c.document_id || citationName(c);
}

/** Where in the file one passage is: only what the source really has, never invented. */
function citationPlace(c) {
  const loc = c.location || {};
  if (loc.page != null) return { page: Number(loc.page) };
  if (loc.slide != null) return { slide: Number(loc.slide) };
  if (loc.sheet) {
    const where = loc.cell_range ? `${loc.sheet}!${loc.cell_range}` : loc.row != null ? `${loc.sheet} row ${loc.row}` : String(loc.sheet);
    return { name: where };
  }
  if (loc.section) return { name: String(loc.section) };
  // Older citations carry the place only in their title: "lease.pdf · page 2".
  const suffix = String(c.title || "").split(CITE_SPLIT)[1] || "";
  const page = suffix.match(/^page (\d+)$/i);
  if (page) return { page: Number(page[1]) };
  const slide = suffix.match(/^slide (\d+)$/i);
  if (slide) return { slide: Number(slide[1]) };
  return suffix ? { name: suffix } : {};
}

function placesText(group) {
  const nums = (list) => [...new Set(list)].sort((a, b) => a - b);
  const parts = [];
  const pages = nums(group.pages);
  const slides = nums(group.slides);
  if (pages.length) parts.push(`${pages.length === 1 ? "page" : "pages"} ${pages.join(", ")}`);
  if (slides.length) parts.push(`${slides.length === 1 ? "slide" : "slides"} ${slides.join(", ")}`);
  parts.push(...new Set(group.names));
  const MAX = 8;
  const flat = parts.join(", ").split(", ");
  return flat.length > MAX ? `${flat.slice(0, MAX).join(", ")} … and ${flat.length - MAX} more` : parts.join(", ");
}

function renderCitations(article, citations) {
  const body = bubble(article);
  body.querySelector(".citations")?.remove();
  const usable = (citations ?? []).filter((c) => c && !c.none);
  if (!usable.length) return;
  const groups = new Map();
  usable.forEach((c, index) => {
    const key = citationKey(c);
    if (!groups.has(key)) groups.set(key, { name: citationName(c), numbers: [], pages: [], slides: [], names: [], dates: [] });
    const group = groups.get(key);
    group.numbers.push(index + 1);
    const place = citationPlace(c);
    if (place.page != null && !Number.isNaN(place.page)) group.pages.push(place.page);
    else if (place.slide != null && !Number.isNaN(place.slide)) group.slides.push(place.slide);
    else if (place.name) group.names.push(place.name);
    if (c.as_of) group.dates.push(String(c.as_of));
  });
  const list = document.createElement("ul");
  list.className = "citations";
  list.setAttribute("aria-label", "Sources");
  list.dataset.files = String(groups.size);
  list.innerHTML = [...groups.values()].map((g) => {
    const latest = g.dates.sort().at(-1);
    const meta = [g.numbers.map((n) => `[${n}]`).join(" "), placesText(g),
      latest ? `as of ${formatDate(latest) ?? latest}` : ""].filter(Boolean).join(" · ");
    return `
    <li>
      <span class="cite-title">${escapeHtml(g.name)}</span>
      <span class="cite-meta">${escapeHtml(meta)}</span>
    </li>`;
  }).join("");
  body.appendChild(list);
}

function renderAsOf(article, asOf) {
  if (!asOf) return;
  const note = document.createElement("p");
  note.className = "asof";
  note.innerHTML = `Knowledge as of <b>${escapeHtml(formatDate(asOf) ?? asOf)}</b>`;
  bubble(article).appendChild(note);
}

function renderVisual(article, data) {
  const wrap = document.createElement("div");
  wrap.className = "visual";
  wrap.innerHTML = data.kind === "bar" ? barChart(data) : `<p class="muted">Unsupported visual.</p>`;
  bubble(article).appendChild(wrap);
}

function renderDeliverable(article, data) {
  // DEF-009-B (SIGN-49): only kinds this page can draw get a card. A plan ("business_blueprint") is already in the
  // answer itself; its card had no branch here and was drawn as an empty box under the answer.
  if (data?.kind !== "presentation" && data?.kind !== "image") return;
  const wrap = document.createElement("div");
  wrap.className = "deliverable-card";
  wrap.style.margin = "1rem 0";
  wrap.style.padding = "1.2rem";
  wrap.style.border = "1px solid #E6DFD4";
  wrap.style.borderRadius = "8px";
  wrap.style.background = "#FFFDF8";

  // DEF-CC-052: a deployed page's apiBase is "" (its own address, DEPLOY-03). `||` took that for "missing" and sent the
  // founder's download to localhost; `??` keeps "" and falls back only when no configuration was loaded at all.
  const apiBase = (window.SALAAR_CONFIG?.apiBase ?? "http://localhost:8000").replace(/\/$/, "");
  const resolveUrl = (u) => {
    if (!u) return "";
    return u.startsWith("http://") || u.startsWith("https://") ? u : `${apiBase}${u.startsWith("/") ? "" : "/"}${u}`;
  };

  if (data.kind === "presentation") {
    const outlineHtml = (data.outline || []).map((t, i) => `<li>${i + 1}. ${escapeHtml(t)}</li>`).join("");
    const downloadHref = resolveUrl(data.download_url);
    wrap.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.8rem;">
        <span style="font-weight:700; color:#111111; font-size:1.1rem;">📊 ${escapeHtml(data.title)}</span>
        <span style="background:#F6EEE2; color:#C85A32; padding:3px 10px; border-radius:12px; font-size:0.8rem; font-weight:600;">
          ${data.slide_count} Slides • 16:9 PPTX
        </span>
      </div>
      <div style="font-size:0.9rem; color:#555555; margin-bottom:1rem;">
        <details>
          <summary style="cursor:pointer; color:#C85A32; font-weight:500;">View Slide Outline</summary>
          <ul style="margin:0.5rem 0 0 1.2rem; line-height:1.6;">${outlineHtml}</ul>
        </details>
      </div>
      <a href="${escapeHtml(downloadHref)}" download="${escapeHtml(data.filename)}" target="_blank" rel="noopener noreferrer"
         style="display:inline-flex; align-items:center; gap:8px; background:#111111; color:#ffffff; padding:8px 16px; border-radius:6px; text-decoration:none; font-size:0.9rem; font-weight:600;">
        📥 Download PowerPoint (.pptx)
      </a>
    `;
  } else if (data.kind === "image") {
    const imgHref = resolveUrl(data.url);
    wrap.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.8rem;">
        <span style="font-weight:700; color:#111111; font-size:1.1rem;">🎨 ${escapeHtml(data.title || "Generated Visual Creative")}</span>
        <span style="background:#F6EEE2; color:#C85A32; padding:3px 10px; border-radius:12px; font-size:0.8rem; font-weight:600;">
          ${data.width}x${data.height} PNG
        </span>
      </div>
      <div style="margin-bottom:1rem; border-radius:6px; overflow:hidden; border:1px solid #E6DFD4;">
        <img src="${escapeHtml(imgHref)}" alt="${escapeHtml(data.title)}" style="width:100%; max-width:480px; display:block; height:auto;" />
      </div>
      <a href="${escapeHtml(imgHref)}" download="${escapeHtml(data.filename)}" target="_blank" rel="noopener noreferrer"
         style="display:inline-flex; align-items:center; gap:8px; background:#111111; color:#ffffff; padding:8px 16px; border-radius:6px; text-decoration:none; font-size:0.9rem; font-weight:600;">
        📥 Download Image (.png)
      </a>
    `;
  }
  bubble(article).appendChild(wrap);
}

/**
 * Read the answer aloud.
 *
 * Audio arrives as base64 clips, one per sentence group. They play in order through a
 * single Audio element, so a long answer is one continuous read rather than a stutter of
 * separate players.
 */
let playback = null;

async function listen(article, text, button) {
  if (playback) { playback.stop(); return; }
  const original = button.textContent;
  button.textContent = "Preparing…";
  button.disabled = true;
  const cleanText = (text || "").replace(/[*_#`[\]]/g, " ").replace(/\s+/g, " ").trim();

  try {
    const { clips } = await speak(cleanText, chosenLanguage() === "auto" ? null : chosenLanguage());
    if (!clips || !clips.length) throw new Error("No backend audio returned.");

    let index = 0;
    const audio = new Audio();
    const finish = () => {
      playback = null;
      button.textContent = original;
      button.disabled = false;
      button.classList.remove("playing");
    };
    playback = { stop: () => { audio.pause(); audio.src = ""; finish(); } };

    const next = () => {
      if (index >= clips.length) { finish(); return; }
      audio.src = `data:audio/wav;base64,${clips[index++]}`;
      audio.play().catch(finish);
    };
    audio.addEventListener("ended", next);
    button.textContent = "Stop";
    button.disabled = false;
    button.classList.add("playing");
    next();
  } catch (_error) {
    // Graceful fallback to browser-native speech synthesis
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(cleanText.slice(0, 1500));
      const lang = chosenLanguage() === "auto" ? "en-IN" : chosenLanguage();
      utterance.lang = lang;
      const finishFallback = () => {
        playback = null;
        button.textContent = original;
        button.disabled = false;
        button.classList.remove("playing");
      };
      utterance.onend = finishFallback;
      utterance.onerror = finishFallback;
      playback = {
        stop: () => {
          window.speechSynthesis.cancel();
          finishFallback();
        },
      };
      button.textContent = "Stop";
      button.disabled = false;
      button.classList.add("playing");
      window.speechSynthesis.speak(utterance);
    } else {
      playback = null;
      button.textContent = original;
      button.disabled = false;
      toast("Audio playback is not supported on this device.", "error");
    }
  }
}

/** Markdown to the plain form WhatsApp understands. Mirrors the server's rules. */
function forWhatsApp(markdown, title) {
  const out = [];
  if (title) out.push(`*${title}*`, "");
  const rows = [];
  const flush = () => {
    rows.forEach((r) => {
      const cells = r.filter(Boolean);
      if (cells.length >= 2) out.push(`• ${cells[0]} — ${cells.slice(1).join(" · ")}`);
      else if (cells.length) out.push(`• ${cells[0]}`);
    });
    if (rows.length) out.push("");
    rows.length = 0;
  };
  let inFence = false;
  for (const raw of (markdown || "").split("\n")) {
    const line = raw.trimEnd();
    if (line.trim().startsWith("```")) { inFence = !inFence; continue; }
    if (inFence) continue;   // a chart's JSON is not a message
    if (line.trim().startsWith("|")) {
      const inner = line.trim().replace(/^\||\|$/g, "");
      if (!/^[\s:|-]+$/.test(inner)) rows.push(inner.split("|").map((c) => c.trim()));
      continue;
    }
    flush();
    if (!line.trim()) { out.push(""); continue; }
    const heading = line.trim().match(/^#{1,4}\s+(.*)$/);
    if (heading) { out.push(`*${heading[1].trim()}*`); continue; }
    out.push(line
      .replace(/\*\*([^*]+)\*\*/g, "\u0001$1\u0001")
      .replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1_$2_")
      .replace(/\u0001/g, "*")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .trim());
  }
  flush();
  return out.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

async function copyForWhatsApp(button, text, title) {
  const original = button.textContent;
  try {
    await navigator.clipboard.writeText(forWhatsApp(text, title));
    button.textContent = "Copied";
    setTimeout(() => { button.textContent = original; }, 1600);
  } catch {
    toast("Could not copy. Select the text and copy it manually.", "error");
  }
}

async function downloadPdf(button, text, title, language, theme) {
  const original = button.textContent;
  button.textContent = "Making…";
  button.disabled = true;
  try {
    const blob = await exportPdf({ markdown: text, title, language, theme });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${(title || "salaar").replace(/[^\w -]/g, "").trim() || "salaar"}.pdf`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch (error) {
    toast(error.message ?? "Could not make the PDF.", "error");
  } finally {
    button.textContent = original;
    button.disabled = false;
  }
}

/** "Go deeper / just the risks / shorter" — contextual follow-up actions. */
const REFINEMENT_CONFIG = {
  deep: {
    prompt: "Expand the competitor analysis, provide more supporting evidence and explain the financial assumptions in greater detail.",
    display: "Go deeper — expanded analysis, competitor breakdown & financial assumptions",
  },
  risks: {
    prompt: "Give me just the risks: what are the key financial, operational, market, and regulatory risks, along with early warning signs and mitigations?",
    display: "Just the risks — financial, operational, market & regulatory risks",
  },
  quick: {
    prompt: "Produce a concise version of the previous answer: preserve critical numbers, break-even targets, and the main immediate action.",
    display: "Shorter — concise executive brief and key numbers",
  },
};

/** PLAIN-WORDS-01: the model's family name ("Sarvam"), not its version string. */
function modelFamily(execution) {
  const provider = String(execution?.provider || "").toLowerCase();
  const names = { sarvam: "Sarvam", openai: "OpenAI", anthropic: "Claude", fake: "Practice model" };
  return names[provider] || String(execution?.model || "SALAAR").split(/[-_ ]/)[0].replace(/^./, (ch) => ch.toUpperCase());
}

function renderRefinements(article, question, assigned) {
  if (!question || bubble(article).querySelector(".refinements")) return;
  const row = document.createElement("div");
  row.className = "refinements";
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", "Ask for a different depth");
  const title = (question || "Salaar").slice(0, 60);

  const execPill = state.lastExecution
    ? `<span class="msg-execution-pill" title="The model that wrote this answer, and what it cost">${escapeHtml(modelFamily(state.lastExecution))}${state.lastExecution.cost ? ` &middot; &#8377;${Number(state.lastExecution.cost).toFixed(2)}` : ""}</span>`
    : "";

  row.innerHTML = [
    `<button class="chip sm listen" type="button" data-listen>Listen</button>`,
    `<button class="chip sm" type="button" data-copy>Copy</button>`,
    `<button class="chip sm" type="button" data-feedback="up" title="Helpful response">&#128077;</button>`,
    `<button class="chip sm" type="button" data-feedback="down" title="Needs improvement">&#128078;</button>`,
    `<button class="chip sm" type="button" data-pdf>PDF</button>`,
    ...REFINEMENTS.map((r) => `
      <button class="chip sm" type="button" data-depth="${r.depth}">${r.label}</button>`),
    execPill,
  ].join("");
  bubble(article).appendChild(row);
  const answerText = () => article.querySelector(".text")?.innerText ?? "";
  row.querySelector("[data-listen]")?.addEventListener("click", (event) => {
    listen(article, article.querySelector(".text")?.textContent ?? "", event.currentTarget);
  });
  row.querySelector("[data-copy]")?.addEventListener("click", (event) => {
    copyForWhatsApp(event.currentTarget, answerText(), title);
  });
  row.querySelectorAll("[data-feedback]").forEach((btn) => {
    btn.addEventListener("click", () => {
      btn.classList.add("feedback-active");
      toast("Thank you for your feedback!");
    });
  });
  row.querySelector("[data-pdf]")?.addEventListener("click", (event) => {
    downloadPdf(event.currentTarget, answerText(), title, chosenLanguage(), chosenTheme());
  });
  row.querySelectorAll("[data-depth]").forEach((button) => {
    button.addEventListener("click", () => {
      row.remove();                       // one refinement per answer
      const conf = REFINEMENT_CONFIG[button.dataset.depth] || {};
      const promptText = conf.prompt || question;
      send(promptText, assigned, button.dataset.depth, conf.display || button.textContent);
    });
  });
}

/** One quiet line under the answer. Used for the basis and for the critic's caveat. */
function noteOnAnswer(article, text) {
  const line = document.createElement("p");
  line.className = "basis";
  line.textContent = text;
  bubble(article).appendChild(line);
}

/**
 * DEF-CC-039: what an answer rests on, in three cases: passages from the founder's documents,
 * a file that could not be read (no text in it), or general knowledge because nothing matched.
 */
/**
 * The basis line (master prompt item 2, SIGN-23). `provenance.evidence` counts everything the answer was given -
 * the founder's files and Knowledge Base, but also shared public documents, official records and image findings - so
 * the line never calls them all "your documents": it points at the list of sources directly beneath it, which names
 * each one. `listed` is false when no source list is shown, and the line then does not say "listed below".
 */
function basisLine(provenance, { listed = true, files = 0 } = {}) {
  const unreadable = provenance.unreadable ?? [];
  const names = unreadable.map((name) => `"${name}"`).join(", ");
  const couldNot = unreadable.length
    ? `Could not read ${names}: no text in ${unreadable.length === 1 ? "it" : "them"} (a scan or pictures of pages).`
    : "";
  if (provenance.evidence) {
    const n = Number(provenance.evidence);
    const from = listed && files ? ` from ${files} file${files === 1 ? "" : "s"}` : "";
    const based = `Based on ${n} passage${n === 1 ? "" : "s"}${from}${listed ? ", listed below" : ""}.`;
    return couldNot ? `${based} ${couldNot}` : based;
  }
  return couldNot || "Answered from general knowledge, not from your documents.";
}

/** One quiet line under the answer, above its sources: what it was based on. Drawn once. */
function renderBasis(article, provenance) {
  const body = bubble(article);
  if (body.querySelector(".basis")) return;
  const sources = body.querySelector(".citations");
  const line = document.createElement("p");
  line.className = "basis";
  line.textContent = basisLine(provenance, { listed: Boolean(sources), files: Number(sources?.dataset.files) || 0 });
  body.insertBefore(line, sources ?? null);
}

function renderApprovalCard(article, data) {
  const card = document.createElement("div");
  card.className = "action-approval-card";
  card.setAttribute("role", "alertdialog");
  card.setAttribute("aria-label", "Action Approval Required");

  const approvalId = data.approval_id || data.id;
  const toolName = escapeHtml(data.tool || "Sensitive Operation");
  const agentName = escapeHtml(data.node || data.requesting_agent || "Specialist Agent");
  const reasonText = escapeHtml(data.reason || data.why_required || "Action requires founder authorization.");
  const riskLevel = escapeHtml((data.risk || "high").toUpperCase());

  // Evidence presentation
  const evidenceItems = Array.isArray(data.evidence) && data.evidence.length
    ? data.evidence.map((ev) => `
        <li class="approval-evidence-item">
          <strong>${escapeHtml(ev.title || "Document Source")}</strong>
          <p>${escapeHtml(ev.text || "")}</p>
        </li>`).join("")
    : `<li class="approval-evidence-none">No supporting evidence attached.</li>`;

  card.innerHTML = `
    <div class="approval-header">
      <span class="badge warn">APPROVAL REQUIRED</span>
      <span class="badge">${riskLevel} RISK</span>
      <span class="approval-agent">Agent: ${agentName}</span>
    </div>

    <div class="approval-body">
      <div class="approval-section">
        <h4>A. What SALAAR wants to do</h4>
        <p>Execute tool <code>${toolName}</code></p>
      </div>

      <div class="approval-section">
        <h4>B. Why this action is required</h4>
        <p>${reasonText}</p>
      </div>

      <div class="approval-section">
        <h4>C. Evidence supporting the action</h4>
        <ul class="approval-evidence-list">${evidenceItems}</ul>
      </div>

      <div class="approval-section">
        <h4>D. Expected Consequences</h4>
        <p><strong>If approved:</strong> SALAAR executes the tool and resumes autonomous planning.</p>
        <p class="muted"><strong>If rejected:</strong> The action is blocked and the agent will seek an alternative or stop.</p>
      </div>
    </div>

    <div class="approval-actions" id="actions-${escapeHtml(approvalId)}">
      <button class="btn sm" type="button" data-decision="approved">✓ Approve Action</button>
      <button class="btn sm ghost" type="button" data-decision="rejected">✕ Reject Action</button>
    </div>`;

  bubble(article).appendChild(card);

  const actionsDiv = card.querySelector(`#actions-${approvalId}`);
  actionsDiv?.querySelectorAll("[data-decision]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const decision = btn.dataset.decision;
      btn.disabled = true;
      btn.textContent = decision === "approved" ? "Approving…" : "Rejecting…";
      try {
        await decideApproval(approvalId, decision);
        actionsDiv.innerHTML = `<span class="badge ${decision === "approved" ? "ok" : "warn"}">
          Action ${decision === "approved" ? "Approved & Resumed" : "Rejected"}
        </span>`;
        toast(`Action ${decision === "approved" ? "approved" : "rejected"}.`, "ok");
      } catch (err) {
        btn.disabled = false;
        btn.textContent = decision === "approved" ? "✓ Approve Action" : "✕ Reject Action";
        toast(err.message ?? "Failed to submit decision.", "error");
      }
    });
  });
}

function renderUpgrade(article, data) {
  const card = document.createElement("div");
  card.className = "upgrade";
  card.innerHTML = `
    <h3>${escapeHtml(data.message ?? "You are out of tokens.")}</h3>
    <p class="muted">Your balance is ${escapeHtml(String(data.balance ?? 0))} tokens.</p>
    <div class="plans">
      ${(data.upgrade_options ?? []).map((p) => `
        <a class="plan-card" href="./usage.html">
          <b>${escapeHtml(p.name)}</b>
          <span class="price">${escapeHtml(p.price_inr === "0.00" ? "Free" : `₹${p.price_inr}/mo`)}</span>
          <span class="muted">${escapeHtml(String(p.token_quota))} tokens / month</span>
        </a>`).join("")}
    </div>`;
  bubble(article).appendChild(card);
}

function renderRefusal(article, data) {
  bubble(article).innerHTML = `
    <div class="refusal">
      <p>${escapeHtml(data.message || "I cannot act on that request.")}</p>
    </div>`;
}

/**
 * DEF-CC-030 (reopened, SIGN-22): the block card. Its first sentence is the cause the server recorded (the
 * `critic_blocked_deliverable` warning's message, DEF-CC-030 `c5ee37f`); until that arrives it says only that the
 * gate blocked the answer. It never states a cause the checker did not find, and never shows the execution id, which
 * stays in the server logs and in the answer's `data-execution-id`.
 */
/**
 * PLAIN-WORDS-01 Part A (SIGN-31): the checker's codes are never shown. Each code has a plain name; the checker's own
 * sentence (with its numbers) follows it. tests/browser/cc_plain_words.e2e.mjs fails if a code the checkers can emit
 * has no name here.
 */
const CHECK_NAMES = {
  UNALLOCATED_BUDGET_GAP: "Part of your budget isn't assigned",
  BUDGET_SUM_RECONCILIATION: "The budget lines don't add up to the total",
  STATED_TOTAL_DISCREPANCY: "The total stated doesn't match its lines",
  CONFLICTING_TABLE_TOTALS: "Two tables give different totals",
  BUDGET_OVERALLOCATION: "The plan spends more than your budget",
  PERCENTAGE_SUM_MISMATCH: "The percentages don't add up to 100%",
  LINE_ITEM_PERCENTAGE_MISMATCH: "A line's percentage doesn't match its amount",
  ZERO_VALUE_ALLOCATION: "A budget line is ₹0",
  NEGATIVE_BUDGET_VALUE: "A budget line is below zero",
  UNVERIFIED_RANGE_ALLOCATION: "A budget line is a range, not an amount",
  DUPLICATE_ALLOCATION_DETECTED: "The same cost is counted twice",
  MISSING_WORKING_CAPITAL_ALLOCATION: "No money set aside for day-to-day running",
  WORKING_CAPITAL_RUNWAY_DEFICIT: "Day-to-day money runs out before the plan ends",
  RUNWAY_UNSUPPORTED_BY_RESERVE: "The months claimed aren't covered by the money set aside",
  MISSING_CONTINGENCY_RESERVE: "No money kept aside for surprises",
  INSUFFICIENT_CONTINGENCY_RESERVE: "Too little kept aside for surprises",
  DAILY_TO_MONTHLY_REVENUE_MISMATCH: "Daily and monthly sales don't match",
  ZERO_OR_NEGATIVE_CONTRIBUTION: "A sale earns nothing, or loses money, after its costs",
  CHANNEL_CONTRIBUTION_MARGIN_MISMATCH: "A sales channel's margin doesn't add up",
  BREAKEVEN_ARITHMETIC_ERROR: "The break-even sum is wrong",
  NARRATIVE_TABLE_CONTRADICTION: "The text and the table give different figures",
  FINAL_RESPONSE_PLAN_MISMATCH: "The answer's total differs from the plan SALAAR worked out",
  TRUNCATED_MARKDOWN_TABLE: "A table in the answer was cut off",
  MALFORMED_JSON_TABLE: "A table in the answer could not be read",
  NO_BUDGET_SECTION_FOUND: "No budget found to check",
};

/** A finding's plain name: never the code itself. */
function checkName(code) {
  if (!code) return "A finding";
  return CHECK_NAMES[String(code).toUpperCase()] ?? "A figure that doesn't add up";
}

function renderBlockCard(answer, { financial = false, cause = null, violations = [] } = {}) {
  answer._blockCard = { financial, cause, violations };
  const title = "&#9888; SALAAR held back this answer";
  const first = cause ? escapeHtml(cause) : "SALAAR's checks held back this answer.";
  const findings = violations.length
    ? `<p style="margin:0.6rem 0 0 0; font-size:0.85rem; color:#333333;">${financial ? "What did not add up:" : "What could not be checked:"}</p>
       <ul style="margin:0.3rem 0 0 1.2rem; color:#A83210; font-size:0.85rem; line-height:1.5;">
         ${violations.map((v) => `<li><strong>${escapeHtml(checkName(v.rule_id || v.rule))}</strong>: ${escapeHtml(v.description || v.detail || "")}</li>`).join("")}
       </ul>`
    : "";
  bubble(answer).innerHTML = `
    <div class="invariant-blocked-card" style="border: 2px solid #C85A32; background: #FFF7F5; padding: 1.2rem; border-radius: 8px; margin: 0.5rem 0;">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.6rem;">
        <span style="font-weight:700; color:#A83210; font-size:1.05rem;">${title}</span>
        <span style="background:#FCEBE6; color:#A83210; padding:2px 8px; border-radius:10px; font-size:0.75rem; font-weight:700;">Not sent</span>
      </div>
      <p data-role="cause" style="margin:0; font-size:0.9rem; color:#333333;">${first}</p>
      ${findings}
    </div>
  `;
}

function renderNotice(article, message) {
  const note = document.createElement("p");
  note.className = "answer-notice";
  note.textContent = message;
  article.querySelector(".bubble")?.appendChild(note);
}

function renderError(article, error) {
  bubble(article).innerHTML = `
    <div class="failure" role="alert">
      <p>${escapeHtml(error.message ?? "Something went wrong.")}</p>
      ${error.code === "conversation_changed" || error.retryable === false ? ""   // DEF-CC-012: only when it can help
        : '<button class="btn ghost sm" type="button" data-role="retry">Try again</button>'}
    </div>`;
  article.querySelector('[data-role="retry"]')?.addEventListener("click", () => {
    article.remove();
    send(state.pending ?? "");
  });
}

/* -------------------------------------------------------------------- send */

/**
 * The live activity line.
 *
 * `stage` is a key from ACTIVITY. Each call changes the line, appends to the trace, and
 * restarts the mark's animation so a new stage visibly *starts* rather than the text
 * quietly swapping underneath.
 */
const seenStages = new Set();

function showThinking(stage) {
  if (!els.thinking) return;
  if (!stage) {
    els.thinking.hidden = true;
    seenStages.clear();
    if (els.activityTrace) els.activityTrace.textContent = "";
    return;
  }
  // DEF-CC-046: a step this table does not know never prints its internal key; the line keeps what it said.
  const entry = ACTIVITY[stage];
  if (!entry) return;
  els.thinking.hidden = false;
  if (els.thinkingText) els.thinkingText.textContent = entry.text;

  // Restart the animation, so a new phase reads as a new thing happening.
  const mark = els.thinking.querySelector(".activity-mark");
  if (mark) {
    mark.classList.remove("pulse");
    void mark.offsetWidth;      // force a reflow so the animation restarts
    mark.classList.add("pulse");
  }

  if (entry.trace && !seenStages.has(entry.trace)) {
    seenStages.add(entry.trace);
    if (els.activityTrace) {
      els.activityTrace.textContent = [...seenStages].slice(-6).join(" · ");
    }
  }
}

function setStatus(text) {
  if (els.status) els.status.textContent = text;
}

/**
 * DEF-CC-046 (SIGN-38): the server's progress messages are written for its logs ("Selected model: sarvam/... (CATEGORY)",
 * "Verified 2 attachment(s)"). A founder reads a plain line per stage instead. Only the three steps whose messages are
 * already plain (SIGN-24/25: the word count, the check, the number of claims checked) show the server's own text.
 * Any other stage leaves the line as it was.
 */
const PLAIN_SERVER_STEPS = new Set(["writing", "checking", "checked", "reading_scan", "fixing"]);   // item 8: "reading_scan"; DEF-CC-043: "fixing"
const STAGE_WORDS = {
  PROCESSING_ATTACHMENTS: { running: "Reading your files", completed: "Your files are ready" },
  AGENT_SELECTION: { running: "Choosing how to answer", completed: "Choosing how to answer" },
  VISION_ANALYSIS: { running: "Looking at your pictures", completed: "Looked at your pictures" },
  PRESENTATION_GENERATION: { running: "Making your slides", completed: "Your slides are ready" },
  IMAGE_GENERATION: { running: "Making your picture", completed: "Your picture is ready" },
  RESPONSE_ASSEMBLY: { running: "Putting the answer together", completed: "Putting the answer together" },
  GENERATION: { running: "Writing your answer", completed: "Writing your answer" },
  VERIFICATION: { running: "Checking the answer against your sources", completed: "Checking the answer against your sources" },
};

export function progressWords(data) {
  if (!data) return "";
  if (PLAIN_SERVER_STEPS.has(data.step) && typeof data.message === "string") return data.message;
  const words = STAGE_WORDS[data.stage];
  if (!words) return "";
  return data.status === "completed" ? words.completed : words.running;
}

/* --------------------------------------------------------------- the agents */

let roster = [];

/**
 * Command Centre item 3 (SIGN-23): the plan's reason, credited to what decided it - SALAAR's rule-based planner, not
 * the Coordinator agent - in the planner's own plain-English words. Only a normal answer plan shows it: a greeting or a
 * clarification that carries on into an answer has an internal reason, which stays off screen.
 */
function surfaceReason(panel, data) {
  const el = panel?.querySelector('[data-role="reason"]');
  if (!el) return;
  const text = data && data.mode === "answer" && typeof data.reason === "string" && data.reason.trim()
    ? `SALAAR's planner: ${data.reason.trim()}` : "";
  el.textContent = text;
  el.hidden = !text;
}

/** HOLD-01 header fix: when a run ends, the panel's header states how it ended ("blocked", "failed", "stopped"),
 *  never an in-progress label such as "working…" or "plan · …". */
function settleHeader(panel, text) {
  const summary = panel?.querySelector('[data-role="summary"]');
  if (summary) summary.textContent = text;
}

function showRoster(agents, active) {
  roster = agents ?? roster;
  if (els.rail && roster.length) renderAgentsRail(els.rail, roster, active ?? []);
}

/** A `step` event updates the rail as well as the transcript panel. */
function markAgent(node, status) {
  const map = { retrieval: "retrieval", analysis: "analysis", strategy: "strategy",
                marketing: "marketing", legal: "legal", operations: "operations",
                product: "product", critic: "critic" };
  const name = map[node] ?? (node === "plan" ? "coordinator" : null);
  if (name && els.rail) setAgentState(els.rail, name, status);
  if (node === "finalize" && els.rail) {
    els.rail.querySelectorAll(".agent").forEach((item) => {
      if (item.classList.contains("running")) setAgentState(els.rail, item.dataset.agent, "done");
    });
  }
}

/* ---------------------------------------------------------- chat attachments

   Files picked here are attached to the NEXT message, as a collection. They upload to
   /v1/attachments (ConversationAttachment) — the per-conversation path that reads images
   through vision and documents through the text extractor, and that the chat turn binds to
   this conversation. This is deliberately NOT /v1/documents (the permanent Knowledge
   Centre), which is text-only and 415s images. The ids ride along with the question as
   `attachment_ids`; the backend resolves and scopes them to the owner.
*/

const ATTACH_MAX_FILES = 10;
const ATTACH_MAX_BYTES = 25 * 1024 * 1024;   // mirrors the backend's 25 MB ceiling
// Documents only until image reading (G3) is reviewed: an image would start a vision call (SIGN-08).
const ATTACH_ACCEPT = /\.(pdf|docx|pptx|xlsx|csv|tsv|txt|md|markdown|json|xml|ya?ml|rtf|html?|log|py|js|ts|tsx|jsx|sql|css|sh)$/i;
const ATTACH_IMAGE = /\.(png|jpe?g|webp|gif|bmp|tiff?|heic)$/i;
let attachSeq = 0;

function humanSize(bytes) {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** The ids of files that finished uploading — the ones safe to send with a question. */
function readyAttachmentIds() {
  return state.attachments
    .filter((a) => a.status === "ready" && a.attachmentId)
    .map((a) => a.attachmentId);
}

/** DEF-CC-039: the chip's second line. A document with no readable text says so at upload. */
function attachmentMeta(a) {
  if (a.status === "uploading") return "reading…";
  if (a.status === "error") return a.error || "couldn't read";
  if (a.pages && a.readablePages === 0) return "scanned: SALAAR reads it when you ask";   // item 8 (SIGN-46)
  if (a.pages && a.readablePages < a.pages) {
    return `${a.pages - a.readablePages} of ${a.pages} parts have no readable text`;
  }
  // DEF-CC-036 part 3.4 (SIGN-19): what this document adds to the main reply of each answer that uses it, computed
  // by the server from the pipeline's own retrieval limits. A long document is capped: say so, never a per-page rate.
  if (a.tokensPerAnswer) {
    const n = (Math.max(100, Math.round(a.tokensPerAnswer / 100) * 100)).toLocaleString("en-IN");
    return a.tokensPerAnswerCapped
      ? `${humanSize(a.size)} · adds about ${n} tokens to each answer (the most a document adds, however long)`
      : `${humanSize(a.size)} · adds about ${n} tokens to each answer`;
  }
  return humanSize(a.size);
}

/** One authoritative render of the composer's attachment row from state. */
/* ------------------------------------------- KEEP-FILE-01 (SIGN-31): keep a chat file in your Documents */

/** Words for a file's kept state. */
function keptWords(kept) {
  if (!kept) return "";
  if (kept.state === "kept") return kept.already ? "Already in your Documents" : "Kept in your Documents";
  if (kept.state === "keeping") return "Keeping…";
  if (kept.state === "failed") return kept.reason || "Couldn't keep this file";
  return "";
}

/** The composer's choice for a ready document: unticked is "Just this chat" (the default); ticked keeps it. */
function keepControl(a) {
  if (a.status !== "ready" || a.isImage || !a.attachmentId) return "";
  if (a.pages && a.readablePages === 0) return `<span class="attachment-keep">Scans can't be kept yet</span>`;
  if (a.kept && a.kept.state !== "not_kept") {
    return `<span class="attachment-keep" data-keep-state="${escapeHtml(a.kept.state)}">${escapeHtml(keptWords(a.kept))}</span>`;
  }
  return `<label class="attachment-keep"><input type="checkbox" data-keep-composer="${a.localId}"> Also keep in my Documents</label>`;
}

/** Keep a file and follow it until it is kept, or cannot be. Returns its final kept state. */
async function keepFile(id) {
  try {
    let kept = await keepAttachment(id);
    for (let i = 0; kept?.state === "keeping" && i < 30; i++) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      kept = (await attachmentDetail(id))?.kept;
    }
    return kept || { state: "failed", reason: "Couldn't keep this file" };
  } catch (error) {
    return { state: "failed", reason: error?.message || "Couldn't keep this file" };
  }
}

/** Under a question's files: "Keep … in Documents" for each document not kept yet, or its kept state. */
function renderKeepRow(article, items) {
  const keepable = items.filter((f) => (f.attachmentId || f.id) && !f.isImage && !f.thumb);
  if (!keepable.length) return;
  const row = document.createElement("div");
  row.className = "msg-file-keep";
  row.innerHTML = keepable.map((f) => {
    const id = f.attachmentId || f.id;
    const kept = typeof f.kept === "string" ? { state: f.kept } : f.kept;
    // DEF-CC-050 (SIGN-35): a file with no readable text (a scan) is never offered for keeping, live or after a
    // reload; the server would refuse it, and the composer chip already says so.
    const scan = f.keepable === false || (f.pages && f.readablePages === 0);
    if ((!kept || kept.state === "not_kept") && scan) {
      return `<span class="file-kept" data-keep-state="not_keepable">${escapeHtml(f.name)}: Scans can't be kept yet</span>`;
    }
    return kept && kept.state !== "not_kept"
      ? `<span class="file-kept" data-keep-state="${escapeHtml(kept.state)}">${escapeHtml(f.name)}: ${escapeHtml(keptWords(kept))}</span>`
      : `<button type="button" class="chip sm" data-keep-file="${escapeHtml(id)}">Keep ${escapeHtml(f.name)} in Documents</button>`;
  }).join("");
  bubble(article).appendChild(row);
}

function renderAttachments() {
  if (!els.attachments) return;
  // Say where the files go: this message, not the permanent Knowledge Base (SIGN-08).
  const note = state.attachments.length
    ? `<span class="attachment-meta attachments-note" style="flex-basis: 100%">Kept files are used in your future answers and by your agents. Only you can see them.</span>`
    : "";
  els.attachments.innerHTML = note + state.attachments.map((a) => {
    const meta = attachmentMeta(a);
    const face = a.thumb
      ? `<img class="attachment-thumb" src="${a.thumb}" alt="">`
      : `<span class="attachment-mark" aria-hidden="true">
           <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">
             <path d="M14 3v5h5M6 3h9l5 5v13H6z"/></svg></span>`;
    const retry = a.status === "error"
      ? `<button type="button" class="attachment-retry" data-retry="${a.localId}">retry</button>`
      : "";
    return `<div class="attachment ${a.status}" data-id="${a.localId}">
      ${face}
      <span class="attachment-info">
        <span class="attachment-name">${escapeHtml(a.name)}</span>
        <span class="attachment-meta">${escapeHtml(meta)}</span>
      </span>
      ${keepControl(a)}
      ${retry}
      <button type="button" class="attachment-remove" data-remove="${a.localId}"
              aria-label="Remove ${escapeHtml(a.name)}">×</button>
    </div>`;
  }).join("");
}

/** Validate and queue each picked file; uploads run concurrently (capped by the file limit). */
function handleAttachments(files) {
  const list = Array.from(files || []);
  for (const file of list) {
    if (state.attachments.length >= ATTACH_MAX_FILES) {
      toast(`You can attach up to ${ATTACH_MAX_FILES} files per message.`, "error");
      break;
    }
    if (file.size > ATTACH_MAX_BYTES) {
      toast(`"${file.name}" is larger than 25 MB.`, "error");
      continue;
    }
    if (ATTACH_IMAGE.test(file.name)) {
      toast(`"${file.name}" is an image. Images can't be attached to a message yet; attach a document instead.`, "error");
      continue;
    }
    if (!ATTACH_ACCEPT.test(file.name)) {
      toast(`"${file.name}" is a file type I can't read yet.`, "error");
      continue;
    }
    // A double-pick of the same file should not upload it twice.
    if (state.attachments.some((a) => a.name === file.name && a.size === file.size)) {
      continue;
    }
    const entry = {
      localId: `att-${++attachSeq}`,
      name: file.name,
      size: file.size,
      file,
      status: "uploading",
      attachmentId: null,
      isImage: false,
      thumb: "",
      error: "",
    };
    state.attachments.push(entry);
    uploadOne(entry);
  }
  renderAttachments();
}

/** Upload (or re-upload) one file to /v1/attachments, keeping its chip honest throughout. */
async function uploadOne(entry) {
  entry.status = "uploading";
  entry.error = "";
  renderAttachments();
  try {
    const data = await uploadAttachment(entry.file);
    entry.attachmentId = data.id;
    entry.isImage = Boolean(data.is_image);
    entry.thumb = data.thumbnail_data_uri || "";
    if (data.file_size != null) entry.size = data.file_size;
    entry.pages = data.pages ?? null;
    entry.readablePages = data.readable_pages ?? null;
    entry.tokensPerAnswer = data.tokens_per_answer ?? null;
    entry.tokensPerAnswerCapped = Boolean(data.tokens_per_answer_capped);
    entry.status = "ready";
    if (entry.pages && entry.readablePages === 0) {
      // DEF-CC-039 (accept with a warning): keep the file, say now what a question about it will do.
      // Item 8 (SIGN-46): a scan is read with Sarvam Document AI when the founder asks (up to 20 pages).
      toast(`"${entry.name}" is a scan (pictures of pages). SALAAR will read its pages when you ask about it.`, "info");
    }
  } catch (error) {
    entry.status = "error";
    if (error?.code === "unsupported_document" || error?.code === "invalid_image") {
      entry.error = "unsupported format";
    } else if (error?.code === "image_too_large" || error?.code === "file_too_large") {
      entry.error = "too large";
    } else {
      entry.error = "upload failed";
    }
    toast(error?.message ?? `"${entry.name}" could not be read.`, "error");
  }
  renderAttachments();
}

/** Remove a chip; delete the server-side attachment too if it had uploaded. */
async function removeAttachment(localId) {
  const entry = state.attachments.find((a) => a.localId === localId);
  if (!entry) return;
  state.attachments = state.attachments.filter((a) => a.localId !== localId);
  renderAttachments();
  if (entry.attachmentId) {
    try { await deleteAttachment(entry.attachmentId); } catch { /* best effort cleanup */ }
  }
}

/** Compact preview of the files that went out with a user message. */
function renderUserAttachments(article, items) {
  article._files = items;   // item 6: an edit carries these to the edited question
  if (!items.length) return;
  const row = document.createElement("div");
  row.className = "msg-user-attachment-preview";
  row.innerHTML = items.map((a) => a.thumb
    ? `<img src="${a.thumb}" alt="${escapeHtml(a.name)}" title="${escapeHtml(a.name)}">`
    : `<span class="attachment-name">${escapeHtml(a.name)}</span>`).join("");
  bubble(article).appendChild(row);
  renderKeepRow(article, items);   // KEEP-FILE-01
}

/** The whole thread as one document — the working, not just the last paragraph. */
async function exportWholeChat(button) {
  if (!state.conversationId) return;
  const original = button.textContent;
  button.textContent = "Preparing…";
  button.disabled = true;
  try {
    const blob = await exportConversation(state.conversationId, {
      theme: chosenTheme(),
      language: chosenLanguage() === "auto" ? null : chosenLanguage(),
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "salaar-conversation.pdf";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch (error) {
    toast(error.message ?? "Could not export this conversation.", "error");
  } finally {
    button.textContent = original;
    button.disabled = false;
  }
}

/** A read-only link, so a partner can open it on their own Salaar and keep reading. */
async function shareChat(button) {
  if (!state.conversationId) return;
  const original = button.textContent;
  button.textContent = "Making link…";
  button.disabled = true;
  try {
    const share = await shareConversation(state.conversationId);
    const url = `${location.origin}/s/${share.token}`;
    try {
      await navigator.clipboard.writeText(url);
      toast("Link copied. Anyone with it can read this conversation — not edit it.");
    } catch {
      toast(`Share link: ${url}`);
    }
  } catch (error) {
    toast(error.message ?? "Could not create a link.", "error");
  } finally {
    button.textContent = original;
    button.disabled = false;
  }
}

/** The refinements offered with an answer. Depth, not a new question. */
const REFINEMENTS = [
  { depth: "deep", label: "Go deeper" },
  { depth: "risks", label: "Just the risks" },
  { depth: "quick", label: "Shorter" },
];

/** The language the person chose, remembered across visits. "auto" follows what they type. */
const LANG_KEY = "salaar.language";

// Distinct from ui.js's `salaar.theme`, which is the light/dark toggle.
const DOC_THEME_KEY = "salaar.docTheme";

function chosenTheme() {
  try {
    const stored = localStorage.getItem(DOC_THEME_KEY);
    // An empty or unknown value means unset; a stale key must not blank the picker.
    return stored && stored.trim() ? stored : "arch";
  } catch {
    return "arch";
  }
}

function rememberTheme(id) {
  try { localStorage.setItem(DOC_THEME_KEY, id); } catch { /* private mode */ }
}

/** Fill the theme picker from the server, so adding a theme needs no frontend change. */
async function loadThemes() {
  if (!els.theme) return;
  try {
    const list = await fetchThemes();
    if (!list.length) return;
    els.theme.innerHTML = list.map((t) => `
      <option value="${escapeHtml(t.id)}" title="${escapeHtml(t.blurb)}">
        ${escapeHtml(t.name)}
      </option>`).join("");
    // A select whose value matches no option renders blank. Never allow that.
    const wanted = chosenTheme();
    els.theme.value = list.some((t) => t.id === wanted) ? wanted : list[0].id;
    rememberTheme(els.theme.value);
  } catch {
    // the picker keeps its single default; export still works with the house theme
  }
}

function chosenLanguage() {
  try { return localStorage.getItem(LANG_KEY) ?? "auto"; } catch { return "auto"; }
}

function rememberLanguage(code) {
  try {
    if (code && code !== "auto") localStorage.setItem(LANG_KEY, code);
    else localStorage.removeItem(LANG_KEY);
  } catch { /* private mode */ }
}

export async function send(text, assigned = [], depth = null, displayLabel = null, options = {}) {
  if (state.streaming || !text.trim()) return;
  if (!requireSignIn()) return;

  // The files attached to THIS message. Only fully-uploaded ones go; a still-reading or
  // failed file is left out with a note rather than silently dropped. Clear the composer
  // row so the collection is not re-sent with the next question.
  const sentAttachments = state.attachments.filter((a) => a.status === "ready" && a.attachmentId);
  const attachmentIds = sentAttachments.map((a) => a.attachmentId);
  const notReady = state.attachments.length - sentAttachments.length;
  if (notReady > 0) toast(`${notReady} file(s) weren't ready and were not attached.`, "error");
  if (state.attachments.length) { state.attachments = []; renderAttachments(); }

  state.pending = text;
  state.lastQuestion = text;
  state.streaming = true;
  setReplaceControls(true);
  els.send.disabled = true;
  els.stop.hidden = false;
  setStatus("Salaar is working…");
  showThinking("reading");

  if (els.rail) resetAgents(els.rail);
  // Item 5: a regenerate answers the question already on screen; it is never shown twice.
  const userArticle = options.questionArticle ?? addMessage("user");
  if (!options.questionArticle) {
    textNode(userArticle).textContent = displayLabel || text;
    // Item 6 (D1 a): an edited question shows the files the original was sent with, as the server now links them.
    renderUserAttachments(userArticle, [...(options.files ?? []), ...sentAttachments]);
  }
  syncWatermark();

  const answer = addMessage("assistant");
  answer.setAttribute("aria-busy", "true");
  let answerText = "";
  let agents = null;
  let firstTokenSeen = false;
  // DEF-CC-041 Part D: the timeline claims only what this run actually reported.
  let ranSpecialist = false, ranCritic = false, plannedAgents = null;
  const liveCitations = [];   // DEF-CC-047: every source this answer has received, redrawn as one row per file
  // Option A: no words are shown before the whole answer is checked; say so honestly if that takes a while.
  let settled = false, slowShown = false;
  const slowTimer = setTimeout(() => {
    if (settled) return;
    slowShown = true;
    setStatus(SLOW_ANSWER_TEXT);
    const open = agents?.querySelector('.wt-stage[data-stage="writing"].running, .wt-stage[data-stage="verification"].running');
    if (open) wtStage(agents, open.dataset.stage, { detail: SLOW_ANSWER_TEXT });
  }, SLOW_ANSWER_MS);

  state.controller = new AbortController();
  // One stable key per submission, so a transport-level retry of this exact send is
  // replayed by the server instead of charged twice.
  const idemKey = newIdempotencyKey();

  try {
    await chatStream({
      message: text,
      conversationId: state.conversationId,
      agents: assigned,
      depth,
      language: chosenLanguage() === "auto" ? null : chosenLanguage(),
      attachmentIds,
      idempotencyKey: idemKey,
      regenerateQuestion: options.regenerateQuestion ?? null,
      editOf: options.editOf ?? null,
      signal: state.controller.signal,
      onEvent: ({ event, data }) => {
        switch (event) {
          case "conversation":
            rememberConversation(data.conversation_id);
            loadRecent();
            loadHistory();
            break;
          case "question":
            setQuestionId(userArticle, data.question_id, data.edited);
            break;
          case "engine":
            showThinking("screening");
            showRoster(data.roster, data.active);
            if (els.strip) renderEngineStrip(els.strip, data);
            break;
          case "plan":
            state.lastExecution = {
              model: data.model || "Sarvam-105B",
              provider: data.provider || "sarvam",
              tier: data.tier || "strong",
              task_category: data.task_category || "",
              cost: data.estimated_cost_inr ? Number(data.estimated_cost_inr).toFixed(4) : "0.063",
              tokens: data.estimated_tokens || 1024,
            };
            // After planning it searches, so say so rather than leaving "planning" up
            // while the index is queried.
            showThinking(data.retrieval ? "searching" : "planning");
            agents = agents ?? addAgentPanel();
            showRoster(null, data.agents ?? []);
            agents.dataset.tier = data.tier ?? "";
            if (data.agents?.length) {
              agents.querySelector('[data-role="summary"]').textContent =
                data.agents.map(agentName).join(", ");   // PLAIN-WORDS-01: names, never agent keys
            }
            surfaceReason(agents, data);
            plannedAgents = Array.isArray(data.agents) ? data.agents : null;
            // Stages 2-3: the coordinator analysed and chose the specialists. The reason
            // is the coordinator's own, surfaced above; it is never a specialist executing.
            wtStage(agents, "analyzing", { state: "completed",
              title: "SALAAR planned the work",
              detail: "" });   // PLAIN-WORDS-01: the internal category is not shown; the planner's reason says why
            if (data.agents?.length) {
              const names = data.agents.map((w) => (WORKER_STORY[w] || w).split(" ").slice(0, 2).join(" ")).join(", ");
              wtStage(agents, "selected", { state: "completed",
                title: "SALAAR chose the specialists",
                detail: `Chose: ${names}.` });
            }
            break;
          case "step":
            agents = agents ?? addAgentPanel();
            markAgent(data.node, data.status === "failed" ? "failed"
                                : data.status === "done" ? "done" : "running");
            // Drive the work-story timeline from the real step. The coordinator's "plan"
            // node and the "finalize"/"run" bookkeeping nodes are not specialists.
            if (data.node === "critic") ranCritic = true;
            if (["retrieval", "analysis", "strategy", "marketing", "legal", "operations", "product"].includes(data.node)) ranSpecialist = true;
            if (data.node === "critic") {
              wtStage(agents, "verification", {
                state: data.status === "failed" ? "failed" : data.status === "done" ? "completed" : "running",
                title: "Critic reviewed the work" });
            } else if (["retrieval", "analysis", "strategy", "marketing", "legal", "operations", "product"].includes(data.node)) {
              wtStage(agents, "specialists", { state: "running", title: "Specialists did the work" });
              wtSub(agents, data.node, {
                state: data.status === "failed" ? "failed" : data.status === "done" ? "completed" : "running",
                tools: data.tools });
            }
            if (data.status !== "failed") {
              showThinking(data.node === "run" ? "finalize" : data.node);
            }
            break;
          case "run": {
            // The orchestrator announces the run and who is on it. The browser used to
            // drop this, so it never learned the run id and could not resume a run that
            // was interrupted — /v1/runs/{id}/resume existed but nothing called it.
            if (data.run_id) {
              state.runId = data.run_id;
              try { sessionStorage.setItem("salaar.run", data.run_id); } catch { /* private mode */ }
            }
            if (Array.isArray(data.workers) && data.workers.length) {
              showRoster(data.workers, data.workers);
              agents = agents ?? addAgentPanel();
              // Stage 4: the coordinator delegated real tasks to named workers.
              const names = data.workers.map((w) => (WORKER_STORY[w] || w).split(" ").slice(0, 2).join(" ")).join(", ");
              wtStage(agents, "delegated", { state: "completed",
                title: "SALAAR gave each specialist a task", detail: `Assigned to: ${names}.` });
              // Stages 5-6 begin: each worker is planned until its step reports in.
              wtStage(agents, "specialists", { state: "running", title: "Specialists did the work" });
              data.workers.forEach((w) => {
                if (w !== "critic") wtSub(agents, w, { state: "planned" });
              });
            }
            break;
          }
          case "verification": {
            if (data && data.stage === "critic_agent") ranCritic = true;
            if (data && data.execution_id) {
              state.activeExecutionId = data.execution_id;
              answer.dataset.executionId = data.execution_id;
            }
            if (data && (data.passed === false || data.status === "BLOCK")) {
              if (paintTimer) { clearTimeout(paintTimer); paintTimer = null; }
              pendingPaintText = null;
              pendingPaintArticle = null;
              answerText = "";
              setStatus("Held back by SALAAR's checks");
              answer.dataset.verificationStatus = "failed";
              answer.dataset.provisional = "false";
              const violations = data.violations || [];
              const hasFinancialViolation = violations.some((v) => 
                (v.severity === "ERROR" || !v.severity) &&
                String(v.rule_id || "").match(/BUDGET|TOTAL|PERCENTAGE|CONTRADICTION|RUNWAY|NEGATIVE|SUM/)
              );
              settled = true;
              clearTimeout(slowTimer);
              renderBlockCard(answer, { financial: hasFinancialViolation, violations });
              // Stage 7 failed: the specialists ran, but the Critic or Financial Invariants blocked release.
              if (agents) {
                settleSpecialists(agents, ranSpecialist, plannedAgents);
                wtStage(agents, "verification", {
                  state: "failed",
                  title: hasFinancialViolation ? "SALAAR's money check held back the answer" : "The Critic held back the answer",
                  detail: hasFinancialViolation
                    ? "Nothing was sent to you."
                    : "Nothing was sent to you."
                });
              }
            } else if (data && (data.passed === true || data.status === "PASS")) {
              answer.dataset.verificationStatus = "verified";
              answer.dataset.provisional = "false";
              setStatus("Verified");
              if (answerText.trim()) paintAnswer(answer, answerText, true);
              if (agents) {
                // A Critic WARNING is advisory (it arrives with passed: true): the timeline never calls it verified.
                const advisory = data.verdict === "WARNING" || data.status === "WARNING";
                settleSpecialists(agents, ranSpecialist, plannedAgents);
                wtStage(agents, "verification", {
                  state: "completed",
                  title: advisory ? "Advisory — check these"
                    : ranCritic ? "Critic verified the work" : "SALAAR's checker verified the answer"
                });
              }
            }
            break;
          }
          case "citation":
            if (!data.none) {
              liveCitations.push(data);
              // A held-back or failed answer shows no sources (its card replaced the answer).
              if (!answer._blockCard && answer.dataset.verificationStatus !== "failed") renderCitations(answer, liveCitations);
            }
            break;
          case "lifecycle":
            // Option A (SIGN-24/25): progress while the answer is written - a word count, never a word of it -
            // then the check and the real number of claims it checked.
            if (data && data.step === "writing") {
              agents = agents ?? addAgentPanel();
              wtStage(agents, "writing", { state: "running", title: "SALAAR is writing the answer",
                detail: slowShown ? `${data.message} ${SLOW_ANSWER_TEXT}` : data.message });
            } else if (data && data.step === "checking") {
              if (agents) {
                wtStage(agents, "writing", { state: "completed", title: "SALAAR wrote the answer", detail: "" });
                wtStage(agents, "verification", { state: "running", title: "Checking the answer against your sources",
                  detail: slowShown ? SLOW_ANSWER_TEXT : "" });
              }
            } else if (data && data.step === "checked") {
              if (agents) wtStage(agents, "verification", { detail: data.message });
            }
            {
              const words = progressWords(data);   // DEF-CC-046: never the server's log wording
              if (words) {
                if (!slowShown) setStatus(words);
                if (els.activityTrace) els.activityTrace.textContent = words;
              }
            }
            break;
          case "token":
            settled = true;
            clearTimeout(slowTimer);
            if (data && data.execution_id) {
              state.activeExecutionId = data.execution_id;
              answer.dataset.executionId = data.execution_id;
            }
            if (data && data.provisional) {
              answer.dataset.provisional = "true";
            }
            if (!firstTokenSeen) {
              firstTokenSeen = true;
              setStatus(data && data.provisional ? "Generating (Provisional)…" : "Writing…");
              showThinking("writing");
            }
            answerText += data.text;
            paintAnswer(answer, answerText);
            scrollToEnd();
            break;
          case "visual":
            renderVisual(answer, data);
            break;
          case "deliverable":
            renderDeliverable(answer, data);
            break;
          case "greet":
          case "clarify": {
            // An opener carries suggestions; a clarification carries questions.
            if (data.message) paintAnswer(answer, data.message, true);
            if (data.suggestions?.length) {
              const picks = document.createElement("div");
              picks.className = "clarify";
              picks.setAttribute("role", "group");
              picks.setAttribute("aria-label", "Things you could ask");
              picks.innerHTML = `<div class="chips">${data.suggestions.map((s) => `
                <button class="chip" type="button" data-answer="${escapeHtml(s)}">
                  ${escapeHtml(s)}
                </button>`).join("")}</div>`;
              bubble(answer).appendChild(picks);
              picks.querySelectorAll("[data-answer]").forEach((button) => {
                button.addEventListener("click", () => send(button.dataset.answer));
              });
            }
            const chips = document.createElement("div");
            chips.className = "clarify";
            chips.setAttribute("role", "group");
            chips.setAttribute("aria-label", "Clarifying questions");
            chips.innerHTML = (data.questions ?? []).map((q, idx) => {
              const options = q.options ?? [];
              const chipsHtml = options.length
                ? `<div class="chips">${options.map((option) => `
                    <button class="chip" type="button" data-field="${idx}" data-answer="${escapeHtml(option)}">
                      ${escapeHtml(option)}${option === q.default ? ' <span class="chip-def">suggested</span>' : ""}
                    </button>`).join("")}</div>`
                : "";
              // DEF-CC-045 (SIGN-36, D2 a): the box starts empty. The suggestion is only the "suggested" mark on its
              // chip; pre-filling it made a typed answer stick to the end of the suggestion.
              return `
              <fieldset data-question-index="${idx}">
                <legend>${escapeHtml(q.question ?? q.text ?? "")}</legend>
                ${chipsHtml}
                <div class="clarify-custom-wrap">
                  <input type="text" class="clarify-custom-input" data-input-index="${idx}"
                         placeholder="Or type custom answer (e.g. ₹7.5 lakh, specific location)..."
                         value="">
                  <button class="btn sm clarify-custom-btn" type="button" data-submit-index="${idx}">Submit</button>
                </div>
                ${q.why ? `<p class="muted small">${escapeHtml(q.why)}</p>` : ""}
              </fieldset>`;
            }).join("");
            bubble(answer).appendChild(chips);

            chips.querySelectorAll("[data-answer]").forEach((button) => {
              button.addEventListener("click", () => {
                const idx = button.dataset.field;
                const input = chips.querySelector(`[data-input-index="${idx}"]`);
                if (input) input.value = button.dataset.answer;
                send(button.dataset.answer);
              });
            });

            chips.querySelectorAll("[data-submit-index]").forEach((button) => {
              button.addEventListener("click", () => {
                const idx = button.dataset.submitIndex;
                const input = chips.querySelector(`[data-input-index="${idx}"]`);
                const val = input ? input.value.trim() : "";
                if (val) send(val);
              });
            });

            chips.querySelectorAll(".clarify-custom-input").forEach((input) => {
              input.addEventListener("keydown", (e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  const val = input.value.trim();
                  if (val) send(val);
                }
              });
            });
            setStatus("Waiting for your answer");
            break;
          }
          case "warning": {
            if (data?.code === "critic_blocked_deliverable" && data.message) {
              // DEF-CC-030 (reopened): the recorded cause leads the card, once. Financial only when the cause is.
              const reasons = Array.isArray(data.reasons) ? data.reasons : [];
              const prior = answer._blockCard || {};
              // DEF-CC-053 (SIGN-40): for a copy of SALAAR's instructions, the checks' findings describe the copy, not
              // an answer, so they are not listed and the card is not called a money problem.
              const echoed = reasons.includes("instructions_echoed");
              renderBlockCard(answer, {
                financial: echoed ? false
                  : reasons.length ? reasons.includes("mathematical_contradiction") : Boolean(prior.financial),
                cause: data.message,
                violations: echoed ? [] : (prior.violations || data.violations || []),
              });
              answer.dataset.verificationStatus = "failed";
            } else {
              // A degraded step, not a failed request. Say so quietly, next to the answer.
              renderNotice(answer, data.message ?? "Part of this answer could not be prepared.");
            }
            // DEF-CC-041 Part C: a block's real causes arrive here, after the verification event titled the stage.
            const blocked = data?.code === "critic_blocked_deliverable" ? blockStageTitle(data.reasons) : null;
            if (blocked && agents) wtStage(agents, "verification", { state: "failed", ...blocked });
            break;
          }
          case "limit":
            renderUpgrade(answer, data);
            setStatus("Out of tokens");
            break;
          case "refusal":
            renderRefusal(answer, data);
            setStatus("Not something SALAAR can help with");
            break;
          case "approval_required":
            renderApprovalCard(answer, data);
            setStatus("Waiting for your OK");
            // A tool paused for human approval is NEVER shown as completed. The stage and
            // the specialist waiting on it are marked "awaiting approval" until decided.
            if (agents) {
              wtStage(agents, "specialists", { state: "awaiting",
                title: "Specialists did the work",
                detail: data.tool ? `Waiting for you to approve: ${String(data.tool)}${data.reason ? ` — ${String(data.reason)}` : ""}` : "Waiting for your approval." });
              if (data.node) wtSub(agents, data.node, { state: "awaiting" });
            }
            break;
          case "usage":
            if (data.actual_cost_inr !== undefined) {
              state.lastExecution = state.lastExecution || {};
              state.lastExecution.actual_cost_inr = Number(data.actual_cost_inr).toFixed(4);
              state.lastExecution.cost = Number(data.actual_cost_inr).toFixed(4);
              if (data.model) state.lastExecution.model = data.model;
            }
            refreshMeter();
            break;
          case "done": {
            if (data && data.execution_id) {
              state.activeExecutionId = data.execution_id;
              answer.dataset.executionId = data.execution_id;
            }
            const isFailed = data.status === "failed" || data.status === "failed_verification" || data.verified === false || answer.dataset.verificationStatus === "failed";
            if (isFailed) {
              if (paintTimer) { clearTimeout(paintTimer); paintTimer = null; }
              pendingPaintText = null;
              pendingPaintArticle = null;
              answerText = "";
              setStatus(data.status === "failed_verification" ? "Held back by SALAAR's checks" : "Could not finish");
              if (!answer.dataset.verificationStatus) answer.dataset.verificationStatus = "failed";
              if (agents) {
                // Stages with no evidence are left unresolved, not invented as progress.
                wtFinalizeOpen(agents, "skipped");
                wtStage(agents, "delivered", {
                  state: "failed",
                  title: data.status === "failed_verification" ? "Held back" : "Could not complete",
                  detail: data.status === "failed_verification"
                    ? "Nothing was sent to you." : "" });
                settleHeader(agents, data.status === "failed_verification" ? "blocked" : "failed");
              }
              break;
            }
            if (answerText.trim()) paintAnswer(answer, answerText, true, true);   // DEF-CC-054: complete
            renderAsOf(answer, data.as_of);
            // The stored list is authoritative: its order is the order of the answer's [n] numbers.
            if (data.citations?.length) renderCitations(answer, data.citations);
            if (agents) {
              const summary = agents.querySelector('[data-role="summary"]');
              if (summary && data.agent_status) {
                summary.textContent = data.agent_status === "done"
                  ? "verified"
                  : `agents ${data.agent_status}`;
              }
              // Stage 8: delivered. If specialists are still shown running (no separate
              // verification event arrived), settle them — the run finished.
              const spec = agents.querySelector('.wt-stage[data-stage="specialists"]');
              if (spec && spec.dataset.state === "running") {
                wtStage(agents, "specialists", { state: "completed", title: "Specialists did the work" });
              }
              wtStage(agents, "delivered", { state: "completed", title: "Answer delivered",
                detail: data.agent_status === "done" ? "Verified and complete." : "" });
              const verificationTitle = agents.querySelector('.wt-stage[data-stage="verification"] .wt-title');
              if (verificationTitle && verificationTitle.textContent === "Advisory — check these") {
                settleHeader(agents, "check these");
              }
            }
            const DONE_LABEL = {
              done: "", clarify: "Waiting for your answer",
              refused: "Not something SALAAR can help with", limit: "Out of tokens", failed: "Could not finish",
            };
            setStatus(DONE_LABEL[data.status] ?? "");
            // What the answer rests on, said once and quietly. This replaces the model
            // opening every reply with the same bold "No company sources were used".
            if (data.provenance && answerText.trim()) {
              renderBasis(answer, data.provenance);
            }
            // An answer can be the wrong depth. Offer the alternatives now that there is
            // something to react to — asking before answering is a form, asking after is
            // a conversation.
            if (data.status === "done" && answerText.trim()) {
              renderRefinements(answer, state.lastQuestion, assigned);
            }
            break;
          }
          case "error":
            if (paintTimer) { clearTimeout(paintTimer); paintTimer = null; }
            pendingPaintText = null;
            pendingPaintArticle = null;
            answerText = "";
            answer.dataset.verificationStatus = "failed";
            answer.dataset.provisional = "false";
            renderError(answer, data);
            setStatus("Could not finish");
            if (agents) {
              wtFinalizeOpen(agents, "skipped");
              wtStage(agents, "delivered", { state: "failed", title: "Could not complete" });
              settleHeader(agents, "failed");
            }
            break;
          default:
            break;
        }
      },
    });
  } catch (error) {
    if (paintTimer) { clearTimeout(paintTimer); paintTimer = null; }
    pendingPaintText = null;
    pendingPaintArticle = null;
    answerText = "";
    answer.dataset.verificationStatus = "failed";
    answer.dataset.provisional = "false";
    if (error?.name === "AbortError") {
      setStatus("Stopped");
      bubble(answer).innerHTML = '<p class="muted">Stopped.</p>';
      // Settle THIS run's panel. (Looking it up on the page found the first panel — an
      // earlier turn's — and left the current run's stages spinning forever.)
      if (agents) {
        wtFinalizeOpen(agents, "skipped");
        wtStage(agents, "delivered", { state: "failed", title: "Stopped by you" });
        settleHeader(agents, "stopped");
      }
    } else if (error instanceof ApiError) {
      renderError(answer, error);
      setStatus("Could not finish");
    } else {
      // DEF-CC-064 (SIGN-49): "Check the API" means nothing to the person asking. Say what they can do.
      renderError(answer, { message: "SALAAR could not be reached. Check your internet connection and try again.",
                            retryable: true });
      setStatus("Offline");
    }
  } finally {
    settled = true;
    clearTimeout(slowTimer);
    answer.setAttribute("aria-busy", "false");
    state.streaming = false;
    showThinking(null);   // the butterfly leaves when the answer arrives
    state.controller = null;
    placeRegenerate();
    setReplaceControls(false);
    els.send.disabled = false;
    els.stop.hidden = true;
    els.input.focus();
  }
}

/** Task chips and conversation search. Wired once at load.
 *  These listeners used to sit inside send()'s cleanup, so they did nothing until the
 *  first message was sent and then stacked a fresh listener on every send (D-12). */
function wireTaskControls() {
  document.querySelectorAll(".category-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll(".category-chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      const cat = chip.dataset.taskCat;
      if (!cat) return;
      const catPrefixes = {
        research: "@research ",
        finance: "@finance ",
        strategy: "@strategy ",
        marketing: "@marketing ",
        legal: "Verify statutory compliance and legal requirements for ",
        operations: "Plan operational setup and unit economics for ",
        product: "Draft product roadmap and MVP features for ",
      };
      const prefix = catPrefixes[cat] || "";
      if (els.input) {
        if (!els.input.value.startsWith(prefix)) {
          els.input.value = prefix + els.input.value.replace(/^@(research|finance|strategy|marketing)\s*/, "");
        }
        els.input.focus();
      }
    });
  });

  const convSearch = document.getElementById("conv-search");
  if (convSearch) {
    convSearch.addEventListener("input", (e) => {
      const q = e.target.value.toLowerCase().trim();
      if (!state.cachedConversations) return;
      if (!q) {
        renderRecentList(state.cachedConversations);
        return;
      }
      const filtered = state.cachedConversations.filter(c => (c.title || "").toLowerCase().includes(q));
      renderRecentList(filtered);
    });
  }
}

/* ------------------------------------------------------------- the session */

/** Render a stored conversation into the transcript, so returning shows it. */
async function openConversation(id) {
  const data = await conversation(id);
  rememberConversation(id);
  els.transcript.innerHTML = "";
  resetComposer();

  const messages = data.messages ?? [];
  for (const message of messages) {
    const article = addMessage(message.role === "user" ? "user" : "assistant");
    if (message.role === "user") {
      textNode(article).textContent = message.content ?? "";
      setQuestionId(article, message.id, message.edited);
      // DEF-CC-008: the files sent with this turn, exactly as the live send showed them.
      // A thumbnail is only trusted when it is an inline image data URI.
      const SAFE_THUMB = /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/;
      renderUserAttachments(article, (message.attachments ?? []).map((a) => ({
        name: a.filename ?? "attachment",
        thumb: a.is_image && SAFE_THUMB.test(a.thumbnail_data_uri ?? "") ? a.thumbnail_data_uri : null,
        id: a.id, isImage: Boolean(a.is_image), kept: a.kept,   // KEEP-FILE-01
        keepable: a.keepable,   // DEF-CC-050
      })));
    } else {
      const content = message.content ?? "";
      if (content.startsWith("[DELIVERABLE BLOCKED")) {
        // DEF-CC-030: the text after the marker is the cause the release gate recorded. Answers blocked before that
        // fix all stored one fixed "financial invariants" sentence, whatever the cause, so it is not repeated as fact.
        const stated = content.replace(/^\[DELIVERABLE BLOCKED[^\]]*\]:\s*/, "").trim();
        const legacy = /violated SALAAR critical financial invariants/i.test(stated);
        const isFinancial = !legacy && /financial|mathematical/i.test(stated);
        const title = isFinancial ? "&#9888; SALAAR held back this answer" : "&#9888; SALAAR held back this answer";
        const desc = legacy
          ? "SALAAR's checks held back this answer. Its reason was not recorded: answers held back before this was fixed did not keep one."
          : escapeHtml(stated);
        bubble(article).innerHTML = `
          <div class="invariant-blocked-card" style="border: 2px solid #C85A32; background: #FFF7F5; padding: 1.2rem; border-radius: 8px; margin: 0.5rem 0;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.6rem;">
              <span style="font-weight:700; color:#A83210; font-size:1.05rem;">${title}</span>
              <span style="background:#FCEBE6; color:#A83210; padding:2px 8px; border-radius:10px; font-size:0.75rem; font-weight:700;">Not sent</span>
            </div>
            <p style="margin:0; font-size:0.9rem; color:#333333;">${desc}</p>
          </div>`;
      } else if (content.startsWith("[GENERATION INTERRUPTED")) {
        // DEF-CC-042: the stored marker carries an internal execution ID. Say what happened in plain words instead;
        // never print the marker.
        const stated = content.replace(/^\[GENERATION INTERRUPTED[^\]]*\]:\s*/, "").trim();
        const stopped = /^stopped by you\.?$/i.test(stated);
        const isTimeout = !stopped && /timeout|timed out/i.test(stated);
        const title = stopped ? "Stopped by you"
          : isTimeout ? "&#9203; Generation Timed Out" : "&#9888; Generation Interrupted";
        const desc = stopped ? "You stopped this answer before it was finished."
          : isTimeout
            ? "The generation timed out before completion. Retry with a narrower scope or check network connection."
            : "This answer was interrupted before it was finished.";
        bubble(article).innerHTML = `
          <div class="failure" role="alert" style="border: 1px solid #E0B4B4; background: #FFF6F6; padding: 1rem; border-radius: 6px; margin: 0.5rem 0;">
            <div style="font-weight:700; color:#9F3A38; margin-bottom:0.4rem;">${title}</div>
            <p style="margin:0; font-size:0.9rem; color:#333333;">${desc}</p>
          </div>`;
      } else {
        paintAnswer(article, content, true, true);   // DEF-CC-054: a saved answer is complete
        renderCitations(article, message.citations);   // DEF-CC-047 D3: the sources come back after a reload
      }
    }
  }
  // DEF-CC-068 (SIGN-49): a question with no saved reply (refused for lack of tokens, or the page was closed while it
  // ran) is never left standing alone after a reload: say so plainly.
  if (messages.length && messages[messages.length - 1].role === "user") {
    const note = addMessage("assistant");
    bubble(note).innerHTML = '<p class="muted unanswered-note">No answer was saved for this question. '
      + "Ask it again to get one.</p>";
  }

  placeRegenerate();

  // The agent panel belongs to the answer, so a restored thread must show one too —
  // otherwise the same conversation reads "verified" live and empty after a reload.
  const answered = messages.filter((m) => m.role === "assistant");
  if (answered.length) {
    const panel = addAgentPanel({ historical: true });
    panel.dataset.historical = "true";
    const summary = panel.querySelector('[data-role="summary"]');
    if (summary) {
      summary.textContent = "from earlier";
      summary.title = "This answer was produced earlier in the conversation.";
    }
    // Restore the real tools that actually ran (owner-scoped, from the agent-activity
    // endpoint) — truthful execution history, not a re-run.
    const activity = await agentActivity(id);
    const ranTools = activity.flatMap((entry) => entry.tools || []);
    if (ranTools.length) {
      wtStage(panel, "specialists", { state: "completed", title: "Specialists did the work" });
      const stage = panel.querySelector('.wt-stage[data-stage="specialists"] [data-role="subs"]');
      if (stage) {
        stage.hidden = false;
        const li = document.createElement("li");
        li.className = "wt-sub completed";
        li.innerHTML = `
          <span class="wt-dot sm" aria-hidden="true"></span>
          <span class="wt-sub-body"><span class="wt-sub-title">Tools that ran</span>${toolChips(ranTools)}</span>
          <span class="wt-sub-state">done</span>`;
        stage.appendChild(li);
      }
    }
    // DEF-CC-010: the last stage says what happened to the last answer, never "delivered" for a blocked one.
    const last = String(answered[answered.length - 1].content ?? "");
    if (last.startsWith("[DELIVERABLE BLOCKED")) {
      wtStage(panel, "delivered", { state: "failed", title: "Held back (earlier)" });
    } else if (last.startsWith("[GENERATION INTERRUPTED")) {
      wtStage(panel, "delivered", { state: "failed", title: "Could not complete (earlier)" });
    } else {
      wtStage(panel, "delivered", { state: "completed", title: "Answer delivered earlier" });
    }
  }

  renderHistoryList(messages);
  syncWatermark();
  scrollToEnd();
}

/**
 * The check-in block: a switch, and a card per finding.
 *
 * Off is the default and off is respected. When it is on and there is nothing to say, the
 * block says so in one line rather than hiding — silence should be visible, not ambiguous.
 */
async function loadCheckIns() {
  const section = document.getElementById("check-ins-section");
  const list = document.getElementById("check-ins");
  const toggle = document.getElementById("check-ins-toggle");
  const note = document.getElementById("check-ins-note");
  if (!section || !list || !toggle) return;

  let data;
  try {
    data = await fetchRoutine();
  } catch {
    return;  // the rail simply does not show this block if the API is unreachable
  }

  section.hidden = false;
  const on = Boolean(data.routine?.enabled);
  toggle.textContent = on ? "on" : "off";
  toggle.setAttribute("aria-pressed", String(on));

  const findings = data.findings ?? [];
  if (!on) {
    list.innerHTML = "";
    if (note) note.hidden = false;
    return;
  }

  if (note) note.hidden = true;
  if (!findings.length) {
    list.innerHTML = `<li class="checkin-empty">Nothing new this week.</li>`;
    return;
  }

  list.innerHTML = findings.map((f) => `
    <li class="checkin" data-finding="${escapeHtml(f.id)}">
      <h3>${escapeHtml(f.title)}</h3>
      <p>${escapeHtml(f.body)}</p>
      <div class="checkin-actions">
        <button class="btn ghost sm" type="button" data-ask="${escapeHtml(f.suggestion)}">
          Look into it
        </button>
        <button class="btn ghost sm" type="button" data-dismiss="${escapeHtml(f.id)}">
          Dismiss
        </button>
      </div>
    </li>`).join("");

  list.querySelectorAll("[data-ask]").forEach((button) => {
    button.addEventListener("click", () => {
      if (els.input) {
        els.input.value = button.dataset.ask;
        els.input.focus();
      }
    });
  });
  list.querySelectorAll("[data-dismiss]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        await dismissFinding(button.dataset.dismiss);
        button.closest(".checkin")?.remove();
        if (!list.children.length) {
          list.innerHTML = `<li class="checkin-empty">Nothing new this week.</li>`;
        }
      } catch {
        toast("Could not dismiss that.", "error");
      }
    });
  });

}

/** A conversation with an answer in it can be shared or exported; an empty one cannot. */
function syncChatActions() {
  const has = Boolean(state.conversationId)
    && (els.transcript?.querySelector("article.assistant, .bubble") !== null);
  if (els.shareChat) els.shareChat.hidden = !has;
  if (els.exportChat) els.exportChat.hidden = !has;
}

/** Let the watermark step back when there is something to read. */
function syncWatermark() {
  const chat = els.transcript?.closest(".chat");
  if (!chat) return;
  const filled = (els.transcript?.children.length ?? 0) > 0;
  chat.classList.toggle("has-messages", filled);
  syncChatActions();
}

/** Return the composer to its resting state, whatever happened last. */
function resetComposer() {
  state.streaming = false;
  state.controller = null;
  showThinking(null);
  setStatus("");
  if (els.send) els.send.disabled = false;
  if (els.stop) els.stop.hidden = true;
}

function renderRecentList(list) {
  if (!els.recent) return;
  if (!list || !list.length) {
    els.recent.innerHTML = '<li class="muted small" style="padding: 6px 8px;">No conversations found.</li>';
    return;
  }
  els.recent.innerHTML = list.slice(0, 16).map((c) => `
    <li class="recent-item">
      <span class="recent-item-title ${c.id === state.conversationId ? "on" : ""}" data-id="${escapeHtml(c.id)}" title="${escapeHtml(c.title || "Untitled")}">
        ${c.pinned ? '&#128204; ' : ''}${escapeHtml(c.title || "Untitled")}
      </span>
      <div class="recent-actions">
        <button class="recent-btn-icon" type="button" data-rename="${escapeHtml(c.id)}" data-title="${escapeHtml(c.title || "")}" title="Rename conversation">&#9998;</button>
        <button class="recent-btn-icon" type="button" data-delete="${escapeHtml(c.id)}" title="Delete conversation">&#128465;</button>
      </div>
    </li>`).join("");

  els.recent.querySelectorAll("[data-id]").forEach((span) => {
    span.addEventListener("click", async () => {
      try {
        await openConversation(span.dataset.id);
        await loadRecent();
      } catch (error) {
        toast(error.message ?? "Could not open that conversation.", "error");
      }
    });
  });

  els.recent.querySelectorAll("[data-rename]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const current = btn.dataset.title;
      const updated = prompt("Rename conversation:", current);
      if (updated && updated.trim() && updated.trim() !== current) {
        try {
          await renameConversation(btn.dataset.rename, { title: updated.trim() });
          toast("Conversation renamed.");
          await loadRecent();
        } catch (err) {
          toast(err.message ?? "Could not rename conversation.", "error");
        }
      }
    });
  });

  els.recent.querySelectorAll("[data-delete]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("Delete this conversation and its history? This cannot be undone.")) return;
      try {
        await deleteConversation(btn.dataset.delete);
        toast("Conversation deleted.");
        if (state.conversationId === btn.dataset.delete) {
          startNew();
        } else {
          await loadRecent();
        }
      } catch (err) {
        toast(err.message ?? "Could not delete conversation.", "error");
      }
    });
  });
}

/** The conversations this account already has, newest first. */
async function loadRecent() {
  if (!els.recent) return;
  try {
    const list = await conversations();
    state.cachedConversations = list || [];
    renderRecentList(state.cachedConversations);
    // Restoration may only treat a missing id as "gone" when this list loaded AND is complete.
    state.recentLoaded = true;
    state.recentComplete = Boolean(list?.complete);
  } catch {
    // The list is a convenience, not a dependency — but remember it did not load, so a
    // network hiccup is never mistaken for "your conversation was deleted".
    state.recentLoaded = false;
    state.recentComplete = false;
  }
}

/* ----------------------------------------------------------------- history */

function renderHistoryList(messages) {
  if (!els.history) return;
  els.history.innerHTML = (messages ?? []).map((m) => `
      <li>
        <span class="h-role">${escapeHtml(m.role)}</span>
        <span class="h-text">${escapeHtml((m.content ?? "").slice(0, 70))}</span>
        <span class="h-seq">#${escapeHtml(String(m.seq))}</span>
      </li>`).join("");
}

async function loadHistory() {
  if (!els.history || !state.conversationId) return;
  try {
    const data = await conversation(state.conversationId);
    renderHistoryList(data.messages);
  } catch { /* history is a convenience, not a dependency */ }
}

/* -------------------------------------------------------------------- boot */

export async function initChat() {
  cache();
  if (!requireSignIn()) return;

  const [engineReport] = await Promise.all([loadEngine(), loadSources()]);
  try {
    state.customAgents = await fetchAgents();
  } catch { /* the menu still works with the built-ins */ }
  if (engineReport) {
    showRoster(engineReport.agents ?? [], []);
    if (els.strip) renderEngineStrip(els.strip, engineReport);
  }

  // Coming back from another tab: restore the conversation and the draft.
  await loadRecent();
  loadCheckIns();
  const previous = recallConversation();
  if (previous) {
    // Restore the last conversation without ever losing a valid one. A stored id can be
    // stale (deleted, or from another account/session), but the recent list is paginated and
    // can fail to load, so its absence alone proves nothing.
    //  * List loaded, is COMPLETE, and lacks the id → it is gone: forget it quietly, and skip
    //    a request that would only 404.
    //  * Otherwise ask the server: 404 → gone, forget quietly and start fresh; 401 → signed
    //    out, keep the id for after sign-in; network/server failure → KEEP the id (the
    //    conversation is fine, we just could not reach it) and say so calmly.
    const listed = (state.cachedConversations || [])
      .some((c) => String(c.id) === String(previous));
    if (!listed && state.recentLoaded && state.recentComplete) {
      rememberConversation(null);
    } else {
      try {
        await openConversation(previous);
      } catch (error) {
        if (error?.status === 404) {
          rememberConversation(null);
        } else if (error?.status === 401) {
          // request() has already cleared the expired token; keep the id for after sign-in.
        } else {
          console.warn("could not reach SALAAR to restore the conversation; keeping it", error);
          setStatus("Couldn't reach SALAAR to restore your last conversation — it's safe. Refresh to try again.");
        }
      }
    }
  }
  els.input.value = recallDraft();
  els.input.dispatchEvent(new Event("input"));

  // The language control. Without this listener the choice was never saved, so the
  // answer stayed English no matter what was selected.
  els.exportChat?.addEventListener("click", (event) => exportWholeChat(event.currentTarget));
  els.shareChat?.addEventListener("click", (event) => shareChat(event.currentTarget));

  if (els.theme) {
    els.theme.value = chosenTheme();
    els.theme.addEventListener("change", () => {
      rememberTheme(els.theme.value);
      const label = els.theme.options[els.theme.selectedIndex]?.textContent?.trim();
      toast(`Documents will be printed in ${label}.`);
    });
    loadThemes();
  }

  if (els.language) {
    els.language.value = chosenLanguage();
    els.language.addEventListener("change", () => {
      rememberLanguage(els.language.value);
      const label = els.language.options[els.language.selectedIndex]?.textContent?.trim();
      toast(els.language.value === "auto"
        ? "Answers will follow the language you write in."
        : `Answers will be in ${label}.`);
    });
  }

  els.attach?.addEventListener("click", () => els.file?.click());
  els.file?.addEventListener("change", (event) => {
    const files = Array.from(event.target.files || []);
    event.target.value = "";   // so re-picking the same file fires 'change' again
    handleAttachments(files);
  });
  // Remove / retry a single attachment from the composer row.
  els.attachments?.addEventListener("click", (event) => {
    const removeId = event.target.closest("[data-remove]")?.dataset.remove;
    if (removeId) { removeAttachment(removeId); return; }
    const retryId = event.target.closest("[data-retry]")?.dataset.retry;
    if (retryId) {
      const entry = state.attachments.find((a) => a.localId === retryId);
      if (entry) uploadOne(entry);
    }
  });

  // KEEP-FILE-01: ticking "Also keep in my Documents" keeps the file at once; unticked keeps nothing.
  els.attachments?.addEventListener("change", async (event) => {
    const box = event.target.closest("[data-keep-composer]");
    const entry = box && state.attachments.find((f) => f.localId === box.dataset.keepComposer);
    if (!entry || !box.checked) return;
    entry.kept = { state: "keeping" };
    renderAttachments();
    entry.kept = await keepFile(entry.attachmentId);
    renderAttachments();
  });

  // KEEP-FILE-01: "Keep … in Documents" under a question's files, live and after a reload.
  els.transcript?.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-keep-file]");
    if (!button || button.disabled) return;
    button.disabled = true;
    button.textContent = "Keeping…";
    const kept = await keepFile(button.dataset.keepFile);
    const label = document.createElement("span");
    label.className = "file-kept";
    label.dataset.keepState = kept.state;
    label.textContent = keptWords(kept);
    button.replaceWith(label);
  });

  // Chips and conversation search work from first load, not only after the first send.
  wireTaskControls();

  // Dropping a file on the transcript should work too.
  const dropZone = document.querySelector(".chat");
  ["dragover", "drop"].forEach((kind) => {
    dropZone?.addEventListener(kind, (event) => {
      event.preventDefault();
      dropZone.classList.toggle("dragging", kind === "dragover");
      if (kind === "drop") handleAttachments(event.dataTransfer?.files);
    });
  });

  els.form.addEventListener("submit", (event) => {
    event.preventDefault();
    const value = els.input.value;
    els.input.value = "";
    els.input.style.height = "auto";
    rememberDraft("");
    // "@research ..." assigns the work and leaves the request itself intact.
    let assignment = { text: value, agents: [] };
    try { assignment = parseAssignment(value, agentChoices()); }
    catch (error) { console.error("could not read the assignment", error); }
    send(assignment.text || value, assignment.agents);
  });

  els.input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey) return;
    // While the agent menu is open, Enter picks from it rather than sending — otherwise
    // typing "@rese" and pressing Enter sends a half-written name.
    if (els.mentions && !els.mentions.hidden) {
      event.preventDefault();
      const first = els.mentions.querySelector("[data-key]");
      if (first) insertMention(first.dataset.key);
      return;
    }
    event.preventDefault();
    els.form.requestSubmit();
  });

  // --- assigning an agent by typing "@" -------------------------------------
  function mentionQuery() {
    const upToCursor = els.input.value.slice(0, els.input.selectionStart ?? 0);
    const match = upToCursor.match(/(?:^|\s)@([a-z]*)$/i);
    return match ? match[1].toLowerCase() : null;
  }

  function renderMentions() {
    if (!els.mentions) return;
    const query = mentionQuery();
    if (query === null) { els.mentions.hidden = true; return; }
    const hits = agentChoices().filter(
      (a) => a.key.startsWith(query) || a.worker.startsWith(query));
    if (!hits.length) { els.mentions.hidden = true; return; }
    els.mentions.innerHTML = hits.map((a) => `
      <button type="button" role="option" data-key="${a.key}">
        <b>${escapeHtml(a.label)}</b><span>${escapeHtml(a.hint)}</span>
      </button>`).join("");
    els.mentions.hidden = false;
    els.mentions.querySelectorAll("[data-key]").forEach((button) => {
      button.addEventListener("mousedown", (event) => {
        event.preventDefault();
        insertMention(button.dataset.key);
      });
    });
  }

  function insertMention(key) {
    const cursor = els.input.selectionStart ?? els.input.value.length;
    const before = els.input.value.slice(0, cursor).replace(/(^|\s)@[a-z]*$/i, `$1@${key} `);
    els.input.value = before + els.input.value.slice(cursor);
    els.input.selectionStart = els.input.selectionEnd = before.length;
    if (els.mentions) els.mentions.hidden = true;
    rememberDraft(els.input.value);
    els.input.focus();
  }

  // Never let the menu take the composer down with it.
  const safely = (fn) => (...args) => {
    try { return fn(...args); } catch (error) {
      console.error("agent menu failed; typing is unaffected", error);
      if (els.mentions) els.mentions.hidden = true;
    }
  };
  els.input.addEventListener("input", safely(renderMentions));
  els.input.addEventListener("click", safely(renderMentions));
  els.input.addEventListener("blur", () => {
    setTimeout(() => { if (els.mentions) els.mentions.hidden = true; }, 120);
  });

  els.input.addEventListener("input", () => {
    els.input.style.height = "auto";
    els.input.style.height = `${Math.min(els.input.scrollHeight, 200)}px`;
    rememberDraft(els.input.value);
  });

  document.getElementById("new-conversation-2")?.addEventListener("click", () => {
    startNew();
    loadRecent();
  });

  // --- speaking instead of typing -------------------------------------------
  if (!voiceSupported() && !liveSupported() && els.mic) {
    els.mic.hidden = true;   // never show a control that cannot work
  }

  let session = null;
  let live = null;
  let spoken = "";      // text already settled, kept across interim revisions

  /** Live listening: the words land in the composer as they are spoken. */
  function startLive() {
    els.mic?.classList.add("on");
    if (els.listening) els.listening.hidden = false;
    if (els.listeningText) els.listeningText.textContent = "Listening…";
    spoken = "";

    live = listenLive({
      onInterim: (text) => {
        // Show the guess in place, greyed, so it is visibly not committed yet.
        if (els.listeningText) els.listeningText.textContent = text.slice(-46) || "Listening…";
        els.input.value = [spoken, text].filter(Boolean).join(" ").trim();
      },
      onFinal: (text) => {
        spoken = [spoken, text].filter(Boolean).join(" ").trim();
        els.input.value = spoken;
        rememberDraft(spoken);
        els.input.dispatchEvent(new Event("input"));
      },
      onError: (message) => {
        stopLive();
        toast(message, "error");
      },
    });
  }

  function stopLive() {
    live?.stop();
    live = null;
    els.mic?.classList.remove("on");
    if (els.listening) els.listening.hidden = true;
    if (els.listeningText) els.listeningText.textContent = "Listening…";
    els.input.focus();
  }

  async function startListening() {
    if (live || session || state.streaming) return;
    if (liveSupported()) { startLive(); return; }
    try {
      session = await record({
        canvas: els.wave,
        onLevel: (level) => {
          // Let the surface breathe with the voice, so it is obvious it is hearing you.
          if (els.listening) {
            els.listening.style.setProperty("--level", String(Math.min(1, level * 2.4)));
          }
        },
      });
      if (els.listening) els.listening.hidden = false;
      if (els.listeningText) els.listeningText.textContent = "Listening…";
      els.mic?.classList.add("on");
    } catch (error) {
      session = null;
      const denied = error?.name === "NotAllowedError" || error?.name === "SecurityError";
      toast(denied
        ? "Your browser is blocking the microphone. Allow it for this site, then try again."
        : "Could not start recording. You can type instead.", "error");
    }
  }

  async function finishListening() {
    if (!session) return;
    const active = session;
    session = null;
    els.mic?.classList.remove("on");
    if (els.listeningText) els.listeningText.textContent = "Transcribing…";
    try {
      const { blob, mimeType } = await active.stop();
      const text = await transcribe(blob, mimeType);
      if (text) {
        const current = els.input.value.trim();
        els.input.value = current ? `${current} ${text}` : text;
        rememberDraft(els.input.value);
        els.input.dispatchEvent(new Event("input"));
        els.input.focus();
      }
    } catch (error) {
      toast(error.message ?? "Could not transcribe that. You can type instead.", "error");
    } finally {
      if (els.listening) els.listening.hidden = true;
      if (els.listeningText) els.listeningText.textContent = "Listening…";
      els.listening?.style.setProperty("--level", "0");
    }
  }

  els.mic?.addEventListener("click", () => {
    if (live) stopLive();
    else if (session) finishListening();
    else startListening();
  });
  els.listenStop?.addEventListener("click", () => {
    if (live) stopLive();
    else finishListening();
  });

  els.stop.addEventListener("click", () => {
    state.controller?.abort();
  });

  document.querySelectorAll("[data-suggest]").forEach((button) => {
    button.addEventListener("click", () => {
      els.input.value = button.dataset.suggest;
      els.input.focus();
    });
  });

  els.input.focus();
}

export function startNew() {
  rememberConversation(null);
  rememberDraft("");
  resetComposer();
  els.transcript.innerHTML = "";
  syncWatermark();
  if (els.transcript) els.transcript.innerHTML = "";
  if (els.history) els.history.innerHTML = "";
  els.input.value = "";
  toast("Started a new conversation");
}

if (typeof document !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("transcript")) {
      initChat().catch((error) => console.error("chat failed to start", error));
      document.getElementById("new-chat")?.addEventListener("click", startNew);
      if (!isSignedIn()) return;
    }
  });
}
