with open("frontend/assets/chat.js", "r", encoding="utf-8") as f:
    text = f.read()

target = """    wrap.innerHTML = `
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
  }"""

replacement = """    wrap.innerHTML = `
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
  } else if (data.kind === "business_blueprint" || data.kind === "blueprint") {
    const formattedBudget = data.budget ? `₹${Number(data.budget).toLocaleString('en-IN')}` : "";
    wrap.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.8rem;">
        <span style="font-weight:700; color:#111111; font-size:1.1rem;">📋 ${escapeHtml(data.title)}</span>
        <span style="background:#F6EEE2; color:#C85A32; padding:3px 10px; border-radius:12px; font-size:0.8rem; font-weight:600;">
          ${formattedBudget ? `${formattedBudget} • ` : ""}100% Reconciled
        </span>
      </div>
      <div style="font-size:0.9rem; color:#555555; margin-bottom:0.8rem;">
        ${escapeHtml(data.summary || "Deterministic financial plan & regulatory compliance matrix")}
      </div>
      <div style="display:flex; gap:10px; align-items:center;">
        <span style="font-size:0.8rem; color:#777777; font-family:monospace;">Execution ID: ${escapeHtml(data.execution_id || "")}</span>
      </div>
    `;
  }"""

assert target in text, "target not found in frontend/assets/chat.js"
text = text.replace(target, replacement, 1)

with open("frontend/assets/chat.js", "w", encoding="utf-8") as f:
    f.write(text)

print("Successfully updated frontend/assets/chat.js")
