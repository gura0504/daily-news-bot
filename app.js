/* ============================================================================
   The Morning Brief — Static Web Reader
   Zero-dependency vanilla JS reader consuming data/index.json & editions/*.json
   ============================================================================ */

(() => {
  "use strict";

  const STORAGE_KEYS = {
    theme: "morning_brief_theme",
    fontSize: "morning_brief_font_size",
    saved: "morning_brief_saved_v1",
    read: "morning_brief_read_v1",
  };

  const THEMES = [
    { id: "paper", label: "Paper" },
    { id: "sepia", label: "Sepia" },
    { id: "night", label: "Night" },
  ];

  const FONT_SIZES = ["sm", "md", "lg", "xl"];

  const state = {
    index: null,
    edition: null,
    activeTab: "all", // "all" | "saved" | corner.id
    searchQuery: "",
    hideRead: false,
    focusedIndex: -1,
    savedMap: loadJson(STORAGE_KEYS.saved, {}),
    readSet: new Set(loadJson(STORAGE_KEYS.read, [])),
  };

  const dom = {
    progressBar: document.getElementById("reading-progress"),
    editionDate: document.getElementById("edition-date-label"),
    editionUpdated: document.getElementById("edition-updated-label"),
    editionSelect: document.getElementById("edition-select"),
    fontDec: document.getElementById("font-dec"),
    fontInc: document.getElementById("font-inc"),
    themeToggle: document.getElementById("theme-toggle"),
    themeLabel: document.getElementById("theme-label"),
    cornerTabs: document.getElementById("corner-tabs"),
    searchInput: document.getElementById("search-input"),
    searchClear: document.getElementById("search-clear"),
    main: document.getElementById("digest-main"),
    readCounter: document.getElementById("read-counter"),
    readProgressFill: document.getElementById("read-progress-fill"),
    toggleHideRead: document.getElementById("toggle-hide-read"),
    railToc: document.getElementById("rail-toc"),
    railArchive: document.getElementById("rail-archive"),
    footerMeta: document.getElementById("footer-meta"),
  };

  function loadJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }

  function saveJson(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      // Ignore storage quota / private-mode errors
    }
  }

  function isChinese(lang) {
    const lower = String(lang || "").toLowerCase();
    return (
      lower.includes("chinese") ||
      lower.includes("zh") ||
      lower.includes("中文") ||
      lower.includes("繁體") ||
      lower.includes("简体")
    );
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function storyKey(url) {
    return String(url || "").trim().replace(/\/+$/, "").toLowerCase();
  }

  /* ---- Theme & Font Preferences ---- */
  function applyTheme(themeId) {
    const valid = THEMES.find((t) => t.id === themeId) || THEMES[0];
    document.documentElement.setAttribute("data-theme", valid.id);
    dom.themeLabel.textContent = valid.label;
    saveJson(STORAGE_KEYS.theme, valid.id);
  }

  function cycleTheme() {
    const current = document.documentElement.getAttribute("data-theme") || "paper";
    const idx = THEMES.findIndex((t) => t.id === current);
    const next = THEMES[(idx + 1) % THEMES.length];
    applyTheme(next.id);
  }

  function applyFontSize(sizeId) {
    const valid = FONT_SIZES.includes(sizeId) ? sizeId : "md";
    document.documentElement.setAttribute("data-font-size", valid);
    saveJson(STORAGE_KEYS.fontSize, valid);
  }

  function stepFontSize(delta) {
    const current = document.documentElement.getAttribute("data-font-size") || "md";
    const idx = FONT_SIZES.indexOf(current);
    const nextIdx = Math.min(FONT_SIZES.length - 1, Math.max(0, idx + delta));
    applyFontSize(FONT_SIZES[nextIdx]);
  }

  /* ---- Data Fetching ---- */
  async function fetchJson(path) {
    const url = `${path}?v=${Date.now()}`;
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status} loading ${path}`);
    }
    return res.json();
  }

  async function loadInitialData() {
    try {
      const [indexData, latestData] = await Promise.all([
        fetchJson("data/index.json").catch(() => null),
        fetchJson("data/latest.json"),
      ]);
      state.index = indexData;
      populateArchiveControls(indexData, latestData.date);
      setEdition(latestData);
    } catch (err) {
      dom.editionDate.textContent = "Edition unavailable";
      dom.main.innerHTML = `
        <div class="state-card">
          <p class="state-title">No daily edition published yet</p>
          <p class="state-sub">Run the Daily News Digest workflow in GitHub Actions to generate your first edition. (${escapeHtml(err.message)})</p>
        </div>
      `;
    }
  }

  async function loadEditionByDate(dateId) {
    try {
      const path = dateId === "latest" ? "data/latest.json" : `data/editions/${encodeURIComponent(dateId)}.json`;
      const data = await fetchJson(path);
      state.activeTab = "all";
      setEdition(data);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      dom.main.innerHTML = `
        <div class="state-card">
          <p class="state-title">Could not load edition ${escapeHtml(dateId)}</p>
          <p class="state-sub">${escapeHtml(err.message)}</p>
        </div>
      `;
    }
  }

  function setEdition(edition) {
    state.edition = edition;
    state.focusedIndex = -1;
    dom.editionDate.textContent = edition.display_date || edition.date || "";
    dom.editionUpdated.textContent = edition.display_time
      ? `Updated ${edition.display_time}`
      : edition.timezone || "";
    dom.footerMeta.textContent = `Edition ${edition.date} · ${edition.total_stories || 0} stories`;

    if (dom.editionSelect.querySelector(`option[value="${edition.date}"]`)) {
      dom.editionSelect.value = edition.date;
    }

    renderAll();
  }

  function populateArchiveControls(indexData, currentDate) {
    const editions = indexData?.editions || [];
    dom.editionSelect.innerHTML = "";

    if (!editions.length) {
      const opt = document.createElement("option");
      opt.value = "latest";
      opt.textContent = currentDate || "Latest Edition";
      dom.editionSelect.appendChild(opt);
      dom.railArchive.innerHTML = `<li class="mono-meta">First edition</li>`;
      return;
    }

    editions.forEach((ed, idx) => {
      const opt = document.createElement("option");
      opt.value = ed.date;
      opt.textContent = idx === 0 ? `${ed.date} (Latest)` : ed.date;
      dom.editionSelect.appendChild(opt);
    });

    if (currentDate) {
      dom.editionSelect.value = currentDate;
    }

    dom.railArchive.innerHTML = editions
      .slice(0, 10)
      .map(
        (ed) => `
          <li>
            <button type="button" class="rail-link ${ed.date === currentDate ? "is-active" : ""}" data-archive-date="${escapeHtml(ed.date)}">
              <span>${escapeHtml(ed.date)}</span>
              <span class="rail-count">${ed.total_stories || 0}</span>
            </button>
          </li>
        `
      )
      .join("");
  }

  /* ---- Rendering ---- */
  function renderAll() {
    if (!state.edition) return;
    renderTabs();
    renderMainContent();
    renderRail();
  }

  function renderTabs() {
    const corners = state.edition.corners || [];
    const savedCount = Object.keys(state.savedMap).length;
    const totalStories = corners.reduce((sum, c) => sum + (c.stories?.length || 0), 0);

    const tabs = [
      { id: "all", label: "All Sections", count: totalStories },
      ...corners.map((c) => ({
        id: c.id,
        label: `${c.emoji || ""} ${c.name}`.trim(),
        count: c.stories?.length || 0,
      })),
      { id: "saved", label: "Saved", count: savedCount },
    ];

    dom.cornerTabs.innerHTML = tabs
      .map(
        (t) => `
          <button
            type="button"
            class="tab-btn"
            role="tab"
            aria-selected="${state.activeTab === t.id ? "true" : "false"}"
            data-tab="${escapeHtml(t.id)}"
          >
            <span>${escapeHtml(t.label)}</span>
            <span class="tab-count">${t.count}</span>
          </button>
        `
      )
      .join("");
  }

  function matchesSearch(story, cornerName) {
    const q = state.searchQuery.trim().toLowerCase();
    if (!q) return true;
    const hay = [
      story.headline,
      story.summary,
      story.why_it_matters,
      story.source_name,
      cornerName,
      ...(story.tags || []),
    ]
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  }

  function renderStoryCard(story, idx, corner, isLead) {
    const key = storyKey(story.url);
    const isSaved = Boolean(state.savedMap[key]);
    const isRead = state.readSet.has(key);
    const zh = isChinese(corner.language);

    const num = String(idx + 1).padStart(2, "0");
    const whyLabel = zh ? "為何重要" : "Why it matters";
    const readLinkLabel = zh ? `閱讀原文（${story.source_name}）↗` : `Read on ${story.source_name} ↗`;
    const saveLabel = isSaved ? (zh ? "已收藏" : "Saved") : (zh ? "收藏" : "Save");
    const readLabel = isRead ? (zh ? "已讀" : "Read") : (zh ? "標記已讀" : "Mark read");

    const tagsHtml = (story.tags || [])
      .map((tag) => `<span class="tag-chip">${escapeHtml(tag)}</span>`)
      .join("");

    return `
      <article class="story-card ${isLead ? "is-lead" : ""} ${isRead ? "is-read" : ""}" data-story-key="${escapeHtml(key)}">
        <div class="story-top">
          <div class="story-source-row">
            <span class="story-index">${num}</span>
            <span class="story-source">${escapeHtml(story.source_name)}</span>
          </div>
          ${tagsHtml ? `<div class="story-tags">${tagsHtml}</div>` : ""}
        </div>

        <h3 class="story-headline">
          <a href="${escapeHtml(story.url)}" target="_blank" rel="noopener noreferrer" data-open-story="${escapeHtml(key)}">
            ${escapeHtml(story.headline)}
          </a>
        </h3>

        <p class="story-summary">${escapeHtml(story.summary)}</p>

        ${
          story.why_it_matters
            ? `<div class="story-insight"><span class="insight-label">${whyLabel}:</span>${escapeHtml(story.why_it_matters)}</div>`
            : ""
        }

        <div class="story-actions">
          <a class="read-original" href="${escapeHtml(story.url)}" target="_blank" rel="noopener noreferrer" data-open-story="${escapeHtml(key)}">
            ${escapeHtml(readLinkLabel)}
          </a>
          <div class="action-buttons">
            <button
              type="button"
              class="subtle-btn"
              aria-pressed="${isSaved ? "true" : "false"}"
              data-action="save"
              data-story-key="${escapeHtml(key)}"
              data-corner-id="${escapeHtml(corner.id)}"
            >${saveLabel}</button>
            <button
              type="button"
              class="subtle-btn"
              aria-pressed="${isRead ? "true" : "false"}"
              data-action="read"
              data-story-key="${escapeHtml(key)}"
            >${readLabel}</button>
          </div>
        </div>
      </article>
    `;
  }

  function renderSavedView() {
    const entries = Object.values(state.savedMap)
      .filter((item) => matchesSearch(item.story, item.cornerName))
      .sort((a, b) => (b.savedAt || "").localeCompare(a.savedAt || ""));

    if (!entries.length) {
      dom.main.innerHTML = `
        <div class="state-card">
          <p class="state-title">No saved stories yet</p>
          <p class="state-sub">Click “Save” on any story to build your personal reading list.</p>
        </div>
      `;
      return;
    }

    const cards = entries
      .map((entry, idx) =>
        renderStoryCard(
          entry.story,
          idx,
          { id: entry.cornerId || "saved", language: entry.language || "English" },
          false
        )
      )
      .join("");

    dom.main.innerHTML = `
      <section class="corner-section">
        <div class="corner-header">
          <h2 class="corner-title">Saved Reading List</h2>
          <span class="corner-meta">${entries.length} saved</span>
        </div>
        <div class="story-list">${cards}</div>
      </section>
    `;
  }

  function renderMainContent() {
    if (state.activeTab === "saved") {
      renderSavedView();
      return;
    }

    const corners = (state.edition.corners || []).filter(
      (c) => state.activeTab === "all" || c.id === state.activeTab
    );

    const sectionsHtml = corners
      .map((corner) => {
        const zh = isChinese(corner.language);
        const filtered = (corner.stories || []).filter((story) => {
          if (!matchesSearch(story, corner.name)) return false;
          if (state.hideRead && state.readSet.has(storyKey(story.url))) return false;
          return true;
        });

        if (state.searchQuery.trim() && !filtered.length) {
          return "";
        }

        const tldrLabel = zh ? "重點摘要" : "Executive Brief";
        const countMeta = zh
          ? `精選 ${filtered.length} 則 · 共 ${corner.fetched_count || filtered.length} 則來源`
          : `${filtered.length} stories · ${corner.fetched_count || filtered.length} candidates`;

        const cardsHtml = filtered.length
          ? filtered
              .map((story, idx) =>
                renderStoryCard(story, idx, corner, idx === 0 && !state.searchQuery.trim())
              )
              .join("")
          : `<div class="state-card"><p class="state-sub">${
              state.hideRead
                ? "All stories in this section are marked as read."
                : zh
                ? "今日暫無符合條件的新聞。"
                : "No stories in this section today."
            }</p></div>`;

        return `
          <section class="corner-section" id="corner-${escapeHtml(corner.id)}">
            <div class="corner-header">
              <h2 class="corner-title">
                <span aria-hidden="true">${escapeHtml(corner.emoji || "")}</span>
                <span>${escapeHtml(corner.name)}</span>
              </h2>
              <span class="corner-meta">${escapeHtml(countMeta)}</span>
            </div>

            ${
              corner.tldr
                ? `<div class="corner-tldr"><span class="tldr-label">${tldrLabel}</span><p>${escapeHtml(corner.tldr)}</p></div>`
                : ""
            }

            <div class="story-list">${cardsHtml}</div>
          </section>
        `;
      })
      .filter(Boolean)
      .join("");

    if (!sectionsHtml) {
      dom.main.innerHTML = `
        <div class="state-card">
          <p class="state-title">No matching stories</p>
          <p class="state-sub">Try clearing your search filter or showing read stories.</p>
        </div>
      `;
      return;
    }

    dom.main.innerHTML = sectionsHtml;
  }

  function renderRail() {
    const corners = state.edition.corners || [];
    const allStories = corners.flatMap((c) => c.stories || []);
    const readCount = allStories.filter((s) => state.readSet.has(storyKey(s.url))).length;
    const total = allStories.length;
    const pct = total ? Math.round((readCount / total) * 100) : 0;

    dom.readCounter.textContent = `${readCount} / ${total} read`;
    dom.readProgressFill.style.width = `${pct}%`;
    dom.toggleHideRead.textContent = state.hideRead ? "Show read" : "Hide read";

    dom.railToc.innerHTML = corners
      .map(
        (c) => `
          <li>
            <a class="rail-link" href="#corner-${escapeHtml(c.id)}" data-jump-corner="${escapeHtml(c.id)}">
              <span>${escapeHtml(c.emoji || "")} ${escapeHtml(c.name)}</span>
              <span class="rail-count">${c.stories?.length || 0}</span>
            </a>
          </li>
        `
      )
      .join("");

    // Refresh active highlight on archive buttons
    dom.railArchive.querySelectorAll("[data-archive-date]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.archiveDate === state.edition.date);
    });
  }

  /* ---- Interactions ---- */
  function findStoryByKey(key, cornerId) {
    if (state.savedMap[key]) {
      return state.savedMap[key];
    }
    for (const c of state.edition?.corners || []) {
      if (cornerId && c.id !== cornerId) continue;
      for (const s of c.stories || []) {
        if (storyKey(s.url) === key) {
          return {
            story: s,
            cornerId: c.id,
            cornerName: c.name,
            language: c.language,
            editionDate: state.edition.date,
          };
        }
      }
    }
    return null;
  }

  function toggleSaved(key, cornerId) {
    if (state.savedMap[key]) {
      delete state.savedMap[key];
    } else {
      const found = findStoryByKey(key, cornerId);
      if (found) {
        state.savedMap[key] = { ...found, savedAt: new Date().toISOString() };
      }
    }
    saveJson(STORAGE_KEYS.saved, state.savedMap);
    renderAll();
  }

  function toggleRead(key, forceRead = null) {
    const shouldBeRead = forceRead !== null ? forceRead : !state.readSet.has(key);
    if (shouldBeRead) {
      state.readSet.add(key);
    } else {
      state.readSet.delete(key);
    }
    // Cap stored read history to 500 recent items
    const trimmed = Array.from(state.readSet).slice(-500);
    state.readSet = new Set(trimmed);
    saveJson(STORAGE_KEYS.read, trimmed);
    renderAll();
  }

  function moveStoryFocus(delta) {
    const cards = Array.from(dom.main.querySelectorAll(".story-card"));
    if (!cards.length) return;
    state.focusedIndex = Math.min(cards.length - 1, Math.max(0, state.focusedIndex + delta));
    cards.forEach((c, i) => c.classList.toggle("is-focused", i === state.focusedIndex));
    cards[state.focusedIndex].scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function bindEvents() {
    dom.themeToggle.addEventListener("click", cycleTheme);
    dom.fontDec.addEventListener("click", () => stepFontSize(-1));
    dom.fontInc.addEventListener("click", () => stepFontSize(1));

    dom.editionSelect.addEventListener("change", (e) => {
      loadEditionByDate(e.target.value);
    });

    dom.cornerTabs.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-tab]");
      if (!btn) return;
      state.activeTab = btn.dataset.tab;
      state.focusedIndex = -1;
      renderAll();
    });

    dom.searchInput.addEventListener("input", (e) => {
      state.searchQuery = e.target.value;
      dom.searchClear.hidden = !state.searchQuery;
      renderMainContent();
    });

    dom.searchClear.addEventListener("click", () => {
      state.searchQuery = "";
      dom.searchInput.value = "";
      dom.searchClear.hidden = true;
      renderMainContent();
      dom.searchInput.focus();
    });

    dom.toggleHideRead.addEventListener("click", () => {
      state.hideRead = !state.hideRead;
      renderAll();
    });

    dom.main.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action]");
      if (btn) {
        const key = btn.dataset.storyKey;
        if (btn.dataset.action === "save") {
          toggleSaved(key, btn.dataset.cornerId);
        } else if (btn.dataset.action === "read") {
          toggleRead(key);
        }
        return;
      }

      const link = e.target.closest("[data-open-story]");
      if (link) {
        toggleRead(link.dataset.openStory, true);
      }
    });

    dom.railToc.addEventListener("click", (e) => {
      const link = e.target.closest("[data-jump-corner]");
      if (!link) return;
      if (state.activeTab !== "all") {
        e.preventDefault();
        state.activeTab = link.dataset.jumpCorner;
        renderAll();
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    });

    dom.railArchive.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-archive-date]");
      if (!btn) return;
      loadEditionByDate(btn.dataset.archiveDate);
    });

    window.addEventListener(
      "scroll",
      () => {
        const doc = document.documentElement;
        const max = doc.scrollHeight - doc.clientHeight;
        const pct = max > 0 ? Math.min(100, Math.max(0, (window.scrollY / max) * 100)) : 0;
        dom.progressBar.style.width = `${pct}%`;
      },
      { passive: true }
    );

    document.addEventListener("keydown", (e) => {
      const tag = document.activeElement?.tagName;
      const isTyping = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";

      if (e.key === "/" && !isTyping) {
        e.preventDefault();
        dom.searchInput.focus();
      } else if (e.key === "Escape" && state.searchQuery) {
        state.searchQuery = "";
        dom.searchInput.value = "";
        dom.searchClear.hidden = true;
        renderMainContent();
      } else if (!isTyping && e.key === "t") {
        cycleTheme();
      } else if (!isTyping && e.key === "j") {
        moveStoryFocus(1);
      } else if (!isTyping && e.key === "k") {
        moveStoryFocus(-1);
      }
    });
  }

  /* ---- Bootstrap ---- */
  applyTheme(loadJson(STORAGE_KEYS.theme, "paper"));
  applyFontSize(loadJson(STORAGE_KEYS.fontSize, "md"));
  bindEvents();
  loadInitialData();
})();
