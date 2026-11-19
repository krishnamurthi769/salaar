/**
 * Documents & Business Knowledge Centre Controller
 * Complete document lifecycle management, chunk inspection, and RAG retrieval testing.
 */
import {
  deleteDocument,
  documents as fetchDocuments,
  fetchDocumentChunks,
  inspectSearch,
  reprocessDocument,
  uploadDocument,
} from "./api.js";
import { escapeHtml, formatDate, requireSignIn, toast } from "./ui.js";

const STATUS_CLASS = {
  indexed: "status-indexed",
  processing: "status-processing",
  pending: "status-pending",
  failed: "status-failed",
};

const COLLECTION_LABELS = {
  general: "General",
  strategy: "Strategy",
  finance: "Finance",
  legal: "Legal",
  marketing: "Marketing",
  product: "Product",
  operations: "Operations",
  research: "Research",
};

function renderRow(doc) {
  const collectionKey = doc.collection || "general";
  const collectionLabel = COLLECTION_LABELS[collectionKey] || collectionKey;
  const statusClass = STATUS_CLASS[doc.status] || "status-pending";
  const statusLabel = doc.status === "indexed" ? "Ready" : doc.status;

  return `
    <tr data-doc-id="${escapeHtml(doc.id)}">
      <td>
        <b>${escapeHtml(doc.title)}</b>${doc.from_chat ? ' <span class="badge-status status-indexed">From a chat</span>' : ""}
        ${doc.source ? `<br><span class="muted small">${escapeHtml(doc.source)}</span>` : ""}
        ${doc.failure_reason ? `<br><span class="small" style="color: #C5221F;">${escapeHtml(doc.failure_reason)}</span>` : ""}
      </td>
      <td>
        <span class="badge-col">${escapeHtml(collectionLabel)}</span>
      </td>
      <td>
        <span class="badge-status ${statusClass}">${escapeHtml(statusLabel)}</span>
      </td>
      <td>
        <button class="action-btn" type="button" data-inspect="${escapeHtml(doc.id)}" data-title="${escapeHtml(doc.title)}">
          ${escapeHtml(String(doc.chunk_count ?? 0))} chunk(s) &rarr;
        </button>
      </td>
      <td class="muted">${escapeHtml(formatDate(doc.source_date || doc.created_at) ?? "Recent")}</td>
      <td class="action-cell">
        <button class="action-btn" type="button" data-reprocess="${escapeHtml(doc.id)}" title="Re-chunk and re-embed">Reprocess</button>
        <button class="action-btn danger" type="button" data-remove="${escapeHtml(doc.id)}" data-title="${escapeHtml(doc.title)}" title="Delete document">Delete</button>
      </td>
    </tr>`;
}

async function loadDocuments() {
  const tbody = document.getElementById("docs-body");
  if (!tbody) return;

  const collection = document.getElementById("filter-collection")?.value || "";
  const status = document.getElementById("filter-status")?.value || "";
  const q = document.getElementById("search-docs")?.value?.trim() || "";

  try {
    const list = await fetchDocuments({ collection, status, q });
    if (!list || !list.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align: center; padding: 36px;">No documents match your filters. Upload your startup business plans or research above.</td></tr>`;
      return;
    }
    tbody.innerHTML = list.map(renderRow).join("");

    // Bind event handlers
    tbody.querySelectorAll("[data-inspect]").forEach((btn) => {
      btn.addEventListener("click", () => inspectDocChunks(btn.dataset.inspect, btn.dataset.title));
    });

    tbody.querySelectorAll("[data-reprocess]").forEach((btn) => {
      btn.addEventListener("click", () => handleReprocess(btn.dataset.reprocess));
    });

    tbody.querySelectorAll("[data-remove]").forEach((btn) => {
      btn.addEventListener("click", () => handleRemove(btn.dataset.remove, btn.dataset.title));
    });
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align: center; color: #C5221F; padding: 24px;">Failed to load documents: ${escapeHtml(err.message)}</td></tr>`;
  }
}

async function inspectDocChunks(docId, title) {
  const modal = document.getElementById("chunk-modal");
  const modalTitle = document.getElementById("modal-title");
  const modalBody = document.getElementById("modal-chunks-body");
  if (!modal || !modalBody) return;

  modalTitle.textContent = `Chunks in “${title}”`;
  modalBody.innerHTML = `<p class="muted">Loading chunks…</p>`;
  modal.style.display = "flex";

  try {
    const chunks = await fetchDocumentChunks(docId);
    if (!chunks || !chunks.length) {
      modalBody.innerHTML = `<p class="muted">No chunks generated for this document yet.</p>`;
      return;
    }
    modalBody.innerHTML = chunks.map((c) => `
      <div class="chunk-item">
        <div class="chunk-header">
          <span><b>Chunk #${c.ordinal + 1}</b> (ID: ${c.id.slice(0, 8)}…)</span>
          <span>Access Scope: ${escapeHtml(c.access_scope || "company_private")}</span>
        </div>
        <div class="chunk-text">${escapeHtml(c.text)}</div>
      </div>
    `).join("");
  } catch (err) {
    modalBody.innerHTML = `<p style="color: #C5221F;">Failed to retrieve chunks: ${escapeHtml(err.message)}</p>`;
  }
}

async function handleReprocess(docId) {
  toast("Reprocessing document chunks & embeddings…");
  try {
    await reprocessDocument(docId);
    toast("Document enqueued for re-indexing.");
    loadDocuments();
  } catch (err) {
    toast(`Reprocess failed: ${err.message}`, "error");
  }
}

async function handleRemove(docId, title) {
  if (!confirm(`Permanently remove “${title}”?\n\nAll indexed chunks will be deleted and SALAAR answers will no longer cite this document.`)) {
    return;
  }
  try {
    await deleteDocument(docId);
    toast(`Removed “${title}”.`);
    loadDocuments();
  } catch (err) {
    toast(`Deletion failed: ${err.message}`, "error");
  }
}

function initUploadHandlers() {
  const form = document.getElementById("upload-form");
  const fileInput = document.getElementById("file-input");
  const dropZone = document.getElementById("drop-zone");
  const fileNameDisplay = document.getElementById("selected-file-name");
  const statusElem = document.getElementById("upload-status");
  const submitBtn = document.getElementById("btn-submit-upload");

  if (!form || !fileInput || !dropZone) return;

  dropZone.addEventListener("click", () => fileInput.click());

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });

  dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("dragover");
  });

  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files.length) {
      fileInput.files = e.dataTransfer.files;
      updateFileFeedback();
    }
  });

  fileInput.addEventListener("change", updateFileFeedback);

  function updateFileFeedback() {
    if (fileInput.files.length) {
      const file = fileInput.files[0];
      const sizeMb = (file.size / (1024 * 1024)).toFixed(2);
      fileNameDisplay.textContent = `Selected: ${file.name} (${sizeMb} MB)`;
      fileNameDisplay.style.display = "block";
    } else {
      fileNameDisplay.style.display = "none";
    }
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = fileInput.files[0];
    const text = document.getElementById("doc-text")?.value?.trim() || "";
    const title = document.getElementById("doc-title")?.value?.trim() || "";
    const collection = document.getElementById("doc-collection")?.value || "general";

    if (!file && !text) {
      toast("Please select a file or paste text content.", "error");
      return;
    }

    submitBtn.disabled = true;
    statusElem.textContent = "Ingesting and chunking…";

    try {
      const res = await uploadDocument({ file, text, title, collection });
      statusElem.textContent = `Indexed ${res.chunk_count || 1} chunk(s) successfully.`;
      toast(`Document “${res.title}” indexed into collection: ${collection}`);
      form.reset();
      fileNameDisplay.style.display = "none";
      loadDocuments();
    } catch (err) {
      statusElem.textContent = "";
      toast(`Upload failed: ${err.message}`, "error");
    } finally {
      submitBtn.disabled = false;
    }
  });
}

function initRAGInspector() {
  const form = document.getElementById("rag-inspector-form");
  const queryInput = document.getElementById("rag-query");
  const topkSelect = document.getElementById("rag-topk");
  const container = document.getElementById("rag-results-container");

  if (!form || !queryInput || !container) return;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const query = queryInput.value.trim();
    const topK = parseInt(topkSelect?.value || "5", 10);
    if (!query) return;

    container.innerHTML = `<div class="muted small" style="text-align: center; padding: 30px;">Searching vector index &amp; BM25 lexical candidates…</div>`;

    try {
      const result = await inspectSearch(query, topK);
      const evidence = result.evidence || [];

      if (!evidence.length) {
        container.innerHTML = `
          <div class="muted small" style="text-align: center; padding: 30px; border: 1px dashed var(--line-2); border-radius: var(--r-sm);">
            No matching documents found. SALAAR will fall back to general model reasoning and statutory baselines.
          </div>`;
        return;
      }

      container.innerHTML = `
        <div style="margin-bottom: 14px; font-size: 13px; color: var(--ink-2);">
          Retrieved <b>${evidence.length}</b> candidate chunks (from ${result.candidates || evidence.length} total candidates) &bull; As of: <b>${result.as_of || "Current"}</b>
        </div>
        ${evidence.map((item, idx) => `
          <div class="evidence-item">
            <div class="evidence-meta">
              <span><b>#${idx + 1} &bull; ${escapeHtml(item.title)}</b> (${escapeHtml(item.source_ref || "Document passage")})</span>
              <span class="evidence-score">Relevance Score: ${Number(item.score).toFixed(4)}</span>
            </div>
            <div class="chunk-text" style="font-size: 13px;">${escapeHtml(item.text)}</div>
          </div>
        `).join("")}
      `;
    } catch (err) {
      container.innerHTML = `<p style="color: #C5221F; padding: 20px;">Retrieval inspection failed: ${escapeHtml(err.message)}</p>`;
    }
  });
}

function initTabs() {
  const btnDocs = document.getElementById("tab-btn-docs");
  const btnRag = document.getElementById("tab-btn-rag");
  const paneDocs = document.getElementById("pane-docs");
  const paneRag = document.getElementById("pane-rag");

  if (!btnDocs || !btnRag || !paneDocs || !paneRag) return;

  btnDocs.addEventListener("click", () => {
    btnDocs.classList.add("active");
    btnRag.classList.remove("active");
    paneDocs.style.display = "block";
    paneRag.style.display = "none";
  });

  btnRag.addEventListener("click", () => {
    btnRag.classList.add("active");
    btnDocs.classList.remove("active");
    paneDocs.style.display = "none";
    paneRag.style.display = "block";
  });
}

export function initDocuments() {
  if (!requireSignIn()) return;

  initTabs();
  initUploadHandlers();
  initRAGInspector();

  // Search & filter listeners
  document.getElementById("search-docs")?.addEventListener("input", loadDocuments);
  document.getElementById("filter-collection")?.addEventListener("change", loadDocuments);
  document.getElementById("filter-status")?.addEventListener("change", loadDocuments);

  // Modal close handler
  document.getElementById("modal-close-btn")?.addEventListener("click", () => {
    const modal = document.getElementById("chunk-modal");
    if (modal) modal.style.display = "none";
  });

  loadDocuments();
}

if (typeof document !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("docs-body")) initDocuments();
  });
}
