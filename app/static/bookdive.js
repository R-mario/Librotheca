/* Librotheca — BookDive (Explorador Dimensional, Semillas y Grafo de Vecindad) */

window.BookDive = (function () {
  const fetch = window.LibraryAccounts.fetch;
  const $ = sel => document.querySelector(sel);
  const $$ = sel => Array.from(document.querySelectorAll(sel));

  let ctx = {
    openBook: () => {},
    reloadLibrary: async () => {},
    showToast: () => {},
    buildCoverSrc: p => (p ? "/" + p.split("/").map(encodeURIComponent).join("/") : ""),
    canWrite: () => true,
    switchToDiscover: () => {},
  };

  const state = {
    discoverMode: "foryou", // 'foryou' | 'sliders' | 'seeds' | 'neighbors'
    scope: "catalog",       // 'to-read' | 'library' | 'catalog'
    shelf: "all",
    catalogMode: "only_external",
    fiction: "",
    length: "",
    era: "",
    dimensions: [],
    stats: null,
    correlations: null,
    howOpen: false,
    // Sliders mode
    activeDims: {}, // dimId -> boolean
    dimValues: {},  // dimId -> number [-4..4]
    histograms: {},
    sliderItems: [],
    sliderTimer: null,
    sliderSeq: 0,
    // Seeds mode
    seeds: [], // array of book objects (up to 10)
    seedsExcludeRead: true,
    seedItems: [],
    seedSeq: 0,
    // Neighbors mode
    focalId: "",
    neighborsExcludeRead: false,
    graphData: null,
    neighborSeq: 0,
    // Charts
    graphChart: null,
    corrChart: null,
    metaLoaded: false,
    metaSig: "",
    metaSeq: 0,
    acSeq: {},
    sliderCardsRendered: false,
    resizeBound: false,
    resizeTimer: null,
  };

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
  }

  function themeTokens() {
    const theme = document.documentElement.getAttribute("data-theme") || "ink";
    const isPaper = theme === "paper" || theme === "light";
    const css = getComputedStyle(document.documentElement);
    const v = (name, fb) => (css.getPropertyValue(name) || "").trim() || fb;
    return {
      isPaper,
      bg: v("--bg", isPaper ? "#f4f5f7" : "#121418"),
      bgCard: v("--surface", isPaper ? "#ffffff" : "#181b20"),
      bgElev: v("--surface-raised", isPaper ? "#eceef2" : "#21252c"),
      text: v("--text", isPaper ? "#121418" : "#eef0f4"),
      textSec: v("--text-secondary", isPaper ? "#4b5260" : "#a7aebc"),
      muted: v("--text-muted", isPaper ? "#656d7d" : "#788090"),
      border: v("--border", isPaper ? "rgba(18, 20, 24,0.095)" : "rgba(238, 240, 244,0.085)"),
      borderStrong: v("--border-strong", isPaper ? "rgba(18, 20, 24,0.20)" : "rgba(238, 240, 244,0.18)"),
      accent: v("--accent", isPaper ? "#117885" : "#26a6b5"),
      positive: v("--positive", isPaper ? "#1c7d52" : "#3eb87f"),
      negative: v("--negative", isPaper ? "#b82e2e" : "#e05252"),
      series2: v("--series-2", isPaper ? "#6b7383" : "#7d8696"),
      series3: v("--series-3", isPaper ? "#4f7f88" : "#5f8d96"),
    };
  }

  function scopeParams(extra = {}) {
    const p = new URLSearchParams();
    p.set("scope", state.scope);
    if (state.scope === "library" && state.shelf && state.shelf !== "all") {
      p.set("shelf", state.shelf);
    }
    if (state.scope === "catalog" && state.catalogMode) {
      p.set("catalog_mode", state.catalogMode);
    }
    if (state.fiction !== "") p.set("fiction", state.fiction);
    if (state.length) p.set("length", state.length);
    if (state.era) p.set("era", state.era);
    Object.entries(extra).forEach(([k, val]) => {
      if (val !== undefined && val !== null && val !== "") p.set(k, String(val));
    });
    return p;
  }

  function shelfBadgeHtml(item) {
    if (!item.in_library) {
      return `<span class="bd-badge bd-badge-ext">Catálogo externo</span>`;
    }
    if (item.shelf === "to-read") {
      return `<span class="bd-badge bd-badge-tbr">En pendientes</span>`;
    }
    if (item.shelf === "read") {
      const r = item.my_rating ? ` · ${item.my_rating}` : "";
      return `<span class="bd-badge bd-badge-read">Leído${esc(r)}</span>`;
    }
    if (item.shelf === "currently-reading") {
      return `<span class="bd-badge bd-badge-reading">Leyendo</span>`;
    }
    return `<span class="bd-badge">En biblioteca</span>`;
  }

  function coverHtml(item) {
    return ctx.buildCoverImgHtml(item, { lazy: true });
  }

  function init(config) {
    ctx = { ...ctx, ...config };
    bindPrimaryTabs();
    bindScopeControls();
    bindSlidersControls();
    bindSeedsControls();
    bindNeighborsControls();
    bindHowPanel();
    bindAccessNotice();
    if (!state.resizeBound) {
      state.resizeBound = true;
      window.addEventListener("resize", () => {
        clearTimeout(state.resizeTimer);
        state.resizeTimer = setTimeout(() => {
          const discoverView = $("#view-discover");
          if (!discoverView || !discoverView.classList.contains("active")) return;
          const gDom = $("#bd-neighbors-graph");
          if (state.graphChart && gDom && gDom.offsetParent !== null) state.graphChart.resize();
          const cDom = $("#bd-corr-chart");
          if (state.corrChart && cDom && cDom.offsetParent !== null) state.corrChart.resize();
        }, 150);
      });
    }
  }

  function bindPrimaryTabs() {
    $("#discover-mode").onchange = e => setDiscoverMode(e.target.value);
  }

  function setDiscoverMode(mode) {
    state.discoverMode = mode;
    $("#discover-mode").value = mode;
    const main = mode === "foryou";
    $("#discover-panel-foryou").classList.toggle("hidden", !main);
    $("#discover-panel-bookdive").classList.toggle("hidden", main);
    if (main) {
      window.MiLibrotecaFeatures.renderDiscoverView();
      return;
    }
    $("#bd-mode-sliders")?.classList.toggle("hidden", mode !== "sliders");
    $("#bd-mode-seeds")?.classList.toggle("hidden", mode !== "seeds");
    $("#bd-mode-neighbors")?.classList.toggle("hidden", mode !== "neighbors");

    ensureMetaAndLoadCurrent();
  }

  async function ensureMetaAndLoadCurrent() {
    const tasks = [];
    const curSig = scopeParams().toString();
    if (!state.metaLoaded || state.metaSig !== curSig) {
      tasks.push(fetchMeta());
    }
    if (state.discoverMode === "sliders") {
      tasks.push(fetchSliders());
    } else if (state.discoverMode === "seeds") {
      renderSeedChips();
      if (state.seeds.length) tasks.push(fetchSeeds());
      else renderSeedsEmpty();
    } else if (state.discoverMode === "neighbors") {
      tasks.push(fetchNeighbors(state.focalId));
    }
    await Promise.all(tasks);
    if (state.howOpen) {
      renderCorrelationChart();
    }
  }

  function refreshIfActive() {
    state.metaLoaded = false;
    state.metaSig = "";
    if (state.discoverMode !== "foryou") {
      ensureMetaAndLoadCurrent();
    }
  }

  /* =========================================================================
     SCOPE & SECONDARY FILTERS
     ========================================================================= */
  function bindScopeControls() {
    $$("#bd-scope-pills .bd-scope-pill").forEach(btn => {
      btn.addEventListener("click", () => {
        const next = btn.dataset.scope || "to-read";
        if (next === state.scope) return;
        state.scope = next;
        syncScopeUI();
        onScopeOrFilterChanged();
      });
    });

    $("#bd-shelf")?.addEventListener("change", e => {
      state.shelf = e.target.value || "all";
      onScopeOrFilterChanged();
    });
    $("#bd-catalog-mode")?.addEventListener("change", e => {
      state.catalogMode = e.target.value || "exclude_read";
      onScopeOrFilterChanged();
    });
    $("#bd-fiction")?.addEventListener("change", e => {
      state.fiction = e.target.value;
      onScopeOrFilterChanged();
    });
    $("#bd-length")?.addEventListener("change", e => {
      state.length = e.target.value;
      onScopeOrFilterChanged();
    });
    $("#bd-era")?.addEventListener("change", e => {
      state.era = e.target.value;
      onScopeOrFilterChanged();
    });
    syncScopeUI();
  }

  function syncScopeUI() {
    $$("#bd-scope-pills .bd-scope-pill").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.scope === state.scope);
    });
    $("#bd-catalog-mode").value = state.catalogMode;
    $("#bd-shelf")?.classList.toggle("hidden", state.scope !== "library");
    $("#bd-catalog-mode")?.classList.toggle("hidden", state.scope !== "catalog");
    updateCatalogEmptyHint();
  }

  /* ---------- Access errors (401/403) ---------- */
  // Devuelve true si la respuesta es utilizable. Ante 401/403 muestra un aviso
  // con acceso directo a entrar o crear cuenta en lugar de fallar en silencio.
  async function checkAccess(res, action) {
    if (res.ok) {
      hideAccessNotice();
      return true;
    }
    if (res.status === 401 || res.status === 403) {
      const data = await res.clone().json().catch(() => ({}));
      showAccessNotice(res.status, action, data?.error);
    }
    return false;
  }

  function showAccessNotice(status, action, serverMsg) {
    const el = $("#bd-access-notice");
    if (!el) return;
    const accounts = window.LibraryAccounts;
    const signedIn = Boolean(accounts?.isAuthenticated?.());
    const msg = $("#bd-access-msg");
    const btnRegister = $("#bd-access-register");
    const btnLogin = $("#bd-access-login");
    if (status === 401) {
      msg.textContent = `Tu sesión ha caducado. Vuelve a entrar para ${action}.`;
    } else if (!signedIn) {
      msg.textContent = `Necesitas una cuenta para ${action}.`;
    } else {
      msg.textContent = serverMsg || `No tienes acceso para ${action} en esta biblioteca.`;
    }
    const offerAccount = status === 401 || !signedIn;
    btnRegister.classList.toggle("hidden", !(offerAccount && status !== 401 && accounts?.canRegister?.()));
    btnLogin.classList.toggle("hidden", !offerAccount);
    el.classList.remove("hidden");
  }

  function hideAccessNotice() {
    $("#bd-access-notice")?.classList.add("hidden");
  }

  function bindAccessNotice() {
    $("#bd-access-register")?.addEventListener("click", () => window.LibraryAccounts?.openAccess?.("register"));
    $("#bd-access-login")?.addEventListener("click", () => window.LibraryAccounts?.openAccess?.("login"));
  }

  function clearNeighbors() {
    state.graphData = null;
    if (state.graphChart) { state.graphChart.dispose(); state.graphChart = null; }
    $("#bd-focal-card")?.classList.add("hidden");
    $("#bd-neighbors-graph")?.replaceChildren();
    $("#bd-neighbors-list")?.replaceChildren();
  }

  function updateCatalogEmptyHint() {
    const el = $("#bd-catalog-empty-hint");
    if (!el) return;
    const ext = state.stats?.external_only_total ?? 0;
    if (state.scope === "catalog" && ext === 0) {
      el.classList.remove("hidden");
      el.textContent = "No quedan títulos fuera de tu biblioteca.";
    } else {
      el.classList.add("hidden");
    }
  }

  function updateStatsBar(stats, scopeTotal) {
    if (stats) {
      state.stats = stats;
      if ($("#bd-cnt-tbr")) $("#bd-cnt-tbr").textContent = String(stats.tbr_total ?? 0);
      if ($("#bd-cnt-lib")) $("#bd-cnt-lib").textContent = String(stats.library_total ?? 0);
      const catTotal = (stats.external_only_total ?? 0) > 0
        ? (stats.total_indexed ?? 0)
        : (stats.library_total ?? 0);
      if ($("#bd-cnt-cat")) $("#bd-cnt-cat").textContent = String(catTotal);

    }
    const sumEl = $("#bd-scope-summary");
    if (sumEl && scopeTotal != null) {
      const scopeLabel = {
        "to-read": "en tus pendientes",
        library: "en tu biblioteca",
        catalog: "en el catálogo",
      }[state.scope] || "con estos filtros";
      sumEl.textContent = `${scopeTotal} libro${scopeTotal === 1 ? "" : "s"} ${scopeLabel}`;
    }
    updateCatalogEmptyHint();
  }

  async function onScopeOrFilterChanged() {
    if (state.howOpen) {
      fetchMeta();
    }
    if (state.discoverMode === "sliders") {
      await fetchSliders();
    } else if (state.discoverMode === "seeds") {
      if (state.seeds.length) await fetchSeeds();
      else await fetchMeta();
    } else if (state.discoverMode === "neighbors") {
      await fetchNeighbors(state.focalId);
    }
  }

  async function fetchMeta() {
    const seq = ++state.metaSeq;
    const sig = scopeParams().toString();
    try {
      const res = await fetch(`/api/bookdive/meta?${sig}`);
      if (!(await checkAccess(res, "explorar el catálogo"))) return;
      const data = await res.json();
      if (seq !== state.metaSeq) return;
      const prevIds = state.dimensions.map(d => d.id).join(",");
      state.dimensions = data.dimensions || [];
      const nextIds = state.dimensions.map(d => d.id).join(",");
      state.correlations = data.correlations || null;
      state.metaLoaded = true;
      state.metaSig = sig;
      state.dimensions.forEach(d => {
        if (!(d.id in state.dimValues)) state.dimValues[d.id] = 0;
        if (!(d.id in state.activeDims)) state.activeDims[d.id] = false;
      });
      updateStatsBar(data.stats, data.scope_total);
      if (!state.sliderCardsRendered || prevIds !== nextIds) {
        renderSliderCards();
        state.sliderCardsRendered = true;
      }
      renderHowDimensions();
      if (state.howOpen) renderCorrelationChart();
    } catch (_) {}
  }

  /* =========================================================================
     MODE 1: SLIDERS ("DESCRIBE LO QUE TE APETECE")
     ========================================================================= */
  function bindSlidersControls() {
    $("#bd-sliders-reset")?.addEventListener("click", () => {
      state.dimensions.forEach(d => {
        state.activeDims[d.id] = false;
        state.dimValues[d.id] = 0;
      });
      renderSliderCards();
      fetchSliders();
    });
  }

  function buildHistogramSvg(dimId, active, targetVal) {
    const hist = state.histograms[dimId];
    const bins = hist?.bins || new Array(17).fill(0);
    const maxC = Math.max(1, hist?.max_count || 1);
    const n = bins.length;
    const w = 240;
    const h = 38;
    const gap = 2;
    const barW = (w - gap * (n - 1)) / n;
    const targetIdx = Math.round(((targetVal + 4) / 8) * (n - 1));

    const bars = bins.map((c, idx) => {
      const bh = c > 0 ? Math.max(3, Math.round((c / maxC) * (h - 4))) : 1.5;
      const x = (idx * (barW + gap)).toFixed(1);
      const y = (h - bh).toFixed(1);
      const dist = Math.abs(idx - targetIdx);
      const cls = active && dist <= 1 ? "bd-hist-bar is-near" : (c > 0 ? "bd-hist-bar" : "bd-hist-bar is-empty");
      return `<rect x="${x}" y="${y}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" class="${cls}" />`;
    }).join("");

    // Subtle center zero line
    const zeroX = (w / 2).toFixed(1);
    return `<svg class="bd-hist-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
      <line x1="${zeroX}" y1="0" x2="${zeroX}" y2="${h}" class="bd-hist-zero" />
      ${bars}
    </svg>`;
  }

  function renderSliderCards() {
    const grid = $("#bd-sliders-grid");
    if (!grid || !state.dimensions.length) return;

    const activeCount = state.dimensions.filter(d => state.activeDims[d.id]).length;
    const cntEl = $("#bd-active-dims-count");
    if (cntEl) cntEl.textContent = `${activeCount} activa${activeCount === 1 ? "" : "s"}`;

    grid.innerHTML = state.dimensions.map(d => {
      const isOn = !!state.activeDims[d.id];
      const val = Number(state.dimValues[d.id] ?? 0);
      const valText = isOn ? `${val > 0 ? "+" : ""}${val.toFixed(1)}` : "Inactiva";
      return `
        <div class="bd-slider-card ${isOn ? "is-active" : ""}" data-dim="${esc(d.id)}">
          <div class="bd-slider-top">
            <label class="bd-dim-toggle">
              <input type="checkbox" class="bd-dim-chk" data-dim="${esc(d.id)}" ${isOn ? "checked" : ""} />
              <span class="bd-dim-name">${esc(d.name)}</span>
            </label>
            <span class="bd-dim-val mono ${isOn ? "is-on" : "muted"}">${esc(valText)}</span>
          </div>
          <div class="bd-dim-desc muted text-xs">${esc(d.description)}</div>
          <div class="bd-slider-track-wrap">
            ${buildHistogramSvg(d.id, isOn, val)}
            <input type="range" class="bd-range" data-dim="${esc(d.id)}" min="-4" max="4" step="0.5" value="${val}" aria-label="${esc(d.name)}" />
          </div>
          <div class="bd-slider-poles">
            <span class="bd-pole-low">${esc(d.low)}</span>
            <span class="bd-pole-high">${esc(d.high)}</span>
          </div>
        </div>
      `;
    }).join("");

    grid.querySelectorAll(".bd-dim-chk").forEach(chk => {
      chk.addEventListener("change", () => {
        const id = chk.dataset.dim;
        state.activeDims[id] = chk.checked;
        updateSingleSliderCard(id);
        scheduleSlidersFetch();
      });
    });

    grid.querySelectorAll(".bd-range").forEach(rng => {
      rng.addEventListener("input", () => {
        const id = rng.dataset.dim;
        state.dimValues[id] = parseFloat(rng.value);
        state.activeDims[id] = true;
        updateSingleSliderCard(id);
        scheduleSlidersFetch();
      });
    });
  }

  function updateSingleSliderCard(dimId) {
    const card = $(`.bd-slider-card[data-dim="${dimId}"]`);
    if (!card) return;
    const isOn = !!state.activeDims[dimId];
    const val = Number(state.dimValues[dimId] ?? 0);
    card.classList.toggle("is-active", isOn);
    const chk = card.querySelector(".bd-dim-chk");
    if (chk) chk.checked = isOn;
    const valEl = card.querySelector(".bd-dim-val");
    if (valEl) {
      valEl.textContent = isOn ? `${val > 0 ? "+" : ""}${val.toFixed(1)}` : "Inactiva";
      valEl.classList.toggle("is-on", isOn);
      valEl.classList.toggle("muted", !isOn);
    }
    const svg = card.querySelector(".bd-hist-svg");
    if (svg) {
      const rects = svg.querySelectorAll("rect");
      const n = rects.length;
      if (n > 0) {
        const hist = state.histograms[dimId];
        const bins = hist?.bins || new Array(n).fill(0);
        const targetIdx = Math.round(((val + 4) / 8) * (n - 1));
        rects.forEach((r, idx) => {
          const near = isOn && Math.abs(idx - targetIdx) <= 1;
          r.classList.toggle("is-near", near);
          r.classList.toggle("is-empty", !near && !(bins[idx] > 0));
        });
      }
    }

    const activeCount = state.dimensions.filter(d => state.activeDims[d.id]).length;
    const cntEl = $("#bd-active-dims-count");
    if (cntEl) cntEl.textContent = `${activeCount} activa${activeCount === 1 ? "" : "s"}`;
  }

  function scheduleSlidersFetch() {
    clearTimeout(state.sliderTimer);
    state.sliderTimer = setTimeout(fetchSliders, 120);
  }

  async function fetchSliders() {
    const seq = ++state.sliderSeq;
    const targets = {};
    state.dimensions.forEach(d => {
      if (state.activeDims[d.id]) targets[d.id] = Number(state.dimValues[d.id] ?? 0);
    });
    const extra = { limit: 20 };
    if (Object.keys(targets).length) {
      extra.targets = JSON.stringify(targets);
    }
    try {
      const res = await fetch(`/api/bookdive/sliders?${scopeParams(extra).toString()}`);
      if (!(await checkAccess(res, "buscar por características"))) return;
      const data = await res.json();
      if (seq !== state.sliderSeq) return;
      state.histograms = data.histograms || {};
      state.sliderItems = data.items || [];
      updateStatsBar(data.stats, data.total_in_scope);
      // Refresh histograms behind sliders
      state.dimensions.forEach(d => {
        const card = $(`.bd-slider-card[data-dim="${d.id}"]`);
        const svg = card?.querySelector(".bd-hist-svg");
        if (svg) svg.outerHTML = buildHistogramSvg(d.id, !!state.activeDims[d.id], Number(state.dimValues[d.id] ?? 0));
      });
      const titleEl = $("#bd-sliders-results-title");
      const countEl = $("#bd-sliders-results-count");
      const activeN = (data.active_dimensions || []).length;
      if (titleEl) {
        titleEl.textContent = activeN > 0
          ? `Top ${state.sliderItems.length} libros más cercanos a tu perfil (${activeN} dim.)`
          : "Vista previa del alcance activo (activa uno o más sliders arriba)";
      }
      if (countEl) countEl.textContent = `${data.total_in_scope ?? 0} candidatos`;
      renderResultCards($("#bd-sliders-results"), state.sliderItems, { mode: "sliders" });
    } catch (_) {}
  }

  /* =========================================================================
     MODE 2: SEEDS ("PARTE DE LIBROS QUE TE GUSTAN")
     ========================================================================= */
  function bindSeedsControls() {
    const inp = $("#bd-seed-input");
    const dd = $("#bd-seed-dropdown");
    let timer = null;

    if (inp && dd) {
      inp.addEventListener("focus", () => {
        clearTimeout(timer);
        loadAutocomplete(inp.value, dd, book => addSeed(book));
      });
      inp.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(() => loadAutocomplete(inp.value, dd, book => addSeed(book)), 130);
      });
      document.addEventListener("click", e => {
        if (!e.target.closest(".bd-seed-picker")) dd.classList.add("hidden");
      });
    }

    $("#bd-seeds-exclude-read")?.addEventListener("change", e => {
      state.seedsExcludeRead = e.target.checked;
      if (state.seeds.length) fetchSeeds();
    });
  }

  async function loadAutocomplete(query, dropdownEl, onPick) {
    if (!dropdownEl) return;
    const ddKey = dropdownEl.id || "default";
    const seq = (state.acSeq[ddKey] = (state.acSeq[ddKey] || 0) + 1);
    const inputEl = dropdownEl.parentElement?.querySelector('input[type="search"]');
    try {
      const p = new URLSearchParams({ q: (query || "").trim(), limit: "14" });
      const res = await fetch(`/api/bookdive/search?${p.toString()}`);
      if (!(await checkAccess(res, "buscar libros"))) return;
      const data = await res.json();
      if (seq !== state.acSeq[ddKey]) return;
      if (inputEl && document.activeElement !== inputEl) return;
      const items = data.items || [];
      if (!items.length) {
        dropdownEl.innerHTML = `<div class="bd-dd-empty muted text-xs">Sin coincidencias</div>`;
        dropdownEl.classList.remove("hidden");
        return;
      }
      dropdownEl.innerHTML = items.map((b, idx) => `
        <button type="button" class="bd-dd-item" data-idx="${idx}" role="option">
          <div class="bd-dd-main">
            <span class="bd-dd-title">${esc(b.title)}</span>
            <span class="bd-dd-sub muted text-xs">${esc(b.author)}${b.original_pub_year ? ` · ${b.original_pub_year}` : ""}</span>
          </div>
          ${shelfBadgeHtml(b)}
        </button>
      `).join("");
      dropdownEl.classList.remove("hidden");
      dropdownEl.querySelectorAll(".bd-dd-item").forEach(btn => {
        btn.addEventListener("click", () => {
          const picked = items[parseInt(btn.dataset.idx, 10)];
          dropdownEl.classList.add("hidden");
          if (picked) onPick(picked);
        });
      });
    } catch (_) {}
  }

  function addSeed(book, { switchMode = false } = {}) {
    if (!book || !book.id) return;
    if (state.seeds.some(s => s.id === book.id)) {
      if (switchMode) setDiscoverMode("seeds");
      return;
    }
    if (state.seeds.length >= 10) {
      ctx.showToast("Máximo 10 libros de referencia");
      return;
    }
    state.seeds.push(book);
    if ($("#bd-seed-input")) $("#bd-seed-input").value = "";
    renderSeedChips();
    if (switchMode) {
      setDiscoverMode("seeds");
    } else if (state.discoverMode === "seeds") {
      fetchSeeds();
    } else {
      ctx.showToast(`«${book.title}» añadido como referencia (${state.seeds.length}/10)`);
    }
  }

  function removeSeed(bookId) {
    state.seeds = state.seeds.filter(s => s.id !== bookId);
    renderSeedChips();
    if (state.seeds.length) fetchSeeds();
    else renderSeedsEmpty();
  }

  function renderSeedChips() {
    const wrap = $("#bd-seed-chips");
    if (!wrap) return;
    if (!state.seeds.length) {
      wrap.replaceChildren();
      return;
    }
    wrap.innerHTML = state.seeds.map(s => `
      <span class="bd-seed-chip">
        <span class="bd-seed-chip-title">${esc(s.title)}</span>
        <span class="bd-seed-chip-author muted">${esc(s.author)}</span>
        <button type="button" class="bd-seed-chip-rm" data-rm="${esc(s.id)}" aria-label="Quitar ${esc(s.title)}">×</button>
      </span>
    `).join("");
    wrap.querySelectorAll(".bd-seed-chip-rm").forEach(btn => {
      btn.addEventListener("click", () => removeSeed(btn.dataset.rm));
    });
  }

  function renderSeedsEmpty() {
    const grid = $("#bd-seeds-results");
    const cnt = $("#bd-seeds-results-count");
    if (cnt) cnt.textContent = "";
    if (grid) grid.replaceChildren();
    $("#bd-seeds-results-title").classList.add("hidden");
  }

  async function fetchSeeds() {
    $("#bd-seeds-results-title").classList.remove("hidden");
    const seq = ++state.seedSeq;
    const ids = state.seeds.map(s => s.id).join(",");
    try {
      const res = await fetch(`/api/bookdive/seeds?${scopeParams({
        seed_ids: ids,
        exclude_read: state.seedsExcludeRead ? "1" : "0",
        limit: 20,
      }).toString()}`);
      if (!(await checkAccess(res, "buscar libros parecidos"))) return;
      const data = await res.json();
      if (seq !== state.seedSeq) return;
      state.seedItems = data.items || [];
      updateStatsBar(data.stats, data.total_in_scope);
      const cnt = $("#bd-seeds-results-count");
      if (cnt) cnt.textContent = `${state.seedItems.length} de ${data.total_in_scope ?? 0} candidatos`;
      renderResultCards($("#bd-seeds-results"), state.seedItems, { mode: "seeds" });
    } catch (_) {}
  }

  /* =========================================================================
     SHARED RESULT CARDS (SLIDERS + SEEDS)
     ========================================================================= */
  function renderResultCards(container, items, { mode = "sliders" } = {}) {
    if (!container) return;
    if (!items.length) {
      container.innerHTML = `<div class="bd-empty-state muted text-sm">No hay libros con estos filtros.</div>`;
      return;
    }

    const writable = ctx.canWrite();
    container.innerHTML = items.map(it => {
      const meta = [
        it.primary_genre,
        it.pages ? `${it.pages} p.` : "",
        it.original_pub_year ? String(it.original_pub_year) : "",
        it.ext_rating ? `★ ${it.ext_rating}` : "",
      ].filter(Boolean).join(" · ");

      const reasonsHtml = (it.reasons || []).slice(0, 3).map(r => `<span class="bd-reason-chip">${esc(r)}</span>`).join("");

      const seedHtml = (mode === "seeds" && Array.isArray(it.seed_breakdown) && it.seed_breakdown.length > 1)
        ? `<div class="bd-seed-match-row muted text-xs">${it.seed_breakdown.slice(0, 3).map(sb => `<span>${esc(sb.seed_title)}: <b class="mono">${sb.affinity}%</b></span>`).join(" · ")}</div>`
        : "";

      const srcBadge = it.vector_source === "llm"
        ? `<span class="bd-src-tag mono" title="Perfil evaluado con LLM">LLM</span>`
        : "";

      const addBtn = (!it.in_library && writable)
        ? `<button type="button" class="btn-secondary btn-xs bd-act-add" data-cat="${esc(it.id)}">+ A pendientes</button>`
        : "";

      return `
        <article class="bd-result-card" data-id="${esc(it.id)}">
          <div class="bd-result-top">
            <div class="bd-result-cover ${it.in_library ? "is-clickable" : ""}" data-open-lib="${it.in_library ? esc(it.library_book_id || it.id) : ""}">
              ${coverHtml(it)}
            </div>
            <div class="bd-result-info">
              <div class="bd-result-badges">
                ${it.affinity != null ? `<span class="bd-affinity-pill mono">${it.affinity}% afín</span>` : ""}
                ${shelfBadgeHtml(it)}
                ${srcBadge}
              </div>
              <h5 class="bd-result-title ${it.in_library ? "is-clickable" : ""}" data-open-lib="${it.in_library ? esc(it.library_book_id || it.id) : ""}">${esc(it.title)}</h5>
              <div class="bd-result-author muted text-xs">${esc(it.author)}</div>
              ${meta ? `<div class="bd-result-meta muted text-xs mono">${esc(meta)}</div>` : ""}
            </div>
          </div>
          ${reasonsHtml ? `<div class="bd-reasons-row">${reasonsHtml}</div>` : ""}
          ${seedHtml}
          ${it.synopsis ? `<p class="bd-result-synopsis muted text-xs clamp-3">${esc(it.synopsis)}</p>` : ""}
          <div class="bd-result-actions">
            ${it.in_library ? `<button type="button" class="btn-secondary btn-xs bd-act-open" data-lib="${esc(it.library_book_id || it.id)}">Abrir ficha</button>` : ""}
            ${addBtn}
            <button type="button" class="btn-ghost btn-xs bd-act-neighbors" data-id="${esc(it.id)}">Ver mapa</button>
            <button type="button" class="btn-ghost btn-xs bd-act-seed" data-id="${esc(it.id)}">Usar de referencia</button>
          </div>
        </article>
      `;
    }).join("");

    const byId = Object.fromEntries(items.map(it => [it.id, it]));

    container.querySelectorAll("[data-open-lib]").forEach(el => {
      const libId = el.dataset.openLib;
      if (libId) el.addEventListener("click", () => ctx.openBook(libId));
    });
    container.querySelectorAll(".bd-act-open").forEach(btn => {
      btn.addEventListener("click", () => ctx.openBook(btn.dataset.lib));
    });
    container.querySelectorAll(".bd-act-neighbors").forEach(btn => {
      btn.addEventListener("click", () => openNeighbors(btn.dataset.id));
    });
    container.querySelectorAll(".bd-act-seed").forEach(btn => {
      btn.addEventListener("click", () => {
        const it = byId[btn.dataset.id];
        if (it) addSeed(it, { switchMode: mode !== "seeds" });
      });
    });
    container.querySelectorAll(".bd-act-add").forEach(btn => {
      btn.addEventListener("click", () => addCatalogBookToTbr(btn.dataset.cat, btn));
    });
  }

  async function addCatalogBookToTbr(catalogId, btnEl) {
    if (!catalogId || !ctx.canWrite()) return;
    const label = btnEl?.textContent;
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = label === "+" ? "…" : "Añadiendo…";
    }
    try {
      const res = await fetch("/api/bookdive/add-to-tbr", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ catalog_id: catalogId }),
      });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) {
        ctx.showToast("Error: " + (j.error || res.status));
        if (btnEl) { btnEl.disabled = false; btnEl.textContent = label; }
        return;
      }
      ctx.showToast(j.already_in_library ? "Este libro ya estaba en tu biblioteca" : "Añadido a tus pendientes");
      if (btnEl) btnEl.textContent = label === "+" ? "✓" : "En tu biblioteca";
      await ctx.reloadLibrary();

    } catch (_) {
      ctx.showToast("No se pudo añadir a pendientes");
      if (btnEl) { btnEl.disabled = false; btnEl.textContent = label; }
    }
  }

  /* =========================================================================
     MODE 3: NEIGHBORHOOD GRAPH ("UN LIBRO Y SUS VECINOS")
     ========================================================================= */
  function bindNeighborsControls() {
    const inp = $("#bd-focal-input");
    const dd = $("#bd-focal-dropdown");
    let timer = null;
    if (inp && dd) {
      inp.addEventListener("focus", () => {
        clearTimeout(timer);
        loadAutocomplete(inp.value, dd, book => {
          inp.value = "";
          fetchNeighbors(book.id);
        });
      });
      inp.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(() => loadAutocomplete(inp.value, dd, book => {
          inp.value = "";
          fetchNeighbors(book.id);
        }), 130);
      });
      document.addEventListener("click", e => {
        if (!e.target.closest(".bd-focal-wrap")) dd.classList.add("hidden");
      });
    }
    $("#bd-neighbors-exclude-read")?.addEventListener("change", e => {
      state.neighborsExcludeRead = e.target.checked;
      fetchNeighbors(state.focalId);
    });
  }

  async function fetchNeighbors(bookId) {
    const seq = ++state.neighborSeq;
    try {
      const res = await fetch(`/api/bookdive/neighbors?${scopeParams({
        book_id: bookId || "",
        exclude_read: state.neighborsExcludeRead ? "1" : "0",
        limit: 18,
      }).toString()}`);
      if (res.status === 404 && bookId) {
        state.focalId = "";
        return fetchNeighbors("");
      }
      if (!(await checkAccess(res, "ver libros parecidos"))) {
        if (seq === state.neighborSeq && (res.status === 401 || res.status === 403)) clearNeighbors();
        return;
      }
      const data = await res.json();
      if (seq !== state.neighborSeq) return;
      state.graphData = data;
      if (data.focal) state.focalId = data.focal.id;
      updateStatsBar(data.stats, data.scope_total);
      renderFocalCard(data.focal);
      await renderNeighborsGraph(data);
      renderNeighborsList(data);
    } catch (_) {}
  }

  function renderFocalCard(focal) {
    const el = $("#bd-focal-card");
    if (!el) return;
    if (!focal) {
      el.classList.add("hidden");
      return;
    }
    el.classList.remove("hidden");
    const vec = focal.vector || {};
    const topTraits = Object.entries(vec)
      .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
      .slice(0, 4)
      .map(([dimId, val]) => {
        const d = state.dimensions.find(x => x.id === dimId);
        if (!d) return "";
        const lbl = val >= 0 ? d.high : d.low;
        return `<span class="bd-reason-chip">${esc(lbl)} <span class="mono">(${val > 0 ? "+" : ""}${Number(val).toFixed(1)})</span></span>`;
      }).join("");

    const writable = ctx.canWrite();
    el.innerHTML = `
      <div class="bd-focal-inner">
        <div class="bd-focal-cover">${coverHtml(focal)}</div>
        <div class="bd-focal-body">
          <div class="bd-result-badges">
            <span class="section-label">Libro focal</span>
            ${shelfBadgeHtml(focal)}
            ${focal.primary_genre ? `<span class="bd-badge">${esc(focal.primary_genre)}</span>` : ""}
          </div>
          <h4 class="bd-focal-title">${esc(focal.title)}</h4>
          <div class="muted text-xs">${esc(focal.author)}${focal.original_pub_year ? ` · ${focal.original_pub_year}` : ""}${focal.pages ? ` · ${focal.pages} p.` : ""}</div>
          ${topTraits ? `<div class="bd-reasons-row mt-8">${topTraits}</div>` : ""}
        </div>
        <div class="bd-focal-actions">
          ${focal.in_library ? `<button type="button" class="btn-primary btn-sm" id="bd-focal-open">Abrir ficha</button>` : ""}
          ${(!focal.in_library && writable) ? `<button type="button" class="btn-primary btn-sm" id="bd-focal-add">+ Añadir al TBR</button>` : ""}
          <button type="button" class="btn-secondary btn-sm" id="bd-focal-seed">Buscar similares</button>
        </div>
      </div>
    `;
    $("#bd-focal-open")?.addEventListener("click", () => ctx.openBook(focal.library_book_id || focal.id));
    $("#bd-focal-add")?.addEventListener("click", e => addCatalogBookToTbr(focal.id, e.currentTarget));
    $("#bd-focal-seed")?.addEventListener("click", () => addSeed(focal, { switchMode: true }));
  }

  async function renderNeighborsGraph(data) {
    const dom = $("#bd-neighbors-graph");
    if (!dom) return;
    if (!window.echarts && window.ensureChartLibs) {
      await window.ensureChartLibs("echarts");
    }
    if (!window.echarts) return;
    if (!data || !data.focal || !(data.nodes || []).length) {
      if (state.graphChart) { state.graphChart.dispose(); state.graphChart = null; }
      dom.innerHTML = `<div class="bd-empty-state muted text-sm">No hay suficientes libros en este alcance para trazar el grafo de vecindad.</div>`;
      return;
    }

    const t = themeTokens();
    if (!state.graphChart) {
      dom.innerHTML = "";
      state.graphChart = window.echarts.init(dom);
      state.graphChart.on("click", params => {
        if (params.dataType === "node" && params.data?.id && params.data.id !== state.focalId) {
          fetchNeighbors(params.data.id);
        }
      });
    }

    const nodes = (data.nodes || []).map((n, idx) => {
      const isFocal = !!n.is_focal;
      const nodeColor = isFocal
        ? t.accent
        : (n.in_library
          ? (n.shelf === "to-read" ? t.positive : t.series2)
          : t.series3);
      const size = isFocal ? 38 : Math.max(16, Math.round(14 + (n.affinity || 50) * 0.17));
      const shortTitle = n.title.length > 26 ? n.title.slice(0, 24) + "…" : n.title;
      return {
        id: n.id,
        name: shortTitle,
        fullTitle: n.title,
        author: n.author,
        affinity: n.affinity,
        similarity: n.similarity,
        shelf: n.shelf,
        inLibrary: n.in_library,
        genre: n.primary_genre || "",
        symbolSize: size,
        fixed: isFocal,
        x: isFocal ? dom.clientWidth / 2 : undefined,
        y: isFocal ? dom.clientHeight / 2 : undefined,
        itemStyle: {
          color: nodeColor,
          borderColor: isFocal ? t.text : t.bgCard,
          borderWidth: isFocal ? 2.5 : 1.5,
        },
        label: {
          show: isFocal || idx <= 12,
          position: "bottom",
          color: isFocal ? t.text : t.textSec,
          fontSize: isFocal ? 12 : 10.5,
          fontWeight: isFocal ? 600 : 400,
          fontFamily: "'Hanken Grotesk', sans-serif",
        },
      };
    });

    const edges = (data.edges || []).map(e => ({
      source: e.source,
      target: e.target,
      similarity: e.similarity,
      lineStyle: {
        width: e.is_primary ? Math.max(1.2, e.weight * 4.8) : Math.max(0.8, e.weight * 2.0),
        color: e.is_primary ? t.accent : t.borderStrong,
        opacity: e.is_primary ? Math.max(0.28, e.weight * 0.78) : 0.22,
        curveness: e.is_primary ? 0.06 : 0.14,
      },
    }));

    state.graphChart.setOption({
      backgroundColor: "transparent",
      tooltip: {
        trigger: "item",
        backgroundColor: t.bgCard,
        borderColor: t.borderStrong,
        borderWidth: 1,
        textStyle: { color: t.text, fontSize: 12, fontFamily: "'Hanken Grotesk', sans-serif" },
        formatter: p => {
          if (p.dataType === "edge") {
            return `Similitud: <b>${Math.round(((p.data.similarity + 0.35) / 1.35) * 100)}%</b>`;
          }
          const d = p.data || {};
          const badge = !d.inLibrary ? "Catálogo externo" : (d.shelf === "to-read" ? "En pendientes" : (d.shelf === "read" ? "Leído" : "En biblioteca"));
          return `<div style="max-width:240px">
            <div style="font-weight:600;margin-bottom:2px">${esc(d.fullTitle)}</div>
            <div style="opacity:.78">${esc(d.author)}</div>
            <div style="margin-top:4px;font-size:11px;opacity:.85">${esc(badge)}${d.genre ? ` · ${esc(d.genre)}` : ""}${d.affinity < 100 ? ` · <b>${d.affinity}% afín</b>` : " · Libro focal"}</div>
            ${d.affinity < 100 ? `<div style="margin-top:3px;font-size:11px;opacity:.65">Clic para centrar aquí</div>` : ""}
          </div>`;
        },
      },
      series: [{
        type: "graph",
        layout: "force",
        roam: true,
        draggable: true,
        data: nodes,
        links: edges,
        force: {
          repulsion: 240,
          gravity: 0.12,
          edgeLength: [75, 165],
        },
        emphasis: {
          focus: "adjacency",
          lineStyle: { opacity: 0.92 },
        },
      }],
    }, true);
    setTimeout(() => state.graphChart?.resize(), 30);
  }

  function renderNeighborsList(data) {
    const list = $("#bd-neighbors-list");
    if (!list) return;
    const neighbors = (data?.nodes || []).filter(n => !n.is_focal);
    if (!neighbors.length) {
      list.innerHTML = `<div class="muted text-xs">No hay libros parecidos con estos filtros.</div>`;
      return;
    }
    list.innerHTML = `
      <div class="bd-nlist-head">
        <span class="section-label">Vecinos más cercanos</span>
        <span class="mono text-xs muted">${neighbors.length}</span>
      </div>
      <div class="bd-nlist-items">
        ${neighbors.map(n => `
          <button type="button" class="bd-nlist-item" data-id="${esc(n.id)}">
            <div class="bd-nlist-main">
              <span class="bd-nlist-title">${esc(n.title)}</span>
              <span class="bd-nlist-author muted text-xs">${esc(n.author)}</span>
            </div>
            <div class="bd-nlist-right">
              <span class="mono text-xs bd-nlist-pct">${n.affinity}%</span>
              ${shelfBadgeHtml(n)}
            </div>
          </button>
        `).join("")}
      </div>
    `;
    list.querySelectorAll(".bd-nlist-item").forEach(btn => {
      btn.addEventListener("click", () => fetchNeighbors(btn.dataset.id));
    });
  }

  /* =========================================================================
     COLLAPSIBLE "CÓMO FUNCIONA" + CORRELATION MATRIX
     ========================================================================= */
  function bindHowPanel() {
    $("#bd-toggle-how")?.addEventListener("click", () => {
      state.howOpen = !state.howOpen;
      $("#bd-how-panel")?.classList.toggle("hidden", !state.howOpen);
      $("#bd-toggle-how")?.setAttribute("aria-expanded", String(state.howOpen));
      if (state.howOpen) {
        if (state.metaLoaded && state.metaSig === scopeParams().toString() && state.correlations) {
          renderHowDimensions();
          renderCorrelationChart();
        } else {
          fetchMeta();
        }
      }
    });
  }

  function renderHowDimensions() {
    const el = $("#bd-how-dims");
    if (!el || !state.dimensions.length) return;
    el.innerHTML = state.dimensions.map(d => `
      <div class="bd-how-dim-row">
        <div class="bd-how-dim-name">${esc(d.name)}</div>
        <div class="bd-how-dim-poles text-xs muted">
          <span>${esc(d.low)}</span>
          <span class="mono">−4 ↔ +4</span>
          <span>${esc(d.high)}</span>
        </div>
      </div>
    `).join("");
  }

  async function renderCorrelationChart() {
    const dom = $("#bd-corr-chart");
    const corr = state.correlations;
    if (!dom || !corr || !corr.matrix) return;
    if (!window.echarts && window.ensureChartLibs) {
      await window.ensureChartLibs("echarts");
    }
    if (!window.echarts) return;

    const sampleEl = $("#bd-corr-sample");
    if (sampleEl) sampleEl.textContent = `n = ${corr.sample_size || 0}`;

    const t = themeTokens();
    if (!state.corrChart) {
      state.corrChart = window.echarts.init(dom);
    }

    const labels = state.dimensions.map(d => d.name.split(" ")[0]);
    const fullNames = state.dimensions.map(d => d.name);
    const k = corr.matrix.length;
    const heatData = [];
    for (let i = 0; i < k; i++) {
      for (let j = 0; j < k; j++) {
        heatData.push([j, k - 1 - i, corr.matrix[i][j]]);
      }
    }

    state.corrChart.setOption({
      backgroundColor: "transparent",
      tooltip: {
        position: "top",
        backgroundColor: t.bgCard,
        borderColor: t.borderStrong,
        borderWidth: 1,
        textStyle: { color: t.text, fontSize: 12 },
        formatter: p => {
          const j = p.value[0];
          const i = k - 1 - p.value[1];
          const r = p.value[2];
          return `<b>${esc(fullNames[i])}</b> × <b>${esc(fullNames[j])}</b><br/>Correlación Pearson: <span style="font-family:monospace">${r > 0 ? "+" : ""}${Number(r).toFixed(2)}</span>`;
        },
      },
      grid: { top: 10, right: 12, bottom: 58, left: 86 },
      xAxis: {
        type: "category",
        data: labels,
        axisLabel: { color: t.muted, fontSize: 10, rotate: 40 },
        axisLine: { lineStyle: { color: t.border } },
        splitArea: { show: false },
      },
      yAxis: {
        type: "category",
        data: [...labels].reverse(),
        axisLabel: { color: t.muted, fontSize: 10 },
        axisLine: { lineStyle: { color: t.border } },
        splitArea: { show: false },
      },
      visualMap: {
        min: -1,
        max: 1,
        show: false,
        inRange: {
          color: t.isPaper
            ? ["#3e6b89", "#eceef2", "#117885"]
            : ["#4f81a4", "#181b20", "#26a6b5"],
        },
      },
      series: [{
        type: "heatmap",
        data: heatData,
        label: { show: false },
        itemStyle: { borderColor: t.bgCard, borderWidth: 1 },
      }],
    }, true);
    setTimeout(() => state.corrChart?.resize(), 30);

    const insEl = $("#bd-corr-insights");
    if (insEl) {
      const pos = (corr.top_positive || []).map(p => `<span class="bd-reason-chip">${esc(p.a)} + ${esc(p.b)} <span class="mono">+${p.r.toFixed(2)}</span></span>`).join("");
      const neg = (corr.top_negative || []).map(p => `<span class="bd-reason-chip">${esc(p.a)} vs ${esc(p.b)} <span class="mono">${p.r.toFixed(2)}</span></span>`).join("");
      insEl.innerHTML = (pos || neg)
        ? `<div class="bd-reasons-row mt-8">${pos}${neg}</div>`
        : "";
    }
  }

  /* =========================================================================
     DEEP LINKS & THEME SYNC
     ========================================================================= */
  function openNeighbors(bookId) {
    state.focalId = bookId || "";
    if (!$("#view-discover").classList.contains("active")) ctx.switchToDiscover();
    window.scrollTo(0, 0);
    setDiscoverMode("neighbors");

  }

  function addSeedAndOpen(book) {
    if (!$("#view-discover").classList.contains("active")) ctx.switchToDiscover();
    window.scrollTo(0, 0);
    addSeed(book, { switchMode: true });
  }

  function onThemeChange() {
    if (state.graphChart && state.graphData) renderNeighborsGraph(state.graphData);
    if (state.corrChart && state.howOpen) renderCorrelationChart();
  }

  return {
    init,
    setDiscoverMode,
    refreshIfActive,
    openNeighbors,
    addSeedAndOpen,
    addCatalogBookToTbr,
    onThemeChange,
  };
})();
