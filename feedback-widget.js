/**
 * Pin-Anywhere Feedback & Commenting Overlay for Ontology Toolkit Mocks
 *
 * Features:
 * - Click "+ Add Comment" (or press `C`, or Option/Alt+Click anywhere) to drop a pin on any UI element.
 * - Anchors pins to both the target DOM selector + relative bounding-box coordinates AND active tab/lens,
 *   so pins reposition cleanly on resize and hide/restore accurately when switching tabs or lenses.
 * - Auto-syncs to `/api/comments` (`FEEDBACK.md` + `feedback/comments.json` on disk) when served via `server.py`,
 *   and degrades explicitly (never silently) to `localStorage` + 1-click Markdown copy when opened via `file://`.
 */
(function () {
  const LS_KEY = "ontology_toolkit_comments_v1";
  const FONT_KEY = "ontology_toolkit_font_scale_v1";
  const DEFAULT_FONT_SCALE = 125; // 125% (20px root rem) for comfortable reading out of the box
  const MIN_FONT_SCALE = 85;
  const MAX_FONT_SCALE = 185;

  const TAGS = [
    { label: "Feedback", color: "#0f766e", bg: "#f0fdfa", border: "#99f6e4" },
    { label: "Love This", color: "#15803d", bg: "#f0fdf4", border: "#bbf7d0" },
    { label: "UI / Layout", color: "#1d4ed8", bg: "#eff6ff", border: "#bfdbfe" },
    { label: "Schema / MCP", color: "#b45309", bg: "#fffbeb", border: "#fde68a" },
    { label: "Change / Cut", color: "#be123c", bg: "#fff1f2", border: "#fecdd3" }
  ];

  let comments = [];
  let commentMode = false;
  let drawerOpen = false;
  let activePopoverId = null;
  let draftTarget = null;
  let serverSynced = false;
  let hoveredEl = null;
  let fontScale = loadFontScale();

  function loadFontScale() {
    try {
      const saved = parseInt(localStorage.getItem(FONT_KEY) || "", 10);
      if (!Number.isNaN(saved) && saved >= MIN_FONT_SCALE && saved <= MAX_FONT_SCALE) {
        return saved;
      }
    } catch (_) {}
    return DEFAULT_FONT_SCALE;
  }

  function applyFontScale(pct) {
    fontScale = Math.min(MAX_FONT_SCALE, Math.max(MIN_FONT_SCALE, Math.round(pct)));
    document.documentElement.style.fontSize = ((16 * fontScale) / 100).toFixed(2) + "px";
    try {
      localStorage.setItem(FONT_KEY, String(fontScale));
    } catch (_) {}
    const label = document.getElementById("fb-font-pct");
    if (label) label.textContent = fontScale + "%";
    requestAnimationFrame(() => {
      window.dispatchEvent(new Event("resize"));
      renderPins();
    });
  }

  // Apply synchronously before first paint to prevent tiny-text flash
  document.documentElement.style.fontSize = ((16 * fontScale) / 100).toFixed(2) + "px";

  function detectPageName() {
    const p = window.location.pathname;
    if (p.includes("/mocks/user-journeys.html")) return "mocks/user-journeys.html";
    if (p.includes("/mocks/ontology-explorer-hybrid.html")) return "mocks/ontology-explorer-hybrid.html";
    if (p.includes("/mocks/ontology-explorer-constellation.html")) return "mocks/ontology-explorer-constellation.html";
    if (p.includes("/mocks/ontology-explorer-blueprint.html")) return "mocks/ontology-explorer-blueprint.html";
    if (p.includes("/mocks/ontology-visualizer.html")) return "mocks/ontology-visualizer.html";
    if (p.includes("/mocks/mcp-workbench.html")) return "mocks/mcp-workbench.html";
    if (p.includes("/docs/architecture-explorer.html")) return "docs/architecture-explorer.html";
    return "index.html";
  }

  function resolvePageHref(targetPage) {
    const current = detectPageName();
    if (current === targetPage) return null;
    const inSubdir = current.includes("/");
    return inSubdir ? "../" + targetPage : targetPage;
  }

  function detectActiveView() {
    const customKey = document.body.getAttribute("data-fb-view-key");
    const customLabel = document.body.getAttribute("data-fb-view-label");
    if (customKey && customLabel) {
      return {
        viewKey: customKey,
        viewBtnId: customKey,
        viewLabel: customLabel
      };
    }
    const activeBtn = document.querySelector(".lens-tab.active, .wb-tab.active, .nav-btn.active");
    if (activeBtn) {
      return {
        viewKey: activeBtn.id || activeBtn.textContent.trim(),
        viewBtnId: activeBtn.id || "",
        viewLabel: activeBtn.textContent.replace(/\s+/g, " ").trim()
      };
    }
    return { viewKey: "default", viewBtnId: "", viewLabel: "Main View" };
  }

  function buildSelector(el) {
    if (!el || el === document.body || el === document.documentElement) return "body";
    if (el.id && !el.id.startsWith("fb-")) return "#" + CSS.escape(el.id);
    const parts = [];
    let cur = el;
    let depth = 0;
    while (cur && cur !== document.body && depth < 5) {
      if (cur.id && !cur.id.startsWith("fb-")) {
        parts.unshift("#" + CSS.escape(cur.id));
        break;
      }
      let tag = cur.tagName.toLowerCase();
      const parent = cur.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(c => c.tagName === cur.tagName && !c.id?.startsWith("fb-"));
        if (siblings.length > 1) {
          const idx = siblings.indexOf(cur) + 1;
          tag += `:nth-of-type(${idx})`;
        }
      }
      parts.unshift(tag);
      cur = parent;
      depth++;
    }
    return parts.join(" > ") || "body";
  }

  function extractContextSnippet(el) {
    if (!el) return "";
    const heading = el.closest("section, a, button, tr, li, .card-surface, [id]") || el;
    const hText = heading.querySelector?.("h1, h2, h3, h4, strong, code");
    const raw = (hText ? hText.textContent : el.textContent || "").replace(/\s+/g, " ").trim();
    return raw.slice(0, 90);
  }

  function isWidgetElement(el) {
    return !!(el && el.closest && el.closest("[data-fb-ui='true']"));
  }

  // ==========================================================================
  // STORAGE LAYER (Server API with explicit LocalStorage fallback)
  // ==========================================================================
  function readLocal() {
    try {
      const raw = localStorage.getItem(LS_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch (_) {
      return [];
    }
  }

  function writeLocal(list) {
    try {
      localStorage.setItem(LS_KEY, JSON.stringify(list));
    } catch (_) {}
  }

  async function syncFromStore() {
    if (window.location.protocol.startsWith("http")) {
      try {
        const res = await fetch("/api/comments", { cache: "no-store" });
        if (res.ok) {
          const data = await res.json();
          comments = data.comments || [];
          serverSynced = true;
          writeLocal(comments);
          renderAll();
          return;
        }
      } catch (_) {}
    }
    serverSynced = false;
    comments = readLocal();
    comments.forEach((c, idx) => { c.num = idx + 1; });
    renderAll();
  }

  async function createComment(payload) {
    if (serverSynced) {
      try {
        const res = await fetch("/api/comments", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        if (res.ok) {
          const data = await res.json();
          comments = data.comments || [];
          writeLocal(comments);
          renderAll();
          return;
        }
      } catch (_) {
        serverSynced = false;
      }
    }
    const item = {
      ...payload,
      id: "c_" + Date.now(),
      num: comments.length + 1,
      createdAt: new Date().toISOString()
    };
    comments.push(item);
    writeLocal(comments);
    renderAll();
  }

  async function updateComment(id, patch) {
    if (serverSynced) {
      try {
        const res = await fetch("/api/comments/" + encodeURIComponent(id), {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(patch)
        });
        if (res.ok) {
          const data = await res.json();
          comments = data.comments || [];
          writeLocal(comments);
          renderAll();
          return;
        }
      } catch (_) {
        serverSynced = false;
      }
    }
    comments = comments.map(c => (c.id === id ? { ...c, ...patch } : c));
    writeLocal(comments);
    renderAll();
  }

  async function deleteComment(id) {
    if (serverSynced) {
      try {
        const res = await fetch("/api/comments/" + encodeURIComponent(id), {
          method: "DELETE"
        });
        if (res.ok) {
          const data = await res.json();
          comments = data.comments || [];
          writeLocal(comments);
          renderAll();
          return;
        }
      } catch (_) {
        serverSynced = false;
      }
    }
    comments = comments.filter(c => c.id !== id);
    comments.forEach((c, idx) => { c.num = idx + 1; });
    writeLocal(comments);
    renderAll();
  }

  // ==========================================================================
  // STYLES & DOM SHELL
  // ==========================================================================
  function injectStyles() {
    const style = document.createElement("style");
    style.textContent = `
      body.fb-comment-mode, body.fb-comment-mode * {
        cursor: crosshair !important;
      }
      .fb-hover-target {
        outline: 2px dashed #0f766e !important;
        outline-offset: 3px !important;
      }
      .fb-pin {
        position: absolute;
        z-index: 9990;
        width: 1.85rem;
        height: 1.85rem;
        margin-left: -0.925rem;
        margin-top: -0.925rem;
        border-radius: 9999px;
        font-size: 0.75rem;
        font-weight: 800;
        display: flex;
        align-items: center;
        justify-content: center;
        color: #ffffff;
        box-shadow: 0 4px 12px rgba(15, 23, 42, 0.28);
        border: 2px solid #ffffff;
        cursor: pointer !important;
        transition: transform 0.14s ease;
        user-select: none;
      }
      .fb-pin:hover {
        transform: scale(1.15);
      }
      @keyframes fbPulse {
        0% { box-shadow: 0 0 0 0 rgba(15, 118, 110, 0.65); }
        100% { box-shadow: 0 0 0 16px rgba(15, 118, 110, 0); }
      }
      .fb-pin-pulse {
        animation: fbPulse 0.9s ease-out 2;
      }
    `;
    document.head.appendChild(style);
  }

  function createShell() {
    const root = document.createElement("div");
    root.id = "fb-root";
    root.setAttribute("data-fb-ui", "true");
    root.innerHTML = `
      <!-- Mode Banner at Top Center -->
      <div id="fb-mode-banner" class="hidden fixed top-3 left-1/2 -translate-x-1/2 z-[9998] px-4 py-2 rounded-full bg-[#0f766e] text-white text-xs font-semibold shadow-lg flex items-center gap-3">
        <span>Click anywhere on the page to drop a comment pin (Esc to exit)</span>
        <button id="fb-exit-mode-btn" class="px-2 py-0.5 rounded bg-white/20 hover:bg-white/30 text-[0.8125rem]">Done</button>
      </div>

      <!-- Pin Layer -->
      <div id="fb-pins-layer"></div>

      <!-- Active Composer / Editor Popover -->
      <div id="fb-popover" class="hidden fixed z-[9999] w-80 bg-white border-2 border-[#1f2933] rounded-2xl shadow-2xl p-4 space-y-3 text-xs"></div>

      <!-- Floating Bottom-Right Control Pill -->
      <div class="fixed bottom-5 right-5 z-[9995] flex flex-wrap items-center gap-1.5 bg-[#1f2933] text-white p-1.5 rounded-2xl shadow-xl border border-[#323f4b]">
        <div class="flex items-center bg-[#111827] rounded-xl px-1 py-0.5 border border-[#323f4b]" title="Resize text across all mockups (Shortcuts: - and =)">
          <button id="fb-font-dec" type="button" class="px-2 py-1 rounded-lg hover:bg-[#323f4b] text-xs font-bold text-[#cbd2d9] hover:text-white transition-colors" aria-label="Decrease text size">A&minus;</button>
          <button id="fb-font-pct" type="button" class="px-1.5 py-1 text-[0.75rem] font-mono font-semibold text-[#5eead4] hover:underline" title="Click to reset to 125%">${fontScale}%</button>
          <button id="fb-font-inc" type="button" class="px-2 py-1 rounded-lg hover:bg-[#323f4b] text-xs font-bold text-[#cbd2d9] hover:text-white transition-colors" aria-label="Increase text size">A&#xFF0B;</button>
        </div>
        <button id="fb-toggle-mode-btn" title="Shortcut: Press C or Option+Click anywhere" class="px-3.5 py-2 rounded-xl bg-[#0f766e] hover:bg-[#115e59] text-xs font-bold flex items-center gap-1.5 transition-colors">
          <span>&#xFF0B; Pin Comment</span>
          <kbd class="px-1.5 py-0.2 bg-black/25 rounded text-[0.75rem] font-mono">C</kbd>
        </button>
        <button id="fb-toggle-drawer-btn" class="px-3 py-2 rounded-xl hover:bg-[#323f4b] text-xs font-semibold flex items-center gap-1.5 transition-colors">
          <span>Comments</span>
          <span id="fb-count-pill" class="px-1.5 py-0.5 rounded-full bg-[#323f4b] text-[#5eead4] text-[0.75rem] font-bold">0</span>
        </button>
      </div>

      <!-- Slide-Over All Comments Drawer -->
      <aside id="fb-drawer" class="hidden fixed top-0 right-0 h-full w-full max-w-md bg-white border-l border-[#e7e2d9] shadow-2xl z-[9997] flex flex-col">
        <div class="p-4 border-b border-[#e7e2d9] bg-[#faf8f5] flex items-center justify-between">
          <div>
            <div class="flex items-center gap-2">
              <h3 class="text-base font-bold text-[#1f2933]">Mockup Feedback Pins</h3>
              <span id="fb-sync-badge" class="text-[0.75rem] font-bold px-2 py-0.5 rounded-full"></span>
            </div>
            <p class="text-[0.8125rem] text-[#52606d] mt-0.5">Tip: Press <kbd class="px-1 bg-white border rounded">C</kbd> or <kbd class="px-1 bg-white border rounded">Option+Click</kbd> any card to add feedback.</p>
          </div>
          <button id="fb-close-drawer-btn" class="p-1.5 rounded-lg text-[#52606d] hover:text-[#1f2933] hover:bg-[#e7e2d9]/50 text-sm font-bold">&#x2715;</button>
        </div>

        <div class="px-4 py-2.5 border-b border-[#f0ebe1] flex items-center justify-between gap-2 bg-white text-xs">
          <span id="fb-drawer-summary" class="text-[#52606d] font-medium"></span>
          <button id="fb-copy-md-btn" class="px-2.5 py-1 rounded-lg bg-[#faf8f5] border border-[#d6d0c4] hover:bg-[#f1ede6] text-[#1f2933] font-semibold">
            Copy Markdown
          </button>
        </div>

        <div id="fb-drawer-list" class="flex-1 overflow-y-auto p-4 space-y-3"></div>
      </aside>
    `;
    document.body.appendChild(root);

    document.getElementById("fb-font-dec").addEventListener("click", () => applyFontScale(fontScale - 10));
    document.getElementById("fb-font-inc").addEventListener("click", () => applyFontScale(fontScale + 10));
    document.getElementById("fb-font-pct").addEventListener("click", () => applyFontScale(DEFAULT_FONT_SCALE));
    document.getElementById("fb-toggle-mode-btn").addEventListener("click", () => setCommentMode(!commentMode));
    document.getElementById("fb-exit-mode-btn").addEventListener("click", () => setCommentMode(false));
    document.getElementById("fb-toggle-drawer-btn").addEventListener("click", () => setDrawer(!drawerOpen));
    document.getElementById("fb-close-drawer-btn").addEventListener("click", () => setDrawer(false));
    document.getElementById("fb-copy-md-btn").addEventListener("click", copyMarkdownToClipboard);
  }

  function setCommentMode(on) {
    commentMode = on;
    if (hoveredEl) {
      hoveredEl.classList.remove("fb-hover-target");
      hoveredEl = null;
    }
    document.body.classList.toggle("fb-comment-mode", on);
    document.getElementById("fb-mode-banner").classList.toggle("hidden", !on);
    const btn = document.getElementById("fb-toggle-mode-btn");
    if (on) {
      btn.className = "px-3.5 py-2 rounded-xl bg-[#d97706] hover:bg-[#b45309] text-xs font-bold flex items-center gap-1.5 transition-colors";
      btn.innerHTML = `<span>Click to Place Pin...</span><kbd class="px-1.5 py-0.2 bg-black/25 rounded text-[0.75rem] font-mono">Esc</kbd>`;
    } else {
      btn.className = "px-3.5 py-2 rounded-xl bg-[#0f766e] hover:bg-[#115e59] text-xs font-bold flex items-center gap-1.5 transition-colors";
      btn.innerHTML = `<span>&#xFF0B; Pin Comment</span><kbd class="px-1.5 py-0.2 bg-black/25 rounded text-[0.75rem] font-mono">C</kbd>`;
    }
  }

  function setDrawer(open) {
    drawerOpen = open;
    document.getElementById("fb-drawer").classList.toggle("hidden", !open);
    if (open) renderDrawer();
  }

  // ==========================================================================
  // PIN POSITIONING & RENDERING
  // ==========================================================================
  function computePinCoords(c) {
    const activeView = detectActiveView();
    if (c.viewKey && c.viewKey !== "default" && activeView.viewKey !== "default" && c.viewKey !== activeView.viewKey) {
      return null; // Hidden because pin belongs to another tab/lens on this page
    }
    if (c.selector && c.selector !== "body") {
      try {
        const el = document.querySelector(c.selector);
        if (el) {
          const r = el.getBoundingClientRect();
          if (r.width === 0 && r.height === 0) return null;
          return {
            x: window.scrollX + r.left + r.width * (typeof c.relX === "number" ? c.relX : 0.5),
            y: window.scrollY + r.top + r.height * (typeof c.relY === "number" ? c.relY : 0.5)
          };
        }
      } catch (_) {}
    }
    return { x: c.pageX || 120, y: c.pageY || 120 };
  }

  function tagColor(tagLabel) {
    const found = TAGS.find(t => t.label === tagLabel);
    return found ? found.color : "#0f766e";
  }

  function renderPins() {
    const layer = document.getElementById("fb-pins-layer");
    if (!layer) return;
    const page = detectPageName();
    const pageComments = comments.filter(c => c.page === page);

    layer.innerHTML = "";
    pageComments.forEach(c => {
      const pos = computePinCoords(c);
      if (!pos) return;
      const pin = document.createElement("button");
      pin.id = "fb-pin-" + c.id;
      pin.className = "fb-pin";
      pin.style.left = Math.max(16, pos.x) + "px";
      pin.style.top = Math.max(16, pos.y) + "px";
      pin.style.backgroundColor = tagColor(c.tag);
      pin.title = `#${c.num} [${c.tag}]: ${c.text}`;
      pin.textContent = String(c.num);
      pin.addEventListener("click", (e) => {
        e.stopPropagation();
        openEditPopover(c, e.clientX, e.clientY);
      });
      layer.appendChild(pin);
    });

    const pill = document.getElementById("fb-count-pill");
    if (pill) pill.textContent = String(comments.length);
  }

  // ==========================================================================
  // COMPOSER & EDIT POPOVER
  // ==========================================================================
  function positionPopover(clientX, clientY) {
    const pop = document.getElementById("fb-popover");
    const pad = 16;
    const w = pop.offsetWidth || 340;
    const h = pop.offsetHeight || 290;
    const left = Math.min(window.innerWidth - w - pad, Math.max(pad, clientX + 12));
    const top = Math.min(window.innerHeight - h - pad, Math.max(pad, clientY + 12));
    pop.style.left = left + "px";
    pop.style.top = top + "px";
  }

  function openNewPopover(targetInfo, clientX, clientY) {
    draftTarget = targetInfo;
    activePopoverId = "__new__";
    const pop = document.getElementById("fb-popover");
    let chosenTag = "Feedback";

    pop.innerHTML = `
      <div class="flex items-center justify-between">
        <span class="font-bold text-[#1f2933] text-xs">New Pin on <span class="text-[#0f766e]">${escapeHtml(targetInfo.viewLabel)}</span></span>
        <button id="fb-pop-cancel" class="text-[#616e7c] hover:text-[#1f2933] font-bold">&#x2715;</button>
      </div>
      ${targetInfo.contextSnippet ? `<div class="px-2.5 py-1.5 rounded-lg bg-[#faf8f5] border border-[#e7e2d9] text-[0.8125rem] text-[#52606d] truncate">Target: <strong>${escapeHtml(targetInfo.contextSnippet)}</strong></div>` : ""}
      <div id="fb-tag-row" class="flex flex-wrap gap-1">
        ${TAGS.map(t => `<button type="button" data-tag="${t.label}" class="fb-tag-opt px-2 py-0.5 rounded-md border text-[0.75rem] font-bold transition-all">${t.label}</button>`).join("")}
      </div>
      <textarea id="fb-pop-text" rows="3" placeholder="What should change, stay, or work differently here? (Cmd+Enter to save)" class="w-full p-2.5 rounded-xl border border-[#d6d0c4] text-xs text-[#1f2933] focus:outline-none focus:border-[#0f766e]"></textarea>
      <div class="flex items-center justify-between pt-1">
        <span class="text-[0.75rem] text-[#616e7c]">${serverSynced ? "Auto-saves to FEEDBACK.md" : "Saves to browser"}</span>
        <button id="fb-pop-save" class="px-3.5 py-1.5 rounded-xl bg-[#0f766e] text-white font-bold text-xs hover:bg-[#115e59]">Save Pin</button>
      </div>
    `;
    pop.classList.remove("hidden");
    positionPopover(clientX, clientY);

    function refreshTagButtons() {
      pop.querySelectorAll(".fb-tag-opt").forEach(b => {
        const t = TAGS.find(x => x.label === b.dataset.tag);
        const active = b.dataset.tag === chosenTag;
        b.style.backgroundColor = active ? t.color : t.bg;
        b.style.color = active ? "#ffffff" : t.color;
        b.style.borderColor = active ? t.color : t.border;
      });
    }
    refreshTagButtons();

    pop.querySelectorAll(".fb-tag-opt").forEach(b => {
      b.addEventListener("click", () => {
        chosenTag = b.dataset.tag;
        refreshTagButtons();
      });
    });

    const ta = document.getElementById("fb-pop-text");
    ta.focus();

    const submit = async () => {
      const txt = ta.value.trim();
      if (!txt) return;
      closePopover();
      await createComment({ ...targetInfo, tag: chosenTag, text: txt });
    };

    ta.addEventListener("keydown", (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") {
        ev.preventDefault();
        submit();
      } else if (ev.key === "Escape") {
        closePopover();
      }
    });

    document.getElementById("fb-pop-save").addEventListener("click", submit);
    document.getElementById("fb-pop-cancel").addEventListener("click", closePopover);
  }

  function openEditPopover(c, clientX, clientY) {
    activePopoverId = c.id;
    const pop = document.getElementById("fb-popover");
    let chosenTag = c.tag || "Feedback";

    pop.innerHTML = `
      <div class="flex items-center justify-between">
        <span class="font-bold text-[#1f2933] text-xs">Pin #${c.num} &bull; <span class="text-[#52606d]">${escapeHtml(c.viewLabel || "")}</span></span>
        <button id="fb-pop-cancel" class="text-[#616e7c] hover:text-[#1f2933] font-bold">&#x2715;</button>
      </div>
      ${c.contextSnippet ? `<div class="px-2.5 py-1.5 rounded-lg bg-[#faf8f5] border border-[#e7e2d9] text-[0.8125rem] text-[#52606d] truncate">Target: <strong>${escapeHtml(c.contextSnippet)}</strong></div>` : ""}
      <div class="flex flex-wrap gap-1">
        ${TAGS.map(t => `<button type="button" data-tag="${t.label}" class="fb-tag-opt px-2 py-0.5 rounded-md border text-[0.75rem] font-bold transition-all">${t.label}</button>`).join("")}
      </div>
      <textarea id="fb-pop-text" rows="3" class="w-full p-2.5 rounded-xl border border-[#d6d0c4] text-xs text-[#1f2933] focus:outline-none focus:border-[#0f766e]">${escapeHtml(c.text)}</textarea>
      <div class="flex items-center justify-between pt-1">
        <button id="fb-pop-delete" class="px-2.5 py-1.5 rounded-xl bg-[#fff1f2] text-[#be123c] border border-[#fecdd3] font-semibold text-xs hover:bg-[#ffe4e6]">Delete</button>
        <button id="fb-pop-save" class="px-3.5 py-1.5 rounded-xl bg-[#0f766e] text-white font-bold text-xs hover:bg-[#115e59]">Update</button>
      </div>
    `;
    pop.classList.remove("hidden");
    positionPopover(clientX, clientY);

    function refreshTagButtons() {
      pop.querySelectorAll(".fb-tag-opt").forEach(b => {
        const t = TAGS.find(x => x.label === b.dataset.tag);
        const active = b.dataset.tag === chosenTag;
        b.style.backgroundColor = active ? t.color : t.bg;
        b.style.color = active ? "#ffffff" : t.color;
        b.style.borderColor = active ? t.color : t.border;
      });
    }
    refreshTagButtons();

    pop.querySelectorAll(".fb-tag-opt").forEach(b => {
      b.addEventListener("click", () => {
        chosenTag = b.dataset.tag;
        refreshTagButtons();
      });
    });

    const ta = document.getElementById("fb-pop-text");
    ta.focus();

    const saveEdit = async () => {
      const txt = ta.value.trim();
      if (!txt) return;
      closePopover();
      await updateComment(c.id, { text: txt, tag: chosenTag });
    };

    ta.addEventListener("keydown", (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") {
        ev.preventDefault();
        saveEdit();
      } else if (ev.key === "Escape") {
        closePopover();
      }
    });

    document.getElementById("fb-pop-save").addEventListener("click", saveEdit);
    document.getElementById("fb-pop-delete").addEventListener("click", async () => {
      closePopover();
      await deleteComment(c.id);
    });
    document.getElementById("fb-pop-cancel").addEventListener("click", closePopover);
  }

  function closePopover() {
    activePopoverId = null;
    draftTarget = null;
    const pop = document.getElementById("fb-popover");
    if (pop) pop.classList.add("hidden");
  }

  // ==========================================================================
  // DRAWER & JUMP-TO-PIN NAVIGATION
  // ==========================================================================
  function renderDrawer() {
    const syncBadge = document.getElementById("fb-sync-badge");
    if (syncBadge) {
      if (serverSynced) {
        syncBadge.textContent = "Synced to FEEDBACK.md";
        syncBadge.className = "text-[0.75rem] font-bold px-2 py-0.5 rounded-full bg-[#f0fdfa] text-[#0f766e] border border-[#99f6e4]";
      } else {
        syncBadge.textContent = "Browser Local (Copy MD to share)";
        syncBadge.className = "text-[0.75rem] font-bold px-2 py-0.5 rounded-full bg-[#fffbeb] text-[#b45309] border border-[#fde68a]";
      }
    }

    const curPage = detectPageName();
    const onThisPage = comments.filter(c => c.page === curPage).length;
    document.getElementById("fb-drawer-summary").textContent =
      `${comments.length} total (${onThisPage} on this page)`;

    const list = document.getElementById("fb-drawer-list");
    if (!comments.length) {
      list.innerHTML = `
        <div class="p-6 rounded-2xl border border-dashed border-[#d6d0c4] text-center space-y-2">
          <div class="text-sm font-bold text-[#1f2933]">No comments pinned yet</div>
          <p class="text-xs text-[#52606d]">Click <strong>+ Pin Comment</strong> (or press <kbd class="px-1.5 py-0.5 bg-[#faf8f5] border rounded">C</kbd>) and click any card, node, or schema block to leave notes.</p>
        </div>
      `;
      return;
    }

    list.innerHTML = comments.map(c => `
      <div data-jump-id="${c.id}" class="fb-drawer-card cursor-pointer p-3.5 rounded-xl border border-[#e7e2d9] hover:border-[#0f766e] bg-[#faf8f5] transition-all space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5">
            <span class="w-5 h-5 rounded-full text-white text-[0.75rem] font-bold inline-flex items-center justify-content-center justify-center" style="background:${tagColor(c.tag)}">${c.num}</span>
            <span class="text-[0.8125rem] font-bold text-[#1f2933]">${escapeHtml(c.tag)}</span>
            <span class="text-[0.75rem] text-[#616e7c]">&bull; ${escapeHtml(c.page.replace('mocks/', ''))}</span>
          </div>
          <button data-del-id="${c.id}" class="fb-drawer-del text-[0.8125rem] text-[#616e7c] hover:text-[#be123c] px-1" title="Delete comment">&#x2715;</button>
        </div>
        <div class="text-[0.8125rem] text-[#0f766e] font-semibold truncate">${escapeHtml(c.viewLabel || "Main View")} ${c.contextSnippet ? "— " + escapeHtml(c.contextSnippet) : ""}</div>
        <p class="text-xs text-[#1f2933] leading-relaxed whitespace-pre-wrap">${escapeHtml(c.text)}</p>
      </div>
    `).join("");

    list.querySelectorAll(".fb-drawer-del").forEach(btn => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await deleteComment(btn.dataset.delId);
      });
    });

    list.querySelectorAll(".fb-drawer-card").forEach(card => {
      card.addEventListener("click", () => {
        const target = comments.find(c => c.id === card.dataset.jumpId);
        if (target) jumpToComment(target);
      });
    });
  }

  function jumpToComment(c) {
    const otherHref = resolvePageHref(c.page);
    if (otherHref) {
      window.location.href = otherHref + "#fb-jump=" + encodeURIComponent(c.id);
      return;
    }
    if (typeof window.__restoreJourneyStep === "function" && c.viewKey && c.viewKey.includes("__step_")) {
      window.__restoreJourneyStep(c.viewKey);
    } else if (c.viewBtnId) {
      const tabBtn = document.getElementById(c.viewBtnId);
      if (tabBtn) tabBtn.click();
    }
    requestAnimationFrame(() => {
      renderPins();
      const pin = document.getElementById("fb-pin-" + c.id);
      if (pin) {
        pin.scrollIntoView({ behavior: "smooth", block: "center" });
        pin.classList.add("fb-pin-pulse");
        setTimeout(() => pin.classList.remove("fb-pin-pulse"), 2000);
      }
    });
  }

  function checkPendingHashJump() {
    const h = window.location.hash || "";
    if (!h.startsWith("#fb-jump=")) return;
    const cid = decodeURIComponent(h.replace("#fb-jump=", ""));
    const target = comments.find(c => c.id === cid);
    history.replaceState(null, "", window.location.pathname + window.location.search);
    if (target) jumpToComment(target);
  }

  function formatCommentsAsMarkdown() {
    if (!comments.length) return "No comments pinned yet.";
    return comments.map(c =>
      `### Pin #${c.num} [${c.tag}] — \`${c.page}\` (${c.viewLabel || "Main View"})\n` +
      (c.contextSnippet ? `- **Target:** \`${c.contextSnippet}\`\n` : "") +
      (c.selectedText ? `- **Quote:** "${c.selectedText}"\n` : "") +
      `- **Feedback:** ${c.text}\n`
    ).join("\n");
  }

  async function copyMarkdownToClipboard() {
    const btn = document.getElementById("fb-copy-md-btn");
    try {
      await navigator.clipboard.writeText(formatCommentsAsMarkdown());
      btn.textContent = "Copied Markdown!";
      setTimeout(() => { btn.textContent = "Copy Markdown"; }, 1600);
    } catch (_) {
      btn.textContent = "See FEEDBACK.md";
    }
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderAll() {
    renderPins();
    if (drawerOpen) renderDrawer();
  }

  // ==========================================================================
  // GLOBAL EVENT LISTENERS (CAPTURE CLICK IN COMMENT MODE OR ALT+CLICK)
  // ==========================================================================
  function attachEvents() {
    document.addEventListener("mousemove", (e) => {
      if (!commentMode) return;
      const el = e.target;
      if (isWidgetElement(el)) {
        if (hoveredEl) hoveredEl.classList.remove("fb-hover-target");
        hoveredEl = null;
        return;
      }
      if (hoveredEl !== el) {
        if (hoveredEl) hoveredEl.classList.remove("fb-hover-target");
        hoveredEl = el;
        hoveredEl.classList.add("fb-hover-target");
      }
    });

    document.addEventListener("click", (e) => {
      if (isWidgetElement(e.target)) return;

      if (commentMode || e.altKey) {
        e.preventDefault();
        e.stopPropagation();

        const el = e.target;
        const rect = el.getBoundingClientRect();
        const relX = rect.width > 0 ? Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width)) : 0.5;
        const relY = rect.height > 0 ? Math.min(1, Math.max(0, (e.clientY - rect.top) / rect.height)) : 0.5;
        const view = detectActiveView();
        const selectedText = (window.getSelection?.().toString() || "").trim().slice(0, 140);

        const targetInfo = {
          page: detectPageName(),
          viewKey: view.viewKey,
          viewBtnId: view.viewBtnId,
          viewLabel: view.viewLabel,
          selector: buildSelector(el),
          relX: Number(relX.toFixed(4)),
          relY: Number(relY.toFixed(4)),
          pageX: Math.round(e.pageX),
          pageY: Math.round(e.pageY),
          contextSnippet: extractContextSnippet(el),
          selectedText
        };

        setCommentMode(false);
        openNewPopover(targetInfo, e.clientX, e.clientY);
        return;
      }

      if (activePopoverId) {
        closePopover();
      }
      // Re-render pins shortly after any tab/lens click updates the DOM
      setTimeout(renderPins, 40);
    }, true);

    document.addEventListener("keydown", (e) => {
      const tag = (e.target && e.target.tagName) || "";
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target?.isContentEditable;
      if (e.key === "Escape") {
        if (activePopoverId) closePopover();
        if (commentMode) setCommentMode(false);
      } else if (!typing && !e.metaKey && !e.ctrlKey && (e.key === "c" || e.key === "C")) {
        e.preventDefault();
        setCommentMode(!commentMode);
      } else if (!typing && !e.metaKey && !e.ctrlKey && (e.key === "=" || e.key === "+" || e.key === "]")) {
        e.preventDefault();
        applyFontScale(fontScale + 10);
      } else if (!typing && !e.metaKey && !e.ctrlKey && (e.key === "-" || e.key === "_" || e.key === "[")) {
        e.preventDefault();
        applyFontScale(fontScale - 10);
      }
    });

    window.addEventListener("resize", () => requestAnimationFrame(renderPins));
  }

  window.addEventListener("DOMContentLoaded", async () => {
    injectStyles();
    createShell();
    attachEvents();
    await syncFromStore();
    checkPendingHashJump();
  });
})();
