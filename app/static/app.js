/* Librotheca — Frontend SPA */

(function () {
  const state = {
    books: [],
    analytics: null,
    meta: null,
    taxonomy: { genres: [], non_fiction_genres: [] },
    readingGoals: {},
    activeView: "library",
    viewMode: "grid",
    analyticsRendered: false,
    analyticsRenderTimer: null,
    pendingScrollTarget: null,
    pendingScrollInstant: false,
    lastAnalyticsCompact: false,
    quotesOffset: 0,
    quotesTotal: 0,
    quotesColor: "",
    serendipityQuote: null,
    activeBook: null,
    detailFilterColor: "",
    detailOnlyNotes: false,
    detailSearch: "",
    editingHighlightId: null,
    grReviewsCache: {},
    coverVersions: {},
    coverTriedUrls: {},
    coversPollTimer: null,
    suppressHashSync: false,
    auth: {
      read_only: false,
      strict_read_only: false,
      can_read: true,
      can_write: true,
      role: "local",
      authenticated: false,
      requires_login: false,
      admin_login_available: false,
      viewer_login_required: false,
    },
  };

  function getHcUsername() {
    return (state.meta && state.meta.ratings_stats && state.meta.ratings_stats.hc_username) || "";
  }

  function getGenreOptions() {
    if (Array.isArray(state.taxonomy?.genres) && state.taxonomy.genres.length) {
      return state.taxonomy.genres;
    }
    return [
      "Ciencia Ficción", "Fantasía", "Terror y Horror Cósmico", "Thriller, Misterio y Policiaca",
      "Ficción Literaria y Contemporánea", "Clásicos y Literatura Universal", "Relatos y Cuentos",
      "Filosofía", "Psicología y Ciencia Cognitiva", "Ciencia y Divulgación",
      "Política, Economía y Sociedad", "Historia y Memorias",
    ];
  }

  function canWrite() {
    return !!state.auth?.can_write;
  }

  async function fetchAuthStatus() {
    try {
      const r = await fetch("/api/auth/status");
      if (r.ok) {
        state.auth = await r.json();
      }
    } catch (_) {}
    applyAuthUI();
    return state.auth;
  }

  function applyAuthUI() {
    const a = state.auth || {};
    document.body.classList.toggle("is-readonly", !a.can_write);

    const gate = $("#auth-gate");
    if (gate) {
      const showGate = !!a.requires_login;
      gate.classList.toggle("hidden", !showGate);
      if (showGate) {
        const inp = $("#auth-gate-password");
        if (inp) setTimeout(() => inp.focus(), 40);
      }
    }

    $("#manage-users").classList.toggle("hidden", !a.can_manage_users);
    document.querySelectorAll(".account-login").forEach(input => input.classList.toggle("hidden", !a.accounts_enabled));
    const badge = $("#readonly-badge");
    const authBtn = $("#btn-auth-action");
    const authLbl = $("#btn-auth-label");

    if (authBtn && authLbl && badge) {
      if (a.authenticated) {
        badge.classList.add("hidden");
        authBtn.classList.remove("hidden");
        authBtn.classList.toggle("btn-auth-active", a.role === "admin");
        authLbl.textContent = a.role === "admin" ? "Salir (Admin)" : "Salir";
        authBtn.title = a.role === "admin" ? "Cerrar sesión de administrador" : "Cerrar sesión";
      } else if (a.admin_login_available) {
        badge.classList.add("hidden");
        authBtn.classList.remove("hidden");
        authBtn.classList.remove("btn-auth-active");
        authLbl.textContent = "Entrar";
        authBtn.title = "Iniciar sesión";
      } else if (a.read_only) {
        authBtn.classList.add("hidden");
        badge.classList.remove("hidden");
      } else {
        authBtn.classList.add("hidden");
        badge.classList.add("hidden");
      }
    }
    updateMobileMoreVisibility();
  }

  function closeMobileMenu() {
    const menu = $("#topbar-secondary");
    const btn = $("#btn-mobile-more");
    if (menu) menu.classList.remove("is-open");
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  function updateMobileMoreVisibility() {
    const moreBtn = $("#btn-mobile-more");
    const menu = $("#topbar-secondary");
    if (!moreBtn || !menu) return;
    const writable = canWrite();
    const hasVisibleItem =
      writable ||
      !$("#readonly-badge")?.classList.contains("hidden") ||
      !$("#btn-auth-action")?.classList.contains("hidden");
    moreBtn.classList.toggle("hidden", !hasVisibleItem);
    if (!hasVisibleItem) closeMobileMenu();
  }

  function syncThemeColorMeta(theme) {
    const meta = $("#meta-theme-color");
    if (!meta) return;
    meta.setAttribute("content", (theme === "paper" || theme === "light") ? "#f1eee8" : "#171b1a");
  }

  function openAuthModal() {
    const m = $("#auth-modal");
    if (!m) return;
    $("#auth-modal-error")?.classList.add("hidden");
    const inp = $("#auth-modal-password");
    if (inp) inp.value = "";
    m.classList.remove("hidden");
    m.setAttribute("aria-hidden", "false");
    if (inp) setTimeout(() => inp.focus(), 40);
  }

  function closeAuthModal() {
    const m = $("#auth-modal");
    if (!m) return;
    m.classList.add("hidden");
    m.setAttribute("aria-hidden", "true");
  }

  async function submitAuthPassword(password, errEl, onSuccess) {
    if (errEl) {
      errEl.classList.add("hidden");
      errEl.textContent = "";
    }
    try {
      const r = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password, username: errEl.closest("form").elements.username.value.trim() }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {
        if (errEl) {
          errEl.textContent = j.error || "Contraseña incorrecta";
          errEl.classList.remove("hidden");
        }
        return false;
      }
      if (j.user) { location.reload(); return true; }
      state.auth = j;
      applyAuthUI();
      if (onSuccess) await onSuccess(j);
      return true;
    } catch (_) {
      if (errEl) {
        errEl.textContent = "Error de conexión con el servidor";
        errEl.classList.remove("hidden");
      }
      return false;
    }
  }

  async function logoutAuth() {
    try {
      const r = await fetch("/api/auth/logout", { method: "POST" });
      if (r.ok) {
        location.reload();
        return;
      }
    } catch (_) {}
    applyAuthUI();
    closeBookModal();
    $("#hc-modal")?.classList.add("hidden");
    $("#pipe-modal")?.classList.add("hidden");
    if (state.auth.requires_login) {
      state.books = [];
      state.analytics = null;
      $("#library-grid").innerHTML = "";
      $("#brand-sub").textContent = "Acceso protegido";
      showToast("Sesión cerrada");
    } else {
      await reloadLibrary();
      showToast("Sesión cerrada (modo solo lectura)");
    }
  }

  function buildCoverSrc(coverPath, bookId) {
    if (!coverPath) return "";
    const base = "/" + coverPath.split("/").map(encodeURIComponent).join("/");
    const ver = bookId ? state.coverVersions[bookId] : 0;
    return ver ? `${base}?v=${ver}` : base;
  }

  function buildCoverImgHtml(book, { lazy = false } = {}) {
    const coverSrc = buildCoverSrc(book.cover_path, book.id);
    if (!book.cover_path) {
      return `<div class="cover-fallback"><div class="cover-fallback-title">${esc(book.title)}</div><div class="cover-fallback-author">${esc(book.author)}</div></div>`;
    }
    const lazyAttr = lazy ? ' loading="lazy"' : "";
    return `<img src="${esc(coverSrc)}" alt="${esc(book.title)}" data-cover-fallback="1" data-author="${esc(book.author || "")}"${lazyAttr} />`;
  }

  function replaceBrokenCoverImg(img) {
    if (!img || !img.parentNode) return;
    const wrap = document.createElement("div");
    wrap.className = "cover-fallback";
    const titleEl = document.createElement("div");
    titleEl.className = "cover-fallback-title";
    titleEl.textContent = img.getAttribute("alt") || "";
    wrap.appendChild(titleEl);
    const author = img.getAttribute("data-author") || "";
    if (author) {
      const authorEl = document.createElement("div");
      authorEl.className = "cover-fallback-author";
      authorEl.textContent = author;
      wrap.appendChild(authorEl);
    }
    img.replaceWith(wrap);
  }

  function bumpCoverVersion(bookId) {
    if (!bookId) return;
    state.coverVersions[bookId] = (state.coverVersions[bookId] || 0) + 1;
  }

  function updateSingleBookCoverInUI(bookId, newCoverPath, updatedBook) {
    bumpCoverVersion(bookId);

    const idx = state.books.findIndex(item => item.id === bookId);
    let targetBook = null;
    if (idx !== -1) {
      state.books[idx] = {
        ...state.books[idx],
        ...(updatedBook || {}),
        cover_path: newCoverPath,
        cover_missing: false,
      };
      targetBook = state.books[idx];
    }
    if (state.activeBook && state.activeBook.id === bookId) {
      state.activeBook = {
        ...state.activeBook,
        ...(updatedBook || {}),
        cover_path: newCoverPath,
        cover_missing: false,
        highlights: state.activeBook.highlights,
        progress_updates: state.activeBook.progress_updates,
      };
      targetBook = state.activeBook;
    }

    updateMissingCoversBadge();

    if (!targetBook) return;

    // Update ONLY the open book modal's cover
    const detailCover = $("#modal-body .detail-cover");
    if (detailCover && state.activeBook && state.activeBook.id === bookId) {
      detailCover.innerHTML = buildCoverImgHtml(targetBook);
    }

    // Update ONLY this single book's card in the library grid without touching any other cover
    const card = $$("#library-grid .book-card").find(el => el.dataset.book === bookId);
    if (card) {
      if ($("#chk-no-cover")?.checked) {
        card.remove();
        const remaining = $$("#library-grid .book-card").length;
        $("#lib-count").textContent = `${remaining} libro${remaining === 1 ? "" : "s"}`;
      } else {
        const wrap = card.querySelector(".cover-wrap");
        if (wrap) wrap.innerHTML = buildCoverImgHtml(targetBook, { lazy: true });
      }
    }
  }

  const $ = sel => document.querySelector(sel);
  const $$ = sel => Array.from(document.querySelectorAll(sel));

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function showToast(msg) {
    const t = $("#toast");
    t.textContent = msg;
    t.classList.remove("hidden");
    clearTimeout(t._timer);
    t._timer = setTimeout(() => t.classList.add("hidden"), 2800);
  }

  function formatHours(sec) {
    if (!sec || sec < 60) return "—";
    const h = sec / 3600;
    return h >= 1 ? `${h.toFixed(1)} h` : `${Math.round(sec / 60)} min`;
  }

  function formatRating(b) {
    if (!b.my_rating && !b.decimal_rating) return "—";
    const dec = b.decimal_rating;
    if (dec && b.my_rating && dec !== b.my_rating) return `${dec} (GR ${b.my_rating})`;
    return `${dec || b.my_rating}`;
  }

  function formatShortRating(b) {
    const v = b.decimal_rating || b.my_rating;
    return v ? `${v} / 5` : "";
  }

  const STAR_PATH_D = "M7 1.25L8.68 4.86L12.64 5.34L9.71 8.05L10.48 11.98L7 10.02L3.52 11.98L4.29 8.05L1.36 5.34L5.32 4.86Z";
  const FIVE_STARS_SVG = `<svg viewBox="0 0 78 14" fill="currentColor" aria-hidden="true">`
    + `<path d="${STAR_PATH_D}"/>`
    + `<path d="${STAR_PATH_D}" transform="translate(16 0)"/>`
    + `<path d="${STAR_PATH_D}" transform="translate(32 0)"/>`
    + `<path d="${STAR_PATH_D}" transform="translate(48 0)"/>`
    + `<path d="${STAR_PATH_D}" transform="translate(64 0)"/>`
    + `</svg>`;

  const ICO_SIG_QUOTE = `<svg class="sig-ico" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 2.5h7v9.25L7 9.5l-3.5 2.25V2.5Z"/></svg>`;
  const ICO_SIG_NOTE = `<svg class="sig-ico" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.75 2.25 11.75 4.25 5 11H3V9L9.75 2.25Z"/></svg>`;
  const ICO_SIG_REVIEW = `<svg class="sig-ico" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3.75h8M3 7h8M3 10.25h5.25"/></svg>`;

  function calcStarsFillPct(rating) {
    const v = Math.max(0, Math.min(5, Number(rating) || 0));
    if (v <= 0) return 0;
    if (v >= 5) return 100;
    const whole = Math.floor(v);
    const frac = v - whole;
    const px = frac === 0
      ? Math.max(0, whole * 16 - 1.5)
      : (whole * 16 + 1.36 + frac * 11.28);
    return Math.max(0, Math.min(100, (px / 78) * 100));
  }

  function buildRatingStarsHtml(rating, { size = "md", community = false, title = "", showValue = false, valueText = "" } = {}) {
    const num = Number(rating);
    if (!Number.isFinite(num) || num <= 0) return "";
    const pct = calcStarsFillPct(num).toFixed(2);
    const formatted = valueText || (Number.isInteger(num) ? `${num}` : `${+num.toFixed(2)}`);
    const defaultTitle = community ? `Media comunidad: ${formatted} / 5` : `Tu nota: ${formatted} / 5`;
    const tooltip = title || defaultTitle;
    const isPerfect = !community && num >= 4.95;
    return `
      <span class="rating-stars rating-stars-${size}${community ? " is-community" : ""}${isPerfect ? " is-perfect" : ""}" role="img" aria-label="${esc(tooltip)}" title="${esc(tooltip)}">
        <span class="rating-stars-meter" aria-hidden="true">
          <span class="rating-stars-track">${FIVE_STARS_SVG}</span>
          <span class="rating-stars-fill" style="width:${pct}%">${FIVE_STARS_SVG}</span>
        </span>
        ${showValue ? `<span class="rating-stars-num">${esc(formatted)}</span>` : ""}
      </span>
    `;
  }

  function buildDeltaVisualHtml(delta) {
    if (delta == null || !Number.isFinite(Number(delta))) return "—";
    const d = Number(delta);
    const isPos = d >= 0;
    const magPct = Math.min(50, (Math.abs(d) / 1.5) * 50);
    const barStyle = isPos
      ? `left:50%;width:${magPct.toFixed(1)}%`
      : `left:${(50 - magPct).toFixed(1)}%;width:${magPct.toFixed(1)}%`;
    return `
      <span class="delta-viz" title="Diferencia respecto a la media externa: ${isPos ? "+" : ""}${d.toFixed(2)}">
        <span class="delta-bar-track" aria-hidden="true">
          <span class="delta-bar-zero"></span>
          <span class="delta-bar-fill ${isPos ? "is-pos" : "is-neg"}" style="${barStyle}"></span>
        </span>
        <span class="${isPos ? "delta-pos" : "delta-neg"}">${isPos ? "+" : ""}${d.toFixed(2)}</span>
      </span>
    `;
  }

  function buildGoalRingSvg(readCount, goalTarget, expectedPct) {
    const r = 22;
    const c = 2 * Math.PI * r;
    const pct = goalTarget > 0 ? Math.min(100, Math.round((readCount / goalTarget) * 100)) : 0;
    const offset = c * (1 - pct / 100);
    const done = goalTarget > 0 && readCount >= goalTarget;
    let paceDot = "";
    if (!done && expectedPct > 0 && expectedPct < 100) {
      const rad = (expectedPct / 100) * 2 * Math.PI - Math.PI / 2;
      const cx = (28 + r * Math.cos(rad)).toFixed(2);
      const cy = (28 + r * Math.sin(rad)).toFixed(2);
      paceDot = `<circle class="goal-ring-pace" cx="${cx}" cy="${cy}" r="2.6" />`;
    }
    return `
      <svg class="goal-ring-svg${done ? " is-done" : ""}" viewBox="0 0 56 56" aria-hidden="true">
        <circle class="goal-ring-track" cx="28" cy="28" r="${r}" />
        <circle class="goal-ring-fill" cx="28" cy="28" r="${r}"
          stroke-dasharray="${c.toFixed(2)}"
          stroke-dashoffset="${offset.toFixed(2)}"
          transform="rotate(-90 28 28)" />
        ${paceDot}
        <text class="goal-ring-pct" x="28" y="31.5" text-anchor="middle">${pct}%</text>
      </svg>
    `;
  }

  function getCommunityRating(b) {
    return b.average_rating || b.consensus_rating || b.hc_rating || null;
  }

  function getEffectiveDelta(b) {
    if (b.rating_delta != null) return b.rating_delta;
    const ext = getCommunityRating(b);
    const mine = b.decimal_rating || b.my_rating || null;
    if (mine && ext) return +(mine - ext).toFixed(2);
    return null;
  }

  function shelfLabel(s) {
    return {
      read: "Leído",
      "currently-reading": "Leyendo",
      "to-read": "Por leer",
      forgotten: "Abandonado",
    }[s] || s || "—";
  }

  function colorLabel(c) {
    return { yellow: "Amarillo", green: "Verde", blue: "Azul", red: "Rojo", pink: "Rosa", none: "Sin color" }[c] || "Amarillo";
  }

  function hlColorClass(c) {
    return ["yellow", "green", "blue", "red", "pink"].includes(c) ? `hl-color-${c}` : "hl-color-yellow";
  }

  function sourceLabel(s) {
    return { kobo: "Kobo", gpb: "Play Libros", manual: "Manual (físico)" }[s] || s;
  }

  async function apiGet(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  function buildCurrentHash() {
    if (state.activeBook && !$("#book-modal")?.classList.contains("hidden")) {
      return `#book/${encodeURIComponent(state.activeBook.id)}`;
    }
    if (state.activeView === "quotes") {
      const p = new URLSearchParams();
      const tag = $("#q-tag")?.value || "";
      const q = ($("#q-search")?.value || "").trim();
      if (tag) p.set("tag", tag);
      if (q) p.set("q", q);
      const qs = p.toString();
      return qs ? `#quotes?${qs}` : "#quotes";
    }
    return `#${state.activeView || "library"}`;
  }

  function syncUrlHash(replace = false) {
    if (state.suppressHashSync) return;
    const target = buildCurrentHash();
    if (window.location.hash === target) return;
    try {
      if (replace) history.replaceState(null, "", target);
      else history.pushState(null, "", target);
    } catch (_) {
      window.location.hash = target;
    }
  }

  function resolveAnchorRoute(rawPart, validViews) {
    if (!rawPart) return null;
    let anchorId = rawPart;
    try { anchorId = decodeURIComponent(rawPart); } catch (_) {}
    const targetEl = document.getElementById(anchorId);
    const viewEl = targetEl?.closest(".view");
    if (!targetEl || !viewEl?.id?.startsWith("view-")) return null;
    const viewName = viewEl.id.slice(5);
    if (!validViews.has(viewName)) return null;
    return { view: viewName, targetEl };
  }

  function scrollToElement(el, { instant = false } = {}) {
    if (!el) return;
    requestAnimationFrame(() => {
      if (instant) {
        try {
          el.scrollIntoView({ behavior: "instant", block: "start" });
          return;
        } catch (_) {}
      }
      el.scrollIntoView({ block: "start" });
    });
  }

  async function applyRouteFromHash() {
    const raw = (window.location.hash || "").replace(/^#/, "");
    if (!raw) {
      if (state.activeBook) closeBookModal({ skipHash: true });
      return;
    }
    state.suppressHashSync = true;
    try {
      if (raw.startsWith("book/")) {
        const bookId = decodeURIComponent(raw.slice(5));
        if (bookId && (!state.activeBook || state.activeBook.id !== bookId)) {
          await openBookDetail(bookId, { skipHash: true });
        }
        return;
      }
      if (state.activeBook) closeBookModal({ skipHash: true });
      const [viewPart, queryPart] = raw.split("?", 2);
      const validViews = new Set(["library", "discover", "quotes", "analytics"]);
      let view = validViews.has(viewPart) ? viewPart : "library";
      let scrollTarget = null;
      if (!validViews.has(viewPart)) {
        const resolved = resolveAnchorRoute(viewPart, validViews);
        if (resolved) {
          view = resolved.view;
          scrollTarget = resolved.targetEl;
        }
      }
      if (view === "quotes" && queryPart) {
        const p = new URLSearchParams(queryPart);
        if (p.has("tag") && $("#q-tag")) $("#q-tag").value = p.get("tag") || "";
        if (p.has("q") && $("#q-search")) $("#q-search").value = p.get("q") || "";
        state.quotesOffset = 0;
      }
      const changedView = state.activeView !== view;
      switchView(view, { skipHash: true, scrollTarget, instantScroll: changedView });
      if (view === "quotes" && queryPart) {
        await loadQuotes(true);
        if (scrollTarget) scrollToElement(scrollTarget, { instant: changedView });
      }
    } finally {
      state.suppressHashSync = false;
    }
  }

  function navigateToQuotesByTag(tag) {
    if (!tag) return;
    if (state.activeBook) closeBookModal({ skipHash: true });
    const sel = $("#q-tag");
    if (sel) {
      if (!Array.from(sel.options).some(o => o.value === tag)) {
        const opt = document.createElement("option");
        opt.value = tag;
        opt.textContent = tag;
        sel.appendChild(opt);
      }
      sel.value = tag;
    }
    state.quotesOffset = 0;
    switchView("quotes", { skipHash: true });
    loadQuotes(true);
    syncUrlHash(false);
  }

  async function init() {
    bindEvents();
    const savedTheme = localStorage.getItem("milibroteca_theme");
    const resolvedTheme = (savedTheme === "paper" || savedTheme === "light") ? "paper" : "ink";
    document.documentElement.setAttribute("data-theme", resolvedTheme);
    syncThemeColorMeta(resolvedTheme);

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }

    if (window.MiLibrotecaFeatures) {
      window.MiLibrotecaFeatures.init({
        getBooks: () => state.books,
        getAnalytics: () => state.analytics,
        getMeta: () => state.meta,
        getHcUsername,
        openBook: openBookDetail,
        reloadLibrary,
        showToast,
        buildCoverSrc,
        canWrite,
        navigateToQuotesByTag,
      });
    }

    await fetchAuthStatus();
    if (!state.auth.requires_login) {
      await reloadLibrary();
      loadSerendipityQuote();
      if (window.location.hash) {
        await applyRouteFromHash();
      }
    } else {
      $("#brand-sub").textContent = "Acceso protegido";
    }
  }

  async function reloadLibrary() {
    const data = await apiGet("/api/library");
    state.books = data.books || [];
    state.analytics = data.analytics || {};
    state.meta = data.meta || {};
    state.taxonomy = data.taxonomy || { genres: [], non_fiction_genres: [] };
    state.readingGoals = data.reading_goals || {};
    clearTimeout(state.analyticsRenderTimer);
    state.analyticsRenderTimer = null;
    state.analyticsRendered = false;

    const readBooks = state.books.filter(b => b.shelf === "read");

    $("#brand-sub").textContent = `${readBooks.length} leídos`;

    const hcUser = getHcUsername();
    const hcTitle = $("#hc-modal-title");
    if (hcTitle) hcTitle.textContent = hcUser ? `Sincronización Goodreads y Hardcover (@${hcUser})` : "Sincronización Goodreads y Hardcover";
    const hcCol = $("#hc-col-user");
    if (hcCol) hcCol.textContent = hcUser ? `Hardcover @${hcUser}` : "Hardcover";

    populateFilters();
    updateMissingCoversBadge();
    renderKPIs();
    renderReadingNowStrip();
    renderLibrary();
    if (state.activeView === "discover") {
      window.MiLibrotecaFeatures?.renderDiscoverView();
    }
  }

  function updateMissingCoversBadge() {
    const missing = state.books.filter(b => b.cover_missing || !b.cover_path).length;
    const badge = $("#missing-covers-count");
    const btn = $("#btn-refresh-covers");
    if (!badge || !btn) return;
    if (missing > 0) {
      badge.textContent = String(missing);
      badge.classList.remove("hidden");
      btn.classList.add("has-active");
    } else {
      badge.classList.add("hidden");
      btn.classList.remove("has-active");
    }
  }

  async function pollCoversStatus() {
    try {
      const st = await apiGet("/api/covers/status");
      const btn = $("#btn-refresh-covers");
      const lbl = $("#btn-refresh-covers-label");
      const ico = $("#ico-refresh-covers");
      if (st.running) {
        if (btn) btn.disabled = true;
        if (ico) ico.classList.add("is-spinning");
        if (lbl) lbl.textContent = `Portadas ${st.processed}/${st.total}…`;
        clearTimeout(state.coversPollTimer);
        state.coversPollTimer = setTimeout(pollCoversStatus, 1200);
      } else {
        clearTimeout(state.coversPollTimer);
        state.coversPollTimer = null;
        if (btn) btn.disabled = false;
        if (ico) ico.classList.remove("is-spinning");
        if (lbl) lbl.textContent = "Portadas";
        const updatedIds = Array.isArray(st.updated_ids) && st.updated_ids.length
          ? st.updated_ids
          : (st.recent || []).filter(item => item.ok && item.id).map(item => item.id);
        updatedIds.forEach(bumpCoverVersion);
        if (st.updated > 0) {
          await reloadLibrary();
          if (state.activeBook && updatedIds.includes(state.activeBook.id)) {
            await openBookDetail(state.activeBook.id);
          }
        }
        if (st.total > 0) {
          const msg = st.failed > 0
            ? `Portadas actualizadas: ${st.updated} de ${st.total} (${st.failed} sin resultados)`
            : `Portadas actualizadas: ${st.updated} de ${st.total}`;
          showToast(msg);
        }
      }
    } catch (_) {
      clearTimeout(state.coversPollTimer);
      state.coversPollTimer = null;
      const btn = $("#btn-refresh-covers");
      const lbl = $("#btn-refresh-covers-label");
      const ico = $("#ico-refresh-covers");
      if (btn) btn.disabled = false;
      if (ico) ico.classList.remove("is-spinning");
      if (lbl) lbl.textContent = "Actualizar portadas";
    }
  }

  async function startBatchCoverRefresh() {
    const btn = $("#btn-refresh-covers");
    const lbl = $("#btn-refresh-covers-label");
    const ico = $("#ico-refresh-covers");
    if (btn) btn.disabled = true;
    if (ico) ico.classList.add("is-spinning");
    if (lbl) lbl.textContent = "Buscando…";
    try {
      const res = await fetch("/api/covers/refresh-missing", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const j = await res.json();
      if (res.status === 202 || j.running) {
        showToast(`Buscando portadas automáticamente para ${j.total} libros…`);
        pollCoversStatus();
      } else {
        if (btn) btn.disabled = false;
        if (ico) ico.classList.remove("is-spinning");
        if (lbl) lbl.textContent = "Portadas";
        showToast(j.message || "Todos los libros ya tienen portada");
      }
    } catch (_) {
      if (btn) btn.disabled = false;
      if (ico) ico.classList.remove("is-spinning");
      if (lbl) lbl.textContent = "Actualizar portadas";
      showToast("Error al iniciar la actualización de portadas");
    }
  }

  function populateFilters() {
    const genres = Array.from(new Set(state.books.map(b => b.primary_genre).filter(Boolean))).sort();
    const years = Array.from(new Set(state.books.map(b => b.date_read ? b.date_read.slice(0, 4) : null).filter(y => y && /^\d{4}$/.test(y)))).sort().reverse();
    const shelves = Array.from(new Set(state.books.flatMap(b => b.custom_shelves || []))).sort();

    fillSelect("#f-genre", genres, "Todas las temáticas");
    fillSelect("#q-genre", genres, "Todas las temáticas");
    fillSelect("#f-year", years, "Cualquier año");
    fillSelect("#q-year", years, "Cualquier año");
    fillSelect("#f-custom-shelf", shelves, "Etiqueta Goodreads");
    fillSelect("#q-tag", state.analytics?.concept_tags || [], "Etiqueta #concepto");
  }

  function fillSelect(sel, values, placeholder) {
    const el = $(sel);
    if (!el) return;
    const prev = el.value;
    el.innerHTML = `<option value="">${esc(placeholder)}</option>` + values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    if (values.includes(prev)) el.value = prev;
  }

  function renderKPIs() {
    const read = state.books.filter(b => b.shelf === "read");
    const toRead = state.books.filter(b => b.shelf === "to-read");
    const readingNow = state.books.filter(b => b.shelf === "currently-reading");
    const rated = read.filter(b => b.decimal_rating || b.my_rating);
    const avgRatingNum = rated.length
      ? rated.reduce((a, b) => a + (b.decimal_rating || b.my_rating), 0) / rated.length
      : 0;
    const avgRating = rated.length ? avgRatingNum.toFixed(2) : "—";
    const totalPages = read.reduce((a, b) => a + (b.pages || 0), 0);
    const avgPages = read.length ? Math.round(totalPages / read.length) : 0;
    const totalHours = state.books.reduce((a, b) => a + (b.reading_seconds || 0), 0) / 3600;
    const totalHl = state.books.reduce((a, b) => a + (b.highlight_count || 0), 0);
    const totalNotes = state.books.reduce((a, b) => a + (b.note_count || 0), 0);
    const booksWithHl = state.books.filter(b => b.highlight_count > 0).length;
    const reviewed = read.filter(b => (b.my_review || "").trim()).length;

    const now = new Date();
    const curYearNum = now.getFullYear();
    const curYr = String(curYearNum);
    const readThisYear = read.filter(b => (b.date_read || "").startsWith(curYr)).length;

    // 1. Yearly reading pace mini-bars (last 6 years)
    const yearKeys = Array.from({ length: 6 }, (_, i) => String(curYearNum - 5 + i));
    const yearMap = Object.fromEntries(yearKeys.map(y => [y, 0]));
    read.forEach(b => {
      const yr = (b.date_read || "").slice(0, 4);
      if (yr in yearMap) yearMap[yr] += 1;
    });
    const maxYearVal = Math.max(...Object.values(yearMap), 1);
    const yearlyBarsHtml = `
      <div class="kpi-bars kpi-bars-6" aria-hidden="true">
        ${yearKeys.map(yr => {
          const val = yearMap[yr];
          const hPct = val > 0 ? Math.max(14, Math.round((val / maxYearVal) * 100)) : 6;
          const isCur = yr === curYr;
          return `
            <div class="kpi-bar-col" title="${yr}: ${val} libro${val === 1 ? "" : "s"}">
              <div class="kpi-bar-well">
                <span class="kpi-bar-fill${isCur ? " is-accent" : ""}${val === 0 ? " is-empty" : ""}" style="height:${hPct}%"></span>
              </div>
              <span class="kpi-bar-lbl">${yr.slice(2)}</span>
            </div>
          `;
        }).join("")}
      </div>
    `;

    // 2. Book length profile (4 buckets) + fiction/non-fiction split
    const pageBuckets = [
      { label: "<200", title: "Cortos (< 200 págs.)", count: 0 },
      { label: "200+", title: "Medios (200–349 págs.)", count: 0 },
      { label: "350+", title: "Largos (350–499 págs.)", count: 0 },
      { label: "500+", title: "Extensos (500+ págs.)", count: 0 },
    ];
    let fictionCount = 0;
    let nonFictionCount = 0;
    read.forEach(b => {
      const p = b.pages || 0;
      if (p > 0) {
        if (p < 200) pageBuckets[0].count++;
        else if (p < 350) pageBuckets[1].count++;
        else if (p < 500) pageBuckets[2].count++;
        else pageBuckets[3].count++;
      }
      if (b.is_fiction === 0) nonFictionCount++;
      else fictionCount++;
    });
    const maxBucket = Math.max(...pageBuckets.map(b => b.count), 1);
    const pagesHistHtml = `
      <div class="kpi-bars kpi-bars-4" aria-hidden="true">
        ${pageBuckets.map((bk, idx) => {
          const hPct = bk.count > 0 ? Math.max(14, Math.round((bk.count / maxBucket) * 100)) : 6;
          const isPeak = bk.count === maxBucket && bk.count > 0;
          return `
            <div class="kpi-bar-col" title="${bk.title}: ${bk.count} libros">
              <div class="kpi-bar-well">
                <span class="kpi-bar-fill kpi-bar-tone-${idx + 1}${isPeak ? " is-peak" : ""}${bk.count === 0 ? " is-empty" : ""}" style="height:${hPct}%"></span>
              </div>
              <span class="kpi-bar-lbl">${bk.label}</span>
            </div>
          `;
        }).join("")}
      </div>
    `;
    const ficPct = read.length ? Math.round((fictionCount / read.length) * 100) : 0;
    const pagesSub = read.length
      ? `Ficción ${ficPct} % · No ficción ${100 - ficPct} %`
      : `Media: ${avgPages} págs./libro`;

    // 3. Rating distribution (1★–5★) + fractional stars
    const ratingBins = [1, 2, 3, 4, 5].map(star => ({ star, count: 0 }));
    rated.forEach(b => {
      const r = b.decimal_rating || b.my_rating || 0;
      const idx = Math.min(5, Math.max(1, Math.round(r))) - 1;
      ratingBins[idx].count += 1;
    });
    const maxRatingBin = Math.max(...ratingBins.map(x => x.count), 1);
    const ratingHistHtml = `
      <div class="kpi-bars kpi-bars-5" aria-hidden="true">
        ${ratingBins.map(bin => {
          const hPct = bin.count > 0 ? Math.max(14, Math.round((bin.count / maxRatingBin) * 100)) : 6;
          const share = rated.length ? Math.round((bin.count / rated.length) * 100) : 0;
          const isHigh = bin.star >= 4 && bin.count > 0;
          return `
            <div class="kpi-bar-col" title="${bin.star}★: ${bin.count} libros (${share} %)">
              <div class="kpi-bar-well">
                <span class="kpi-bar-fill${isHigh ? " is-accent" : ""}${bin.count === 0 ? " is-empty" : ""}" style="height:${hPct}%"></span>
              </div>
              <span class="kpi-bar-lbl">${bin.star}★</span>
            </div>
          `;
        }).join("")}
      </div>
    `;
    const avgStarsHtml = rated.length
      ? buildRatingStarsHtml(avgRatingNum, {
          size: "lg",
          title: `Nota media personal: ${avgRating} / 5 (${rated.length} libros valorados)`,
          showValue: true,
          valueText: avgRating,
        })
      : `<div class="kpi-val">—</div>`;

    // 4. Highlights color spectrum bar
    const colorCounts = state.analytics?.colors?.counts || {};
    const paletteOrder = ["yellow", "green", "blue", "red", "pink"];
    const colorEntries = paletteOrder
      .map(c => ({ key: c, label: colorLabel(c), count: colorCounts[c] || 0 }))
      .filter(x => x.count > 0);
    const colorTotal = colorEntries.reduce((s, x) => s + x.count, 0);
    const notesPct = totalHl ? Math.round((totalNotes / totalHl) * 100) : 0;
    const hlColorBarHtml = colorTotal > 0 ? `
      <div class="kpi-spectrum-wrap">
        <div class="kpi-spectrum-bar" aria-hidden="true">
          ${colorEntries.map(e => {
            const rawPct = (e.count / colorTotal) * 100;
            const visualGrow = Math.max(4, rawPct);
            return `<span class="kpi-spectrum-seg seg-${e.key}" style="flex:${visualGrow.toFixed(2)} 1 0%" title="${esc(e.label)}: ${e.count.toLocaleString("es-ES")} (${Math.round(rawPct)} %)"></span>`;
          }).join("")}
        </div>
        <div class="kpi-spectrum-legend">
          ${colorEntries.slice(0, 4).map(e => {
            const pct = Math.max(1, Math.round((e.count / colorTotal) * 100));
            return `<span class="kpi-legend-item" title="${esc(e.label)}: ${e.count.toLocaleString("es-ES")}"><span class="dot dot-${e.key}"></span>${pct}%</span>`;
          }).join("")}
        </div>
      </div>
    ` : `<div class="kpi-viz-empty">Sin subrayados registrados</div>`;

    // 5. Kobo reading hours + circadian rhythm (12 x 2h bins)
    const hourTotals = state.analytics?.circadian?.hour_totals || [];
    const avgPph = state.analytics?.reading_speed?.avg_pages_per_hour || null;
    const measuredBooks = state.analytics?.reading_speed?.measured_books || 0;
    let circadianHtml = "";
    let koboSub = avgPph ? `${avgPph} págs./hora` : "Sin registros Kobo";
    const hasCircadian = Array.isArray(hourTotals) && hourTotals.length === 24 && hourTotals.some(v => v > 0);
    if (hasCircadian) {
      const bins12 = Array.from({ length: 12 }, (_, i) => ({
        start: i * 2,
        end: (i + 1) * 2,
        count: (hourTotals[i * 2] || 0) + (hourTotals[i * 2 + 1] || 0),
      }));
      const maxBin = Math.max(...bins12.map(b => b.count), 1);
      const peakBin = bins12.reduce((best, cur) => (cur.count > best.count ? cur : best), bins12[0]);
      const pad2 = n => String(n).padStart(2, "0");
      circadianHtml = `
        <div class="kpi-circadian-wrap" aria-hidden="true">
          <div class="kpi-circadian-bars">
            ${bins12.map(b => {
              const hPct = b.count > 0 ? Math.max(14, Math.round((b.count / maxBin) * 100)) : 7;
              const isPeak = b.count === maxBin && b.count > 0;
              return `<span class="kpi-circ-bar${isPeak ? " is-accent" : ""}${b.count === 0 ? " is-empty" : ""}" style="height:${hPct}%" title="${pad2(b.start)}:00–${pad2(b.end)}:00 · ${b.count} citas"></span>`;
            }).join("")}
          </div>
          <div class="kpi-circ-axis"><span>00h</span><span>12h</span><span>24h</span></div>
        </div>
      `;
      koboSub = `Pico ${pad2(peakBin.start)}–${pad2(peakBin.end)} h${measuredBooks ? ` · ${measuredBooks} libros` : ""}`;
    } else if (avgPph) {
      const speedPct = Math.min(100, Math.round((avgPph / 60) * 100));
      circadianHtml = `
        <div class="kpi-speed-meter" title="${avgPph} págs./hora">
          <div class="goal-bar"><div class="goal-bar-fill" style="width:${speedPct}%"></div></div>
          <div class="kpi-circ-axis"><span>Lento</span><span>Ritmo</span><span>Ágil</span></div>
        </div>
      `;
    }

    // 6. Annual reading goal with circular SVG progress ring
    const goalTarget = parseInt(state.readingGoals?.[curYr] || "0", 10) || 0;
    let goalCardHtml = "";
    if (goalTarget > 0) {
      const pct = Math.min(100, Math.round((readThisYear / goalTarget) * 100));
      const startOfYear = new Date(curYearNum, 0, 1);
      const dayOfYear = Math.max(1, Math.floor((now - startOfYear) / 86400000) + 1);
      const expected = (goalTarget * dayOfYear) / 365;
      const expectedPct = Math.min(100, (dayOfYear / 365) * 100);
      const diff = Math.round(readThisYear - expected);
      const paceText = readThisYear >= goalTarget
        ? "Objetivo cumplido"
        : (diff > 0 ? `+${diff} por delante del ritmo` : (diff < 0 ? `${Math.abs(diff)} por detrás del ritmo` : "Al día con el ritmo"));
      goalCardHtml = `
        <div class="kpi-item kpi-goal${canWrite() ? " is-clickable" : ""}" id="kpi-goal-card" ${canWrite() ? 'role="button" tabindex="0" title="Editar reto anual de lectura"' : ""}>
          <div class="kpi-head">
            <span class="kpi-label">Reto ${curYr}</span>
            ${canWrite() ? `<span class="kpi-chip">Editar</span>` : `<span class="kpi-chip">${pct} %</span>`}
          </div>
          <div class="kpi-goal-body">
            ${buildGoalRingSvg(readThisYear, goalTarget, expectedPct)}
            <div class="kpi-goal-stats">
              <div class="kpi-val">${readThisYear}<span class="kpi-goal-denom">/${goalTarget}</span></div>
              <div class="kpi-goal-pace${readThisYear >= goalTarget ? " is-pos" : ""}">${esc(paceText)}</div>
            </div>
          </div>
        </div>
      `;
    } else if (canWrite()) {
      goalCardHtml = `
        <div class="kpi-item kpi-goal is-clickable" id="kpi-goal-card" role="button" tabindex="0" title="Definir reto anual de lectura">
          <div class="kpi-head">
            <span class="kpi-label">Reto ${curYr}</span>
            <span class="kpi-chip">Fijar</span>
          </div>
          <div class="kpi-goal-body">
            <svg class="goal-ring-svg is-unset" viewBox="0 0 56 56" aria-hidden="true">
              <circle class="goal-ring-track is-dashed" cx="28" cy="28" r="22" />
              <path d="M28 21v14M21 28h14" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
            <div class="kpi-goal-stats">
              <div class="kpi-val">${readThisYear}</div>
              <div class="kpi-goal-pace">Definir meta anual →</div>
            </div>
          </div>
        </div>
      `;
    }

    const shelfSub = readingNow.length
      ? `${toRead.length} por leer · ${readingNow.length} en curso`
      : `${toRead.length} por leer`;

    $("#library-kpis").innerHTML = `
      <div class="kpi-item">
        <div class="kpi-head">
          <span class="kpi-label">Leídos</span>
          ${readThisYear > 0 ? `<span class="kpi-chip is-accent">+${readThisYear} en ${curYr}</span>` : ""}
        </div>
        <div class="kpi-val">${read.length}</div>
        <div class="kpi-viz">${yearlyBarsHtml}</div>
        <div class="kpi-sub">${esc(shelfSub)}</div>
      </div>

      <div class="kpi-item">
        <div class="kpi-head">
          <span class="kpi-label">Páginas</span>
          ${avgPages > 0 ? `<span class="kpi-chip">Ø ${avgPages} p.</span>` : ""}
        </div>
        <div class="kpi-val">${totalPages.toLocaleString("es-ES")}</div>
        <div class="kpi-viz">${pagesHistHtml}</div>
        <div class="kpi-sub">${esc(pagesSub)}</div>
      </div>

      <div class="kpi-item">
        <div class="kpi-head">
          <span class="kpi-label">Nota media</span>
          <span class="kpi-chip">${rated.length} val.</span>
        </div>
        <div class="kpi-rating-hero">${avgStarsHtml}</div>
        <div class="kpi-viz">${ratingHistHtml}</div>
        <div class="kpi-sub">${reviewed} reseñas propias</div>
      </div>

      <div class="kpi-item">
        <div class="kpi-head">
          <span class="kpi-label">Subrayados</span>
          <span class="kpi-chip">${booksWithHl} libros</span>
        </div>
        <div class="kpi-val">${totalHl.toLocaleString("es-ES")}</div>
        <div class="kpi-viz">${hlColorBarHtml}</div>
        <div class="kpi-sub">${totalNotes} apuntes${totalHl ? ` (${notesPct} %)` : ""}</div>
      </div>

      <div class="kpi-item">
        <div class="kpi-head">
          <span class="kpi-label">Horas Kobo</span>
          ${avgPph ? `<span class="kpi-chip">${avgPph} p./h</span>` : ""}
        </div>
        <div class="kpi-val">${Math.round(totalHours)} h</div>
        <div class="kpi-viz">${circadianHtml}</div>
        <div class="kpi-sub">${esc(koboSub)}</div>
      </div>

      ${goalCardHtml}
    `;

    const goalCard = $("#kpi-goal-card");
    if (goalCard && canWrite()) {
      const openGoal = () => openGoalModal(curYr, goalTarget);
      goalCard.addEventListener("click", openGoal);
      goalCard.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openGoal(); }
      });
    }
  }

  function renderReadingNowStrip() {
    const strip = $("#reading-now-strip");
    if (!strip) return;
    const current = state.books.filter(b => b.shelf === "currently-reading");
    if (!current.length) {
      strip.classList.add("hidden");
      strip.innerHTML = "";
      return;
    }
    strip.classList.remove("hidden");
    strip.innerHTML = `
      <div class="reading-now-head">
        <span class="section-label">Leyendo ahora (${current.length})</span>
      </div>
      <div class="reading-now-list">
        ${current.map(b => {
          const pct = b.kobo_percent_read != null ? Math.round(b.kobo_percent_read) : null;
          const coverHtml = buildCoverImgHtml(b, { lazy: true });
          return `
            <article class="reading-now-card" data-book="${esc(b.id)}" tabindex="0">
              <div class="reading-now-cover">${coverHtml}</div>
              <div class="reading-now-info">
                <div class="reading-now-title truncate" title="${esc(b.title)}">${esc(b.title)}</div>
                <div class="reading-now-author truncate">${esc(b.author)}</div>
                <div class="reading-now-meta">
                  <span>${esc(b.platform || "Físico")}</span>
                  ${b.pages ? `<span>${b.pages} p.</span>` : ""}
                  ${pct != null ? `<span>${pct} %</span>` : ""}
                  ${b.highlight_count ? `<span>${b.highlight_count} citas</span>` : ""}
                </div>
                ${pct != null ? `<div class="goal-bar"><div class="goal-bar-fill" style="width:${Math.min(100, pct)}%"></div></div>` : ""}
              </div>
            </article>
          `;
        }).join("")}
      </div>
    `;
    strip.querySelectorAll(".reading-now-card").forEach(el => {
      el.addEventListener("click", () => openBookDetail(el.dataset.book));
      el.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openBookDetail(el.dataset.book);
        }
      });
    });
  }

  function openGoalModal(year, currentTarget) {
    const m = $("#goal-modal");
    if (!m) return;
    const title = $("#goal-modal-title");
    if (title) title.textContent = `Reto de lectura ${year}`;
    const inp = $("#goal-target-input");
    if (inp) {
      inp.value = currentTarget || "";
      inp.dataset.year = year;
    }
    m.classList.remove("hidden");
    m.setAttribute("aria-hidden", "false");
    if (inp) setTimeout(() => inp.focus(), 40);
  }

  function closeGoalModal() {
    const m = $("#goal-modal");
    if (!m) return;
    m.classList.add("hidden");
    m.setAttribute("aria-hidden", "true");
  }

  function openAddBookModal() {
    if (!canWrite()) return;
    const m = $("#add-book-modal");
    if (!m) return;
    const form = $("#form-add-book");
    if (form) form.reset();
    const gSel = $("#ab-genre");
    if (gSel) {
      gSel.innerHTML = `<option value="">Sin clasificar</option>` + getGenreOptions().map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join("");
    }
    m.classList.remove("hidden");
    m.setAttribute("aria-hidden", "false");
    setTimeout(() => $("#ab-title")?.focus(), 40);
  }

  function closeAddBookModal() {
    const m = $("#add-book-modal");
    if (!m) return;
    m.classList.add("hidden");
    m.setAttribute("aria-hidden", "true");
  }

  function updateActiveFilterBadge() {
    let count = 0;
    if ($("#f-platform").value) count++;
    if ($("#f-genre").value) count++;
    if ($("#f-fiction").value !== "") count++;
    if ($("#f-language").value) count++;
    if ($("#f-year").value) count++;
    if ($("#f-rating").value !== "") count++;
    if ($("#f-custom-shelf").value) count++;
    if ($("#chk-has-hl").checked) count++;
    if ($("#chk-has-notes").checked) count++;
    if ($("#chk-has-review").checked) count++;
    if ($("#chk-no-cover")?.checked) count++;

    const badge = $("#active-filter-count");
    const btn = $("#btn-toggle-filters");
    if (count > 0) {
      badge.textContent = String(count);
      badge.classList.remove("hidden");
      btn.classList.add("has-active");
    } else {
      badge.classList.add("hidden");
      btn.classList.remove("has-active");
    }
  }

  function getFilteredBooks() {
    const q = ($("#lib-search").value || "").trim().toLowerCase();
    const shelf = $("#f-shelf").value;
    const platform = $("#f-platform").value;
    const genre = $("#f-genre").value;
    const fiction = $("#f-fiction").value;
    const language = $("#f-language").value;
    const year = $("#f-year").value;
    const rating = $("#f-rating").value;
    const customShelf = $("#f-custom-shelf").value;
    const onlyHl = $("#chk-has-hl").checked;
    const onlyNotes = $("#chk-has-notes").checked;
    const onlyRev = $("#chk-has-review").checked;
    const onlyNoCover = $("#chk-no-cover")?.checked;
    const sort = $("#f-sort").value;

    let list = state.books.filter(b => {
      if (shelf !== "all" && b.shelf !== shelf) return false;
      if (platform && b.platform !== platform) return false;
      if (genre && b.primary_genre !== genre) return false;
      if (fiction !== "" && String(b.is_fiction) !== fiction) return false;
      if (language && (b.language || "es") !== language) return false;
      if (year && !(b.date_read || "").startsWith(year)) return false;
      if (customShelf && !(b.custom_shelves || []).includes(customShelf)) return false;
      if (onlyHl && !b.highlight_count) return false;
      if (onlyNotes && !b.note_count) return false;
      if (onlyRev && !(b.my_review || "").trim()) return false;
      if (onlyNoCover && !(b.cover_missing || !b.cover_path)) return false;
      if (rating !== "") {
        const r = b.decimal_rating || b.my_rating || 0;
        if (rating === "0" && r > 0) return false;
        if (rating === "5" && r < 4.75) return false;
        if (rating === "4" && r < 4) return false;
        if (rating === "3" && (r < 2.75 || r >= 3.75)) return false;
        if (rating === "2" && (r === 0 || r > 2.6)) return false;
      }
      if (q) {
        const hay = `${b.title} ${b.author} ${b.publisher || ""} ${b.primary_genre || ""} ${b.my_review || ""} ${b.synopsis || ""} ${(b.custom_shelves || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const sorters = {
      date_desc: (a, b) => (b.date_read || b.date_added || "").localeCompare(a.date_read || a.date_added || ""),
      rating_desc: (a, b) => (b.decimal_rating || 0) - (a.decimal_rating || 0) || (getCommunityRating(b) || 0) - (getCommunityRating(a) || 0),
      highlights_desc: (a, b) => (b.highlight_count || 0) - (a.highlight_count || 0),
      density_desc: (a, b) => (b.highlight_density || 0) - (a.highlight_density || 0),
      hours_desc: (a, b) => (b.reading_seconds || 0) - (a.reading_seconds || 0),
      pages_desc: (a, b) => (b.pages || 0) - (a.pages || 0),
      pages_asc: (a, b) => (a.pages || 99999) - (b.pages || 99999),
      contrarian_pos: (a, b) => (getEffectiveDelta(b) ?? -99) - (getEffectiveDelta(a) ?? -99),
      contrarian_neg: (a, b) => (getEffectiveDelta(a) ?? 99) - (getEffectiveDelta(b) ?? 99),
      pub_asc: (a, b) => (a.original_pub_year || 9999) - (b.original_pub_year || 9999),
      title_asc: (a, b) => a.title.localeCompare(b.title, "es"),
    };
    list.sort(sorters[sort] || sorters.date_desc);
    return list;
  }

  function renderLibrary() {
    updateActiveFilterBadge();
    const list = getFilteredBooks();
    $("#lib-count").textContent = `${list.length} libro${list.length === 1 ? "" : "s"}`;

    if (state.viewMode === "grid") {
      $("#library-grid").classList.remove("hidden");
      $("#library-table-wrap").classList.add("hidden");
      $("#library-grid").innerHTML = list.map(b => {
        const coverHtml = buildCoverImgHtml(b, { lazy: true });
        const pctRead = b.shelf === "currently-reading" && b.kobo_percent_read != null
          ? Math.max(0, Math.min(100, Math.round(b.kobo_percent_read)))
          : null;
        const progressHtml = pctRead != null
          ? `<div class="cover-progress" title="Avance de lectura: ${pctRead} %"><div class="cover-progress-fill" style="width:${pctRead}%"></div></div>`
          : "";

        const ratingVal = b.decimal_rating || b.my_rating;
        const commVal = getCommunityRating(b);
        let ratingHtml = "";
        if (ratingVal) {
          const tipParts = [`Tu nota: ${formatRating(b)} / 5`];
          if (commVal) tipParts.push(`Comunidad: ${commVal}`);
          ratingHtml = buildRatingStarsHtml(ratingVal, { size: "md", title: tipParts.join(" · ") });
        } else if (b.shelf === "to-read" && commVal) {
          ratingHtml = buildRatingStarsHtml(commVal, {
            size: "md",
            community: true,
            title: `Media comunidad: ${commVal} / 5`,
          });
        }

        const yearText = b.date_read ? b.date_read.slice(0, 4) : "";
        const hasRatingRow = !!(ratingHtml || yearText);

        const signalItems = [];
        if (b.highlight_count > 0) {
          signalItems.push(`<span class="book-sig" title="${b.highlight_count} ${b.highlight_count === 1 ? "subrayado" : "subrayados"}">${ICO_SIG_QUOTE}<span>${b.highlight_count}</span></span>`);
        }
        if (b.note_count > 0) {
          signalItems.push(`<span class="book-sig" title="${b.note_count} ${b.note_count === 1 ? "apunte" : "apuntes"}">${ICO_SIG_NOTE}<span>${b.note_count}</span></span>`);
        }
        if ((b.my_review || "").trim()) {
          signalItems.push(`<span class="book-sig is-review" title="Tiene reseña propia">${ICO_SIG_REVIEW}</span>`);
        }

        const hasFoot = !!(b.primary_genre || signalItems.length);

        return `
          <article class="book-card" data-book="${esc(b.id)}" tabindex="0">
            <div class="cover-wrap">${coverHtml}${progressHtml}</div>
            <div class="book-card-body">
              <div class="book-title" title="${esc(b.title)}">${esc(b.title)}</div>
              <div class="book-author" title="${esc(b.author)}">${esc(b.author)}</div>
              ${hasRatingRow ? `
                <div class="book-rating-row">
                  ${ratingHtml}
                  ${yearText ? `<span class="book-year">${esc(yearText)}</span>` : ""}
                </div>
              ` : ""}
              ${hasFoot ? `
                <div class="book-meta-foot">
                  ${b.primary_genre ? `<span class="book-meta-genre" title="${esc(b.primary_genre)}">${esc(b.primary_genre)}</span>` : ""}
                  ${signalItems.length ? `<span class="book-signals">${signalItems.join("")}</span>` : ""}
                </div>
              ` : ""}
            </div>
          </article>
        `;
      }).join("");
      $$("#library-grid .book-card").forEach(el => {
        el.addEventListener("click", () => openBookDetail(el.dataset.book));
        el.addEventListener("keydown", e => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openBookDetail(el.dataset.book);
          }
        });
      });
    } else {
      $("#library-grid").classList.add("hidden");
      $("#library-table-wrap").classList.remove("hidden");
      $("#library-table-body").innerHTML = list.map(b => {
        const effDelta = getEffectiveDelta(b);
        const deltaHtml = buildDeltaVisualHtml(effDelta);
        const ratingVal = b.decimal_rating || b.my_rating;
        const commVal = getCommunityRating(b);
        const ratingCellHtml = ratingVal
          ? buildRatingStarsHtml(ratingVal, { size: "sm", title: `Tu nota: ${formatRating(b)} / 5` })
          : (b.shelf === "to-read" && commVal
            ? buildRatingStarsHtml(commVal, { size: "sm", community: true, title: `Media comunidad: ${commVal} / 5` })
            : `<span class="muted">—</span>`);
        const isSel = state.activeBook && state.activeBook.id === b.id;
        return `
          <tr data-book="${esc(b.id)}" tabindex="0" class="${isSel ? "is-selected" : ""}">
            <td class="table-title">${esc(b.title)}</td>
            <td class="muted">${esc(b.author)}</td>
            <td class="table-genre">${esc(b.primary_genre || "—")}</td>
            <td class="muted">${esc(b.platform || "—")}</td>
            <td class="num table-rating-cell">${ratingCellHtml}</td>
            <td class="num">${deltaHtml}</td>
            <td class="num muted">${b.pages || "—"}</td>
            <td class="num muted">${esc(b.date_read || "—")}</td>
            <td class="num muted">${b.highlight_count || 0} / ${b.note_count || 0}</td>
          </tr>
        `;
      }).join("");
      $$("#library-table-body tr").forEach(el => {
        el.addEventListener("click", () => openBookDetail(el.dataset.book));
        el.addEventListener("keydown", e => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openBookDetail(el.dataset.book);
          }
        });
      });
    }
  }

  /* ==================== BOOK DETAIL MODAL ==================== */
  async function openBookDetail(bookId, { skipHash = false } = {}) {
    const book = await apiGet(`/api/books/${encodeURIComponent(bookId)}`);
    state.activeBook = book;
    state.detailFilterColor = "";
    state.detailOnlyNotes = false;
    state.detailSearch = "";
    state.editingHighlightId = null;
    renderBookModal();
    const sheetTitle = $("#modal-sheet-title");
    if (sheetTitle) sheetTitle.textContent = book.title || "Ficha de libro";
    const sheet = $("#book-modal .modal-sheet");
    if (sheet) sheet.scrollTop = 0;
    $("#book-modal").classList.remove("hidden");
    $("#book-modal").setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    if (!skipHash) syncUrlHash(false);
  }

  function closeBookModal({ skipHash = false } = {}) {
    $("#book-modal").classList.add("hidden");
    $("#book-modal").setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    state.activeBook = null;
    state.editingHighlightId = null;
    if (!skipHash) syncUrlHash(false);
  }

  function buildHeatmapBar(hls) {
    if (!hls.length) return "";
    const bins = new Array(40).fill(0);
    let hasProg = false;
    hls.forEach(h => {
      if (h.book_progress != null) {
        hasProg = true;
        const idx = Math.min(39, Math.max(0, Math.floor(h.book_progress * 40)));
        bins[idx] += 1;
      }
    });
    if (!hasProg) return "";
    const maxB = Math.max(...bins, 1);
    return `
      <div class="heatmap-bar-wrap">
        <div class="heatmap-label">Distribución de subrayados a lo largo del libro (0 % a 100 %)</div>
        <div class="heatmap-bar">
          ${bins.map((v, i) => {
            const pctH = v ? Math.max(18, Math.round((v / maxB) * 100)) : 8;
            const op = v ? (0.30 + 0.70 * (v / maxB)).toFixed(2) : "0.10";
            return `<div class="hm-bin" style="height:${pctH}%;opacity:${op}" title="Tramo ${Math.round(i * 2.5)}%–${Math.round((i + 1) * 2.5)}%: ${v} subrayados"></div>`;
          }).join("")}
        </div>
        <div class="hm-axis"><span>Inicio</span><span>25 %</span><span>50 %</span><span>75 %</span><span>Final</span></div>
      </div>
    `;
  }

  function getGoodreadsReviewsUrl(b) {
    const gid = String(b?.goodreads_id || "").trim();
    if (gid && /^\d+$/.test(gid)) {
      return `https://www.goodreads.com/book/show/${encodeURIComponent(gid)}#CommunityReviews`;
    }
    const cleanTitle = String(b?.title || "").replace(/\s*\([^)]*\)\s*/g, " ").trim();
    const q = `${cleanTitle} ${b?.author || ""}`.trim();
    return `https://www.goodreads.com/search?q=${encodeURIComponent(q)}`;
  }

  function renderGoodreadsReviewsContent(data, b) {
    const reviewsUrl = data?.reviews_url || getGoodreadsReviewsUrl(b);
    if (!data?.has_goodreads_id && !(data?.reviews || []).length) {
      return `
        <div class="gr-reviews-empty">
          <p class="muted text-sm">Este libro no tiene un identificador de Goodreads vinculado, pero puedes consultar sus reseñas buscando directamente allí.</p>
          <a class="btn-secondary btn-sm" target="_blank" rel="noopener" href="${esc(reviewsUrl)}">Buscar reseñas en Goodreads ↗</a>
        </div>
      `;
    }
    if (data?.error) {
      return `
        <div class="gr-reviews-empty">
          <p class="muted text-sm">${esc(data.error)}</p>
          <a class="btn-secondary btn-sm" target="_blank" rel="noopener" href="${esc(reviewsUrl)}">Abrir reseñas en Goodreads ↗</a>
        </div>
      `;
    }
    const reviews = data?.reviews || [];
    if (!reviews.length) {
      return `
        <div class="gr-reviews-empty">
          <p class="muted text-sm">No se encontraron reseñas públicas para mostrar aquí.</p>
          <a class="btn-secondary btn-sm" target="_blank" rel="noopener" href="${esc(reviewsUrl)}">Ver en Goodreads ↗</a>
        </div>
      `;
    }

    return `
      <div class="gr-reviews-head">
        <span class="gr-reviews-meta">${reviews.length} reseñas destacadas de la comunidad</span>
        <div class="row-actions">
          <button type="button" class="text-btn gr-reviews-refresh" id="btn-gr-reviews-refresh" title="Volver a consultar Goodreads">Actualizar</button>
          <a class="gr-reviews-ext" target="_blank" rel="noopener" href="${esc(reviewsUrl)}">Ver todas en Goodreads ↗</a>
        </div>
      </div>
      <div class="gr-reviews-list">
        ${reviews.map((rev, idx) => {
          const isLong = (rev.text || "").length > 440;
          const isSpoiler = !!rev.spoiler;
          const likesStr = rev.likes ? `${rev.likes.toLocaleString("es-ES")} me gusta` : "";
          return `
            <article class="gr-review-card">
              <div class="gr-review-top">
                <span class="gr-review-author">${esc(rev.author || "Lector de Goodreads")}</span>
                <div class="gr-review-meta-right">
                  ${rev.rating ? `<span class="gr-review-stars">${buildRatingStarsHtml(rev.rating, { size: "sm", title: `${rev.rating} / 5` })}</span>` : ""}
                  ${rev.date ? `<span class="gr-review-date">${esc(rev.date)}</span>` : ""}
                  ${likesStr ? `<span class="gr-review-likes">${esc(likesStr)}</span>` : ""}
                </div>
              </div>
              ${isSpoiler ? `
                <div class="gr-spoiler-wrap" data-spoiler-idx="${idx}">
                  <div class="gr-spoiler-bar">
                    <span class="muted text-xs">Marcada con spoilers en Goodreads</span>
                    <button type="button" class="text-btn btn-reveal-spoiler">Mostrar reseña</button>
                  </div>
                  <div class="gr-review-body hidden ${isLong ? "is-clamped" : ""}">${esc(rev.text)}</div>
                  ${isLong ? `<button type="button" class="text-btn btn-expand-gr-review hidden">Leer reseña completa</button>` : ""}
                </div>
              ` : `
                <div class="gr-review-body ${isLong ? "is-clamped" : ""}">${esc(rev.text)}</div>
                ${isLong ? `<button type="button" class="text-btn btn-expand-gr-review">Leer reseña completa</button>` : ""}
              `}
            </article>
          `;
        }).join("")}
      </div>
    `;
  }

  function renderBookModal() {
    const b = state.activeBook;
    if (!b) return;
    const hls = b.highlights || [];
    const progs = b.progress_updates || [];
    const coverHtml = buildCoverImgHtml(b);
    const grReviewsUrl = getGoodreadsReviewsUrl(b);

    const effDelta = getEffectiveDelta(b);
    const deltaStr = effDelta != null
      ? `<span class="${effDelta >= 0 ? "delta-pos" : "delta-neg"}">${effDelta >= 0 ? "+" : ""}${effDelta.toFixed(2)}</span>`
      : "";

    const filteredHls = hls.filter(h => {
      if (state.detailFilterColor && h.color !== state.detailFilterColor) return false;
      if (state.detailOnlyNotes && !(h.note || "").trim()) return false;
      if (state.detailSearch) {
        const q = state.detailSearch.toLowerCase();
        if (!`${h.quote} ${h.note || ""} ${h.chapter || ""}`.toLowerCase().includes(q)) return false;
      }
      return true;
    });

    // Strictly book-level objective facts (no personal shelf/platform here)
    const bookFacts = [
      `<span>${esc(b.primary_genre || "Sin género")}</span>`,
      `<span>${b.is_fiction === 0 ? "No ficción" : "Ficción"}</span>`,
    ];
    if (b.pages) {
      bookFacts.push(`<span class="mono">${b.pages} págs.</span>`);
    }
    if (b.language) {
      const srcLbl = { highlights: "subrayados", review: "reseña", manual: "manual", isbn: "ISBN", publisher: "editorial", edition: "edición" }[b.language_source] || b.language_source || "";
      bookFacts.push(`<span title="Idioma detectado por: ${esc(srcLbl)}">${esc(b.language.toUpperCase())}</span>`);
    }
    if ((b.publisher || "").trim()) {
      bookFacts.push(`<span>${esc(b.publisher.trim())}</span>`);
    }

    const authorParts = [esc(b.author || "Autor desconocido")];
    if (b.author_country) authorParts.push(esc(b.author_country));
    if (b.original_pub_year) authorParts.push(`<span class="mono">${esc(b.original_pub_year)}</span>`);

    let seriesEyebrow = "";
    if ((b.series_name || "").trim()) {
      const posStr = b.series_position != null ? ` · #${b.series_position}${b.series_total ? ` de ${b.series_total}` : ""}` : "";
      seriesEyebrow = `<div class="detail-series-eyebrow">${esc(b.series_name)}${esc(posStr)}</div>`;
    }

    const moodTags = (b.hc_moods || []).map(m => `<span class="tag-mood">${esc(m)}</span>`);
    const customTags = (b.custom_shelves || []).map(s => `<span class="tag-neutral">${esc(s)}</span>`);

    const writable = canWrite();
    const hcUser = getHcUsername();
    const hcSyncLabel = hcUser ? `Sincronizar @${hcUser}` : "Sincronizar HC";
    const isManualBook = String(b.id || "").startsWith("manual:");

    const synopsisText = (b.synopsis || "").trim();
    const synopsisIsLong = synopsisText.length > 520;

    const readDateDisplay = (() => {
      const start = (b.date_started || "").slice(0, 10);
      const end = (b.date_read || "").slice(0, 10);
      if (start && end && start !== end) return `${start} → ${end}`;
      if (end) return end;
      if (start) return `Inicio ${start}`;
      return "—";
    })();

    const hlCountText = `${filteredHls.length}${filteredHls.length !== hls.length ? ` de ${hls.length}` : ""}`;
    const emptyHlText = hls.length === 0
      ? "Sin anotaciones todavía."
      : "No hay anotaciones que coincidan con el filtro.";

    $("#modal-body").innerHTML = `
      <!-- ==================== CABECERA: IDENTIDAD DEL LIBRO ==================== -->
      <header class="detail-hero">
        <div class="detail-cover-col">
          <div class="detail-cover">${coverHtml}</div>
          ${writable ? `
          <button type="button" class="btn-secondary btn-sm detail-cover-btn" id="btn-refresh-book-cover" title="Buscar y descargar automáticamente una portada para este libro">
            <svg class="ico" id="ico-book-cover-refresh" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M13.5 8a5.5 5.5 0 1 1-1.35-3.6M13.5 2.5v2.75H10.75" />
            </svg>
            <span>Actualizar portada</span>
          </button>` : ""}
        </div>

        <div class="detail-heading-col">
          ${seriesEyebrow}
          <h2 class="detail-title">${esc(b.title)}</h2>
          <div class="detail-author">${authorParts.join('<span class="meta-sep" aria-hidden="true">·</span>')}</div>
          <div class="detail-meta-line">${bookFacts.join('<span class="meta-sep" aria-hidden="true">·</span>')}</div>
          ${moodTags.length ? `<div class="detail-tags">${moodTags.join("")}</div>` : ""}
          <div class="detail-ext-links">
            <button type="button" class="ext-link-pill" id="btn-share-book-top" title="Compartir reseña o ficha del libro">
              <svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M8 2.25v7.5M5 5.25 8 2.25l3 3M3 9.75v2.5A1.5 1.5 0 0 0 4.5 13.75h7a1.5 1.5 0 0 0 1.5-1.5v-2.5" />
              </svg>
              <span>Compartir</span>
            </button>
            <a class="ext-link-pill" target="_blank" rel="noopener" href="${esc(grReviewsUrl)}" title="Abrir página y reseñas de este libro en Goodreads">
              <svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M6.5 3.5H3.75A1.25 1.25 0 0 0 2.5 4.75v7.5A1.25 1.25 0 0 0 3.75 13.5h7.5a1.25 1.25 0 0 0 1.25-1.25V9.5M9.5 2.5h4v4M7 9l6.5-6.5" />
              </svg>
              <span>${b.goodreads_id ? "Reseñas en Goodreads" : "Buscar en Goodreads"}</span>
            </a>
            ${b.hc_slug ? `
            <a class="ext-link-pill" target="_blank" rel="noopener" href="https://hardcover.app/books/${esc(b.hc_slug)}">
              <svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M6.5 3.5H3.75A1.25 1.25 0 0 0 2.5 4.75v7.5A1.25 1.25 0 0 0 3.75 13.5h7.5a1.25 1.25 0 0 0 1.25-1.25V9.5M9.5 2.5h4v4M7 9l6.5-6.5" />
              </svg>
              <span>Hardcover</span>
            </a>` : ""}
          </div>
        </div>
      </header>

      <!-- ==================== ZONA 1: SOBRE EL LIBRO ==================== -->
      <section class="detail-zone zone-book" aria-label="Información del libro">
        <div class="detail-zone-head">
          <div class="detail-zone-title-wrap">
            <svg class="ico zone-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M2.75 3.75A1.5 1.5 0 0 1 4.25 2.25h2.5A2 2 0 0 1 8 3a2 2 0 0 1 1.25-.75h2.5a1.5 1.5 0 0 1 1.5 1.5v8.5a1 1 0 0 1-1 1h-3A1.5 1.5 0 0 0 8 14a1.5 1.5 0 0 0-1.25-.75h-3a1 1 0 0 1-1-1v-8.5Z" />
              <path d="M8 3v10.25" />
            </svg>
            <span class="detail-zone-title">Sobre el libro</span>
            <span class="detail-zone-sub">Sinopsis y valoración de la comunidad</span>
          </div>
        </div>

        <div class="detail-section section-synopsis">
          <h3>
            <span>Sinopsis</span>
            ${writable && !synopsisText ? `
              <button type="button" class="btn-secondary btn-sm" id="btn-fetch-synopsis">
                <svg class="ico" id="ico-fetch-synopsis" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M13.5 8a5.5 5.5 0 1 1-1.35-3.6M13.5 2.5v2.75H10.75" />
                </svg>
                <span>Buscar sinopsis</span>
              </button>` : ""}
          </h3>
          ${synopsisText ? `
            <div class="synopsis-text ${synopsisIsLong ? "is-clamped" : ""}" id="detail-synopsis-body">${esc(synopsisText)}</div>
            ${synopsisIsLong ? `<button type="button" class="text-btn mt-8" id="btn-toggle-synopsis">Leer sinopsis completa</button>` : ""}
          ` : `
            <div class="empty-inline-row">
              <p class="muted text-sm" id="detail-synopsis-empty">Sin sinopsis guardada todavía.</p>
              ${!writable ? `<a class="text-btn" target="_blank" rel="noopener" href="${esc(grReviewsUrl)}">Consultar en Goodreads ↗</a>` : ""}
            </div>
          `}
        </div>

        <div class="detail-section section-community">
          <h3>
            <span>Comunidad</span>
            <div class="row-actions">
              <button type="button" class="btn-secondary btn-sm" id="btn-toggle-gr-reviews" aria-expanded="false" aria-controls="gr-reviews-panel">
                <svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M2.75 3.5h10.5a1 1 0 0 1 1 1v6.25a1 1 0 0 1-1 1H6.25L3.25 14v-2.25h-.5a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
                </svg>
                <span>Ver reseñas de Goodreads</span>
              </button>
              <a class="btn-ghost btn-sm" target="_blank" rel="noopener" href="${esc(grReviewsUrl)}" title="Abrir en Goodreads">Goodreads ↗</a>
            </div>
          </h3>

          <div class="multi-ratings-bar">
            <div class="mr-chip">
              <span class="mr-src">Goodreads</span>
              <span class="mr-val">${b.average_rating || "—"}</span>
              <span class="mr-sub">${b.average_rating ? "Media comunidad" : "Sin datos"}</span>
            </div>
            <div class="mr-chip">
              <span class="mr-src">Hardcover</span>
              <span class="mr-val">${b.hc_rating || "—"}</span>
              <span class="mr-sub">${b.hc_ratings_count ? b.hc_ratings_count.toLocaleString("es-ES") + " votos" : "Sin votos"}</span>
            </div>
            <div class="mr-chip">
              <span class="mr-src">Open Library</span>
              <span class="mr-val">${b.ol_rating || "—"}</span>
              <span class="mr-sub">${b.ol_ratings_count ? b.ol_ratings_count.toLocaleString("es-ES") + " votos" : "Sin datos"}</span>
            </div>
            <div class="mr-chip">
              <span class="mr-src">Google Books</span>
              <span class="mr-val">${b.gb_rating || "—"}</span>
              <span class="mr-sub">${b.gb_ratings_count ? b.gb_ratings_count.toLocaleString("es-ES") + " votos" : "Sin datos"}</span>
            </div>
            <div class="mr-chip">
              <span class="mr-src">Consenso</span>
              <span class="mr-val">${b.consensus_rating || "—"}</span>
              <span class="mr-sub">Media externa</span>
            </div>
          </div>

          <div id="gr-reviews-panel" class="gr-reviews-panel hidden"></div>
        </div>
      </section>

      <!-- ==================== ZONA 2: MI LECTURA ==================== -->
      <section class="detail-zone zone-personal" aria-label="Mi lectura">
        <div class="detail-zone-head is-personal">
          <div class="detail-zone-title-wrap">
            <span class="zone-dot" aria-hidden="true"></span>
            <span class="detail-zone-title">Mi lectura</span>
            <span class="detail-zone-sub">Tu valoración, reseña, diario y anotaciones</span>
          </div>
          <div class="row-actions">
            ${writable && b.hc_book_id ? `<button type="button" class="btn-ghost btn-sm" id="btn-hc-sync-book">${esc(hcSyncLabel)}</button>` : ""}
            ${writable ? `<button type="button" class="btn-secondary btn-sm" id="btn-toggle-edit-book">Editar ficha</button>` : ""}
            ${writable && isManualBook ? `<button type="button" class="btn-danger-link" id="btn-delete-book">Eliminar libro</button>` : ""}
          </div>
        </div>

        <div class="detail-section section-personal-summary">
          <div class="detail-metrics personal-metrics">
            <div class="metric-box">
              <div class="m-lbl">Tu nota</div>
              <div class="m-val-row">
                <span class="m-val is-accent">${formatRating(b)}</span>
                ${deltaStr ? `<span class="m-delta" title="Diferencia respecto a la media externa">Δ ${deltaStr}</span>` : ""}
              </div>
              ${(b.decimal_rating || b.my_rating) ? `<div class="m-stars">${buildRatingStarsHtml(b.decimal_rating || b.my_rating, { size: "sm", title: `Tu nota: ${formatRating(b)} / 5` })}</div>` : ""}
            </div>
            <div class="metric-box">
              <div class="m-lbl">Estado</div>
              <div class="m-val text-sm">${esc(shelfLabel(b.shelf))}</div>
            </div>
            <div class="metric-box">
              <div class="m-lbl">Formato</div>
              <div class="m-val text-sm">${esc(b.platform || "Físico")}</div>
            </div>
            <div class="metric-box">
              <div class="m-lbl">Fechas</div>
              <div class="m-val text-sm">${esc(readDateDisplay)}</div>
            </div>
            ${b.reading_seconds > 600 ? `
              <div class="metric-box">
                <div class="m-lbl">Tiempo Kobo</div>
                <div class="m-val">${formatHours(b.reading_seconds)}</div>
              </div>` : ""}
            <div class="metric-box">
              <div class="m-lbl">Anotaciones / Diario</div>
              <div class="m-val">${hls.length} / ${progs.length}</div>
            </div>
          </div>

          ${customTags.length ? `
            <div class="personal-tags-row">
              <span class="personal-tags-lbl">Mis etiquetas</span>
              <div class="detail-tags detail-tags-inline">${customTags.join("")}</div>
            </div>` : ""}

          ${writable ? `
          <form id="form-edit-book" class="inline-form hidden">
            <div class="form-grid-3">
              <div>
                <label>Estantería</label>
                <select name="shelf">
                  ${[["read", "Leído"], ["currently-reading", "Leyendo"], ["to-read", "Por leer"], ["forgotten", "Abandonado"]].map(([val, lbl]) => `<option value="${val}" ${b.shelf === val ? "selected" : ""}>${lbl}</option>`).join("")}
                </select>
              </div>
              <div>
                <label>Formato</label>
                <select name="platform">
                  ${["Físico", "Kobo", "Google Play Libros", "Kobo + Play Libros", "Digital"].map(p => `<option value="${p}" ${b.platform === p ? "selected" : ""}>${p}</option>`).join("")}
                </select>
              </div>
              <div>
                <label>Nota decimal (0.5–5.0)</label>
                <input type="number" step="0.5" min="0.5" max="5" name="decimal_rating" value="${b.decimal_rating || ""}" placeholder="ej. 4.5" />
              </div>
            </div>
            <div class="form-grid-edit">
              <div>
                <label>Temática principal</label>
                <select name="primary_genre">
                  ${getGenreOptions().map(g => `<option value="${esc(g)}" ${b.primary_genre === g ? "selected" : ""}>${esc(g)}</option>`).join("")}
                </select>
              </div>
              <div>
                <label>Idioma de lectura</label>
                <select name="language">
                  ${[["es", "Español (ES)"], ["en", "Inglés (EN)"], ["ca", "Catalán (CA)"], ["fr", "Francés (FR)"], ["pt", "Portugués (PT)"]].map(([code, lbl]) => `<option value="${code}" ${(b.language || "es") === code ? "selected" : ""}>${lbl}</option>`).join("")}
                </select>
              </div>
              <div>
                <label>Páginas (impresa)</label>
                <input type="number" min="1" max="5000" name="pages" value="${b.pages || ""}" placeholder="ej. 352" />
              </div>
            </div>
            <div class="form-grid-3">
              <div>
                <label>Fecha de inicio</label>
                <input type="date" name="date_started" value="${(b.date_started || "").slice(0, 10)}" />
              </div>
              <div>
                <label>Fecha de lectura</label>
                <input type="date" name="date_read" value="${(b.date_read || "").slice(0, 10)}" />
              </div>
              <div>
                <label>Etiquetas / estanterías</label>
                <input type="text" name="custom_shelves" value="${esc((b.custom_shelves || []).join(", "))}" placeholder="ej. favoritos, ciencia-ficcion" />
              </div>
            </div>
            <label>Reseña personal</label>
            <textarea name="my_review" placeholder="Escribe o actualiza tu reseña personal…">${esc(b.my_review || "")}</textarea>
            <label>Sinopsis</label>
            <textarea name="synopsis" class="textarea-sm" placeholder="Sinopsis del libro…">${esc(b.synopsis || "")}</textarea>
            <label>Notas privadas (ocultas para visitantes en modo solo lectura)</label>
            <textarea name="private_notes" class="textarea-sm" placeholder="Apuntes privados solo visibles para ti…">${esc(b.private_notes || "")}</textarea>
            <div class="row-actions-end">
              <button type="button" class="btn-secondary btn-sm" id="btn-cancel-edit-book">Cancelar</button>
              <button type="submit" class="btn-primary btn-sm">Guardar cambios</button>
            </div>
          </form>` : ""}
        </div>

        <div class="detail-section section-review">
          <h3>
            <span>Reseña</span>
            <div class="row-actions">
              ${(b.my_review || "").trim() ? `
              <button type="button" class="btn-ghost btn-sm" id="btn-share-book-review" title="Compartir reseña en redes o descargar imagen">
                <svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M8 2.25v7.5M5 5.25 8 2.25l3 3M3 9.75v2.5A1.5 1.5 0 0 0 4.5 13.75h7a1.5 1.5 0 0 0 1.5-1.5v-2.5" />
                </svg>
                <span>Compartir reseña</span>
              </button>` : ""}
              ${writable ? `<button type="button" class="btn-ghost btn-sm" id="btn-edit-review-quick">${(b.my_review || "").trim() ? "Editar reseña" : "Escribir reseña"}</button>` : ""}
            </div>
          </h3>
          <div class="review-text">${(b.my_review || "").trim() ? esc(b.my_review) : '<span class="muted">Sin reseña todavía.</span>'}</div>
        </div>

        ${(progs.length || writable) ? `
          <div class="detail-section section-diary">
            <h3>
              <span class="section-heading-with-count">Diario <span class="section-count">${progs.length}</span></span>
              ${writable ? `<button type="button" class="btn-secondary btn-sm" id="btn-toggle-add-prog">Añadir avance</button>` : ""}
            </h3>
            ${writable ? `
            <form id="form-add-prog" class="inline-form hidden">
              <div class="form-grid-2">
                <div>
                  <label>Página actual</label>
                  <input type="number" name="page" min="0" max="10000" placeholder="${b.pages ? `de ${b.pages}` : "ej. 120"}" />
                </div>
                <div>
                  <label>Porcentaje (%)</label>
                  <input type="number" name="percent" min="0" max="100" placeholder="ej. 45" />
                </div>
              </div>
              <textarea name="note_text" class="textarea-sm" placeholder="Impresiones del momento de lectura (opcional)…"></textarea>
              <div class="row-actions-end">
                <button type="button" class="btn-secondary btn-sm" id="btn-cancel-add-prog">Cancelar</button>
                <button type="submit" class="btn-primary btn-sm">Guardar avance</button>
              </div>
            </form>` : ""}
            ${progs.length ? `
            <div class="progress-timeline">
              ${progs.map(p => `
                <div class="prog-item">
                  <div class="prog-head">
                    <span>${esc((p.created_at || "").replace("T", " ").slice(0, 16))}</span>
                    ${p.page != null ? `<span>Pág. ${p.page}</span>` : ""}
                    ${p.percent != null ? `<span>${p.percent} %</span>` : ""}
                  </div>
                  ${(p.note_text || "").trim() ? `<div class="prog-body">${esc(p.note_text)}</div>` : `<div class="muted text-xs">Actualización de progreso registrada</div>`}
                </div>
              `).join("")}
            </div>` : `<p class="muted text-sm">Aún no hay entradas en el diario.</p>`}
          </div>` : ""}

        <div class="detail-section section-notes">
          <h3>
            <span class="section-heading-with-count">Anotaciones <span class="section-count" id="detail-hl-count">${hlCountText}</span></span>
            ${writable ? `<button type="button" class="btn-primary btn-sm" id="btn-toggle-add-hl">Añadir cita manual</button>` : ""}
          </h3>

          ${buildHeatmapBar(hls)}

          <form id="form-add-hl" class="inline-form hidden">
            <div class="ocr-box">
              <div class="ocr-drop" id="ocr-dropzone" title="Sube una foto o pega una captura (Ctrl+V) para extraer el texto">
                <div class="stack-xs">
                  <div class="ocr-title-row">
                    <svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                      <path d="M2 5.25A1.25 1.25 0 0 1 3.25 4H5l1-1.5h4L11 4h1.75A1.25 1.25 0 0 1 14 5.25v6.5A1.25 1.25 0 0 1 12.75 13h-9.5A1.25 1.25 0 0 1 2 11.75v-6.5Z" />
                      <circle cx="8" cy="8.5" r="2.25" />
                    </svg>
                    <span>Captura rápida desde libro físico (OCR)</span>
                  </div>
                  <div class="muted text-xs">Toca o haz clic para subir una foto<span class="ocr-kbd-hint">, arrastra una imagen o pulsa <kbd class="kbd-key">Ctrl V</kbd></span></div>
                </div>
                <select id="ocr-lang" class="ocr-lang-select" onclick="event.stopPropagation()">
                  <option value="spa+eng">ES + EN</option>
                  <option value="spa">Español</option>
                  <option value="eng">Inglés</option>
                  <option value="cat">Catalán</option>
                </select>
                <input type="file" id="ocr-file" accept="image/*" class="hidden" />
              </div>
              <div id="ocr-status" class="ocr-status hidden"></div>
            </div>
            <textarea name="quote" placeholder="Cita literal subrayada (separa varias citas con --- para guardarlas en lote)"></textarea>
            <textarea name="note" class="textarea-sm" placeholder="Apunte o reflexión sobre este pasaje (opcional)"></textarea>
            <div class="form-grid-3">
              <input type="number" name="page_number" placeholder="Página (ej. 142)" />
              <input type="text" name="chapter" placeholder="Capítulo (opcional)" />
              <select name="color">
                <option value="yellow">Amarillo</option>
                <option value="green">Verde</option>
                <option value="blue">Azul</option>
                <option value="red">Rojo</option>
              </select>
            </div>
            <div class="row-actions">
              <input type="text" name="tags" class="flex-1" placeholder="Etiquetas conceptuales (ej. conciencia, lenguaje)" />
              <label class="toggle-chip">
                <input type="checkbox" name="is_favorite" value="1" />
                <svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="m8 2.25 1.8 3.65 4.03.58-2.92 2.84.69 4.02L8 11.45 4.4 13.34l.69-4.02-2.92-2.84 4.03-.58L8 2.25Z" />
                </svg>
                <span>Favorita</span>
              </label>
            </div>
            <div class="row-actions-end">
              <button type="button" class="btn-secondary btn-sm" id="btn-cancel-add-hl">Cancelar</button>
              <button type="submit" class="btn-primary btn-sm">Guardar anotación</button>
            </div>
          </form>

          ${hls.length ? `
            <div class="filter-row mt-12 mb-12">
              <input type="search" id="detail-hl-search" class="detail-hl-search" value="${esc(state.detailSearch)}" placeholder="Filtrar anotaciones de este libro" />
              <div class="color-pills">
                ${["", "yellow", "green", "blue", "red"].map(c => `
                  <button type="button" class="color-pill detail-col-pill ${state.detailFilterColor === c ? "active" : ""}" data-color="${c}">
                    ${c ? `<span class="dot dot-${c}"></span>${colorLabel(c)}` : "Todos"}
                  </button>`).join("")}
              </div>
              <label class="toggle-chip"><input type="checkbox" id="detail-only-notes" ${state.detailOnlyNotes ? "checked" : ""} /> <span>Solo apuntes</span></label>
            </div>` : ""}

          <div id="detail-hl-list" class="stack-md mt-12">
            ${filteredHls.length ? filteredHls.map(renderHighlightCardInDetail).join("") : `<p class="muted text-sm">${esc(emptyHlText)}</p>`}
          </div>
        </div>

        ${writable && (b.private_notes || "").trim() ? `
          <div class="detail-section section-private">
            <h3>
              <span>Notas privadas</span>
              <span class="section-count">Solo admin</span>
            </h3>
            <div class="review-text">${esc(b.private_notes)}</div>
          </div>` : ""}
      </section>
    `;

    // Bind synopsis expand/collapse & fetch
    $("#btn-toggle-synopsis")?.addEventListener("click", e => {
      const body = $("#detail-synopsis-body");
      if (!body) return;
      const expanded = !body.classList.toggle("is-clamped");
      e.currentTarget.textContent = expanded ? "Mostrar menos" : "Leer sinopsis completa";
    });

    const synFetchBtn = $("#btn-fetch-synopsis");
    if (synFetchBtn) {
      synFetchBtn.addEventListener("click", async () => {
        const ico = $("#ico-fetch-synopsis");
        const lbl = synFetchBtn.querySelector("span");
        synFetchBtn.disabled = true;
        if (ico) ico.classList.add("is-spinning");
        if (lbl) lbl.textContent = "Buscando…";
        try {
          const r = await fetch(`/api/books/${encodeURIComponent(b.id)}/fetch-synopsis`, { method: "POST" });
          const j = await r.json().catch(() => ({}));
          if (r.ok && j.ok && j.synopsis) {
            state.activeBook.synopsis = j.synopsis;
            const inList = state.books.find(x => x.id === b.id);
            if (inList) inList.synopsis = j.synopsis;
            showToast(`Sinopsis guardada (${j.source || "automática"})`);
            renderBookModal();
          } else {
            showToast(j.error || "No se encontró sinopsis automática");
            synFetchBtn.disabled = false;
            if (ico) ico.classList.remove("is-spinning");
            if (lbl) lbl.textContent = "Buscar sinopsis";
          }
        } catch (_) {
          showToast("Error de red buscando sinopsis");
          synFetchBtn.disabled = false;
          if (ico) ico.classList.remove("is-spinning");
          if (lbl) lbl.textContent = "Buscar sinopsis";
        }
      });
    }

    // Bind Goodreads community reviews panel
    const grToggleBtn = $("#btn-toggle-gr-reviews");
    const grPanel = $("#gr-reviews-panel");
    const bindGrPanelEvents = () => {
      if (!grPanel) return;
      grPanel.querySelectorAll(".btn-reveal-spoiler").forEach(btn => {
        btn.addEventListener("click", () => {
          const wrap = btn.closest(".gr-spoiler-wrap");
          if (!wrap) return;
          wrap.querySelector(".gr-spoiler-bar")?.classList.add("hidden");
          wrap.querySelector(".gr-review-body")?.classList.remove("hidden");
          wrap.querySelector(".btn-expand-gr-review")?.classList.remove("hidden");
        });
      });
      grPanel.querySelectorAll(".btn-expand-gr-review").forEach(btn => {
        btn.addEventListener("click", () => {
          const card = btn.closest(".gr-review-card");
          const body = card?.querySelector(".gr-review-body");
          if (!body) return;
          const expanded = !body.classList.toggle("is-clamped");
          btn.textContent = expanded ? "Mostrar menos" : "Leer reseña completa";
        });
      });
      grPanel.querySelector("#btn-gr-reviews-refresh")?.addEventListener("click", () => {
        loadGoodreadsReviews(true);
      });
    };

    const loadGoodreadsReviews = async (forceRefresh = false) => {
      if (!grPanel) return;
      if (!forceRefresh && state.grReviewsCache[b.id]) {
        grPanel.innerHTML = renderGoodreadsReviewsContent(state.grReviewsCache[b.id], b);
        bindGrPanelEvents();
        return;
      }
      grPanel.innerHTML = `<div class="gr-reviews-loading muted text-sm">Cargando reseñas de Goodreads…</div>`;
      try {
        const url = `/api/books/${encodeURIComponent(b.id)}/goodreads-reviews${forceRefresh ? "?refresh=1" : ""}`;
        const r = await fetch(url);
        const data = await r.json();
        if (!data.error) {
          state.grReviewsCache[b.id] = data;
        }
        if (state.activeBook?.id !== b.id) return;
        grPanel.innerHTML = renderGoodreadsReviewsContent(data, b);
        bindGrPanelEvents();
      } catch (_) {
        if (state.activeBook?.id !== b.id) return;
        grPanel.innerHTML = renderGoodreadsReviewsContent({
          has_goodreads_id: !!b.goodreads_id,
          reviews_url: grReviewsUrl,
          reviews: [],
          error: "Error de red consultando Goodreads.",
        }, b);
      }
    };

    if (grToggleBtn && grPanel) {
      grToggleBtn.addEventListener("click", () => {
        const isNowOpen = !grPanel.classList.toggle("hidden");
        grToggleBtn.setAttribute("aria-expanded", String(isNowOpen));
        const lbl = grToggleBtn.querySelector("span");
        if (lbl) lbl.textContent = isNowOpen ? "Ocultar reseñas" : "Ver reseñas de Goodreads";
        if (isNowOpen) {
          loadGoodreadsReviews(false);
        }
      });
    }

    // Share book / review modal triggers (defaults to review checked, quote optional)
    const openBookShare = () => window.MiLibrotecaFeatures?.openShareBookModal(b);
    $("#btn-share-book-top")?.addEventListener("click", openBookShare);
    $("#btn-share-book-review")?.addEventListener("click", openBookShare);

    // Quick-edit review button opens the edit form and focuses the review textarea
    $("#btn-edit-review-quick")?.addEventListener("click", () => {
      const form = $("#form-edit-book");
      if (!form) return;
      form.classList.remove("hidden");
      const ta = form.querySelector('textarea[name="my_review"]');
      if (ta) {
        ta.scrollIntoView({ behavior: "smooth", block: "center" });
        setTimeout(() => ta.focus(), 180);
      }
    });

    // Bind modal interactions
    const covBtn = $("#btn-refresh-book-cover");
    if (covBtn) {
      covBtn.addEventListener("click", async () => {
        const ico = $("#ico-book-cover-refresh");
        const lbl = covBtn.querySelector("span");
        covBtn.disabled = true;
        if (ico) ico.classList.add("is-spinning");
        if (lbl) lbl.textContent = "Buscando…";
        try {
          const skip = state.coverTriedUrls[b.id] || [];
          const r = await fetch(`/api/books/${encodeURIComponent(b.id)}/refresh-cover`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ skip_urls: skip }),
          });
          const j = await r.json();
          if (r.ok && j.ok) {
            if (j.url) {
              state.coverTriedUrls[b.id] = Array.from(new Set([...skip, j.url]));
            }
            updateSingleBookCoverInUI(b.id, j.cover_path, j.book);
            showToast(`Portada actualizada (${j.source || "automática"})`);
          } else {
            showToast(j.error || "No se encontró ninguna portada nueva");
          }
        } catch (_) {
          showToast("Error de red buscando portada");
        } finally {
          covBtn.disabled = false;
          if (ico) ico.classList.remove("is-spinning");
          if (lbl) lbl.textContent = "Actualizar portada";
        }
      });
    }

    const hcSyncBtn = $("#btn-hc-sync-book");
    if (hcSyncBtn) {
      hcSyncBtn.addEventListener("click", async () => {
        hcSyncBtn.disabled = true;
        hcSyncBtn.textContent = "Sincronizando…";
        try {
          const r = await fetch(`/api/books/${encodeURIComponent(b.id)}/hardcover-sync`, { method: "POST" });
          const j = await r.json();
          if (r.ok && j.synced) {
            const hcTag = hcUser ? ` @${hcUser}` : "";
            showToast(`Sincronizado en Hardcover${hcTag} (${j.hc_user_status}${j.hc_user_rating ? ", " + j.hc_user_rating : ""})`);
            await reloadLibrary();
            await openBookDetail(b.id, { skipHash: true });
          } else {
            showToast("Error Hardcover: " + (j.error || r.status));
            hcSyncBtn.disabled = false;
            hcSyncBtn.textContent = hcSyncLabel;
          }
        } catch (_) {
          showToast("Error de red sincronizando con Hardcover");
          hcSyncBtn.disabled = false;
          hcSyncBtn.textContent = hcSyncLabel;
        }
      });
    }

    $("#btn-toggle-add-prog")?.addEventListener("click", () => $("#form-add-prog")?.classList.toggle("hidden"));
    $("#btn-cancel-add-prog")?.addEventListener("click", () => $("#form-add-prog")?.classList.add("hidden"));
    $("#form-add-prog")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const fd = new FormData(e.target);
      const payload = {
        page: fd.get("page"),
        percent: fd.get("percent"),
        note_text: fd.get("note_text"),
      };
      const res = await fetch(`/api/books/${encodeURIComponent(b.id)}/progress`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        showToast("Avance guardado en el diario");
        await reloadLibrary();
        await openBookDetail(b.id, { skipHash: true });
      } else {
        const j = await res.json().catch(() => ({}));
        showToast(j.error || "Indica página, porcentaje o comentario");
      }
    });

    $("#btn-delete-book")?.addEventListener("click", async () => {
      if (!canWrite() || !confirm(`¿Eliminar definitivamente «${b.title}» y sus citas manuales?`)) return;
      const res = await fetch(`/api/books/${encodeURIComponent(b.id)}`, { method: "DELETE" });
      if (res.ok) {
        closeBookModal();
        await reloadLibrary();
        showToast("Libro manual eliminado");
      } else {
        const j = await res.json().catch(() => ({}));
        showToast(j.error || "No se pudo eliminar el libro");
      }
    });

    $("#btn-toggle-edit-book")?.addEventListener("click", () => $("#form-edit-book")?.classList.toggle("hidden"));
    $("#btn-cancel-edit-book")?.addEventListener("click", () => $("#form-edit-book")?.classList.add("hidden"));
    $("#form-edit-book")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const fd = new FormData(e.target);
      const payload = {
        shelf: fd.get("shelf"),
        platform: fd.get("platform"),
        primary_genre: fd.get("primary_genre"),
        language: fd.get("language"),
        my_review: fd.get("my_review"),
        synopsis: fd.get("synopsis"),
        private_notes: fd.get("private_notes"),
        custom_shelves: fd.get("custom_shelves"),
        date_started: fd.get("date_started") || "",
        date_read: fd.get("date_read") || "",
      };
      const dr = fd.get("decimal_rating");
      payload.decimal_rating = dr ? parseFloat(dr) : null;
      const pg = fd.get("pages");
      if (pg && parseInt(pg, 10) > 0) payload.pages = parseInt(pg, 10);

      const res = await fetch(`/api/books/${encodeURIComponent(b.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        showToast("Ficha guardada y Markdown actualizado");
        await reloadLibrary();
        await openBookDetail(b.id, { skipHash: true });
      } else {
        const j = await res.json().catch(() => ({}));
        showToast(j.error || "No se pudieron guardar los cambios");
      }
    });

    $("#btn-toggle-add-hl")?.addEventListener("click", () => $("#form-add-hl")?.classList.toggle("hidden"));
    $("#btn-cancel-add-hl")?.addEventListener("click", () => $("#form-add-hl")?.classList.add("hidden"));
    if (writable) {
      window.MiLibrotecaFeatures?.bindOcrInModal($("#form-add-hl"));
    }
    $("#form-add-hl")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const fd = new FormData(e.target);
      const rawQuote = (fd.get("quote") || "").trim();
      const chunks = rawQuote.includes("\n---\n")
        ? rawQuote.split(/\n\s*---+\s*\n/).map(s => s.trim()).filter(Boolean)
        : [rawQuote];

      const baseMeta = {
        note: fd.get("note"),
        page_number: fd.get("page_number"),
        chapter: fd.get("chapter"),
        color: fd.get("color"),
        tags: fd.get("tags"),
        is_favorite: !!fd.get("is_favorite"),
      };
      const payload = chunks.length > 1
        ? { items: chunks.map((q, i) => ({ ...baseMeta, quote: q, note: i === 0 ? baseMeta.note : "" })) }
        : { ...baseMeta, quote: chunks[0] || "" };

      const res = await fetch(`/api/books/${encodeURIComponent(b.id)}/highlights`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        showToast(chunks.length > 1 ? `${chunks.length} citas guardadas en SQLite y Markdown` : "Subrayado guardado en SQLite y Vault Markdown");
        await reloadLibrary();
        await openBookDetail(b.id, { skipHash: true });
      } else {
        const j = await res.json().catch(() => ({}));
        showToast(j.error || "Escribe al menos una cita o un apunte");
      }
    });

    bindDetailHighlightListEvents(b);

    const dSearch = $("#detail-hl-search");
    if (dSearch) {
      dSearch.addEventListener("input", e => {
        state.detailSearch = e.target.value;
        updateDetailHighlightsList();
      });
    }
    $$(".detail-col-pill").forEach(btn => btn.addEventListener("click", () => {
      state.detailFilterColor = btn.dataset.color;
      $$(".detail-col-pill").forEach(p => p.classList.toggle("active", p.dataset.color === state.detailFilterColor));
      updateDetailHighlightsList();
    }));
    const dNotes = $("#detail-only-notes");
    if (dNotes) {
      dNotes.addEventListener("change", e => {
        state.detailOnlyNotes = e.target.checked;
        updateDetailHighlightsList();
      });
    }
  }

  function updateDetailHighlightsList() {
    const b = state.activeBook;
    if (!b) return;
    const hls = b.highlights || [];
    const filteredHls = hls.filter(h => {
      if (state.detailFilterColor && h.color !== state.detailFilterColor) return false;
      if (state.detailOnlyNotes && !(h.note || "").trim()) return false;
      if (state.detailSearch) {
        const q = state.detailSearch.toLowerCase();
        if (!`${h.quote} ${h.note || ""} ${h.chapter || ""}`.toLowerCase().includes(q)) return false;
      }
      return true;
    });
    const countEl = $("#detail-hl-count");
    if (countEl) {
      countEl.textContent = `${filteredHls.length}${filteredHls.length !== hls.length ? ` de ${hls.length}` : ""}`;
    }
    const listEl = $("#detail-hl-list");
    if (listEl) {
      const emptyMsg = hls.length === 0 ? "Sin anotaciones todavía." : "No hay anotaciones que coincidan con el filtro.";
      listEl.innerHTML = filteredHls.length
        ? filteredHls.map(renderHighlightCardInDetail).join("")
        : `<p class="muted text-sm">${emptyMsg}</p>`;
      bindDetailHighlightListEvents(b);
    }
  }

  function bindDetailHighlightListEvents(b) {
    const listEl = $("#detail-hl-list");
    if (!listEl) return;
    window.MiLibrotecaFeatures?.bindHighlightActions(listEl, async () => {
      await reloadLibrary();
      await openBookDetail(b.id, { skipHash: true });
    });
    listEl.querySelectorAll(".btn-del-hl").forEach(btn => btn.addEventListener("click", async () => {
      if (!confirm("¿Eliminar este subrayado manual?")) return;
      const res = await fetch(`/api/highlights/${encodeURIComponent(btn.dataset.hl)}`, { method: "DELETE" });
      if (res.ok) {
        showToast("Subrayado manual eliminado");
        await reloadLibrary();
        await openBookDetail(b.id, { skipHash: true });
      }
    }));
    listEl.querySelectorAll(".btn-edit-hl").forEach(btn => btn.addEventListener("click", () => {
      const hlId = btn.dataset.hl;
      state.editingHighlightId = state.editingHighlightId === hlId ? null : hlId;
      updateDetailHighlightsList();
    }));
    listEl.querySelectorAll(".btn-cancel-edit-hl").forEach(btn => btn.addEventListener("click", () => {
      state.editingHighlightId = null;
      updateDetailHighlightsList();
    }));
    listEl.querySelectorAll(".form-edit-hl").forEach(form => form.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const hlId = form.dataset.hl;
      const fd = new FormData(form);
      const res = await fetch(`/api/highlights/${encodeURIComponent(hlId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          quote: fd.get("quote"),
          note: fd.get("note"),
          page_number: fd.get("page_number"),
          chapter: fd.get("chapter"),
          color: fd.get("color"),
        }),
      });
      if (res.ok) {
        state.editingHighlightId = null;
        showToast("Cita manual actualizada");
        await reloadLibrary();
        await openBookDetail(b.id, { skipHash: true });
      } else {
        const j = await res.json().catch(() => ({}));
        showToast(j.error || "No se pudo actualizar la cita");
      }
    }));
  }

  function renderHighlightCardInDetail(h) {
    const pg = h.page_number ? `Pág. ${h.page_number}${h.page_is_estimated ? " (est.)" : ""}` : "";
    const pct = h.book_progress != null ? `${Math.round(h.book_progress * 100)} %` : "";
    const dt = (h.created_at || "").replace("T", " ").slice(0, 16);
    const isEditing = canWrite() && h.source === "manual" && state.editingHighlightId === h.id;
    const hWithBook = {
      ...h,
      book_id: state.activeBook?.id || h.book_id || "",
      book_title: state.activeBook?.title || "",
      book_author: state.activeBook?.author || "",
      cover_path: state.activeBook?.cover_path || "",
    };
    return `
      <div class="hl-card ${hlColorClass(h.color)}">
        ${isEditing ? `
          <form class="inline-form form-edit-hl" data-hl="${esc(h.id)}" style="margin-top:0">
            <textarea name="quote" required>${esc(h.quote || "")}</textarea>
            <textarea name="note" class="textarea-sm" placeholder="Apunte personal (opcional)">${esc(h.note || "")}</textarea>
            <div class="form-grid-3">
              <input type="number" name="page_number" value="${h.page_number || ""}" placeholder="Página" />
              <input type="text" name="chapter" value="${esc(h.chapter || "")}" placeholder="Capítulo" />
              <select name="color">
                ${[["yellow", "Amarillo"], ["green", "Verde"], ["blue", "Azul"], ["red", "Rojo"]].map(([c, lbl]) => `<option value="${c}" ${h.color === c ? "selected" : ""}>${lbl}</option>`).join("")}
              </select>
            </div>
            <div class="row-actions-end">
              <button type="button" class="btn-secondary btn-sm btn-cancel-edit-hl">Cancelar</button>
              <button type="submit" class="btn-primary btn-sm">Guardar cita</button>
            </div>
          </form>
        ` : `
          <div class="hl-quote">«${esc(h.quote)}»</div>
          ${(h.note || "").trim() ? `
            <div class="hl-note">
              <span class="hl-note-label">Apunte personal</span>
              ${esc(h.note)}
            </div>` : ""}
          <div class="hl-meta">
            <span>${sourceLabel(h.source)}</span>
            ${h.chapter ? `<span>${esc(h.chapter)}</span>` : ""}
            ${pg ? `<span>${pg}</span>` : ""}
            ${pct ? `<span>${pct}</span>` : ""}
            ${dt ? `<span>${esc(dt)}</span>` : ""}
            ${h.source_url ? `<a class="hl-book-link" target="_blank" rel="noopener" href="${esc(h.source_url)}">Play Libros ↗</a>` : ""}
            ${canWrite() && h.source === "manual" ? `<button type="button" class="text-btn btn-edit-hl" data-hl="${esc(h.id)}" style="font-size:12px">Editar</button>` : ""}
            ${canWrite() && h.source === "manual" ? `<button type="button" class="btn-danger-link btn-del-hl" data-hl="${esc(h.id)}">Borrar</button>` : ""}
          </div>
          ${window.MiLibrotecaFeatures ? window.MiLibrotecaFeatures.renderHighlightActionBar(hWithBook) : ""}
        `}
      </div>
    `;
  }

  /* ==================== CITAS Y NOTAS ==================== */
  async function loadSerendipityQuote() {
    const shareBtn = $("#btn-share-random-quote");
    try {
      const data = await apiGet("/api/highlights?random=1");
      const h = data.items && data.items[0];
      state.serendipityQuote = h || null;
      if (shareBtn) shareBtn.disabled = !h;
      if (!h) {
        $("#serendipity-content").innerHTML = `<span class="muted">Sin citas cargadas todavía.</span>`;
        return;
      }
      $("#serendipity-content").innerHTML = `
        <div class="serendipity-quote">«${esc(h.quote)}»</div>
        ${(h.note || "").trim() ? `<div class="hl-note" style="margin-bottom:10px"><span class="hl-note-label">Apunte personal</span>${esc(h.note)}</div>` : ""}
        <div class="hl-meta">
          <a class="hl-book-link" id="serendipity-book-link">${esc(h.book_title)}</a>
          <span>— ${esc(h.book_author)}</span>
          ${h.page_number ? `<span>Pág. ${h.page_number}${h.page_is_estimated ? " (est.)" : ""}</span>` : ""}
          ${h.created_at ? `<span>${esc(h.created_at.slice(0, 10))}</span>` : ""}
        </div>
      `;
      $("#serendipity-book-link").addEventListener("click", () => openBookDetail(h.book_id));
    } catch (_) {
      state.serendipityQuote = null;
      if (shareBtn) shareBtn.disabled = true;
    }
  }

  async function loadQuotes(reset = true) {
    if (reset) state.quotesOffset = 0;
    const src = $("#q-source").value;

    if (src === "goodreads_gdpr") {
      const params = new URLSearchParams();
      const q = ($("#q-search").value || "").trim();
      if (q) params.set("q", q);
      if ($("#q-has-note").checked) params.set("has_note", "1");
      const data = await apiGet(`/api/progress?${params.toString()}`);
      state.quotesTotal = data.total || 0;
      $("#q-count").textContent = `${state.quotesTotal} entrada${state.quotesTotal === 1 ? "" : "s"} de diario`;
      $("#quotes-list").innerHTML = (data.items || []).map(p => `
        <article class="hl-card hl-color-accent">
          <div class="hl-quote">${(p.note_text || "").trim() ? esc(p.note_text) : '<span class="muted">Registro de progreso sin nota</span>'}</div>
          <div class="hl-meta">
            <a class="hl-book-link" data-book="${esc(p.book_id)}">${esc(p.book_title)}</a>
            <span>— ${esc(p.book_author)}</span>
            ${p.page != null ? `<span>Pág. ${p.page}</span>` : ""}
            ${p.percent != null ? `<span>${p.percent} %</span>` : ""}
            ${p.created_at ? `<span>${esc(p.created_at.replace("T", " ").slice(0, 16))}</span>` : ""}
            <span>Diario Goodreads</span>
          </div>
        </article>
      `).join("") || `<p class="muted">No hay entradas que coincidan.</p>`;
      $$("#quotes-list .hl-book-link").forEach(a => a.addEventListener("click", () => openBookDetail(a.dataset.book)));
      $("#btn-quotes-more").classList.add("hidden");
      return;
    }

    const params = new URLSearchParams();
    const q = ($("#q-search").value || "").trim();
    if (q) params.set("q", q);
    if (state.quotesColor) params.set("color", state.quotesColor);
    if (src) params.set("source", src);
    const gen = $("#q-genre").value;
    if (gen) params.set("genre", gen);
    const yr = $("#q-year").value;
    if (yr) params.set("year", yr);
    const tag = $("#q-tag")?.value || "";
    if (tag) params.set("tag", tag);
    if ($("#q-only-fav")?.checked) params.set("favorite", "1");
    if ($("#q-has-note").checked) params.set("has_note", "1");
    params.set("limit", "60");
    params.set("offset", String(state.quotesOffset));

    const data = await apiGet(`/api/highlights?${params.toString()}`);
    state.quotesTotal = data.total || 0;
    $("#q-count").textContent = `${state.quotesTotal.toLocaleString("es-ES")} resultado${state.quotesTotal === 1 ? "" : "s"}`;

    const html = (data.items || []).map(h => {
      const pg = h.page_number ? `Pág. ${h.page_number}${h.page_is_estimated ? " (est.)" : ""}` : "";
      const dt = (h.created_at || "").replace("T", " ").slice(0, 16);
      return `
        <article class="hl-card ${hlColorClass(h.color)}">
          <div class="hl-quote">«${esc(h.quote)}»</div>
          ${(h.note || "").trim() ? `
            <div class="hl-note">
              <span class="hl-note-label">Apunte personal</span>
              ${esc(h.note)}
            </div>` : ""}
          <div class="hl-meta">
            <a class="hl-book-link" data-book="${esc(h.book_id)}">${esc(h.book_title)}</a>
            <span>— ${esc(h.book_author)}</span>
            ${pg ? `<span>${pg}</span>` : ""}
            ${dt ? `<span>${esc(dt)}</span>` : ""}
            <span>${sourceLabel(h.source)}</span>
          </div>
          ${window.MiLibrotecaFeatures ? window.MiLibrotecaFeatures.renderHighlightActionBar(h) : ""}
        </article>
      `;
    }).join("");

    if (reset) {
      $("#quotes-list").innerHTML = html || `<p class="muted">No se encontraron subrayados con esos criterios</p>`;
    } else {
      $("#quotes-list").insertAdjacentHTML("beforeend", html);
    }

    $$("#quotes-list .hl-book-link").forEach(a => {
      if (!a._bound) {
        a._bound = true;
        a.addEventListener("click", () => openBookDetail(a.dataset.book));
      }
    });
    window.MiLibrotecaFeatures?.bindHighlightActions($("#quotes-list"), () => reloadLibrary().then(() => loadQuotes(true)));

    state.quotesOffset += (data.items || []).length;
    const moreBtn = $("#btn-quotes-more");
    if (state.quotesOffset < state.quotesTotal) {
      moreBtn.classList.remove("hidden");
      moreBtn.textContent = `Cargar más (${state.quotesTotal - state.quotesOffset} restantes)`;
    } else {
      moreBtn.classList.add("hidden");
    }
  }

  /* ==================== NAVIGATION & EVENTS ==================== */
  function switchView(viewName, { skipHash = false, scrollTarget = null, instantScroll = false } = {}) {
    closeMobileMenu();
    const prevView = state.activeView;
    state.activeView = viewName;
    state.pendingScrollTarget = scrollTarget || null;
    state.pendingScrollInstant = !!instantScroll;
    $$(".nav-tab").forEach(t => {
      const isAct = t.dataset.view === viewName;
      t.classList.toggle("active", isAct);
      t.setAttribute("aria-selected", String(isAct));
    });
    $$(".view").forEach(v => v.classList.toggle("active", v.id === `view-${viewName}`));
    if (window.innerWidth <= 768 && !scrollTarget) {
      window.scrollTo(0, 0);
    }
    if (viewName === "discover") {
      window.MiLibrotecaFeatures?.renderDiscoverView();
    }
    if (viewName === "quotes" && state.quotesOffset === 0) {
      loadQuotes(true);
    }
    let waitingForAnalyticsRender = false;
    if (viewName === "analytics" && !state.analyticsRendered) {
      state.analyticsRendered = true;
      state.lastAnalyticsCompact = window.innerWidth <= 640;
      waitingForAnalyticsRender = true;
      clearTimeout(state.analyticsRenderTimer);
      state.analyticsRenderTimer = setTimeout(() => {
        state.analyticsRenderTimer = null;
        window.LibraryAnalytics.render(state.books, state.analytics, openBookDetail);
        if (state.pendingScrollTarget && state.activeView === "analytics") {
          const target = state.pendingScrollTarget;
          const instant = state.pendingScrollInstant;
          state.pendingScrollTarget = null;
          scrollToElement(target, { instant });
        }
      }, 40);
    } else if (viewName === "analytics" && state.analyticsRenderTimer) {
      waitingForAnalyticsRender = true;
    }
    if (scrollTarget && !waitingForAnalyticsRender) {
      state.pendingScrollTarget = null;
      scrollToElement(scrollTarget, { instant: instantScroll || prevView !== viewName });
    }
    if (!skipHash) syncUrlHash(false);
  }

  function bindEvents() {
    // Safe cover error fallback (capture phase since img error doesn't bubble)
    document.addEventListener("error", e => {
      const t = e.target;
      if (t && t.tagName === "IMG" && t.dataset && t.dataset.coverFallback === "1") {
        replaceBrokenCoverImg(t);
      }
    }, true);

    window.addEventListener("hashchange", () => {
      if (!state.auth?.requires_login) applyRouteFromHash();
    });

    $$(".nav-tab").forEach(btn => btn.addEventListener("click", () => switchView(btn.dataset.view)));
    $("#brand-home").addEventListener("click", () => switchView("library"));
    $("#brand-home").addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        switchView("library");
      }
    });

    // Hardcover Diff & Sync modal is handled by MiLibrotecaFeatures on #btn-hc-pull

    $("#theme-toggle").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme") || "ink";
      const next = (cur === "paper" || cur === "light") ? "ink" : "paper";
      document.documentElement.setAttribute("data-theme", next);
      syncThemeColorMeta(next);
      localStorage.setItem("milibroteca_theme", next);
      if (state.activeView === "analytics") {
        window.LibraryAnalytics.render(state.books, state.analytics, openBookDetail);
      } else {
        clearTimeout(state.analyticsRenderTimer);
        state.analyticsRenderTimer = null;
        state.analyticsRendered = false;
      }
    });

    // Mobile secondary actions popover
    $("#btn-mobile-more")?.addEventListener("click", e => {
      e.stopPropagation();
      const menu = $("#topbar-secondary");
      const btn = $("#btn-mobile-more");
      if (!menu || !btn) return;
      const willOpen = !menu.classList.contains("is-open");
      menu.classList.toggle("is-open", willOpen);
      btn.setAttribute("aria-expanded", String(willOpen));
    });
    $("#topbar-secondary")?.addEventListener("click", e => {
      if (e.target.closest("button")) closeMobileMenu();
    });
    document.addEventListener("click", e => {
      const menu = $("#topbar-secondary");
      if (!menu || !menu.classList.contains("is-open")) return;
      if (!e.target.closest("#topbar-secondary") && !e.target.closest("#btn-mobile-more")) {
        closeMobileMenu();
      }
    });

    // Advanced filters toggle
    const filterToggle = $("#btn-toggle-filters");
    if (filterToggle) {
      filterToggle.addEventListener("click", () => {
        const panel = $("#advanced-filters");
        const willOpen = panel.classList.contains("hidden");
        panel.classList.toggle("hidden", !willOpen);
        filterToggle.setAttribute("aria-expanded", String(willOpen));
      });
    }

    // Library filters (debounced search input)
    let libSearchTimer;
    $("#lib-search")?.addEventListener("input", () => {
      clearTimeout(libSearchTimer);
      libSearchTimer = setTimeout(renderLibrary, 120);
    });
    ["#f-shelf", "#f-platform", "#f-genre", "#f-fiction", "#f-language", "#f-year", "#f-rating", "#f-custom-shelf", "#f-sort", "#chk-has-hl", "#chk-has-notes", "#chk-has-review", "#chk-no-cover"].forEach(sel => {
      const el = $(sel);
      if (el) el.addEventListener("change", renderLibrary);
    });

    // Add book modal
    $("#btn-add-book-open")?.addEventListener("click", openAddBookModal);
    $("#add-book-close")?.addEventListener("click", closeAddBookModal);
    $("#add-book-backdrop")?.addEventListener("click", closeAddBookModal);
    $("#btn-add-book-cancel")?.addEventListener("click", closeAddBookModal);
    $("#form-add-book")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const fd = new FormData(e.target);
      const payload = {
        title: fd.get("title"),
        author: fd.get("author"),
        shelf: fd.get("shelf"),
        platform: fd.get("platform"),
        language: fd.get("language"),
        primary_genre: fd.get("primary_genre"),
        pages: fd.get("pages"),
        decimal_rating: fd.get("decimal_rating"),
        date_started: fd.get("date_started"),
        date_read: fd.get("date_read"),
        synopsis: fd.get("synopsis"),
      };
      const res = await fetch("/api/books", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await res.json().catch(() => ({}));
      if (res.ok && j.id) {
        closeAddBookModal();
        showToast(`Libro añadido: ${j.title}`);
        await reloadLibrary();
        await openBookDetail(j.id);
      } else {
        showToast(j.error || "No se pudo crear el libro");
      }
    });

    // Reading goal modal
    $("#goal-modal-close")?.addEventListener("click", closeGoalModal);
    $("#goal-modal-backdrop")?.addEventListener("click", closeGoalModal);
    $("#btn-goal-cancel")?.addEventListener("click", closeGoalModal);
    $("#form-goal-modal")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const inp = $("#goal-target-input");
      const year = inp?.dataset.year || String(new Date().getFullYear());
      const target = parseInt(inp?.value || "0", 10) || 0;
      const res = await fetch("/api/goals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ year, target }),
      });
      const j = await res.json().catch(() => ({}));
      if (res.ok) {
        state.readingGoals = j.reading_goals || {};
        closeGoalModal();
        renderKPIs();
        showToast(target > 0 ? `Reto ${year} guardado: ${target} libros` : `Reto ${year} eliminado`);
      } else {
        showToast(j.error || "No se pudo guardar el reto");
      }
    });

    $("#btn-refresh-covers")?.addEventListener("click", startBatchCoverRefresh);

    $("#btn-grid-mode").addEventListener("click", () => {
      state.viewMode = "grid";
      $("#btn-grid-mode").classList.add("active");
      $("#btn-table-mode").classList.remove("active");
      renderLibrary();
    });
    $("#btn-table-mode").addEventListener("click", () => {
      state.viewMode = "table";
      $("#btn-table-mode").classList.add("active");
      $("#btn-grid-mode").classList.remove("active");
      renderLibrary();
    });

    $("#btn-reset-filters").addEventListener("click", () => {
      $("#lib-search").value = "";
      $("#f-shelf").value = "read";
      $("#f-platform").value = "";
      $("#f-genre").value = "";
      $("#f-fiction").value = "";
      $("#f-language").value = "";
      $("#f-year").value = "";
      $("#f-rating").value = "";
      $("#f-custom-shelf").value = "";
      $("#f-sort").value = "date_desc";
      $("#chk-has-hl").checked = false;
      $("#chk-has-notes").checked = false;
      $("#chk-has-review").checked = false;
      if ($("#chk-no-cover")) $("#chk-no-cover").checked = false;
      renderLibrary();
    });

    // Quotes filters
    let qTimer;
    $("#q-search").addEventListener("input", () => {
      clearTimeout(qTimer);
      qTimer = setTimeout(() => loadQuotes(true), 220);
    });
    $$("#q-color-pills .color-pill").forEach(btn => btn.addEventListener("click", () => {
      $$("#q-color-pills .color-pill").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      state.quotesColor = btn.dataset.color;
      loadQuotes(true);
    }));
    ["#q-source", "#q-genre", "#q-year", "#q-tag", "#q-only-fav", "#q-has-note"].forEach(sel => {
      const el = $(sel);
      if (el) el.addEventListener("change", () => loadQuotes(true));
    });
    $("#btn-quotes-more").addEventListener("click", () => loadQuotes(false));
    $("#btn-random-quote").addEventListener("click", loadSerendipityQuote);
    $("#btn-share-random-quote")?.addEventListener("click", () => {
      if (state.serendipityQuote && window.MiLibrotecaFeatures) {
        window.MiLibrotecaFeatures.openShareQuoteModal(state.serendipityQuote);
      }
    });

    // Modal close
    $("#modal-close").addEventListener("click", closeBookModal);
    $("#modal-backdrop").addEventListener("click", closeBookModal);

    // Auth controls
    const usersDialog = $("#users-dialog");
    async function userRequest(path, method = "GET", data) {
      const response = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "No se pudo completar la operación");
      return result;
    }

    async function refreshUsers() {
      const { items } = await userRequest("/api/admin/users");
      const list = $("#users-list");
      list.replaceChildren();
      for (const user of items) {
        const row = document.createElement("li");
        row.textContent = user.username + (user.role === "admin" ? " · Administrador " : " ");
        if (!user.is_primary && user.id !== state.auth.user?.id) {
          const toggle = document.createElement("button");
          toggle.className = "btn-secondary btn-sm";
          toggle.textContent = user.is_active ? "Desactivar" : "Activar";
          toggle.onclick = async () => {
            toggle.disabled = true;
            try {
              await userRequest("/api/admin/users/" + encodeURIComponent(user.id), "PATCH", { is_active: !user.is_active });
              await refreshUsers();
            } catch (error) { $("#users-error").textContent = error.message; }
            finally { toggle.disabled = false; }
          };
          row.append(toggle);
        }
        list.append(row);
      }
    }

    $("#manage-users").onclick = async () => {
      $("#users-error").textContent = "";
      $("#user-submit").textContent = state.auth.needs_admin_setup ? "Crear administrador principal" : "Crear usuario";
      usersDialog.showModal();
      try { await refreshUsers(); } catch (error) { $("#users-error").textContent = error.message; }
    };
    $("#users-close").onclick = () => usersDialog.close();
    $("#user-create").onsubmit = async event => {
      event.preventDefault();
      const form = event.target;
      const setup = state.auth.needs_admin_setup;
      $("#user-submit").disabled = true;
      $("#users-error").textContent = "";
      try {
        await userRequest(setup ? "/api/auth/setup-admin" : "/api/admin/users", "POST", Object.fromEntries(new FormData(form)));
        form.reset();
        if (setup) location.reload();
        else await refreshUsers();
      } catch (error) { $("#users-error").textContent = error.message; }
      finally { $("#user-submit").disabled = false; }
    };

    $("#btn-auth-action")?.addEventListener("click", () => {
      if (state.auth?.authenticated) {
        logoutAuth();
      } else if (state.auth?.admin_login_available) {
        openAuthModal();
      }
    });
    $("#auth-modal-close")?.addEventListener("click", closeAuthModal);
    $("#auth-modal-backdrop")?.addEventListener("click", closeAuthModal);
    $("#btn-auth-modal-cancel")?.addEventListener("click", closeAuthModal);

    $("#form-auth-modal")?.addEventListener("submit", async e => {
      e.preventDefault();
      const inp = $("#auth-modal-password");
      const btn = $("#btn-auth-modal-submit");
      if (btn) btn.disabled = true;
      try {
        await submitAuthPassword(inp?.value || "", $("#auth-modal-error"), async authSt => {
          closeAuthModal();
          await reloadLibrary();
          if (state.activeBook) await openBookDetail(state.activeBook.id);
          if (state.activeView === "quotes") loadQuotes(true);
          showToast(authSt.role === "admin" ? "Modo administrador activado" : "Sesión iniciada");
        });
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    $("#form-auth-gate")?.addEventListener("submit", async e => {
      e.preventDefault();
      const inp = $("#auth-gate-password");
      const btn = $("#btn-auth-gate-submit");
      if (btn) btn.disabled = true;
      try {
        await submitAuthPassword(inp?.value || "", $("#auth-gate-error"), async authSt => {
          if (inp) inp.value = "";
          await reloadLibrary();
          loadSerendipityQuote();
          if (window.location.hash) {
            await applyRouteFromHash();
          }
          showToast(authSt.role === "admin" ? "Bienvenido (modo administrador)" : "Acceso concedido (solo lectura)");
        });
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    document.addEventListener("keydown", e => {
      if (e.key === "Escape") {
        closeMobileMenu();
        if (!$("#share-quote-modal")?.classList.contains("hidden")) window.MiLibrotecaFeatures?.closeShareQuoteModal();
        else if (!$("#auth-modal")?.classList.contains("hidden")) closeAuthModal();
        else if (!$("#add-book-modal")?.classList.contains("hidden")) closeAddBookModal();
        else if (!$("#goal-modal")?.classList.contains("hidden")) closeGoalModal();
        else if (!$("#book-modal").classList.contains("hidden")) closeBookModal();
      }
    });

    // Resize ECharts cleanly (re-render if crossing mobile/desktop chart layout)
    let resizeTimer;
    window.addEventListener("resize", () => {
      if (window.innerWidth > 768) closeMobileMenu();
      if (state.activeView !== "analytics") return;
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        const isCompact = window.innerWidth <= 640;
        if (isCompact !== state.lastAnalyticsCompact) {
          state.lastAnalyticsCompact = isCompact;
          window.LibraryAnalytics?.render(state.books, state.analytics, openBookDetail);
        } else if (window.LibraryAnalytics && window.LibraryAnalytics.resize) {
          window.LibraryAnalytics.resize();
        }
      }, 160);
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
