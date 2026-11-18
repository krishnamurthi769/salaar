/** The usage surface: balance, plan, statement and upgrades. */
import { plans as fetchPlans, startCheckout, usage as fetchUsage } from "./api.js";
import { escapeHtml, formatDate, formatTokens, refreshMeter, requireSignIn, toast } from "./ui.js";

/** DEF-CC-018 (SIGN-15): a charge the provider did not fully report is marked, never shown as exact. */
const BASIS_MARKS = {
  estimated: ["estimated", "Estimated from the length of the text: the model did not report its token count."],
  mixed: ["partly estimated", "Part of this charge was estimated from the length of the text."],
  unknown: ["not measured", "Charged before token counts were recorded: this count was not measured."],
};

export function basisMark(entry) {
  const mark = entry.reason === "usage" ? BASIS_MARKS[entry.usage_basis] : undefined;
  return mark ? ` <span class="tag" title="${escapeHtml(mark[1])}">${escapeHtml(mark[0])}</span>` : "";
}

function statementRow(entry) {
  const positive = Number(entry.delta) >= 0;
  return `
    <tr>
      <td>${escapeHtml(entry.reason.replace(/_/g, " "))}${basisMark(entry)}</td>
      <td class="${positive ? "pos" : "neg"}">${positive ? "+" : ""}${formatTokens(entry.delta)}</td>
      <td>${formatTokens(entry.balance_after)}</td>
      <td class="muted">${escapeHtml(formatDate(entry.created_at) ?? "")}</td>
    </tr>`;
}

function planCard(plan, currentCode) {
  const isCurrent = plan.code === currentCode;
  const price = plan.price_display ?? (Number(plan.price_inr) <= 0 ? "Free" : `₹${plan.price_inr}/mo`);
  const showPrice = price.toLowerCase() !== String(plan.name).toLowerCase();
  return `
    <article class="plan-card ${isCurrent ? "current" : ""}">
      <header>
        <b>${escapeHtml(plan.name)}</b>
        ${isCurrent ? '<span class="tag fact">current</span>' : ""}
      </header>
      ${showPrice ? `<p class="price">${escapeHtml(price)}</p>` : ""}
      <p class="muted">${formatTokens(plan.token_quota)} tokens / month</p>
      <ul class="plan-features">
        ${(plan.features ?? []).map((f) => `<li>${escapeHtml(f)}</li>`).join("")}
      </ul>
      ${isCurrent ? "" : `<button class="btn" type="button" data-plan="${escapeHtml(plan.code)}">
        ${Number(plan.price_inr) <= 0 ? "Switch" : "Upgrade"}</button>`}
    </article>`;
}

// DEF-CC-036 part 3.4 (SIGN-19). Measured offline after DEF-CC-037 (def_cc_036_evidence/measure_after_037.txt):
// a document adds at most ~6,500 tokens to an answer's main reply however long it is (retrieval caps it), and each
// specialist on the answer adds up to ~1,500 more. A typical answer without a document is ~4,000 tokens [ESTIMATE].
// Each attachment's own figure is computed by the server and shown on its chip.
const DOC_MAX_TOKENS_PER_ANSWER = 6500;
const SPECIALIST_DOC_TOKENS = 1500;
const TYPICAL_ANSWER_TOKENS = 4000;

/** The usage page's one line on what documents cost, and how many such answers the balance covers. */
export function documentCostLine(balance) {
  const covers = Math.floor(Math.max(0, Number(balance) || 0) / (DOC_MAX_TOKENS_PER_ANSWER + TYPICAL_ANSWER_TOKENS));
  const n = (v) => Number(v).toLocaleString("en-IN");
  const tail = covers > 0
    ? `Your balance covers about ${n(covers)} such ${covers === 1 ? "answer" : "answers"}.`
    : "Your balance does not cover one such answer.";
  return `A document adds at most about ${n(DOC_MAX_TOKENS_PER_ANSWER)} tokens to each answer that uses it, however `
    + `long it is. Each specialist on the answer adds up to about ${n(SPECIALIST_DOC_TOKENS)} more. ${tail}`;
}

export async function initUsage() {
  if (!requireSignIn()) return;

  const balanceEl = document.getElementById("balance");
  const planEl = document.getElementById("plan-name");
  const renewEl = document.getElementById("renews");
  const barEl = document.getElementById("quota-bar");
  const tableEl = document.getElementById("statement");
  const plansEl = document.getElementById("plans");

  try {
    const [data, catalogue] = await Promise.all([fetchUsage(), fetchPlans()]);

    balanceEl.textContent = formatTokens(data.balance);
    let docCost = document.getElementById("doc-cost");
    if (!docCost) {
      docCost = document.createElement("p");
      docCost.id = "doc-cost";
      docCost.className = "muted doc-cost";
      (balanceEl.parentElement ?? document.body).appendChild(docCost);
    }
    docCost.textContent = documentCostLine(data.balance);
    planEl.textContent = data.plan?.name ?? "—";
    const quota = Number(data.plan?.token_quota ?? 0);
    const used = Math.max(0, quota - Number(data.balance ?? 0));
    barEl.style.setProperty("--pct", `${quota ? Math.min(100, Math.round((used / quota) * 100)) : 0}%`);
    barEl.setAttribute("aria-valuenow", String(quota ? Math.round((used / quota) * 100) : 0));
    renewEl.textContent = data.subscription?.renews
      ? `Renews ${formatDate(data.subscription.period_end) ?? "—"}`
      : "No active subscription";

    tableEl.innerHTML = (data.statement ?? []).map(statementRow).join("")
      || '<tr><td colspan="4" class="muted">No activity yet.</td></tr>';

    plansEl.innerHTML = catalogue.map((p) => planCard(p, data.plan?.code)).join("");
    plansEl.querySelectorAll("[data-plan]").forEach((button) => {
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const key = crypto.randomUUID();
          const result = await startCheckout(button.dataset.plan, key);
          toast(`Order ${result.gateway_order_id} created for ${result.amount_inr}. Complete it in the payment sheet.`);
          refreshMeter();
        } catch (error) {
          toast(error.message ?? "Checkout failed.", "error");
        } finally {
          button.disabled = false;
        }
      });
    });
  } catch (error) {
    toast(error.message ?? "Could not load usage.", "error");
  }
}

if (typeof document !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("statement")) initUsage();
  });
}
