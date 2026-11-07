/**
 * Demo transport.
 *
 * Emits the same event sequence the backend does, so the interface can be reviewed
 * (and tested) with no API, no keys and no network. It is selected only when
 * `SALAAR_CONFIG.demo` is true — it can never shadow the real API by accident.
 */
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function pick(message) {
  const text = message.toLowerCase();
  if (/ipl|cricket|match|who won|joke|weather/.test(text)) return "refusal";
  if (/\bhelp\b|^start|business$/.test(text) && text.split(/\s+/).length < 6) return "clarify";
  if (/budget|cost|lakh|crore|₹|rs\.?\s?\d/.test(text)) return "answer";
  return "clarify";
}

const ANSWER = [
  "Demand", " for", " the", " idea", " looks", " real,", " and", " the",
  " competitive", " field", " is", " thinner", " than", " it", " looks.",
  "\n\n", "Two", " things", " decide", " the", " outcome:", " order", " density",
  " and", " your", " delivery", " cost", " per", " order.", " Both", " are",
  " inside", " your", " ₹5", " lakh", " budget", " for", " the", " first", " quarter",
  " if", " you", " start", " with", " one", " kitchen.",
];

export async function demoChatStream({ message, conversationId, signal, onEvent }) {
  const emit = (event, data) => {
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    onEvent({ event, data });
  };
  const wait = async (ms) => { await sleep(ms); if (signal?.aborted) throw new DOMException("Aborted", "AbortError"); };

  emit("conversation", {
    conversation_id: conversationId ?? "demo-conversation-0001",
    title: message.slice(0, 60),
  });
  await wait(120);

  const kind = pick(message);

  if (kind === "refusal") {
    emit("refusal", {
      message:
        "That is outside what SALAAR can help with. I work on the startup journey — validating an idea, reading a market, costing a plan, and connecting you with the people who can help.",
      reason: "Matches out-of-scope category 'live_sports'.",
      category: "live_sports",
    });
    await wait(80);
    emit("done", { status: "refused" });
    return;
  }

  if (kind === "clarify") {
    emit("clarify", {
      message: "I can do that. One thing I need first:",
      questions: [{
        id: "location",
        question: "Which city is this for?",
        options: ["Hyderabad", "Bengaluru", "Raichur", "Pune"],
        default: "Hyderabad",
        why: "Market evidence and competitors differ by city.",
      }],
    });
    await wait(80);
    emit("done", { status: "clarify" });
    return;
  }

  emit("engine", {
    provider: "fake", model: "salaar-strong", tier: "strong",
    roster: (await demoEngine()).agents,
    active: ["coordinator", "retrieval", "analysis", "strategy", "critic"],
    retrieval: true,
    capabilities: { agents: true, metering: true, verification: true, sources: 4 },
  });
  emit("plan", {
    mode: "answer", tier: "strong", retrieval: true,
    agents: ["retrieval", "analysis", "strategy"],
    reason: "Multi-deliverable or budget-bearing request.",
  });
  await wait(120);

  emit("citation", {
    document_id: "demo-doc-1", title: "Food delivery unit economics",
    source: "food_delivery_economics.md", source_ref: "food_delivery_economics.md",
    as_of: new Date().toISOString().slice(0, 10),
  });
  emit("citation", {
    document_id: "demo-doc-2", title: "Hyderabad market note",
    source: "market_hyderabad.md", source_ref: "market_hyderabad.md",
    as_of: new Date(Date.now() - 40 * 864e5).toISOString().slice(0, 10),
  });
  await wait(120);

  for (const [node, status] of [
    ["plan", "done"], ["retrieval", "done"], ["analysis", "done"],
    ["strategy", "done"], ["critic", "done"], ["finalize", "done"],
  ]) {
    emit("step", { node, status, tokens: 120 + Math.floor(Math.random() * 400) });
    await wait(180);
  }

  for (const token of ANSWER) {
    emit("token", { text: token });
    await wait(18);
  }

  emit("visual", {
    kind: "bar",
    title: "Cost per order vs. order density",
    x_label: "Orders per kitchen per day",
    y_label: "₹ per order",
    series: [
      { label: "20 orders", value: 96 },
      { label: "40 orders", value: 61 },
      { label: "60 orders", value: 48 },
      { label: "80 orders", value: 42 },
    ],
  });
  await wait(120);

  emit("usage", { tokens_in: 812, tokens_out: 146, tokens_agents: 1840, total: 2798, balance_after: 471202 });
  emit("done", {
    status: "done", agent_status: "done", duration_ms: 2140,
    as_of: new Date().toISOString().slice(0, 10),
    citations: [
      { title: "Food delivery unit economics", source_ref: "food_delivery_economics.md", as_of: new Date().toISOString().slice(0, 10) },
      { title: "Hyderabad market note", source_ref: "market_hyderabad.md", as_of: new Date(Date.now() - 40 * 864e5).toISOString().slice(0, 10) },
    ],
  });
}

export async function demoConversation(id) {
  return {
    id,
    title: "Food delivery, Hyderabad",
    messages: [
      { id: "m1", role: "user", seq: 1,
        content: "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget and give me a 90 day plan" },
      { id: "m2", role: "assistant", seq: 2,
        content: "Demand for the idea looks real, and the competitive field is thinner than it looks.",
        as_of: new Date().toISOString().slice(0, 10), citations: [] },
    ],
  };
}

export async function demoConversationList() {
  return [{
    id: "demo-conversation-0001", title: "Food delivery, Hyderabad",
    message_count: 2, pinned: false, folder: "",
    updated_at: new Date().toISOString(),
  }];
}

export async function demoUsage() {
  return {
    plan: { code: "pro", name: "Pro", token_quota: 500000, features: ["Premium reports", "Unlimited missions"] },
    balance: 471202,
    exhausted: false,
    subscription: { status: "active", period_end: new Date(Date.now() + 21 * 864e5).toISOString(), renews: true },
    statement: [
      { delta: -2798, reason: "usage", balance_after: 471202, note: "chat", created_at: new Date().toISOString() },
      { delta: -1180, reason: "usage", balance_after: 474000, note: "chat", created_at: new Date(Date.now() - 6e5).toISOString() },
      { delta: 500000, reason: "purchase", balance_after: 500000, note: "Plan pro", created_at: new Date(Date.now() - 9 * 864e5).toISOString() },
      { delta: 20000, reason: "signup_grant", balance_after: 20000, note: "Welcome allowance", created_at: new Date(Date.now() - 30 * 864e5).toISOString() },
    ],
  };
}

export async function demoPlans() {
  return [
    { code: "free", name: "Free", price_display: "Free", token_quota: 20000, features: ["Ask Salaar", "Market signals"] },
    { code: "pro", name: "Pro", price_display: "₹999.00/month", token_quota: 500000, features: ["Premium market reports", "Unlimited missions"] },
    { code: "scale", name: "Scale", price_display: "₹4999.00/month", token_quota: 3000000, features: ["Investor access", "Team seats"] },
  ];
}

export async function demoDocuments() {
  return [
    { id: "demo-doc-1", title: "Food delivery unit economics", source: "food_delivery_economics.md", status: "indexed", chunk_count: 4, source_date: new Date().toISOString() },
    { id: "demo-doc-2", title: "Hyderabad market note", source: "market_hyderabad.md", status: "indexed", chunk_count: 3, source_date: new Date(Date.now() - 40 * 864e5).toISOString() },
  ];
}

export async function demoEngine() {
  return {
    providers_configured: [],
    tiers: { fast: { provider: "fake", model: "salaar-fast" },
             strong: { provider: "fake", model: "salaar-strong" } },
    using_fake_model: true,
    capabilities: { agents: true, retrieval: true, metering: true, verification: true,
                    live_sources: 2 },
    objectives: { p95_latency_ms: 3000, error_rate: 0.005, faithfulness_target: 0.6 },
    agents: [
      { name: "coordinator", role: "Coordinator", focus: "breaks the goal into work and decides who does what.", tools: [] },
      { name: "retrieval", role: "Research Agent", focus: "find the market evidence and competitor facts in the supplied sources.", tools: ["search"] },
      { name: "analysis", role: "Finance Agent", focus: "reason about budget, costs and unit economics within the stated budget.", tools: ["calculator"] },
      { name: "strategy", role: "Strategy Agent", focus: "turn the evidence into positioning and a sequenced set of milestones.", tools: [] },
      { name: "marketing", role: "Marketing Agent", focus: "propose concrete customer-acquisition experiments.", tools: [] },
      { name: "critic", role: "Critic", focus: "verifies the work and sends it back if it does not hold up.", tools: [] },
    ],
  };
}

export async function demoSources() {
  return { sources: [
    { name: "ecosystem-news", kind: "rss", enabled: true, visibility: "shared",
      last_status: "ok", last_documents: 24, last_run_at: new Date().toISOString(), last_error: "" },
    { name: "policy-api", kind: "json_api", enabled: true, visibility: "shared",
      last_status: "never", last_documents: 0, last_run_at: null, last_error: "" },
  ] };
}

export async function demoAgents() {
  const mk = (id, name, role, purpose, motif, body, accent, status, tools = []) => ({
    id, name, role, purpose, status, activity: "", motif,
    look: { motif, body, accent, material: "matte", eyes: "calm", accessory: "none" },
    tools, worker: "", is_default: true,
  });
  return { count: 6, agents: [
    mk("a1", "Coordinator", "Coordinator", "Breaks your goal into work and assembles the answer.", "arch", "#C04824", "#F4E4C1", "idle"),
    mk("a2", "Research Agent", "Research Agent", "Finds the market evidence and competitor facts in your sources.", "butterfly", "#008484", "#F4E4C1", "working", ["search"]),
    mk("a3", "Finance Agent", "Finance Agent", "Reasons about budget, costs and unit economics.", "butterfly", "#C04824", "#E8A33D", "idle", ["calculator"]),
    mk("a4", "Strategy Agent", "Strategy Agent", "Turns the evidence into positioning and milestones.", "peacock", "#F05430", "#008484", "waiting"),
    mk("a5", "Marketing Agent", "Marketing Agent", "Proposes acquisition experiments you can run this week.", "peacock", "#008484", "#E8A33D", "idle"),
    mk("a6", "Critic", "Critic", "Verifies the work and sends it back when it does not hold up.", "arch", "#60240C", "#F4E4C1", "paused"),
  ] };
}
