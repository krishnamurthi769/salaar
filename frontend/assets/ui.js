/**
 * Shared shell: theme, top bar, formatting, charts and small a11y helpers.
 *
 * Everything here is dependency-free on purpose — the theme is CSS variables and
 * the two chart types are inline SVG, so the interface ships without a charting or
 * animation runtime.
 */
import { getToken, isSignedIn, logout, usage as fetchUsage } from "./api.js";

/* ------------------------------------------------------------------ theme */

const THEME_KEY = "salaar.theme";

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem(THEME_KEY, theme); } catch { /* private mode */ }
  const button = document.getElementById("theme-toggle");
  if (button) {
    button.setAttribute("aria-pressed", String(theme === "dark"));
    button.setAttribute("aria-label",
      theme === "dark" ? "Switch to light theme" : "Switch to dark theme");
  }
}

export function currentTheme() {
  let stored = null;
  try { stored = localStorage.getItem(THEME_KEY); } catch { /* private mode */ }
  if (stored === "light" || stored === "dark") return stored;
  // UI-THEME-01 (SIGN-49, owner 2026-12-02 "the UI changed from before"): SALAAR's look is the warm cream light theme,
  // so a first visit opens light whatever the computer's dark-mode setting. This was in the owner's working copy until
  // it was set aside on 2026-12-01 (SIGN-48), after which the page followed the OS and opened dark. A choice made with
  // the theme button is stored above and always respected.
  return "light";
}

export function initTheme() {
  applyTheme(currentTheme());
  const button = document.getElementById("theme-toggle");
  if (button) {
    button.addEventListener("click", () => {
      applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
    });
  }
}

/* ------------------------------------------------------------- formatting */

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

/** Indian numbering: 4,71,202 and 5.0 lakh, because that is how the user reads it. */
export function formatTokens(value) {
  const n = Number(value ?? 0);
  return n.toLocaleString("en-IN");
}

export function humanTokens(value) {
  const n = Number(value ?? 0);
  if (n >= 1e7) return `${(n / 1e7).toFixed(1)} crore`;
  if (n >= 1e5) return `${(n / 1e5).toFixed(1)} lakh`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}k`;
  return String(n);
}

export function formatDate(value) {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

/* ------------------------------------------------------------------ charts */

/**
 * An inline SVG bar chart. No runtime, no canvas, and it inherits the theme via
 * `currentColor`, so it is correct in both light and dark without extra work.
 */
export function barChart(spec) {
  const series = spec.series ?? [];
  if (!series.length) return "";
  const max = Math.max(...series.map((d) => Number(d.value) || 0), 1);
  const rowHeight = 34;
  const labelWidth = 110;
  const width = 560;
  const barMax = width - labelWidth - 64;
  const height = series.length * rowHeight + 16;

  const rows = series.map((d, i) => {
    const value = Number(d.value) || 0;
    const barWidth = Math.max(2, Math.round((value / max) * barMax));
    const y = i * rowHeight + 8;
    return `
      <g class="chart-row">
        <text x="0" y="${y + 15}" class="chart-label">${escapeHtml(d.label)}</text>
        <rect x="${labelWidth}" y="${y + 2}" width="${barWidth}" height="18" rx="4"
              class="chart-bar" style="--i:${i}"></rect>
        <text x="${labelWidth + barWidth + 10}" y="${y + 15}" class="chart-value">${escapeHtml(value)}</text>
      </g>`;
  }).join("");

  return `
    <figure class="chart" role="img"
            aria-label="${escapeHtml(spec.title ?? "Chart")}. ${series.map((d) => `${d.label}: ${d.value}`).join(", ")}">
      <figcaption class="chart-title">${escapeHtml(spec.title ?? "")}</figcaption>
      <svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}"
           preserveAspectRatio="xMinYMin meet" aria-hidden="true">
        ${rows}
      </svg>
      ${spec.y_label ? `<p class="chart-axis">${escapeHtml(spec.y_label)}</p>` : ""}
    </figure>`;
}

/* ------------------------------------------------------------------- shell */

export function mountShell({ active }) {
  const host = document.getElementById("shell");
  if (!host) return;
  const signedIn = isSignedIn();

  const links = [
    ["chat", "./index.html", "Command Centre"],
    ["documents", "./documents.html", "Documents"],
    ["missions", "./missions.html", "Missions"],
    ["wall", "./wall.html", "Wall"],
    ["connectors", "./connectors.html", "Connectors"],
    ["usage", "./usage.html", "Usage"],
    ["intelligence", "./intelligence.html", "Intelligence"],
  ];
  const navLinks = (cls) => links.map(([key, href, label]) =>
    `<a class="${cls}${active === key ? " on" : ""}" href="${href}"${active === key ? ' aria-current="page"' : ""}>${label}</a>`
  ).join("");
  const signOutBtn = signedIn
    ? '<button class="btn ghost sm" data-action="sign-out" type="button">Sign out</button>'
    : '<a class="btn sm" href="./login.html">Sign in</a>';

  host.innerHTML = `
    <a class="skip-link" href="#main">Skip to content</a>
    <header class="top">
      <button class="nav-toggle" id="nav-toggle" type="button"
              aria-label="Open menu" aria-expanded="false" aria-controls="nav-drawer">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
             stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
      </button>
      <a class="brand" href="./index.html">
        <span class="mark">S</span><b>Starto</b>
        <span class="sep">/</span><span class="sub">Salaar</span>
      </a>
      <nav class="nav-top" aria-label="Sections">${navLinks("")}</nav>
      <div class="top-act">
        <span class="meter" id="usage-meter" aria-live="off" title="Token balance">
          <span class="meter-dot" aria-hidden="true"></span>
          <span id="usage-balance">—</span>
          <span class="meter-plan" id="usage-plan"></span>
        </span>
        <button class="ico" id="theme-toggle" type="button" aria-pressed="false"
                aria-label="Switch theme">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
               aria-hidden="true"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.2 5.2l1.6 1.6M17.2 17.2l1.6 1.6M18.8 5.2l-1.6 1.6M6.8 17.2l-1.6 1.6"/></svg>
        </button>
        <span class="top-act-signout">${signOutBtn}</span>
      </div>
    </header>
    <div class="drawer-backdrop" id="drawer-backdrop" hidden></div>
    <nav class="drawer" id="nav-drawer" aria-label="Menu" aria-hidden="true">
      <div class="drawer-head">
        <span class="drawer-title">Menu</span>
        <button class="ico sm" id="drawer-close" type="button" aria-label="Close menu">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
               stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>
        </button>
      </div>
      <div class="drawer-links">${navLinks("drawer-link")}</div>
      <div class="drawer-foot">${signOutBtn}</div>
    </nav>`;

  document.querySelectorAll('[data-action="sign-out"]').forEach((button) => {
    button.addEventListener("click", () => { logout(); location.href = "./login.html"; });
  });
  wireDrawer();
  initTheme();
  refreshMeter();
}

/** The mobile navigation drawer. The top nav is hidden on small screens, so without this
 *  there was no way to change pages, reach history, or sign out on a phone. */
function wireDrawer() {
  const toggle = document.getElementById("nav-toggle");
  const drawer = document.getElementById("nav-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  const closeBtn = document.getElementById("drawer-close");
  if (!toggle || !drawer) return;

  const setOpen = (open) => {
    drawer.classList.toggle("open", open);
    drawer.setAttribute("aria-hidden", String(!open));
    if (backdrop) backdrop.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("drawer-open", open);
    if (open) drawer.querySelector("a, button")?.focus();
    else toggle.focus();
  };

  toggle.addEventListener("click", () => setOpen(!drawer.classList.contains("open")));
  closeBtn?.addEventListener("click", () => setOpen(false));
  backdrop?.addEventListener("click", () => setOpen(false));
  drawer.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => setOpen(false)));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && drawer.classList.contains("open")) setOpen(false);
  });
}

export async function refreshMeter() {
  const balance = document.getElementById("usage-balance");
  const plan = document.getElementById("usage-plan");
  if (!balance) return;
  if (!getToken()) { balance.textContent = "Not signed in"; return; }
  try {
    const data = await fetchUsage();
    balance.textContent = `${humanTokens(data.balance)} tokens`;
    plan.textContent = data.plan?.name ?? "";
    balance.closest(".meter")?.classList.toggle("low", Number(data.balance) <= 0);
  } catch {
    balance.textContent = "—";
  }
}

/* -------------------------------------------------------------------- toast */

export function toast(message, kind = "info") {
  let host = document.getElementById("toasts");
  if (!host) {
    host = document.createElement("div");
    host.id = "toasts";
    host.className = "toasts";
    host.setAttribute("role", "status");
    host.setAttribute("aria-live", "polite");
    document.body.appendChild(host);
  }
  // One at a time. Three identical "rejected the request" cards stacked over the sidebar
  // looked like three separate failures, which it was not.
  host.querySelectorAll(".toast").forEach((old) => old.remove());

  const node = document.createElement("div");
  node.className = `toast ${kind}`;
  node.textContent = message;
  host.appendChild(node);
  setTimeout(() => node.remove(), 5200);
}

export function requireSignIn() {
  if (isSignedIn()) return true;
  location.href = "./login.html";
  return false;
}


// auto-mount the shell for whichever page is loaded
if (typeof document !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("shell")) {
      mountShell({ active: document.body.dataset.page ?? "" });
    }
  });
}
