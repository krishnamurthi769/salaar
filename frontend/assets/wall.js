/**
 * The wall.
 *
 * One arch per agent — the arch is the frame, the creature lives in it. The frame is
 * drawn by masking a panel with the arch artwork, so a single asset produces a whole
 * facade; the emblem inside is either a mask (butterfly, arch — recolourable) or fixed
 * artwork (peacock).
 *
 * Status is carried by motion, not by a badge you have to read: idle is still, working
 * bobs and glows, waiting bobs slower in amber, paused desaturates.
 */
import { agents as fetchAgents, createAgent } from "./api.js";
import { escapeHtml, requireSignIn, toast } from "./ui.js";

const STATUS_LABEL = {
  idle: "idle", working: "working", waiting: "waiting for you", paused: "paused",
};

function niche(agent, index) {
  const look = agent.look ?? {};
  const status = STATUS_LABEL[agent.status] ? agent.status : "idle";
  return `
    <article class="niche" role="listitem" data-id="${escapeHtml(agent.id)}"
             data-status="${status}" data-motif="${escapeHtml(agent.motif)}"
             style="--i:${index}; --body:${escapeHtml(look.body ?? "#C04824")};
                    --accent:${escapeHtml(look.accent ?? "#F4E4C1")};">
      <div class="niche-frame">
        <span class="niche-glow" aria-hidden="true"></span>
        <span class="emblem" aria-hidden="true"></span>
      </div>
      <div class="niche-meta">
        <h3>${escapeHtml(agent.name)}</h3>
        <p class="niche-purpose">${escapeHtml(agent.purpose || agent.role || "")}</p>
        <span class="niche-state">
          <i class="dot ${status}" aria-hidden="true"></i>${STATUS_LABEL[status]}
        </span>
        ${agent.tools?.length
          ? `<span class="niche-tools">${agent.tools.map((t) => `<code>${escapeHtml(t)}</code>`).join("")}</span>`
          : ""}
      </div>
    </article>`;
}

function render(host, agents) {
  if (!agents.length) {
    host.innerHTML = '<p class="muted">No agents yet. Add one below.</p>';
    return;
  }
  host.innerHTML = agents.map(niche).join("");
}

export async function initWall() {
  if (!requireSignIn()) return;
  const host = document.getElementById("wall");

  let agents = [];
  try {
    // Accept either shape: the list itself, or an envelope carrying it. Changing this
    // function's return type once emptied the whole wall.
    const payload = await fetchAgents();
    agents = Array.isArray(payload) ? payload : (payload?.agents ?? []);
    render(host, agents);
  } catch (error) {
    toast(error.message ?? "Could not load your agents.", "error");
    return;
  }

  // A gentle parallax: the wall should feel alive under the cursor, not animated at you.
  if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    host.addEventListener("pointermove", (event) => {
      const node = event.target.closest(".niche");
      if (!node) return;
      const box = node.getBoundingClientRect();
      const dx = (event.clientX - box.left) / box.width - 0.5;
      const dy = (event.clientY - box.top) / box.height - 0.5;
      node.style.setProperty("--tilt-x", `${(-dy * 6).toFixed(2)}deg`);
      node.style.setProperty("--tilt-y", `${(dx * 6).toFixed(2)}deg`);
    });
    host.addEventListener("pointerleave", () => {
      host.querySelectorAll(".niche").forEach((node) => {
        node.style.setProperty("--tilt-x", "0deg");
        node.style.setProperty("--tilt-y", "0deg");
      });
    });
  }

  // Keep the wall honest while it is open.
  const poll = setInterval(async () => {
    try {
      const payload = await fetchAgents();
      for (const agent of payload.agents ?? []) {
        const node = host.querySelector(`[data-id="${CSS.escape(agent.id)}"]`);
        if (node && node.dataset.status !== agent.status) {
          node.dataset.status = agent.status;
          const label = node.querySelector(".niche-state");
          if (label) {
            label.innerHTML = `<i class="dot ${agent.status}" aria-hidden="true"></i>${
              STATUS_LABEL[agent.status] ?? agent.status}`;
          }
        }
      }
    } catch { /* the wall is a view, not a dependency */ }
  }, 5000);
  window.addEventListener("beforeunload", () => clearInterval(poll));

  const form = document.getElementById("new-agent");
  const status = document.getElementById("new-agent-status");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.textContent = "Adding…";
    const data = Object.fromEntries(new FormData(form));
    try {
      await createAgent(data);
      form.reset();
      status.textContent = "";
      const payload = await fetchAgents();
      render(host, payload.agents ?? []);
      toast("Added to the wall.");
    } catch (error) {
      status.textContent = "";
      toast(error.message ?? "Could not add that agent.", "error");
    }
  });
}

if (typeof document !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("wall")) initWall().catch((error) => console.error("wall failed to start", error));
  });
}
