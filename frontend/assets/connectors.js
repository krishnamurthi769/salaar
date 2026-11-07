/** The Connectors page: what feeds the knowledge base, and how it last behaved. */
import { connectSource, refreshSource, sources as fetchSources } from "./api.js";
import { loadEngine, renderEngineStrip } from "./engine.js";
import { escapeHtml, formatDate, requireSignIn, toast } from "./ui.js";

const STATUS_TAG = {
  ok: "fact", never: "signal", failed: "rec", disabled: "signal",
};

function row(source) {
  const last = source.last_run_at ? formatDate(source.last_run_at) : "never";
  const shared = source.visibility === "shared";
  return `
    <tr data-name="${escapeHtml(source.name)}">
      <td><b>${escapeHtml(source.name)}</b>${source.url
        ? `<br><span class="muted small">${escapeHtml(source.url)}</span>` : ""}</td>
      <td>${escapeHtml(source.kind.replace("_", " "))}</td>
      <td><span class="tag ${shared ? "fact" : "inf"}">${shared ? "shared" : "private"}</span></td>
      <td><span class="tag ${STATUS_TAG[source.last_status] ?? "signal"}">${escapeHtml(source.last_status)}</span>${
        source.last_error ? `<br><span class="muted small">${escapeHtml(source.last_error.slice(0, 80))}</span>` : ""}</td>
      <td>${escapeHtml(String(source.last_documents ?? 0))}</td>
      <td class="muted">${escapeHtml(last)}</td>
      <td><button class="btn ghost sm" type="button" data-refresh="${escapeHtml(source.name)}">Refresh</button></td>
    </tr>`;
}

async function refresh() {
  const body = document.getElementById("sources-body");
  try {
    const payload = await fetchSources();
    const list = payload.sources ?? [];
    body.innerHTML = list.length
      ? list.map(row).join("")
      : '<tr><td colspan="7" class="muted">No sources connected. Until one is, Salaar answers only from what you upload — and says so.</td></tr>';

    body.querySelectorAll("[data-refresh]").forEach((button) => {
      button.addEventListener("click", async () => {
        button.disabled = true;
        button.textContent = "Fetching…";
        try {
          const result = await refreshSource(button.dataset.refresh);
          toast(result.error
            ? `${result.source}: ${result.error}`
            : `${result.source}: ${result.created} new, ${result.updated} updated, ${result.unchanged} unchanged.`,
            result.error ? "error" : "info");
          await refresh();
        } catch (error) {
          toast(error.message ?? "The refresh failed.", "error");
          button.disabled = false;
          button.textContent = "Refresh";
        }
      });
    });
  } catch (error) {
    toast(error.message ?? "Could not load connectors.", "error");
  }
}

export async function initConnectors() {
  if (!requireSignIn()) return;
  const report = await loadEngine();
  if (report) renderEngineStrip(document.getElementById("engine-strip"), report);
  await refresh();

  const form = document.getElementById("connect");
  const status = document.getElementById("connect-status");
  // A folder source needs a directory; a feed needs a URL. Ask for the right one rather
  // than letting the server reject a well-formed answer to the wrong question.
  const kindField = form.querySelector('[name="kind"]');
  const urlField = form.querySelector('[name="url"]');
  const dirField = form.querySelector('[name="directory"]');
  function syncFields() {
    const isFolder = kindField?.value === "file_drop";
    if (urlField) urlField.hidden = isFolder;
    if (dirField) dirField.hidden = !isFolder;
    if (urlField) urlField.required = !isFolder;
    if (dirField) dirField.required = isFolder;
  }
  kindField?.addEventListener("change", syncFields);
  syncFields();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.textContent = "Connecting…";
    const data = Object.fromEntries(new FormData(form));
    try {
      await connectSource({
        name: data.name,
        kind: data.kind,
        url: data.url,
        directory: data.directory,
      });
      status.textContent = "Connected. Refresh it to pull the first items.";
      form.reset();
      await refresh();
    } catch (error) {
      status.textContent = "";
      toast(error.message ?? "Could not connect that source.", "error");
    }
  });
}

if (typeof document !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("sources-body")) initConnectors().catch((error) => console.error("connectors failed to start", error));
  });
}
