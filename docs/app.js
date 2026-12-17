(() => {
  const LAB_NAMES = {
    gemini: "Gemini / DeepMind",
    openai: "OpenAI",
    anthropic: "Anthropic",
    abundant: "Abundant"
  };

  const STORAGE = {
    read: "fr_read_ids_v1",
    saved: "fr_saved_ids_v1",
    theme: "fr_theme_v1",
    fontSize: "fr_font_size_v1"
  };

  const state = {
    posts: [],
    updatedAt: null,
    filter: "all",
    search: "",
    unreadOnly: false,
    readIds: new Set(loadJson(STORAGE.read, [])),
    savedIds: new Set(loadJson(STORAGE.saved, [])),
    activePost: null,
    deferredInstallPrompt: null,
    fontSize: Number(localStorage.getItem(STORAGE.fontSize) || 17)
  };

  const els = {
    updatedLabel: document.getElementById("updatedLabel"),
    statusBanner: document.getElementById("statusBanner"),
    feedList: document.getElementById("feedList"),
    emptyState: document.getElementById("emptyState"),
    filterBar: document.getElementById("filterBar"),
    searchInput: document.getElementById("searchInput"),
    clearSearchBtn: document.getElementById("clearSearchBtn"),
    unreadOnlyBtn: document.getElementById("unreadOnlyBtn"),
    refreshBtn: document.getElementById("refreshBtn"),
    themeBtn: document.getElementById("themeBtn"),
    installBtn: document.getElementById("installBtn"),
    metaThemeColor: document.getElementById("metaThemeColor"),
    readerOverlay: document.getElementById("readerOverlay"),
    readerCloseBtn: document.getElementById("readerCloseBtn"),
    readerMeta: document.getElementById("readerMeta"),
    readerTitle: document.getElementById("readerTitle"),
    readerSummary: document.getElementById("readerSummary"),
    readerContent: document.getElementById("readerContent"),
    readerOrigLink: document.getElementById("readerOrigLink"),
    readerFooterLink: document.getElementById("readerFooterLink"),
    readerSaveBtn: document.getElementById("readerSaveBtn"),
    fontDownBtn: document.getElementById("fontDownBtn"),
    fontUpBtn: document.getElementById("fontUpBtn")
  };

  function loadJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }

  function saveSets() {
    localStorage.setItem(STORAGE.read, JSON.stringify([...state.readIds]));
    localStorage.setItem(STORAGE.saved, JSON.stringify([...state.savedIds]));
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem(STORAGE.theme, theme);
    els.themeBtn.textContent = theme === "dark" ? "☀" : "☾";
    els.metaThemeColor.setAttribute("content", theme === "dark" ? "#0d1117" : "#f6f7f9");
  }

  function applyFontSize(px) {
    state.fontSize = Math.max(14, Math.min(23, px));
    document.documentElement.style.setProperty("--reader-size", `${state.fontSize}px`);
    localStorage.setItem(STORAGE.fontSize, String(state.fontSize));
  }

  function formatDate(iso) {
    if (!iso) return "Recent";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "Recent";
    const now = new Date();
    const diffMs = now - d;
    const diffHrs = Math.floor(diffMs / 3600000);
    if (diffHrs >= 0 && diffHrs < 24) {
      return diffHrs <= 1 ? "Today" : `${diffHrs}h ago`;
    }
    const diffDays = Math.floor(diffMs / 86400000);
    if (diffDays >= 1 && diffDays <= 6) {
      return `${diffDays}d ago`;
    }
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  function formatUpdated(iso) {
    if (!iso) return "Offline cache";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "Updated recently";
    return "Updated " + d.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit"
    });
  }

  function escapeHtml(str) {
    return (str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function updateCounts() {
    const counts = { all: 0, gemini: 0, openai: 0, anthropic: 0, abundant: 0, saved: 0 };
    for (const p of state.posts) {
      counts.all++;
      if (counts[p.lab] !== undefined) counts[p.lab]++;
      if (state.savedIds.has(p.id)) counts.saved++;
    }
    for (const [key, val] of Object.entries(counts)) {
      const el = document.getElementById(`count-${key}`);
      if (el) el.textContent = String(val);
    }
  }

  function getFilteredPosts() {
    const q = state.search.trim().toLowerCase();
    return state.posts.filter((p) => {
      if (state.filter === "saved") {
        if (!state.savedIds.has(p.id)) return false;
      } else if (state.filter !== "all" && p.lab !== state.filter) {
        return false;
      }
      if (state.unreadOnly && state.readIds.has(p.id)) return false;
      if (q) {
        const hay = `${p.title} ${p.summary} ${p.source} ${(p.tags || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderFeed() {
    updateCounts();
    const list = getFilteredPosts();
    els.feedList.innerHTML = "";
    els.emptyState.classList.toggle("hidden", list.length > 0);

    const frag = document.createDocumentFragment();
    for (const post of list) {
      const isRead = state.readIds.has(post.id);
      const isSaved = state.savedIds.has(post.id);
      const hasFullText = Array.isArray(post.blocks) && post.blocks.length > 0;

      const card = document.createElement("article");
      card.className = `post-card${isRead ? " is-read" : ""}`;
      card.tabIndex = 0;
      card.innerHTML = `
        <div class="card-meta">
          <div class="card-meta-left">
            ${isRead ? "" : '<span class="unread-dot" aria-label="Unread"></span>'}
            <span class="lab-badge ${escapeHtml(post.lab)}">${escapeHtml(LAB_NAMES[post.lab] || post.lab)}</span>
            <span>${escapeHtml(formatDate(post.published_at))}</span>
            ${post.read_minutes ? `<span>· ${post.read_minutes} min</span>` : ""}
          </div>
          <button class="card-save-btn${isSaved ? " saved" : ""}" type="button" aria-label="Bookmark">
            ${isSaved ? "★" : "☆"}
          </button>
        </div>
        <h2 class="card-title">${escapeHtml(post.title)}</h2>
        ${post.summary ? `<p class="card-summary">${escapeHtml(post.summary)}</p>` : ""}
        <div class="card-footer">
          <span>${escapeHtml(post.source || "")}</span>
          <span class="reader-chip">${hasFullText ? "In-app reader" : "Summary + link"}</span>
        </div>
      `;

      const saveBtn = card.querySelector(".card-save-btn");
      saveBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleSaved(post.id);
      });

      card.addEventListener("click", () => openReader(post));
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openReader(post);
        }
      });

      frag.appendChild(card);
    }
    els.feedList.appendChild(frag);
  }

  function toggleSaved(id) {
    if (state.savedIds.has(id)) {
      state.savedIds.delete(id);
    } else {
      state.savedIds.add(id);
    }
    saveSets();
    renderFeed();
    if (state.activePost && state.activePost.id === id) {
      syncReaderSaveButton();
    }
  }

  function syncReaderSaveButton() {
    if (!state.activePost) return;
    const saved = state.savedIds.has(state.activePost.id);
    els.readerSaveBtn.textContent = saved ? "★" : "☆";
    els.readerSaveBtn.style.color = saved ? "#f5b942" : "";
  }

  function openReader(post) {
    state.activePost = post;
    if (!state.readIds.has(post.id)) {
      state.readIds.add(post.id);
      saveSets();
      renderFeed();
    }

    els.readerMeta.innerHTML = `
      <span class="lab-badge ${escapeHtml(post.lab)}">${escapeHtml(LAB_NAMES[post.lab] || post.lab)}</span>
      <span>${escapeHtml(formatDate(post.published_at))}</span>
      ${post.author ? `<span>· ${escapeHtml(post.author)}</span>` : ""}
      ${post.read_minutes ? `<span>· ${post.read_minutes} min read</span>` : ""}
    `;
    els.readerTitle.textContent = post.title;
    els.readerSummary.textContent = post.summary || "";
    els.readerSummary.classList.toggle("hidden", !post.summary);
    els.readerOrigLink.href = post.url;
    els.readerFooterLink.href = post.url;
    syncReaderSaveButton();

    els.readerContent.innerHTML = "";
    if (Array.isArray(post.blocks) && post.blocks.length > 0) {
      const frag = document.createDocumentFragment();
      for (const blk of post.blocks) {
        let node;
        if (blk.type === "heading") {
          node = document.createElement("h3");
        } else if (blk.type === "quote") {
          node = document.createElement("blockquote");
        } else if (blk.type === "bullet") {
          node = document.createElement("li");
        } else {
          node = document.createElement("p");
        }
        node.textContent = blk.text;
        frag.appendChild(node);
      }
      els.readerContent.appendChild(frag);
    } else {
      const note = document.createElement("div");
      note.className = "reader-fallback-note";
      note.textContent =
        "This publisher only exposes a summary in its feed. Tap the button below to read the full official post in your browser.";
      els.readerContent.appendChild(note);
    }

    els.readerOverlay.classList.remove("hidden");
    document.getElementById("readerBody").scrollTop = 0;
    document.body.style.overflow = "hidden";
    history.pushState({ reader: true }, "");
  }

  function closeReader(fromPopState = false) {
    if (els.readerOverlay.classList.contains("hidden")) return;
    els.readerOverlay.classList.add("hidden");
    document.body.style.overflow = "";
    state.activePost = null;
    if (!fromPopState && history.state && history.state.reader) {
      history.back();
    }
  }

  async function loadPosts(showToast = false) {
    els.refreshBtn.disabled = true;
    els.updatedLabel.textContent = "Checking for new posts...";
    try {
      const resp = await fetch(`./data/posts.json?t=${Date.now()}`, { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      state.posts = Array.isArray(data.posts) ? data.posts : [];
      state.updatedAt = data.updated_at || null;
      els.updatedLabel.textContent = formatUpdated(state.updatedAt);
      els.statusBanner.classList.add("hidden");
      renderFeed();
      if (showToast) {
        els.statusBanner.textContent = `Feed refreshed · ${state.posts.length} official posts loaded.`;
        els.statusBanner.classList.remove("hidden");
        setTimeout(() => els.statusBanner.classList.add("hidden"), 2600);
      }
    } catch (err) {
      els.updatedLabel.textContent = "Offline / could not refresh";
      els.statusBanner.textContent = "Could not load fresh posts right now. Check your connection and tap ↻ to retry.";
      els.statusBanner.classList.remove("hidden");
    } finally {
      els.refreshBtn.disabled = false;
    }
  }

  // Event listeners
  els.filterBar.addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    els.filterBar.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.filter = btn.dataset.filter;
    renderFeed();
  });

  els.searchInput.addEventListener("input", (e) => {
    state.search = e.target.value;
    els.clearSearchBtn.classList.toggle("hidden", !state.search);
    renderFeed();
  });

  els.clearSearchBtn.addEventListener("click", () => {
    state.search = "";
    els.searchInput.value = "";
    els.clearSearchBtn.classList.add("hidden");
    renderFeed();
  });

  els.unreadOnlyBtn.addEventListener("click", () => {
    state.unreadOnly = !state.unreadOnly;
    els.unreadOnlyBtn.setAttribute("aria-pressed", String(state.unreadOnly));
    renderFeed();
  });

  els.refreshBtn.addEventListener("click", () => loadPosts(true));

  els.themeBtn.addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  els.readerCloseBtn.addEventListener("click", () => closeReader(false));
  els.readerSaveBtn.addEventListener("click", () => {
    if (state.activePost) toggleSaved(state.activePost.id);
  });
  els.fontDownBtn.addEventListener("click", () => applyFontSize(state.fontSize - 1));
  els.fontUpBtn.addEventListener("click", () => applyFontSize(state.fontSize + 1));

  window.addEventListener("popstate", () => closeReader(true));
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeReader(false);
  });

  // Android PWA install prompt
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredInstallPrompt = e;
    els.installBtn.classList.remove("hidden");
  });

  els.installBtn.addEventListener("click", async () => {
    if (!state.deferredInstallPrompt) return;
    state.deferredInstallPrompt.prompt();
    await state.deferredInstallPrompt.userChoice;
    state.deferredInstallPrompt = null;
    els.installBtn.classList.add("hidden");
  });

  // Register Service Worker
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    });
  }

  // Init
  applyTheme(localStorage.getItem(STORAGE.theme) || "dark");
  applyFontSize(state.fontSize);
  loadPosts(false);
})();
