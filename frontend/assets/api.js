/**
 * The API client.
 *
 * One transport, two implementations: `fetch` against the real backend, or a local
 * scripted stream in demo mode. Both emit exactly the same event sequence, so the
 * UI code never branches on which one is running.
 */
import {
  demoAgents, demoChatStream, demoConversation, demoConversationList, demoDocuments,
  demoEngine, demoPlans, demoSources, demoUsage,
} from "./demo.js";

const cfg = () => window.SALAAR_CONFIG ?? { apiBase: "http://localhost:8000", demo: false };

/** A unique idempotency key for one request. */
export function newIdempotencyKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

let accessToken = null;

/**
 * DEF-CC-078 (SIGN-49): the access token lasts 30 minutes and the refresh token 14 days, but the page kept only the
 * access token, so the first request after 30 minutes failed with "Your session has expired" - mid-question. The
 * refresh token is now kept beside it (same place, same lifetime: this browser tab's session), and a 401 renews the
 * pair once through /v1/auth/refresh and retries. Signing out, or a refresh the server refuses, clears both.
 */
export function setToken(token, refresh) {
  accessToken = token;
  if (token) sessionStorage.setItem("salaar.access", token);
  else sessionStorage.removeItem("salaar.access");
  if (refresh) sessionStorage.setItem("salaar.refresh", refresh);
  else if (!token) sessionStorage.removeItem("salaar.refresh");
}

function getRefreshToken() {
  try { return sessionStorage.getItem("salaar.refresh"); } catch { return null; }
}

let refreshing = null;   // one renewal at a time: parallel 401s wait for the same one

/** Renew the token pair. True when a new access token is in place. */
async function renewSession() {
  const refresh = getRefreshToken();
  if (!refresh) return false;
  if (!refreshing) {
    refreshing = (async () => {
      try {
        const response = await fetch(`${cfg().apiBase}/v1/auth/refresh`, {
          method: "POST",
          headers: { Accept: "application/json", "Content-Type": "application/json" },
          body: JSON.stringify({ refresh }),
        });
        if (!response.ok) return false;
        const data = await response.json();
        if (!data.access) return false;
        setToken(data.access, data.refresh);
        return true;
      } catch {
        return false;   // offline: the caller reports the original failure
      } finally {
        setTimeout(() => { refreshing = null; }, 0);
      }
    })();
  }
  return refreshing;
}

/**
 * fetch with the signed-in person's token. On a 401 it renews the session once and retries with the new token; only
 * when that fails is the session over. The retry is safe: a 401 means the server did nothing with the request.
 */
async function authedFetch(url, init = {}) {
  const response = await fetch(url, init);
  // Signing in or up answers 401 for a wrong password: that is never a reason to renew anything.
  if (response.status !== 401 || !getRefreshToken() || String(url).includes("/v1/auth/")) return response;
  if (!(await renewSession())) return response;
  const retryHeaders = { ...(init.headers || {}), Authorization: `Bearer ${getToken()}` };
  return fetch(url, { ...init, headers: retryHeaders });
}

export function getToken() {
  if (accessToken) return accessToken;
  accessToken = sessionStorage.getItem("salaar.access");
  return accessToken;
}

export function isSignedIn() {
  return Boolean(getToken());
}

export class ApiError extends Error {
  constructor(message, { status = 0, code = "error", retryable = false } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryable = retryable;
  }
}

function headers(extra = {}) {
  const base = { Accept: "application/json", ...extra };
  const token = getToken();
  if (token) base.Authorization = `Bearer ${token}`;
  return base;
}

async function request(path, { method = "GET", body, raw = false } = {}) {
  const isForm = body instanceof FormData;
  const response = await authedFetch(`${cfg().apiBase}${path}`, {
    method,
    headers: headers(isForm ? {} : body ? { "Content-Type": "application/json" } : {}),
    body: isForm ? body : body ? JSON.stringify(body) : undefined,
  });

  if (response.status === 401) {
    setToken(null);
    throw new ApiError("Your session has expired. Please sign in again.", {
      status: 401, code: "unauthenticated",
    });
  }
  if (!response.ok) {
    let detail = {};
    try { detail = await response.json(); } catch { /* not JSON */ }
    throw new ApiError(detail.message ?? `Request failed (${response.status}).`, {
      status: response.status,
      code: detail.code ?? "error",
      retryable: Boolean(detail.retryable),
    });
  }
  return raw ? response : response.json();
}

/* ------------------------------------------------------------------ auth */

export async function signup(email, password, fullName = "") {
  const data = await request("/v1/auth/signup", {
    method: "POST", body: { email, password, full_name: fullName },
  });
  setToken(data.access, data.refresh);   // DEF-CC-078
  return data;
}

export async function login(email, password) {
  const data = await request("/v1/auth/login", { method: "POST", body: { email, password } });
  setToken(data.access, data.refresh);   // DEF-CC-078
  return data;
}

export function logout() {
  setToken(null);
}

/* --------------------------------------------------------------- reading */

export async function usage() {
  if (cfg().demo) return demoUsage();
  return request("/v1/usage");
}

export async function documents(params = {}) {
  if (cfg().demo) return demoDocuments();
  const searchParams = new URLSearchParams();
  if (params.collection) searchParams.set("collection", params.collection);
  if (params.status) searchParams.set("status", params.status);
  if (params.q) searchParams.set("q", params.q);
  const qs = searchParams.toString();
  const data = await request(`/v1/documents${qs ? `?${qs}` : ""}`);
  return data.results ?? data;
}

export async function fetchDocumentChunks(id) {
  const data = await request(`/v1/documents/${encodeURIComponent(id)}/chunks`);
  return data.results ?? data;
}

export async function reprocessDocument(id) {
  return request(`/v1/documents/${encodeURIComponent(id)}/reprocess`, { method: "POST" });
}

export async function inspectSearch(query, top_k = 5) {
  return request("/v1/search", { method: "POST", body: { query, top_k } });
}

export async function renameConversation(id, { title, pinned } = {}) {
  const body = {};
  if (title !== undefined) body.title = title;
  if (pinned !== undefined) body.pinned = pinned;
  return request(`/v1/conversations/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body,
  });
}

export async function deleteConversation(id) {
  return request(`/v1/conversations/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

/** Create a project report. The numbers are computed server-side, never here. */
export async function createReport(payload) {
  return request("/v1/reports", { method: "POST", body: payload });
}

export async function getReport(id) {
  return request(`/v1/reports/${id}`);
}

/** The PDF itself, as a blob — the thing the founder takes to the bank. */
export async function reportPdf(id) {
  const response = await authedFetch(`${cfg().apiBase}/v1/reports/${id}/pdf`, {
    headers: headers(),
  });
  if (!response.ok) {
    throw new ApiError("Could not build the PDF.", { status: response.status });
  }
  return response.blob();
}

/* ---------------------------------------------------------------- missions */

export async function listMissions() {
  return request("/v1/missions");
}

export async function createMission(payload) {
  return request("/v1/missions", { method: "POST", body: payload });
}

export async function getMission(id) {
  return request(`/v1/missions/${id}`);
}

/** Run the agents. Ends in `awaiting_approval` — the system never finishes its own work. */
export async function runMission(id) {
  return request(`/v1/missions/${id}/run`, { method: "POST", body: {} });
}

export async function approveMission(id, note = "") {
  return request(`/v1/missions/${id}/approve`, { method: "POST", body: { note } });
}

export async function rejectMission(id, reason) {
  return request(`/v1/missions/${id}/reject`, { method: "POST", body: { reason } });
}

export async function listApprovals(status = "pending") {
  return request(`/v1/approvals${status ? `?status=${encodeURIComponent(status)}` : ""}`);
}

export async function decideApproval(id, decision, reason = "") {
  return request(`/v1/approvals/${encodeURIComponent(id)}/decision`, {
    method: "POST",
    body: { decision, reason },
  });
}

export async function missionDocument(id) {
  const response = await authedFetch(`${cfg().apiBase}/v1/missions/${id}/document`, {
    headers: headers(),
  });
  if (!response.ok) {
    throw new ApiError("This mission has not been approved yet.",
                       { status: response.status });
  }
  return response.blob();
}

export async function plans() {
  if (cfg().demo) return demoPlans();
  return (await request("/v1/billing/plans")).plans ?? [];
}

export async function uploadDocument({ file, text, title, collection = "general" }) {
  if (file) {
    const form = new FormData();
    form.append("file", file);
    if (title) form.append("title", title);
    if (collection) form.append("collection", collection);
    return request("/v1/documents", { method: "POST", body: form });
  }
  return request("/v1/documents", { method: "POST", body: { title, text, collection } });
}

/** The whole conversation as a PDF, Markdown, or JSON. */
export async function exportConversation(id, { theme, language, title, format = "pdf" } = {}) {
  const response = await authedFetch(`${cfg().apiBase}/v1/conversations/${id}/export`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ theme, language, title, format }),
  });
  if (!response.ok) {
    let message = "Could not export this conversation.";
    try { message = (await response.json()).message ?? message; } catch { /* not json */ }
    throw new ApiError(message, { status: response.status });
  }
  if (format === "json") {
    return response.json();
  }
  return response.blob();
}

/** A read-only link someone else can open. */
export async function shareConversation(id, label = "") {
  return request(`/v1/conversations/${id}/share`, { method: "POST", body: { label } });
}

export async function revokeShare(id, token) {
  return request(`/v1/conversations/${id}/share`, { method: "DELETE", body: { token } });
}

/** The check-in: its setting, and whatever it has found. */
export async function routine() {
  return request("/v1/routines");
}

export async function setRoutine(enabled) {
  return request("/v1/routines", { method: "POST", body: { enabled } });
}

export async function dismissFinding(id) {
  return request("/v1/routines", { method: "DELETE", body: { id } });
}

/** One document, for polling its indexing status. */
export async function getDocument(id) {
  return request(`/v1/documents/${id}`);
}

export async function startCheckout(planCode, idempotencyKey) {
  return request("/v1/billing/checkout", {
    method: "POST", body: { plan_code: planCode, idempotency_key: idempotencyKey },
  });
}

/** Send a recording and get back what was said. The audio is not stored. */
export async function transcribe(blob, mimeType = "audio/webm", language = null) {
  if (cfg().demo) return "Analyse the market for a food delivery startup in Hyderabad";
  const body = new FormData();
  body.append("audio", blob, "speech.webm");
  if (language) body.append("language", language);
  const data = await request("/v1/transcribe", { method: "POST", body, raw: true });
  return (data.text ?? "").trim();
}

/** Remove a document and everything indexed from it. Irreversible. */
export async function deleteDocument(id) {
  return request(`/v1/documents/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** Turn an answer into speech. Returns base64 clips, in order. */
export async function speak(text, language = "en-IN") {
  const data = await request("/v1/speak", {
    method: "POST", body: { text, language },
  });
  return { clips: data.audio ?? [], language: data.language };
}

/** The document themes on offer. */
export async function themes() {
  const data = await request("/v1/export/themes");
  return data.themes ?? [];
}

/** The answer as a PDF. Returns a Blob, ready to download. */
export async function exportPdf({ markdown, title, language, theme }) {
  const response = await authedFetch(`${cfg().apiBase}/v1/export/pdf`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ markdown, title, language, theme }),
  });
  if (!response.ok) {
    let message = "Could not make the PDF.";
    try { message = (await response.json()).message ?? message; } catch { /* not json */ }
    throw new ApiError(message, { status: response.status });
  }
  return response.blob();
}

export async function conversations() {
  if (cfg().demo) return demoConversationList();
  const data = await request("/v1/conversations");
  const list = data.results ?? data;
  // Whether this is the whole list rather than one page of it (the API paginates). It lets
  // a caller tell "definitely not here" from "maybe on a later page". Non-enumerable, so the
  // array behaves exactly as before for every existing caller.
  if (Array.isArray(list)) {
    Object.defineProperty(list, "complete", {
      value: Array.isArray(data) ? true : !data.next,
      enumerable: false,
    });
  }
  return list;
}

export async function conversation(id) {
  if (cfg().demo) return demoConversation(id);
  return request(`/v1/conversations/${id}`);
}

/** The tools that actually ran for each message, to restore the agent panel on reload. */
export async function agentActivity(id) {
  if (cfg().demo) return [];
  try {
    return await request(`/v1/conversations/${id}/agent-activity`);
  } catch {
    return [];  // best-effort: a restored thread still renders without it
  }
}

/* --------------------------------------------------------------- streaming */

/** Parse an SSE byte stream into events. Tolerant of chunk boundaries. */
async function* parseSSE(body) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary;
    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      let name = "message";
      const dataLines = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (!dataLines.length) continue;
      try {
        yield { event: name, data: JSON.parse(dataLines.join("\n")) };
      } catch {
        // A malformed frame is skipped rather than killing the stream.
      }
    }
  }
}

/**
 * Stream one turn.
 *
 * `onEvent` is called for every event in arrival order. The caller decides what to
 * render; this function never buffers the answer.
 */
export async function chatStream({ message, conversationId = null, agents = null,
                                   depth = null, language = null, attachmentIds = null,
                                   idempotencyKey = null, regenerateQuestion = null, editOf = null,
                                   signal, onEvent }) {
  if (cfg().demo) {
    return demoChatStream({ message, conversationId, signal, onEvent });
  }

  // A stable key makes a retry of the SAME submission safe: the server replays the
  // first answer instead of running — and charging — a second time.
  const idemKey = idempotencyKey || newIdempotencyKey();
  const response = await authedFetch(`${cfg().apiBase}/v1/chat`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json", "Idempotency-Key": idemKey }),
    // `agents` is only sent when the user named one, so the planner stays in charge
    // otherwise.
    body: JSON.stringify({ message, conversation_id: conversationId,
                           idempotency_key: idemKey,
                           // Item 5 (SIGN-29): regenerate the latest answer, or replace a question from there on.
                           ...(regenerateQuestion ? { regenerate_question: regenerateQuestion } : {}),
                           ...(editOf ? { edit_of: editOf } : {}),
                           ...(agents?.length ? { agents } : {}),
                           ...(depth ? { depth } : {}),
                           // Without this the choice of language never left the browser,
                           // so picking தமிழ் still answered in English.
                           ...(language ? { language } : {}),
                           ...(attachmentIds?.length ? { attachment_ids: attachmentIds } : {}) }),
    signal,
  });

  if (response.status === 401) {
    setToken(null);
    throw new ApiError("Your session has expired. Please sign in again.",
      { status: 401, code: "unauthenticated" });
  }
  if (!response.ok || !response.body) {
    let detail = {};
    try { detail = await response.json(); } catch { /* not JSON */ }
    throw new ApiError(detail.message ?? "The assistant is unavailable right now.", {
      status: response.status, code: detail.code ?? "error", retryable: true,
    });
  }

  for await (const event of parseSSE(response.body)) {
    onEvent(event);
  }
}

/* --------------------------------------------------- engine and connectors */

export async function engine() {
  if (cfg().demo) return demoEngine();
  return request("/v1/engine");
}

export async function sources() {
  if (cfg().demo) return demoSources();
  return request("/v1/sources");
}

export async function connectSource(payload) {
  return request("/v1/sources", { method: "POST", body: payload });
}

export async function refreshSource(name) {
  return request(`/v1/sources/${encodeURIComponent(name)}/refresh`, { method: "POST" });
}

export async function uploadForChat(file) {
  const body = new FormData();
  body.append("file", file, file.name);
  return request("/v1/attachments", { method: "POST", body });
}

export async function uploadAttachment(file) {
  const body = new FormData();
  body.append("file", file, file.name);
  return request("/v1/attachments", { method: "POST", body });
}

export async function deleteAttachment(id) {
  return request(`/v1/attachments/${id}`, { method: "DELETE" });
}

/** KEEP-FILE-01: keep a chat file in your Documents, so your future answers and your agents can use it. */
export async function keepAttachment(id) {
  return request(`/v1/attachments/${id}/keep`, { method: "POST", body: {} });
}

/** One of your chat files, with whether it is kept. */
export async function attachmentDetail(id) {
  return request(`/v1/attachments/${id}`);
}

/* --------------------------------------------------------------- the agents */

export async function agents() {
  if (cfg().demo) return demoAgents();
  // The endpoint answers with {agents: [...], count: n}. Returning the envelope and then
  // calling .map on it threw on every keystroke, because the composer builds its agent
  // menu from this list.
  const data = await request("/v1/agents");
  return data?.agents ?? (Array.isArray(data) ? data : []);
}

export async function createAgent(payload) {
  return request("/v1/agents", { method: "POST", body: payload });
}
