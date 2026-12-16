/* Librotheca — Frontend SPA */

(function () {
  const fetch = window.LibraryAccounts.fetch;
  const _chartLibPromises = {};
  window.ensureChartLibs = function ensureChartLibs(which = "both") {
    const loadOne = (key, src, check) => {
      if (check()) return Promise.resolve();
      if (!_chartLibPromises[key]) {
        _chartLibPromises[key] = new Promise((resolve, reject) => {
          const s = document.createElement("script");
          s.src = src;
          s.onload = () => resolve();
          s.onerror = err => {
            delete _chartLibPromises[key];
            s.remove();
            reject(err || new Error(`No se pudo cargar ${src}`));
          };
          document.head.appendChild(s);
        });
      }
      return _chartLibPromises[key];
    };
    const jobs = [];
    if (which === "chart" || which === "both") {
      jobs.push(loadOne("chart", "/static/vendor/chart.umd.min.js", () => typeof window.Chart !== "undefined"));
    }
    if (which === "echarts" || which === "both") {
      jobs.push(loadOne("echarts", "/static/vendor/echarts.min.js", () => typeof window.echarts !== "undefined"));
    }
    return Promise.all(jobs);
  };

  const state = {
    books: [],
    analytics: null,
    meta: null,
    taxonomy: { genres: [], non_fiction_genres: [] },
    readingGoals: {},
    activeView: "home",
    lastProfileView: "library",
    viewMode: "grid",
    selectedBooks: new Set(),
    libraryVersion: 0,
    discoverVersion: -1,
    analyticsRendered: false,
    analyticsRenderTimer: null,
    pendingScrollTarget: null,
    pendingScrollInstant: false,
    lastAnalyticsCompact: false,
    quotesOffset: 0,
    quotesTotal: 0,
    highlightCount: 0,
    booksWithHighlights: 0,
    quotesColor: "",
    serendipityQuote: null,
    activeBook: null,
    bookDetailSeq: 0,
    detailFilterColor: "",
    detailOnlyNotes: false,
    detailSearch: "",
    detailSearchTimer: null,
    editingHighlightId: null,
    grReviewsCache: {},
    coverVersions: {},
    coverBooks: new Map(),
    unavailableCovers: new Set(),
    coverTriedUrls: {},
    coversPollTimer: null,
    suppressHashSync: false,
    auth: { can_read: false, can_write: false, requires_login: true },
    libraryOwner: null,
    viewingOther: false,
    canWriteLibrary: false,
    profilePrefs: null,
    hasStats: true,
    hasQuotes: false,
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
    return !!state.auth?.can_write && !!state.canWriteLibrary && !state.viewingOther;
  }

  /* ---------- Navegación principal (paso 1.1) ---------- */
  const PROFILE_VIEWS = new Set(["library", "quotes", "year"]);
  const navForView = view => PROFILE_VIEWS.has(view) ? "profile" : view;

  function moveNavIndicator() {
    const nav = $("#nav-main");
    const ind = nav?.querySelector(".nav-ind");
    const tab = nav?.querySelector(".nav-tab.active");
    if (!ind) return;
    if (!tab || !tab.offsetWidth) {
      ind.style.opacity = "0";
      return;
    }
    const mobile = window.matchMedia("(max-width: 768px)").matches;
    const width = mobile ? 24 : Math.max(0, tab.offsetWidth - 24);
    const left = tab.offsetLeft + (tab.offsetWidth - width) / 2;
    ind.style.opacity = "1";
    ind.style.width = width + "px";
    ind.style.transform = `translateX(${left}px)`;
  }

  function setTheme(theme) {
    const next = theme === "paper" ? "paper" : "ink";
    document.documentElement.setAttribute("data-theme", next);
    syncThemeColorMeta(next);
    $$("#theme-toggle [data-theme-set]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.themeSet === next)));
    try { localStorage.setItem("milibroteca_theme", next); } catch (_) {}
    if (state.activeView === "analytics") {
      window.LibraryAnalytics?.render(state.books, state.analytics, openBookDetail);
    } else {
      clearTimeout(state.analyticsRenderTimer);
      state.analyticsRenderTimer = null;
      state.analyticsRendered = false;
    }
    window.BookDive?.onThemeChange();
    if (isBookPageOpen() && state.bookAmbient) {
      const veil = $("#bk-veil");
      if (veil) veil.style.background = veilBackground(state.bookAmbient);
    }
  }

  function currentTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "ink";
    return cur === "paper" || cur === "light" ? "paper" : "ink";
  }

  const accountItems = () => $$("#account-menu .menu-item").filter(el => el.getClientRects().length);

  function openAccountMenu({ focusLast = false } = {}) {
    const menu = $("#account-menu");
    if (!menu || menu.classList.contains("is-open")) return;
    window.MiLibrotecaFeatures?.closeTopFeatureModal?.();
    menu.classList.add("is-open");
    $("#account-scrim")?.classList.add("is-open");
    $("#btn-account-menu").setAttribute("aria-expanded", "true");
    const items = accountItems();
    (focusLast ? items.at(-1) : items[0])?.focus({ preventScroll: true });
  }

  function closeAccountMenu(returnFocus = false) {
    const menu = $("#account-menu");
    if (!menu?.classList.contains("is-open")) return false;
    menu.classList.remove("is-open");
    $("#account-scrim")?.classList.remove("is-open");
    $("#btn-account-menu").setAttribute("aria-expanded", "false");
    if (returnFocus) $("#btn-account-menu").focus({ preventScroll: true });
    return true;
  }

  function bindAccountMenu() {
    const btn = $("#btn-account-menu");
    const menu = $("#account-menu");
    btn.addEventListener("click", () => (menu.classList.contains("is-open") ? closeAccountMenu(true) : openAccountMenu()));
    btn.addEventListener("keydown", e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        openAccountMenu({ focusLast: e.key === "ArrowUp" });
      }
    });
    menu.addEventListener("keydown", e => {
      const items = accountItems();
      const i = items.indexOf(document.activeElement);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const step = e.key === "ArrowDown" ? 1 : -1;
        items[(i + step + items.length) % items.length]?.focus();
      } else if (e.key === "Home" || e.key === "End") {
        e.preventDefault();
        (e.key === "Home" ? items[0] : items.at(-1))?.focus();
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeAccountMenu(true);
      } else if (e.key === "Tab") {
        closeAccountMenu(false);
      }
    });
    // Las acciones del menú abren su propio diálogo: el menú se cierra antes.
    menu.addEventListener("click", e => {
      if (e.target.closest(".menu-item")) closeAccountMenu(false);
    });
    $("#account-scrim").addEventListener("click", () => closeAccountMenu(true));
    document.addEventListener("pointerdown", e => {
      if (menu.classList.contains("is-open") && !e.target.closest("#account-menu, #btn-account-menu")) closeAccountMenu(false);
    });
    $$("#theme-toggle [data-theme-set]").forEach(b => b.addEventListener("click", () => setTheme(b.dataset.themeSet)));
  }

  function filterLibraryByAuthor(author) {
    $("#lib-search").value = author;
    $("#f-shelf").value = "all";
    renderLibrary();
    switchView("library");
  }

  function syncThemeColorMeta(theme) {
    const meta = $("#meta-theme-color");
    if (!meta) return;
    meta.setAttribute("content", (theme === "paper" || theme === "light") ? "#f4f5f7" : "#121418");
  }

  function buildCoverSrc(coverPath, bookId, remote) {
    const known = state.coverBooks.get(bookId);
    const local = coverPath || known?.cover_path;
    if (local && !(known?.cover_missing && local === known.cover_path)) {
      const base = "/" + local.split("/").map(encodeURIComponent).join("/");
      const ver = bookId ? state.coverVersions[bookId] : 0;
      const params = new URLSearchParams();
      if (ver) params.set("v", String(ver));
      if (state.viewingOther && state.libraryOwner?.username) {
        params.set("u", state.libraryOwner.username);
      }
      const q = params.toString();
      return q ? `${base}?${q}` : base;
    }
    const url = remote || known?.cover_url;
    return url && /^https:\/\//.test(url) && !state.unavailableCovers.has(url) ? url : "";
  }

  function coverFallback(title, author) {
    const variation = Array.from(title || "").reduce((n, c) => n + c.codePointAt(0), 0) % 3;
    return `<span class="cover-fallback cloth-${variation}">
      <span class="cover-fallback-title">${esc(title)}</span>
      <svg class="cover-imprint" aria-hidden="true" fill="currentColor"><use href="#nivola-mark"/></svg>
      <span class="cover-fallback-author">${esc(author || "")}</span>
    </span>`;
  }

  function buildCoverImgHtml(book, { lazy = false } = {}) {
    const id = book.library_book_id || book.id;
    const coverSrc = buildCoverSrc(book.cover_path, id, book.cover_url);
    if (!coverSrc) return coverFallback(book.title, book.author);
    return `<img src="${esc(coverSrc)}" alt="${esc(book.title)}" data-cover-fallback="1"
      referrerpolicy="no-referrer" data-author="${esc(book.author || "")}"${lazy ? ' loading="lazy"' : ""} />`;
  }

  function replaceBrokenCoverImg(img) {
    if (!img.parentNode) return;
    if (img.src.startsWith("https://") && new URL(img.src).origin !== location.origin) {
      state.unavailableCovers.add(img.src);
      updateMissingCoversBadge();
    }
    img.outerHTML = coverFallback(img.getAttribute("alt"), img.dataset.author);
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
      state.coverBooks.set(bookId, targetBook);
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

    // Solo la portada de la ficha abierta (y su velo)
    const detailCover = $("#book-body .bk-cover");
    if (detailCover && state.activeBook && state.activeBook.id === bookId) {
      detailCover.innerHTML = buildCoverImgHtml(targetBook);
      paintBookVeil();
    }

    // La portada nueva puede sacar el libro del filtro «Sin portada».
    if ($("#chk-no-cover")?.checked) {
      renderLibrary();
    } else {
      const selector = state.viewMode === "grid" ? "#library-grid .book-card" : "#library-table-body tr";
      const item = $$(selector).find(el => el.dataset.book === bookId);
      const cover = item?.querySelector(".cover-wrap, .book-thumb");
      if (cover) cover.innerHTML = buildCoverImgHtml(targetBook, { lazy: true });
    }
    if (targetBook.shelf === "currently-reading") {
      window.NivolaHome?.render();
    }
    if (state.activeView === "year") {
      window.BookYear?.render();
    }
  }

  const $ = sel => document.querySelector(sel);
  const $$ = sel => Array.from(document.querySelectorAll(sel));

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function safeHttpUrl(u) {
    const s = String(u ?? "").trim();
    return /^https?:\/\//i.test(s) ? s : "";
  }

  // Aviso breve. Con `action` muestra un botón (por ejemplo «Deshacer») y dura más.
  function showToast(msg, { action = "", onAction = null } = {}) {
    const t = $("#toast");
    const btn = $("#toast-action");
    $("#toast-text").textContent = msg;
    btn.textContent = action;
    btn.classList.toggle("hidden", !action);
    btn.onclick = action ? () => {
      t.classList.add("hidden");
      clearTimeout(t._timer);
      onAction?.();
    } : null;
    t.classList.remove("hidden");
    clearTimeout(t._timer);
    t._timer = setTimeout(() => t.classList.add("hidden"), action ? 6000 : 2800);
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

  /* ---- Controles del paso 0.2: nota con medias estrellas y slider de progreso ---- */
  const RATING_WORDS = [
    [5, "De cabecera"], [4.5, "Imprescindible"], [3.5, "Muy bueno"], [3, "Bueno"],
    [2.5, "Correcto"], [2, "Irregular"], [1, "Flojo"], [0.5, "Muy flojo"],
  ];
  const ratingWord = v => (v > 0 ? (RATING_WORDS.find(([min]) => v >= min) || RATING_WORDS[RATING_WORDS.length - 1])[1] : "Sin nota");
  const formatRatingValue = v => (v > 0 ? String(Math.round(v * 100) / 100).replace(".", ",") : "—");

  // Selector de nota: un input oculto guarda el valor para que FormData lo envíe igual que antes.
  function mountRatingInput(el, value, onChange = null) {
    if (!el) return;
    const name = el.dataset.name || "decimal_rating";
    const labelled = el.dataset.labelledby ? `aria-labelledby="${esc(el.dataset.labelledby)}"` : 'aria-label="Tu nota"';
    const star = `<span class="rating-input-star">`
      + `<svg class="is-empty" viewBox="1 1 12 12" aria-hidden="true"><path d="${STAR_PATH_D}"/></svg>`
      + `<svg class="is-fill" viewBox="1 1 12 12" aria-hidden="true"><path d="${STAR_PATH_D}"/></svg></span>`;
    el.innerHTML = `<input type="hidden" name="${esc(name)}" />`
      + `<span class="rating-input-stars" role="slider" tabindex="0" aria-valuemin="0" aria-valuemax="5" ${labelled}>${star.repeat(5)}</span>`
      + `<span class="rating-input-value">—</span>`
      + `<span class="rating-input-word"></span>`
      + `<button type="button" class="btn-ghost btn-sm" data-rating-clear>Quitar nota</button>`;
    const hidden = el.querySelector("input");
    const starsEl = el.querySelector(".rating-input-stars");
    const stars = [...el.querySelectorAll(".rating-input-star")];
    const valueEl = el.querySelector(".rating-input-value");
    const wordEl = el.querySelector(".rating-input-word");
    const clearBtn = el.querySelector("[data-rating-clear]");
    let current = Number(value) > 0 ? Math.min(5, Number(value)) : 0;

    const show = (v, preview = false) => {
      stars.forEach((s, i) => s.style.setProperty("--f", Math.max(0, Math.min(1, v - i))));
      valueEl.textContent = formatRatingValue(v);
      wordEl.textContent = ratingWord(v);
      starsEl.classList.toggle("is-preview", preview);
    };
    const set = (v, silent = false) => {
      const prev = current;
      current = Math.max(0, Math.min(5, v));
      hidden.value = current ? String(current) : "";
      show(current);
      starsEl.setAttribute("aria-valuenow", String(current));
      starsEl.setAttribute("aria-valuetext", current ? `${formatRatingValue(current)} de 5, ${ratingWord(current)}` : "Sin nota");
      clearBtn.hidden = !current;
      if (onChange && !silent && current !== prev) onChange(current);
    };
    // La mitad izquierda de cada estrella vale media
    const valueAt = x => {
      for (let i = 0; i < stars.length; i++) {
        const r = stars[i].getBoundingClientRect();
        if (x < r.left + r.width / 2) return i + 0.5;
        if (x <= r.right + 2) return i + 1;
      }
      return 5;
    };
    const step = d => set(Math.round((current + d) * 2) / 2);

    starsEl.addEventListener("pointermove", e => { if (e.pointerType === "mouse") show(valueAt(e.clientX), true); });
    starsEl.addEventListener("pointerleave", () => show(current));
    starsEl.addEventListener("click", e => { const v = valueAt(e.clientX); set(v === current ? 0 : v); });
    starsEl.addEventListener("keydown", e => {
      if (e.key === "ArrowRight" || e.key === "ArrowUp") { e.preventDefault(); step(0.5); }
      else if (e.key === "ArrowLeft" || e.key === "ArrowDown") { e.preventDefault(); step(-0.5); }
      else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); set(0); }
    });
    clearBtn.addEventListener("click", () => { set(0); starsEl.focus(); });
    set(current, true);
  }

  // Última página conocida del diario (por fecha), para arrancar el slider ahí
  function lastProgressPage(b) {
    const pages = Number(b.pages) || 0;
    const latest = (b.progress_updates || [])
      .filter(p => p.page != null || p.percent != null)
      .sort((x, y) => String(y.created_at || "").localeCompare(String(x.created_at || "")))[0];
    if (!latest || !pages) return 0;
    const page = latest.page != null ? Number(latest.page) : Math.round(Number(latest.percent) * pages / 100);
    return Math.max(0, Math.min(pages, page || 0));
  }

  // Relleno petróleo del slider de progreso hasta el valor actual
  function syncRangeFill(input) {
    if (!input) return;
    const min = Number(input.min) || 0;
    const max = Number(input.max) || 100;
    const pct = max > min ? ((Number(input.value) - min) / (max - min)) * 100 : 0;
    input.style.setProperty("--range-p", `${Math.max(0, Math.min(100, pct))}%`);
  }
  document.addEventListener("input", e => {
    if (e.target instanceof HTMLInputElement && e.target.classList.contains("progress-range")) syncRangeFill(e.target);
  });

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
      paused: "Pausado",
      forgotten: "Abandonado",
    }[s] || s || "—";
  }

  const DNF_REASONS = [
    ["momento", "No era el momento"],
    ["ritmo", "El ritmo"],
    ["estilo", "El estilo"],
    ["tema", "El tema no me interesa"],
    ["otro", "Otro"],
  ];
  const DNF_APPROX = [
    ["Apenas empecé", 5],
    ["Primer cuarto", 20],
    ["Hacia la mitad", 50],
    ["Último tramo", 80],
    ["Casi al final", 95],
  ];

  function dnfPositionText(b) {
    const parts = [];
    if (b.dnf_page) parts.push(`pág. ${b.dnf_page}${b.pages ? ` de ${b.pages}` : ""}`);
    if (b.dnf_percent != null) parts.push(`${Math.round(b.dnf_percent)} %`);
    return parts.join(" · ");
  }

  // Asks where the reader stopped. Resolves to the fields to save, or null if cancelled.
  function askStop(book, kind) {
    const pre = kind === "pause" ? "paused" : "dnf";
    const dlg = $("#dnf-dialog");
    if (!dlg || typeof dlg.showModal !== "function") return Promise.resolve({});
    const slider = $("#dnf-slider"), readout = $("#dnf-readout"), sub = $("#dnf-readout-sub");
    const pageWrap = $("#dnf-page-wrap"), pageInput = $("#dnf-page");
    let mode = "percent", percent = book[`${pre}_percent`] ?? 0, reason = kind === "pause" ? "" : (book.dnf_reason || ""), approx = null;
    const pages = book.pages || 0;
    $("#dnf-book").textContent = book.title;
    dlg.classList.toggle("is-pause", kind === "pause");
    dlg.classList.toggle("is-abandon", kind !== "pause");
    $("#dnf-title").textContent = kind === "pause" ? "¿Por dónde vas?" : "¿Hasta dónde has aguantado?";
    $("#dnf-save").textContent = kind === "pause" ? "Pausar libro" : "Abandonar libro";
    $("#dnf-skip").textContent = kind === "pause" ? "Pausar sin indicar" : "Abandonar sin indicar";
    $("#dnf-reason-box").classList.toggle("hidden", kind === "pause");

    const sync = () => {
      const inPage = mode === "page" && pages;
      slider.max = inPage ? pages : 100;
      slider.value = inPage ? Math.round(percent * pages / 100) : percent;
      pageInput.value = pages ? Math.round(percent * pages / 100) : "";
      readout.textContent = inPage ? `pág. ${Math.round(percent * pages / 100)}` : `${Math.round(percent)} %`;
      sub.textContent = pages ? (inPage ? `${Math.round(percent)} %` : `pág. ${Math.round(percent * pages / 100)} de ${pages}`) : "";
      syncRangeFill(slider);
      $$("#dnf-approx button").forEach(btn => btn.classList.toggle("active", Number(btn.dataset.pct) === approx));
    };
    const setMode = m => {
      mode = m;
      $$("#dnf-form [data-mode]").forEach(btn => btn.classList.toggle("active", btn.dataset.mode === m));
      $('#dnf-form [data-pane="slider"]').classList.toggle("hidden", m === "approx");
      $('#dnf-form [data-pane="approx"]').classList.toggle("hidden", m !== "approx");
      pageWrap.classList.toggle("hidden", m !== "page");
      sync();
    };
    $("#dnf-approx").innerHTML = DNF_APPROX.map(([lbl, pct]) => `<button type="button" class="toggle-chip" data-pct="${pct}">${esc(lbl)}</button>`).join("");
    $("#dnf-reasons").innerHTML = DNF_REASONS.map(([k, lbl]) => `<button type="button" class="toggle-chip ${reason === k ? "active" : ""}" data-reason="${k}">${esc(lbl)}</button>`).join("");

    return new Promise(resolve => {
      let result = null;
      const ac = new AbortController();
      const on = (sel, ev, fn) => $(sel).addEventListener(ev, fn, { signal: ac.signal });
      on("#dnf-slider", "input", () => { percent = mode === "page" && pages ? slider.value * 100 / pages : Number(slider.value); approx = null; sync(); });
      on("#dnf-page", "input", () => { if (pages && pageInput.value !== "") { percent = Math.min(100, Number(pageInput.value) * 100 / pages); sync(); } });
      on("#dnf-form", "click", e => {
        const m = e.target.closest("[data-mode]");
        if (m) return setMode(m.dataset.mode);
        const a = e.target.closest("#dnf-approx button");
        if (a) { approx = Number(a.dataset.pct); percent = approx; return sync(); }
        const r = e.target.closest("[data-reason]");
        if (r) {
          reason = reason === r.dataset.reason ? "" : r.dataset.reason;
          $$("#dnf-reasons button").forEach(btn => btn.classList.toggle("active", btn.dataset.reason === reason));
        }
      });
      on("#dnf-form", "submit", e => {
        e.preventDefault();
        result = { [`${pre}_percent`]: Math.round(percent * 10) / 10 };
        if (kind !== "pause") result.dnf_reason = reason;
        if (pages) result[`${pre}_page`] = Math.round(percent * pages / 100);
        dlg.close();
      });
      on("#dnf-skip", "click", () => { result = kind === "pause" ? {} : { dnf_reason: reason }; dlg.close(); });
      on("#dnf-close", "click", () => dlg.close());
      dlg.addEventListener("close", () => { ac.abort(); resolve(result); }, { once: true });
      setMode("percent");
      dlg.showModal();
    });
  }

  // Where the reader left the book (abandoned or paused), as {percent, page} or null.
  function stopPoint(b) {
    const pre = b.shelf === "paused" ? "paused" : "dnf";
    const percent = b[`${pre}_percent`], page = b[`${pre}_page`];
    if (percent == null && !page) return null;
    return { percent: percent ?? (b.pages ? page * 100 / b.pages : null), page };
  }

  // Asks how to pick the book back up. Resolves to {choice, percent} or null if cancelled.
  function askResume(book) {
    const dlg = $("#resume-dialog");
    if (!dlg || typeof dlg.showModal !== "function") return Promise.resolve({ choice: "continue", percent: null });
    const stop = stopPoint(book);
    const pages = book.pages || 0;
    const BACK = 10;
    const fmt = pct => pct == null ? "" : (pages ? `pág. ${Math.round(pct * pages / 100)} · ` : "") + `${Math.round(pct)} %`;
    $("#resume-book").textContent = book.title;
    $("#resume-where").textContent = stop ? `Lo dejaste en ${fmt(stop.percent) || `pág. ${stop.page}`}.` : "No guardaste dónde lo dejaste.";
    const backPct = stop && stop.percent != null ? Math.max(0, stop.percent - BACK) : null;
    const opts = [
      ["continue", "Seguir donde lo dejé", stop ? fmt(stop.percent) : ""],
      ["back", "Retroceder un poco", backPct != null ? `${fmt(backPct)} (${BACK} % atrás)` : "Necesitas haber guardado dónde lo dejaste"],
      ["start", "Volver al principio", "Empezar de cero"],
    ];
    $("#resume-options").innerHTML = opts.map(([k, lbl, hint], i) => `
      <label class="resume-opt ${k === "back" && backPct == null ? "is-disabled" : ""}">
        <input type="radio" name="resume-choice" value="${k}" ${i === 0 ? "checked" : ""} ${k === "back" && backPct == null ? "disabled" : ""} />
        <span><strong>${esc(lbl)}</strong><small>${esc(hint)}</small></span>
      </label>`).join("");
    return new Promise(resolve => {
      let result = null;
      const ac = new AbortController();
      $("#resume-form").addEventListener("submit", e => {
        e.preventDefault();
        const choice = $("#resume-form input[name=resume-choice]:checked")?.value || "continue";
        result = { choice, percent: choice === "start" ? 0 : choice === "back" ? backPct : (stop ? stop.percent : null) };
        dlg.close();
      }, { signal: ac.signal });
      $("#resume-close").addEventListener("click", () => dlg.close(), { signal: ac.signal });
      dlg.addEventListener("close", () => { ac.abort(); resolve(result); }, { once: true });
      dlg.showModal();
    });
  }

  async function resumeBook(book) {
    const pick = await askResume(book);
    if (!pick) return;
    const ok = await changeShelf(book, "currently-reading");
    if (!ok || pick.percent == null) return;
    const body = { percent: Math.round(pick.percent), note_text: { continue: "Retomado donde lo dejé", back: "Retomado unos pasos atrás", start: "Vuelve a empezar" }[pick.choice] };
    if (book.pages) body.page = Math.round(pick.percent * book.pages / 100);
    await fetch(`/api/books/${encodeURIComponent(book.id)}/progress`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    await reloadLibrary();
    if (state.activeBook?.id === book.id) await openBookDetail(book.id, { skipHash: true });
  }

  async function changeShelf(book, shelf, extra = {}) {
    const res = await fetch(`/api/books/${encodeURIComponent(book.id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ shelf, ...extra }),
    });
    if (!res.ok) {
      const j = await res.json().catch(() => ({}));
      showToast(j.error || "No se pudo cambiar el estado");
      return false;
    }
    await reloadLibrary();
    if (state.activeBook?.id === book.id) await openBookDetail(book.id, { skipHash: true });
    return true;
  }

  function colorLabel(c) {
    return { yellow: "Ámbar", green: "Malva", blue: "Petróleo", red: "Rosa", pink: "Rosa", none: "Sin marcador" }[c] || "Ámbar";
  }

  const highlightColors = ["yellow", "green", "blue", "red", "none"];

  function markerColor(color) {
    if (color === "pink") return "red";
    return highlightColors.includes(color) ? color : "none";
  }

  function markerOptions(color = "yellow") {
    return highlightColors.map(c =>
      `<option value="${c}" ${markerColor(color) === c ? "selected" : ""}>${colorLabel(c)}</option>`
    ).join("");
  }

  function editorialQuote(h) {
    const color = markerColor(h.color);
    const marked = color !== "none";
    const quote = esc(h.quote);
    const text = marked ? `<mark class="hl-color-${color}" title="${colorLabel(color)}">${quote}</mark>` : quote;
    return `<blockquote class="hl-quote"><span class="quote-open">«</span>${text}»</blockquote>`;
  }

  function sourceBook(item) {
    return bookByline({ id: item.book_id, title: item.book_title, author: item.book_author, cover_path: item.cover_path });
  }

  function sourceLabel(s) {
    return { kobo: "Kobo", gpb: "Play Libros", manual: "Manual", ebook: "Lector", kindle: "Kindle", goodreads: "Goodreads" }[s] || s;
  }

  async function apiGet(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  function buildCurrentHash() {
    if (state.activeBook && isBookPageOpen()) {
      return `#book/${encodeURIComponent(state.activeBook.id)}`;
    }
    if (state.activeView === "year" && window.BookYear.selection()) return "#year?y=" + window.BookYear.selection();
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
      if (state.activeView !== "home") switchView("home", { skipHash: true });
      return;
    }
    state.suppressHashSync = true;
    try {
      if (raw.startsWith("book/")) {
        let bookId;
        try { bookId = decodeURIComponent(raw.slice(5)); } catch (_) { bookId = ""; }
        if (!state.coverBooks.has(bookId)) {
          history.replaceState(null, "", "#library");
          switchView("library", { skipHash: true });
          return;
        }
        if (bookId && (!state.activeBook || state.activeBook.id !== bookId)) {
          await openBookDetail(bookId, { skipHash: true });
        }
        return;
      }
      if (state.activeBook) closeBookModal({ skipHash: true });
      const [viewPart, queryPart] = raw.split("?", 2);
      const validViews = new Set(["home", "library", "discover", "quotes", "analytics", "year"]);
      let view = validViews.has(viewPart) ? viewPart : "home";
      let scrollTarget = null;
      if (!validViews.has(viewPart)) {
        const resolved = resolveAnchorRoute(viewPart, validViews);
        if (resolved) {
          view = resolved.view;
          scrollTarget = resolved.targetEl;
        }
      }
      if (view === "quotes" && state.hasQuotes && queryPart) {
        const p = new URLSearchParams(queryPart);
        if (p.has("tag") && $("#q-tag")) $("#q-tag").value = p.get("tag") || "";
        if (p.has("q") && $("#q-search")) $("#q-search").value = p.get("q") || "";
        state.quotesOffset = 0;
      }
      if (view === "year" && queryPart) window.BookYear.select(new URLSearchParams(queryPart).get("y"));
      const changedView = state.activeView !== view;
      const customQuotesLoad = view === "quotes" && state.hasQuotes && !!queryPart;
      switchView(view, { skipHash: true, scrollTarget, instantScroll: changedView, skipQuotesLoad: customQuotesLoad });
      if (customQuotesLoad) {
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
    switchView("quotes", { skipHash: true, skipQuotesLoad: true });
    loadQuotes(true);
    syncUrlHash(false);
  }

  async function init() {
    bindEvents();
    let savedTheme;
    try { savedTheme = localStorage.getItem("milibroteca_theme"); } catch (_) {}
    const resolvedTheme = (savedTheme === "paper" || savedTheme === "light") ? "paper" : "ink";
    document.documentElement.setAttribute("data-theme", resolvedTheme);
    syncThemeColorMeta(resolvedTheme);
    $$("#theme-toggle [data-theme-set]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.themeSet === resolvedTheme)));

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }

    if (window.MiLibrotecaFeatures) {
      window.MiLibrotecaFeatures.init({
        getBooks: () => state.books,
        getAnalytics: () => state.analytics,
        getGenres: getGenreOptions,
        quoteOptions: id => ({
          local: !!state.auth.local_context && canWrite(),
          adjacent: state.coverBooks?.get(id)?.highlight_count > 1,
          related: state.booksWithHighlights > 1,
        }),
        getMeta: () => state.meta,
        getHcUsername,
        openBook: openBookDetail,
        reloadLibrary,
        showToast,
        buildCoverSrc,
        buildCoverImgHtml,
        canWrite,
        navigateToQuotesByTag,
        navigate: view => switchView(view),
        filterByAuthor: filterLibraryByAuthor,
        getTheme: currentTheme,
        setTheme,
        closeAccountMenu,
      });
    }

    if (window.BookDive) {
      window.BookDive.init({
        openBook: openBookDetail,
        reloadLibrary,
        showToast,
        buildCoverSrc,
        buildCoverImgHtml,
        canWrite,
        switchToDiscover: () => switchView("discover"),
      });
    }

    window.NivolaHome.init({
      esc, canWrite, buildCoverImgHtml, syncRangeFill, changeShelf, reloadLibrary, markerColor, switchView,
      state: () => state,
      openBook: id => openBookDetail(id),
      toast: showToast,
      saveGoal,
      onBooksChanged: () => {
        renderLibrary();
        window.NivolaHome.renderPulse();
      },
      showPending: () => {
        $("#f-shelf").value = "to-read";
        renderLibrary();
        switchView("library");
      },
      openAnnual: year => {
        window.BookYear.select(year);
        switchView("year");
      },
    });

    window.BookYear.init({
      esc, buildCoverSrc, buildCoverImgHtml, openBook: openBookDetail,
      getData: () => ({ books: state.books, wrapped: state.analytics?.wrapped, goals: state.readingGoals }),
      onChange: () => syncUrlHash(true),
      goLibrary: () => switchView("library"),
    });

    await window.LibraryAccounts.init({
      loadLibrary: async auth => {
        state.auth = auth;
        await reloadLibrary();
      },
      getBooks: () => state.books,
      reloadLibrary,
      showToast,
      onImported: async (isCsv, diary) => {
        if (isCsv) {
          $("#lib-search").value = "";
          $("#f-shelf").value = "all";
        } else {
          state.serendipityQuote = null;
          state.quotesColor = "";
          $$("#q-color-pills button").forEach(b => b.classList.toggle("active", !b.dataset.color));
          $("#q-search").value = $("#q-year").value = $("#q-genre").value = $("#q-tag").value = "";
          $("#q-has-note").checked = $("#q-only-fav").checked = false;
          $("#q-source").value = diary ? "goodreads_gdpr" : "";
        }
        state.quotesOffset = 0;
        await reloadLibrary();
        switchView(isCsv || !state.hasQuotes ? "library" : "quotes");
      },
    });
    if (window.location.hash && state.auth.can_read && !document.body.classList.contains("access-pending")) {
      await applyRouteFromHash();
    }
  }

  async function reloadLibrary() {
    const data = await apiGet("/api/library");
    state.libraryVersion++;
    if (state.libraryOwner?.id !== data.library_owner?.id) state.selectedBooks.clear();
    state.books = (data.books || []).map(b => ({
      ...b,
      _searchHay: `${b.title || ""} ${b.author || ""} ${b.publisher || ""} ${b.primary_genre || ""} ${b.my_review || ""} ${b.synopsis || ""} ${(b.custom_shelves || []).join(" ")}`.toLowerCase(),
    }));
    state.coverBooks = new Map(state.books.map(b => [b.id, b]));
    state.analytics = data.analytics || {};
    state.meta = data.meta || {};
    state.taxonomy = data.taxonomy || { genres: [], non_fiction_genres: [] };
    state.readingGoals = data.reading_goals || {};
    state.libraryOwner = data.library_owner || state.auth.user || null;
    state.viewingOther = Boolean(data.is_viewing_other);
    state.canWriteLibrary = Boolean(data.can_write_library);
    state.profilePrefs = data.profile_prefs || null;
    state.hasStats = !(state.viewingOther && state.profilePrefs && state.profilePrefs.show_stats === false);
    window.LibraryAccounts?.updateProfileBanner?.(data);
    document.body.classList.toggle("is-readonly", !canWrite());
    document.body.classList.toggle("viewing-other", state.viewingOther);
    clearTimeout(state.analyticsRenderTimer);
    state.analyticsRenderTimer = null;
    state.analyticsRendered = false;
    state.quotesOffset = 0;
    if (state.serendipityQuote && !state.coverBooks.has(state.serendipityQuote.book_id)) {
      state.serendipityQuote = null;
    }

    const readBooks = state.books.filter(b => b.shelf === "read");

    const ownerName = state.libraryOwner?.display_name || state.libraryOwner?.username || "";
    state.highlightCount = state.books.reduce((n, b) => n + (b.highlight_count || 0), 0);
    state.booksWithHighlights = state.books.filter(b => b.highlight_count > 0).length;
    const hasHighlights = state.highlightCount > 0;
    $("#serendipity-box").classList.toggle("hidden", state.highlightCount < 2);
    const hasDiary = state.books.some(b => b.progress_count);
    state.hasQuotes = hasHighlights || hasDiary;
    document.body.classList.toggle("no-highlights", !hasHighlights);
    document.body.classList.toggle("no-diary", !hasDiary);
    document.body.classList.toggle("no-hours", !state.books.some(b => b.reading_seconds));
    document.body.classList.toggle("empty-library", !state.books.length);
    $("#library-welcome").classList.toggle("hidden", state.books.length > 0 || !canWrite());
    $(".profile-subtab[data-view=quotes]").classList.toggle("hidden", !state.hasQuotes);
    $("#subtab-quotes-label").textContent = hasHighlights ? "Citas" : "Diario";
    $(".nav-tab[data-nav=analytics]").classList.toggle("hidden", !state.hasStats);
    $(".profile-subtab[data-view=year]").classList.toggle("hidden", !state.hasStats);
    $("#subtab-year-label").textContent = state.viewingOther ? "Su año" : "Tu año";
    $("#nav-profile-label").textContent = state.viewingOther ? "Perfil" : "Mi perfil";
    const yearHeading = $("#view-year h1");
    if (yearHeading) {
      yearHeading.textContent = state.viewingOther && ownerName ? `Año de ${ownerName}` : "Tu año en libros";
    }
    const hideNotesFilter = Boolean(state.viewingOther && state.profilePrefs && !state.profilePrefs.show_notes);
    if (hideNotesFilter) state.detailOnlyNotes = false;
    $("#q-has-note")?.closest("label")?.classList.toggle("hidden", hideNotesFilter);
    if (hideNotesFilter && $("#q-has-note")) $("#q-has-note").checked = false;
    $("#chk-has-notes")?.closest("label")?.classList.toggle("hidden", hideNotesFilter);
    if (hideNotesFilter && $("#chk-has-notes")) $("#chk-has-notes").checked = false;
    const hideReviewsFilter = Boolean(state.viewingOther && state.profilePrefs && !state.profilePrefs.show_reviews);
    $("#chk-has-review")?.closest("label")?.classList.toggle("hidden", hideReviewsFilter);
    if (hideReviewsFilter && $("#chk-has-review")) $("#chk-has-review").checked = false;
    const sources = state.analytics?.colors?.by_source || {};
    for (const opt of $("#q-source").options) {
      opt.hidden = opt.value === "goodreads_gdpr" ? !hasDiary : !!opt.value && !sources[opt.value];
      if (opt.selected && opt.hidden) $("#q-source").value = "";
    }
    $("#q-source").classList.toggle("hidden", !hasDiary && Object.keys(sources).length < 2);
    $("#q-source option[value='']").textContent = hasDiary ? "Todas las citas" : "Todas las fuentes";
    if (!hasHighlights && hasDiary) $("#q-source").value = "goodreads_gdpr";
    if (!hasDiary && $("#q-source").value === "goodreads_gdpr") $("#q-source").value = "";
    if (!hasHighlights) {
      $("#chk-has-hl").checked = $("#chk-has-notes").checked = false;
      state.serendipityQuote = null;
    }
    if (!readBooks.length && $("#f-shelf").value === "read") $("#f-shelf").value = "all";

    const hcUser = getHcUsername();
    const hcTitle = $("#hc-modal-title");
    if (hcTitle) hcTitle.textContent = hcUser ? `Sincronización Goodreads y Hardcover (@${hcUser})` : "Sincronización Goodreads y Hardcover";
    const hcCol = $("#hc-col-user");
    if (hcCol) hcCol.textContent = hcUser ? `Hardcover @${hcUser}` : "Hardcover";

    populateFilters();
    updateMissingCoversBadge();
    renderKPIs();
    window.NivolaHome?.render();
    renderHomeRecent();
    renderLibrary();
    updateNavState();
    if (state.activeView === "quotes") {
      if (!state.hasQuotes) switchView("library", { skipHash: true });
      else loadQuotes(true);
    }
    if (state.activeView === "year") {
      if (!state.hasStats) switchView("library", { skipHash: true });
      else window.BookYear.render();
    }
    if (state.activeView === "discover") {
      if (state.viewingOther) {
        switchView("home", { skipHash: true });
      } else {
        state.discoverVersion = state.libraryVersion;
        window.MiLibrotecaFeatures?.renderDiscoverView();
        window.BookDive?.refreshIfActive();
      }
    }
    if (state.activeView === "analytics") {
      if (!state.hasStats) {
        switchView("home", { skipHash: true });
      } else {
        state.analyticsRendered = true;
        state.lastAnalyticsCompact = window.innerWidth <= 640;
        window.LibraryAnalytics?.render(state.books, state.analytics, openBookDetail);
      }
    }
  }

  function updateMissingCoversBadge() {
    const missing = state.books.filter(b => b.cover_missing).length;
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
        if (lbl) lbl.textContent = "Buscar portadas";
        const updatedIds = Array.isArray(st.updated_ids) && st.updated_ids.length
          ? st.updated_ids
          : (st.recent || []).filter(item => item.ok && item.id).map(item => item.id);
        updatedIds.forEach(bumpCoverVersion);
        if (st.updated > 0) {
          await reloadLibrary();
          if (state.activeBook && updatedIds.includes(state.activeBook.id)) {
            await openBookDetail(state.activeBook.id, { skipHash: true });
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
      if (lbl) lbl.textContent = "Buscar portadas";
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
        if (lbl) lbl.textContent = "Buscar portadas";
        showToast(j.message || "Todos los libros ya tienen portada");
      }
    } catch (_) {
      if (btn) btn.disabled = false;
      if (ico) ico.classList.remove("is-spinning");
      if (lbl) lbl.textContent = "Buscar portadas";
      showToast("Error al iniciar la actualización de portadas");
    }
  }

  function populateFilters() {
    const genres = Array.from(new Set(state.books.map(b => b.primary_genre).filter(Boolean))).sort();
    const years = Array.from(new Set(state.books.map(b => b.date_read ? b.date_read.slice(0, 4) : null).filter(y => y && /^\d{4}$/.test(y)))).sort().reverse();
    const shelves = Array.from(new Set(state.books.flatMap(b => b.custom_shelves || []))).sort();

    fillSelect("#f-genre", genres, "Todas las temáticas");
    fillSelect("#f-year", years, "Cualquier año");
    fillSelect("#f-custom-shelf", shelves, "Etiqueta Goodreads");
    const colors = state.analytics?.colors || {};
    for (const [id, values, label] of [
      ["#q-genre", colors.genres, "Temática"],
      ["#q-year", colors.years, "Cualquier año"],
      ["#q-tag", state.analytics?.concept_tags, "Etiqueta"],
    ]) {
      fillSelect(id, values || [], label);
      $(id).classList.toggle("hidden", !values?.length);
    }
    const palette = [...new Set(Object.keys(colors.counts || {}).map(markerColor))];
    $("#q-color-pills").classList.toggle("hidden", palette.length < 2);
    if (palette.length < 2 || !palette.includes(state.quotesColor)) state.quotesColor = "";
    $$("#q-color-pills button").forEach(el => {
      el.classList.toggle("hidden", !!el.dataset.color && !palette.includes(el.dataset.color));
      el.classList.toggle("active", el.dataset.color === state.quotesColor);
    });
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
    const queue = state.books.filter(b => b.shelf === "to-read").length;
    const rated = read.map(b => b.decimal_rating || b.my_rating).filter(Boolean);
    const avg = rated.length ? rated.reduce((n, r) => n + r, 0) / rated.length : null;
    const pages = read.reduce((n, b) => n + (b.pages || 0), 0);
    const year = String(new Date().getFullYear());
    const count = read.filter(b => b.date_read?.startsWith(year)).length;
    const goal = Number(state.readingGoals[year] || 0);
    const facts = [
      read.length ? `${read.length} ${read.length === 1 ? "leído" : "leídos"}` : "",
      queue ? `${queue} por leer` : "",
      pages ? `${pages.toLocaleString("es-ES")} págs.` : "",
      avg ? `${avg.toLocaleString("es-ES", { maximumFractionDigits: 2 })} ★` : "",
    ].filter(Boolean);
    const libraryTitle = state.viewingOther && state.libraryOwner
      ? `Biblioteca de ${esc(state.libraryOwner.display_name || state.libraryOwner.username)}`
      : (state.auth.user ? "Mi biblioteca" : "Biblioteca");
    $("#library-kpis").innerHTML = `
      <div>
        <h1>${libraryTitle}</h1>
        <div class="library-figures">${facts.map(t => `<span>${t}</span>`).join("")}</div>
      </div>
      ${goal || canWrite() ? `
        <button type="button" class="library-goal" id="kpi-goal-card" ${canWrite() ? "" : "disabled"}>
          ${goal ? buildGoalRingSvg(count, goal, 0) : ""}
          <span>Reto ${year}<strong>${goal ? count + " de " + goal : "Fijar meta"}</strong></span>
        </button>` : ""}`;
    if (canWrite() && $("#kpi-goal-card")) $("#kpi-goal-card").onclick = () => openGoalModal(year, goal);
  }

  // Inicio: los últimos libros terminados, bajo «Leyendo ahora» (el feed del paso 1.3 lo sustituirá).
  function renderHomeRecent() {
    const grid = $("#home-recent");
    if (!grid) return;
    const recent = state.books
      .filter(b => b.shelf === "read" && b.date_read)
      .sort((a, b) => String(b.date_read).localeCompare(String(a.date_read)))
      .slice(0, 6);
    $("#home-recent-block").classList.toggle("hidden", !recent.length);
    grid.innerHTML = recent.map(renderPoster).join("");
  }

  async function saveGoal(year, target) {
    if (!canWrite()) return false;
    try {
      const res = await fetch("/api/goals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ year, target }),
      });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) {
        showToast(j.error || "No se pudo guardar el reto");
        return false;
      }
      state.readingGoals = j.reading_goals || {};
      renderKPIs();
      window.NivolaHome?.renderPulse();
      if (state.activeView === "year") window.BookYear?.render();
      showToast(target > 0 ? `Reto de ${year} guardado: ${target} libros` : `Reto de ${year} eliminado`);
      return true;
    } catch (_) {
      showToast("Error de red al guardar el reto");
      return false;
    }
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
    mountRatingInput($("#ab-rating-input"), null);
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
      if (onlyNoCover && buildCoverSrc(b.cover_path, b.id)) return false;
      if (rating !== "") {
        const r = b.decimal_rating || b.my_rating || 0;
        if (rating === "0" && r > 0) return false;
        if (rating === "5" && r < 4.75) return false;
        if (rating === "4" && r < 4) return false;
        if (rating === "3" && (r < 2.75 || r >= 3.75)) return false;
        if (rating === "2" && (r === 0 || r > 2.6)) return false;
      }
      if (q) {
        const hay = b._searchHay || `${b.title} ${b.author} ${b.publisher || ""} ${b.primary_genre || ""} ${b.my_review || ""} ${b.synopsis || ""} ${(b.custom_shelves || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const sorters = {
      date_desc: (a, b) => (b.date_read || b.date_added || "").localeCompare(a.date_read || a.date_added || ""),
      rating_asc: (a, b) => (a.decimal_rating || a.my_rating || 6) - (b.decimal_rating || b.my_rating || 6),
      rating_desc: (a, b) => (b.decimal_rating || b.my_rating || 0) - (a.decimal_rating || a.my_rating || 0) || (getCommunityRating(b) || 0) - (getCommunityRating(a) || 0),
      highlights_desc: (a, b) => (b.highlight_count || 0) - (a.highlight_count || 0),
      density_desc: (a, b) => (b.highlight_density || 0) - (a.highlight_density || 0),
      hours_desc: (a, b) => (b.reading_seconds || 0) - (a.reading_seconds || 0),
      pages_desc: (a, b) => (b.pages || 0) - (a.pages || 0),
      pages_asc: (a, b) => (a.pages || 99999) - (b.pages || 99999),
      contrarian_pos: (a, b) => (getEffectiveDelta(b) ?? -99) - (getEffectiveDelta(a) ?? -99),
      contrarian_neg: (a, b) => (getEffectiveDelta(a) ?? 99) - (getEffectiveDelta(b) ?? 99),
      pub_asc: (a, b) => (a.original_pub_year || 9999) - (b.original_pub_year || 9999),
      title_asc: (a, b) => a.title.localeCompare(b.title, "es"),
      title_desc: (a, b) => b.title.localeCompare(a.title, "es"),
      shelf_asc: (a, b) => shelfLabel(a.shelf).localeCompare(shelfLabel(b.shelf), "es"),
      shelf_desc: (a, b) => shelfLabel(b.shelf).localeCompare(shelfLabel(a.shelf), "es"),
    };
    list.sort(sorters[sort] || sorters.date_desc);
    return list;
  }

  const ratingNumber = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 2 });

  function readingPercent(b) {
    const value = b.reading_percent ?? b.diary_percent ?? b.kobo_percent_read;
    if (b.shelf !== "currently-reading" || value == null) return null;
    return Math.max(0, Math.min(100, Math.round(value)));
  }

  function renderPoster(b) {
    const pct = readingPercent(b);
    const rating = b.decimal_rating || b.my_rating;
    let reading = "";
    if (pct != null) {
      reading = `<div class="book-progress">
        <span class="book-track"><span style="width:${pct}%"></span></span>${pct} %
      </div>`;
    } else if (rating) {
      reading = buildRatingStarsHtml(rating, {
        showValue: true, valueText: ratingNumber.format(rating), title: `Tu nota: ${formatRating(b)} / 5`,
      });
    }
    return `
      <article class="book-card" role="button" data-book="${esc(b.id)}" tabindex="0">
        <div class="cover-wrap" aria-hidden="true">${buildCoverImgHtml(b, { lazy: true })}</div>
        <div class="book-card-body">
          <div class="book-title" title="${esc(b.title)}">${esc(b.title)}</div>
          <div class="book-author" title="${esc(b.author)}">${esc(b.author)}</div>
        </div>
        ${reading}
      </article>`;
  }

  function lineIcon(path) {
    return `<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg>`;
  }

  const shelfIcons = {
    read: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M8 12l3 3 5-6",
    "currently-reading": "M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",
    "to-read": "M5 5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16l-7-5-7 5Z",
    paused: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 8v8m6-8v8",
    forgotten: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M8 8l8 8m0-8-8 8",
  };

  function bookByline(b) {
    return `<button type="button" class="book-byline" data-book="${esc(b.id)}" title="Abrir ficha">
      <span class="book-thumb" aria-hidden="true">${buildCoverImgHtml(b, { lazy: true })}</span>
      <span><span class="byline-title">${esc(b.title)}</span><span class="byline-author">${esc(b.author)}</span></span>
    </button>`;
  }

  function renderCatalogRow(b) {
    const rating = b.decimal_rating || b.my_rating;
    const status = `<span class="catalog-status" data-shelf="${esc(b.shelf)}">
      ${lineIcon(shelfIcons[b.shelf] || shelfIcons["to-read"])}${esc(shelfLabel(b.shelf))}
    </span>`;
    return `<tr data-book="${esc(b.id)}">
      <td class="catalog-check"><label><input type="checkbox" aria-label="Seleccionar ${esc(b.title)}"
        ${state.selectedBooks.has(b.id) ? "checked" : ""} /></label></td>
      <td>${bookByline(b)}<div class="catalog-mobile-status">${status}</div></td>
      <td class="catalog-shelf">${status}</td>
      <td class="num">${esc(b.pages || "—")}</td>
      <td class="num">${rating ? ratingNumber.format(rating) : "—"}</td>
    </tr>`;
  }

  function updateCatalogSelection() {
    const total = $("#library-table-body").rows.length;
    const count = state.selectedBooks.size;
    const all = $("#catalog-all");
    all.checked = total > 0 && count === total;
    all.indeterminate = count > 0 && count < total;
    $("#catalog-count").textContent = `${total} libro${total === 1 ? "" : "s"}` +
      (count ? ` · ${count} seleccionado${count === 1 ? "" : "s"}` : "");
  }

  function renderLibrary() {
    updateActiveFilterBadge();
    const list = getFilteredBooks();
    $("#library-empty-result").classList.toggle("hidden", !!list.length || (!state.books.length && canWrite()));
    $("#lib-count").textContent = `${list.length} libro${list.length === 1 ? "" : "s"}`;
    const grid = state.viewMode === "grid";
    $("#library-grid").classList.toggle("hidden", !grid);
    $("#library-table-wrap").classList.toggle("hidden", grid || !list.length);
    if (grid) {
      $("#library-grid").innerHTML = list.map(renderPoster).join("");
      return;
    }

    const [key, dir] = $("#f-sort").value.split("_");
    $$(".catalog-index th[data-sort]").forEach(th => {
      const active = th.dataset.sort === key;
      if (active) th.setAttribute("aria-sort", dir === "asc" ? "ascending" : "descending");
      else th.removeAttribute("aria-sort");
      const button = th.querySelector("button");
      button.querySelector("svg")?.remove();
      button.insertAdjacentHTML("beforeend", lineIcon(!active ? "m8 8 4-4 4 4m-8 8 4 4 4-4"
        : dir === "asc" ? "M12 20V4m-6 6 6-6 6 6" : "M12 4v16m-6-6 6 6 6-6"));
    });
    state.selectedBooks = new Set(list.filter(b => state.selectedBooks.has(b.id)).map(b => b.id));
    $("#library-table-body").innerHTML = list.map(renderCatalogRow).join("");
    updateCatalogSelection();
  }

  function bindCatalogIndex() {
    $$(".catalog-index th[data-sort]").forEach(th => {
      th.querySelector("button").addEventListener("click", () => {
        const key = th.dataset.sort;
        const current = th.getAttribute("aria-sort");
        const ascending = current ? current === "descending" : !th.classList.contains("num");
        $("#f-sort").value = key + (ascending ? "_asc" : "_desc");
        renderLibrary();
      });
    });
    const body = $("#library-table-body");
    $("#catalog-all").addEventListener("change", e => {
      state.selectedBooks.clear();
      for (const row of body.rows) {
        row.querySelector("input").checked = e.target.checked;
        if (e.target.checked) state.selectedBooks.add(row.dataset.book);
      }
      updateCatalogSelection();
    });
    body.addEventListener("change", e => {
      const id = e.target.closest("tr").dataset.book;
      if (e.target.checked) state.selectedBooks.add(id);
      else state.selectedBooks.delete(id);
      updateCatalogSelection();
    });
    body.addEventListener("click", e => {
      const row = e.target.closest("tr");
      if (!row || e.target.closest("label")) return;
      if (e.target.closest(".book-byline")) return openBookDetail(row.dataset.book);
      const input = row.querySelector("input");
      input.focus({ preventScroll: true });
      input.click();
    });
    body.addEventListener("keydown", e => {
      const row = e.target.closest("tr");
      if (!row) return;
      if (e.key === "Enter" && e.target.matches("input")) {
        e.preventDefault();
        openBookDetail(row.dataset.book);
      } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        e.preventDefault();
        const next = e.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling;
        next?.querySelector("input").focus();
      }
    });
  }

  /* ==================== FICHA DE LIBRO (página propia, paso 2.3) ==================== */
  const BOOK_ORIGIN_LABELS = { home: "Inicio", library: "Biblioteca", quotes: "Citas", discover: "Descubrir", analytics: "Estadísticas", year: "Tu año" };
  const SHELF_ORDER = ["read", "currently-reading", "to-read", "paused", "forgotten"];

  const isBookPageOpen = () => !$("#view-book")?.classList.contains("hidden");

  // Libros visibles en la vista de origen, en orden, para pasar al anterior o al siguiente
  function collectOriginList(viewName) {
    const view = $(`#view-${viewName}`);
    if (!view) return [];
    const ids = [];
    view.querySelectorAll("[data-book]").forEach(el => {
      const id = el.dataset.book;
      if (id && el.getClientRects().length && state.coverBooks.has(id) && !ids.includes(id)) ids.push(id);
    });
    return ids;
  }

  async function openBookDetail(bookId, { skipHash = false } = {}) {
    const seq = ++state.bookDetailSeq;
    let book;
    try {
      book = await apiGet(`/api/books/${encodeURIComponent(bookId)}`);
    } catch (err) {
      if (seq === state.bookDetailSeq) {
        showToast(err?.message || "No se pudo cargar la ficha del libro");
      }
      return;
    }
    if (seq !== state.bookDetailSeq) return;
    const wasOpen = isBookPageOpen();
    const sameBook = wasOpen && state.activeBook?.id === book.id;
    if (!wasOpen) {
      closeAccountMenu(false);
      state.bookReturn = {
        view: state.activeView,
        scroll: window.scrollY,
        list: collectOriginList(state.activeView),
        pushed: !skipHash,
      };
      if (!state.baseTitle) state.baseTitle = document.title;
    }
    state.activeBook = book;
    if (!sameBook) {
      state.detailFilterColor = "";
      state.detailOnlyNotes = false;
      state.detailSearch = "";
      state.editingHighlightId = null;
    }
    renderBookModal();
    $("#view-book").classList.remove("hidden");
    document.body.classList.add("book-open");
    $("#profile-subnav")?.classList.add("hidden");
    document.title = `${book.title || "Ficha de libro"} · Nivola`;
    if (!sameBook) window.scrollTo(0, 0);
    // De un libro a otro se reemplaza la entrada del historial: Atrás vuelve siempre al origen
    if (!skipHash) syncUrlHash(wasOpen);
  }

  function closeBookModal({ skipHash = false, restoreScroll = true } = {}) {
    state.bookDetailSeq++;
    const ret = state.bookReturn;
    $("#view-book").classList.add("hidden");
    document.body.classList.remove("book-open");
    $("#book-body").innerHTML = "";
    state.activeBook = null;
    state.editingHighlightId = null;
    state.bookReturn = null;
    if (state.baseTitle) document.title = state.baseTitle;
    updateNavState();
    if (restoreScroll && ret) {
      // Tras el cambio de vista que venga después (si vuelve a la misma), recupera la posición
      requestAnimationFrame(() => {
        if (state.activeView === ret.view && !isBookPageOpen()) window.scrollTo(0, ret.scroll);
      });
    }
    if (!skipHash) syncUrlHash(false);
  }

  function leaveBookPage() {
    if (state.bookReturn?.pushed && history.length > 1) history.back();
    else closeBookModal();
  }

  function stepBook(dir) {
    const btn = $(dir < 0 ? "#btn-book-prev" : "#btn-book-next");
    if (btn?.dataset.bookStep) openBookDetail(btn.dataset.bookStep);
  }

  function veilBackground(a) {
    const paper = currentTheme() === "paper";
    const s = Math.min(a.s, 0.55);
    const h = a.h.toFixed(0);
    const color = paper ? `hsl(${h} ${Math.min(s * 110, 52).toFixed(0)}% 76%)` : `hsl(${h} ${(s * 85).toFixed(0)}% 30%)`;
    const peak = paper ? 0.8 : 0.72;
    // Mismo gradiente suavizado de varias paradas que «Leyendo ahora», abierto a todo el ancho
    const stops = [[0, 1], [14, 0.86], [28, 0.66], [42, 0.45], [56, 0.27], [70, 0.13], [84, 0.04], [100, 0]]
      .map(([p, k]) => `color-mix(in srgb, ${color} ${Math.round(peak * k * 100)}%, transparent) ${p}%`).join(", ");
    return `radial-gradient(120% 140% at 12% 0%, ${stops})`;
  }

  function paintBookVeil() {
    const veil = $("#bk-veil");
    const img = $("#book-body .bk-cover img");
    if (!veil) return;
    const paint = () => {
      if (!veil.isConnected) return;
      const a = window.NivolaHome?.ambient(img) || { h: 188, s: 0.22 };
      state.bookAmbient = a;
      veil.style.background = veilBackground(a);
      veil.classList.add("on");
    };
    if (!img || img.complete) paint();
    else {
      img.addEventListener("load", paint, { once: true });
      img.addEventListener("error", paint, { once: true });
    }
  }

  function buildBookToc() {
    const toc = $("#bk-toc");
    if (!toc) return;
    const groups = { book: "Sobre el libro", mine: $("#bk-zone-mine")?.textContent || "Mi lectura" };
    const items = $$("#book-body [data-toc]").filter(el => !el.classList.contains("hidden"));
    let html = "", group = "";
    items.forEach(el => {
      if (el.dataset.tocGroup !== group) {
        group = el.dataset.tocGroup;
        html += `<span class="bk-toc-group">${esc(groups[group] || "")}</span>`;
      }
      html += `<button type="button" class="bk-toc-link" data-target="${el.id}">${esc(el.dataset.toc)}</button>`;
    });
    toc.innerHTML = html;
    toc.querySelectorAll(".bk-toc-link").forEach(link => link.addEventListener("click", () => {
      const target = document.getElementById(link.dataset.target);
      if (!target) return;
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      target.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
    }));
    syncBookToc();
  }

  // Marca en el índice la sección que se está leyendo
  function syncBookToc() {
    if (!isBookPageOpen()) return;
    const links = $$("#bk-toc .bk-toc-link");
    if (!links.length) return;
    const line = (window.innerWidth <= 900 ? 132 : 112);
    let current = links[0].dataset.target;
    links.forEach(l => {
      const el = document.getElementById(l.dataset.target);
      if (el && el.getBoundingClientRect().top <= line) current = l.dataset.target;
    });
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) current = links[links.length - 1].dataset.target;
    links.forEach(l => {
      const on = l.dataset.target === current;
      if (on === l.classList.contains("is-current")) return;
      l.classList.toggle("is-current", on);
      if (on) {
        l.setAttribute("aria-current", "location");
        if (window.innerWidth <= 900) {
          const toc = $("#bk-toc");
          toc.scrollTo({ left: l.offsetLeft - 16, behavior: "smooth" });
        }
      } else l.removeAttribute("aria-current");
    });
  }

  function closeBookMenus(except = null) {
    $$("#book-body .bk-menu").forEach(menu => {
      if (menu === except) return;
      menu.classList.add("hidden");
      menu.parentElement.querySelector("[aria-haspopup]")?.setAttribute("aria-expanded", "false");
    });
  }

  async function setShelfFromDetail(b, shelf) {
    if (!shelf || shelf === b.shelf) return;
    if (shelf === "paused" || shelf === "forgotten") {
      const extra = await askStop(b, shelf === "paused" ? "pause" : "abandon");
      if (extra) await changeShelf(b, shelf, extra);
      return;
    }
    if (shelf === "currently-reading" && ["paused", "forgotten"].includes(b.shelf)) return resumeBook(b);
    if (await changeShelf(b, shelf)) showToast(`Estado: ${shelfLabel(shelf)}`);
  }

  async function saveRatingFromDetail(b, value) {
    try {
      const res = await fetch(`/api/books/${encodeURIComponent(b.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decimal_rating: value || null }),
      });
      if (!res.ok) {
        const j = await res.json().catch(() => ({}));
        showToast(j.error || "No se pudo guardar la nota");
        return;
      }
      showToast(value ? `Nota guardada: ${formatRatingValue(value)}` : "Nota quitada");
      await reloadLibrary();
      if (state.activeBook?.id === b.id) await openBookDetail(b.id, { skipHash: true });
    } catch (_) {
      showToast("Error de red al guardar la nota");
    }
  }

  // Cabecera de la página: volver, pasar de libro, estado, nota, menús, índice y velo
  function bindBookPageChrome(b) {
    $("#btn-book-back")?.addEventListener("click", leaveBookPage);
    $$("#book-body [data-book-step]").forEach(btn => btn.addEventListener("click", () => openBookDetail(btn.dataset.bookStep)));
    $("#btn-book-author")?.addEventListener("click", () => {
      closeBookModal({ skipHash: true, restoreScroll: false });
      filterLibraryByAuthor(b.author || "");
    });
    $$("#book-body .bk-menu-wrap").forEach(wrap => {
      const trigger = wrap.querySelector("[aria-haspopup]");
      const menu = wrap.querySelector(".bk-menu");
      trigger.addEventListener("click", e => {
        e.stopPropagation();
        const open = menu.classList.contains("hidden");
        closeBookMenus(menu);
        menu.classList.toggle("hidden", !open);
        trigger.setAttribute("aria-expanded", String(open));
        if (open) (menu.querySelector('[aria-checked="true"]') || menu.querySelector("button"))?.focus();
      });
      menu.addEventListener("keydown", e => {
        const items = [...menu.querySelectorAll("button")];
        const i = items.indexOf(document.activeElement);
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
        } else if (e.key === "Escape") {
          e.stopPropagation();
          closeBookMenus();
          trigger.focus();
        }
      });
      menu.addEventListener("click", () => closeBookMenus());
    });
    $$("#menu-book-status [data-set-shelf]").forEach(item => item.addEventListener("click", () => setShelfFromDetail(b, item.dataset.setShelf)));
    const heroRating = $("#bk-rating-input");
    if (heroRating) mountRatingInput(heroRating, heroRating.dataset.value, v => saveRatingFromDetail(b, v));
    buildBookToc();
    paintBookVeil();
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
      if (state.detailFilterColor && markerColor(h.color) !== state.detailFilterColor) return false;
      if (state.detailOnlyNotes && !(h.note || "").trim()) return false;
      if (state.detailSearch) {
        const q = state.detailSearch.toLowerCase();
        if (!`${h.quote} ${h.note || ""} ${h.chapter || ""}`.toLowerCase().includes(q)) return false;
      }
      return true;
    });

    // Strictly book-level objective facts (no personal shelf/platform here)
    const bookFacts = [];
    if (b.primary_genre) bookFacts.push(`<span>${esc(b.primary_genre)}</span>`);
    if (b.is_fiction != null) bookFacts.push(`<span>${b.is_fiction === 0 ? "No ficción" : "Ficción"}</span>`);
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
    const community = [
      ["Goodreads", b.average_rating],
      ["Hardcover", b.hc_rating, b.hc_ratings_count],
      ["Open Library", b.ol_rating, b.ol_ratings_count],
      ["Google Books", b.gb_rating, b.gb_ratings_count],
    ].filter(([, score]) => score > 0);
    if (community.length > 1 && b.consensus_rating) community.push(["Media", b.consensus_rating]);
    const hasGoodreads = /^\d+$/.test(b.goodreads_id || "");
    const hasCommunity = community.length > 0 || hasGoodreads;

    const ownerName = state.viewingOther && state.libraryOwner ? (state.libraryOwner.display_name || state.libraryOwner.username) : "";
    const personalTitle = ownerName ? `Lectura de ${esc(ownerName)}` : "Mi lectura";
    const ratingValue = Number(b.decimal_rating || b.my_rating) || 0;
    const ret = state.bookReturn;
    const pagerIdx = ret?.list?.indexOf(b.id) ?? -1;
    const prevId = pagerIdx > 0 ? ret.list[pagerIdx - 1] : "";
    const nextId = pagerIdx >= 0 && pagerIdx < ret.list.length - 1 ? ret.list[pagerIdx + 1] : "";
    const pagerTitle = id => esc(state.coverBooks.get(id)?.title || "");
    const moreItems = [
      writable ? `<button type="button" role="menuitem" class="menu-item" id="btn-refresh-book-cover"><svg class="ico" id="ico-book-cover-refresh" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 8a5.5 5.5 0 1 1-1.35-3.6M13.5 2.5v2.75H10.75" /></svg><span>Actualizar portada</span></button>` : "",
      writable && state.auth.hardcover && b.hc_book_id ? `<button type="button" role="menuitem" class="menu-item" id="btn-hc-sync-book">${esc(hcSyncLabel)}</button>` : "",
      writable && isManualBook ? `<button type="button" role="menuitem" class="menu-item is-danger" id="btn-delete-book">Eliminar libro</button>` : "",
    ].filter(Boolean);
    const specRows = [
      ["Autor", esc(b.author || "Autor desconocido")],
      b.author_country ? ["País", esc(b.author_country)] : null,
      b.original_pub_year ? ["Publicado", `<span class="mono">${esc(b.original_pub_year)}</span>`] : null,
      (b.publisher || "").trim() ? ["Editorial", esc(b.publisher.trim())] : null,
      b.pages ? ["Páginas", `<span class="mono">${b.pages}</span>`] : null,
      b.primary_genre ? ["Temática", esc(b.primary_genre)] : null,
      b.is_fiction != null ? ["Tipo", b.is_fiction === 0 ? "No ficción" : "Ficción"] : null,
      (b.series_name || "").trim() ? ["Saga", `${esc(b.series_name)}${b.series_position != null ? ` <span class="mono">#${esc(b.series_position)}${b.series_total ? ` de ${esc(b.series_total)}` : ""}</span>` : ""}`] : null,
      b.language ? ["Idioma", esc(b.language.toUpperCase())] : null,
      (b.isbn13 || b.isbn) ? ["ISBN", `<span class="mono">${esc(b.isbn13 || b.isbn)}</span>`] : null,
    ].filter(Boolean);
    const heroFacts = [
      b.original_pub_year ? esc(b.original_pub_year) : "",
      b.pages ? `${b.pages} págs.` : "",
      b.language ? esc(b.language.toUpperCase()) : "",
      (b.publisher || "").trim() ? esc(b.publisher.trim()) : "",
    ].filter(Boolean);
    const eyebrow = (b.series_name || "").trim()
      ? `${esc(b.series_name)}${b.series_position != null ? ` · #${esc(b.series_position)}${b.series_total ? ` de ${esc(b.series_total)}` : ""}` : ""}`
      : [b.primary_genre ? esc(b.primary_genre) : "", b.is_fiction != null ? (b.is_fiction === 0 ? "No ficción" : "Ficción") : ""].filter(Boolean).join(" · ");
    const chevron = d => `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}" /></svg>`;
    const extIco = `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 3.5H3.75A1.25 1.25 0 0 0 2.5 4.75v7.5A1.25 1.25 0 0 0 3.75 13.5h7.5a1.25 1.25 0 0 0 1.25-1.25V9.5M9.5 2.5h4v4M7 9l6.5-6.5" /></svg>`;

    $("#book-body").innerHTML = `
      <!-- ==================== CABECERA: IDENTIDAD DEL LIBRO ==================== -->
      <div class="bk-top">
        <div class="bk-veil" id="bk-veil" aria-hidden="true"></div>
        <div class="bk-backrow">
          <button type="button" class="btn-ghost btn-sm" id="btn-book-back">${chevron("M10 3.5 5.5 8l4.5 4.5")}<span>${esc(BOOK_ORIGIN_LABELS[ret?.view] || "Volver")}</span></button>
          ${pagerIdx >= 0 && ret.list.length > 1 ? `
          <div class="bk-pager">
            <button type="button" class="btn-ghost btn-sm btn-icon-only" id="btn-book-prev" ${prevId ? `data-book-step="${esc(prevId)}" title="Anterior: ${pagerTitle(prevId)} (K)"` : "disabled"} aria-label="Libro anterior">${chevron("M10 3.5 5.5 8l4.5 4.5")}</button>
            <span class="bk-pager-pos mono">${pagerIdx + 1} / ${ret.list.length}</span>
            <button type="button" class="btn-ghost btn-sm btn-icon-only" id="btn-book-next" ${nextId ? `data-book-step="${esc(nextId)}" title="Siguiente: ${pagerTitle(nextId)} (J)"` : "disabled"} aria-label="Libro siguiente">${chevron("M6 3.5 10.5 8 6 12.5")}</button>
          </div>` : ""}
        </div>
        <header class="bk-hero">
          <div class="bk-cover detail-cover">${coverHtml}</div>
          <div class="bk-heading">
            ${eyebrow ? `<div class="bk-eyebrow">${eyebrow}</div>` : ""}
            <h1 class="bk-title" id="bk-title">${esc(b.title)}</h1>
            <div class="bk-author">
              <button type="button" class="bk-author-link" id="btn-book-author" title="Ver sus libros en la biblioteca">${esc(b.author || "Autor desconocido")}</button>
              ${b.author_country ? `<span class="bk-author-extra">· ${esc(b.author_country)}</span>` : ""}
            </div>
            ${heroFacts.length ? `<div class="bk-facts">${heroFacts.join('<span class="meta-sep" aria-hidden="true">·</span>')}</div>` : ""}
            <div class="bk-quick">
              ${writable ? `
              <div class="bk-menu-wrap">
                <button type="button" class="btn-secondary bk-status" id="btn-book-status" aria-haspopup="menu" aria-expanded="false" data-shelf="${esc(b.shelf || "")}">
                  <span class="bk-status-dot" aria-hidden="true"></span><span>${esc(shelfLabel(b.shelf))}</span>
                  ${chevron("M4 6l4 4 4-4")}
                </button>
                <div class="bk-menu hidden" id="menu-book-status" role="menu" aria-label="Cambiar estado">
                  ${SHELF_ORDER.map(s => `<button type="button" class="menu-item" role="menuitemradio" aria-checked="${b.shelf === s}" data-set-shelf="${s}"><span class="bk-status-dot" data-shelf="${s}" aria-hidden="true"></span>${shelfLabel(s)}</button>`).join("")}
                </div>
              </div>
              <div class="rating-input bk-rating" id="bk-rating-input" data-name="hero_rating" data-value="${ratingValue || ""}"></div>` : `
              <span class="bk-status is-static" data-shelf="${esc(b.shelf || "")}"><span class="bk-status-dot" aria-hidden="true"></span>${esc(shelfLabel(b.shelf))}</span>
              ${ratingValue ? `<span class="bk-rating-static">${buildRatingStarsHtml(ratingValue, { title: `Nota: ${formatRating(b)} / 5` })}<span class="mono">${formatRating(b)}</span></span>` : ""}`}
              <span class="bk-quick-spacer"></span>
              <button type="button" class="btn-primary" id="btn-share-book-top" title="Compartir reseña o ficha del libro">
                <svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2.25v7.5M5 5.25 8 2.25l3 3M3 9.75v2.5A1.5 1.5 0 0 0 4.5 13.75h7a1.5 1.5 0 0 0 1.5-1.5v-2.5" /></svg>
                <span class="btn-label">Compartir</span>
              </button>
              ${moreItems.length ? `
              <div class="bk-menu-wrap">
                <button type="button" class="btn-secondary btn-icon-only" id="btn-book-more" aria-haspopup="menu" aria-expanded="false" aria-label="Más acciones" title="Más acciones">
                  <svg class="ico" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><circle cx="3.5" cy="8" r="1.25" /><circle cx="8" cy="8" r="1.25" /><circle cx="12.5" cy="8" r="1.25" /></svg>
                </button>
                <div class="bk-menu bk-menu-end hidden" id="menu-book-more" role="menu" aria-label="Más acciones">${moreItems.join("")}</div>
              </div>` : ""}
            </div>
          </div>
        </header>
      </div>

      <div class="bk-layout">
        <nav class="bk-toc" id="bk-toc" aria-label="En esta ficha"></nav>
        <div class="bk-zones">

      <!-- ==================== ZONA 1: SOBRE EL LIBRO ==================== -->
      <section class="bk-zone zone-book" aria-labelledby="bk-zone-book">
        <div class="bk-zone-head">
          <svg class="ico bk-zone-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M2.75 3.75A1.5 1.5 0 0 1 4.25 2.25h2.5A2 2 0 0 1 8 3a2 2 0 0 1 1.25-.75h2.5a1.5 1.5 0 0 1 1.5 1.5v8.5a1 1 0 0 1-1 1h-3A1.5 1.5 0 0 0 8 14a1.5 1.5 0 0 0-1.25-.75h-3a1 1 0 0 1-1-1v-8.5Z" />
            <path d="M8 3v10.25" />
          </svg>
          <h2 id="bk-zone-book">Sobre el libro</h2>
        </div>

        <div class="bk-book-grid">
          ${writable || synopsisText ? `
          <div class="detail-section section-synopsis" id="bk-s-synopsis" data-toc="Sinopsis" data-toc-group="book">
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
            ` : `<p class="muted text-sm">Aún no hay sinopsis.</p>`}
          </div>` : ""}

          <div class="bk-book-side">
            <div class="detail-section section-facts" id="bk-s-facts" data-toc="Ficha editorial" data-toc-group="book">
              <h3><span>Ficha editorial</span></h3>
              <dl class="bk-spec">${specRows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
              ${moodTags.length ? `<div class="detail-tags bk-moods">${moodTags.join("")}</div>` : ""}
            </div>

            <div class="detail-section section-community" id="bk-s-community" data-toc="Comunidad" data-toc-group="book">
              <h3><span>Comunidad</span></h3>
              ${community.length ? `
              <div class="bk-ratings">
                ${community.map(([source, score, votes]) => `
                  <div class="bk-rating-row${source === "Media" ? " is-avg" : ""}">
                    <span>${esc(source)}${votes ? ` <span class="muted mono">· ${Number(votes).toLocaleString("es-ES")} votos</span>` : ""}</span>
                    <span class="bk-rating-bar" aria-hidden="true"><i style="width:${Math.min(100, Number(score) / 5 * 100)}%"></i></span>
                    <span class="mono">${Number(score).toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  </div>`).join("")}
              </div>` : `<p class="muted text-sm">Sin notas de la comunidad todavía.</p>`}
              <div class="bk-links">
                <a class="btn-secondary btn-sm" target="_blank" rel="noopener" href="${esc(grReviewsUrl)}" title="Abrir este libro en Goodreads">${extIco}<span>${b.goodreads_id ? "Goodreads" : "Buscar en Goodreads"}</span></a>
                ${b.hc_slug ? `<a class="btn-secondary btn-sm" target="_blank" rel="noopener" href="https://hardcover.app/books/${esc(b.hc_slug)}">${extIco}<span>Hardcover</span></a>` : ""}
                ${hasGoodreads ? `<button type="button" class="btn-ghost btn-sm" id="btn-toggle-gr-reviews" aria-expanded="false" aria-controls="gr-reviews-panel"><span>Reseñas en Goodreads</span></button>` : ""}
                <button type="button" class="btn-ghost btn-sm" id="btn-bookdive-neighbors" title="Explorar libros parecidos en BookDive">Libros parecidos</button>
              </div>
            </div>
          </div>
        </div>
        <div id="gr-reviews-panel" class="gr-reviews-panel detail-section hidden"></div>
      </section>

      <div class="bk-zone-sep" role="presentation">Lo de arriba es del libro · lo de abajo es ${ownerName ? `de ${esc(ownerName)}` : "tuyo"}</div>

      <!-- ==================== ZONA 2: MI LECTURA ==================== -->
      <section class="bk-zone zone-personal" aria-labelledby="bk-zone-mine">
        <div class="bk-zone-head is-personal">
          <svg class="ico bk-zone-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.5 2.5 13.5 5.5 6 13H3v-3z" /><path d="M9 4l3 3" /></svg>
          <h2 id="bk-zone-mine">${personalTitle}</h2>
          ${ownerName ? "" : `<span class="bk-zone-note">Solo lo ves tú, salvo lo que compartas</span>`}
        </div>

        <div class="detail-section section-personal-summary" id="bk-s-reading" data-toc="Lectura" data-toc-group="mine">
          <h3>
            <span>Lectura</span>
            <div class="row-actions">
              ${writable && b.shelf === "forgotten" ? `<button type="button" class="btn-ghost btn-sm" id="btn-abandon-book">Cambiar punto de parada</button>` : ""}
              ${writable ? `<button type="button" class="btn-ghost btn-sm" id="btn-toggle-edit-book">Editar ficha</button>` : ""}
            </div>
          </h3>
          <div class="bk-metrics">
            <div class="metric-box">
              <div class="m-lbl">Estado</div>
              <div class="m-val is-text">${esc(shelfLabel(b.shelf))}</div>
            </div>
            ${b.shelf === "forgotten" && (dnfPositionText(b) || b.dnf_reason) ? `<div class="metric-box">
              <div class="m-lbl">Lo dejé en</div>
              <div class="m-val">${esc(dnfPositionText(b) || "—")}</div>
              ${b.dnf_reason ? `<div class="m-sub">${esc((DNF_REASONS.find(([k]) => k === b.dnf_reason) || [])[1] || b.dnf_reason)}</div>` : ""}
            </div>` : ""}
            ${b.shelf === "paused" && b.paused_at ? `<div class="metric-box">
              <div class="m-lbl">Pausado desde</div>
              <div class="m-val">${esc(b.paused_at.slice(0, 10))}</div>
              ${b.paused_percent != null || b.paused_page ? `<div class="m-sub">Por ${esc([b.paused_page ? `pág. ${b.paused_page}` : "", b.paused_percent != null ? `${Math.round(b.paused_percent)} %` : ""].filter(Boolean).join(" · "))}</div>` : ""}
            </div>` : ""}
            ${readDateDisplay !== "—" ? `<div class="metric-box">
              <div class="m-lbl">Fechas</div>
              <div class="m-val">${esc(readDateDisplay)}</div>
            </div>` : ""}
            ${b.platform ? `<div class="metric-box">
              <div class="m-lbl">Formato</div>
              <div class="m-val is-text">${esc(b.platform)}</div>
            </div>` : ""}
            ${effDelta != null ? `<div class="metric-box">
              <div class="m-lbl">Frente a la media</div>
              <div class="m-val">${deltaStr}</div>
            </div>` : ""}
            ${b.reading_seconds > 600 ? `<div class="metric-box">
              <div class="m-lbl">Tiempo en Kobo</div>
              <div class="m-val">${formatHours(b.reading_seconds)}</div>
            </div>` : ""}
          </div>

          ${customTags.length ? `
            <div class="personal-tags-row">
              <span class="personal-tags-lbl">Mis etiquetas</span>
              <div class="detail-tags detail-tags-inline">${customTags.join("")}</div>
            </div>` : ""}

          ${writable ? `
          <form id="form-edit-book" class="inline-form hidden">
            <div class="form-grid-2">
              <div>
                <label>Estantería</label>
                <select name="shelf">
                  ${[["read", "Leído"], ["currently-reading", "Leyendo"], ["to-read", "Por leer"], ["paused", "Pausado"], ["forgotten", "Abandonado"]].map(([val, lbl]) => `<option value="${val}" ${b.shelf === val ? "selected" : ""}>${lbl}</option>`).join("")}
                </select>
              </div>
              <div>
                <label>Formato</label>
                <select name="platform">
                  <option value="">Sin especificar</option>
                  ${(() => {
                    const opts = ["Físico", "Kobo", "Google Play Libros", "Kobo + Play Libros", "Digital", "Audiolibro"];
                    if (b.platform && !opts.includes(b.platform)) opts.push(b.platform);
                    return opts.map(p => `<option value="${esc(p)}" ${b.platform === p ? "selected" : ""}>${esc(p)}</option>`).join("");
                  })()}
                </select>
              </div>
            </div>
            <div>
              <label id="edit-rating-label">Tu nota</label>
              <div class="rating-input" id="edit-rating-input" data-name="decimal_rating" data-labelledby="edit-rating-label" data-value="${b.decimal_rating || ""}"></div>
            </div>
            <div class="form-grid-edit">
              <div>
                <label>Temática principal</label>
                <select name="primary_genre">
                  <option value="">Sin clasificar</option>
                  ${(() => {
                    const gOpts = [...getGenreOptions()];
                    if (b.primary_genre && !gOpts.includes(b.primary_genre)) gOpts.push(b.primary_genre);
                    return gOpts.map(g => `<option value="${esc(g)}" ${b.primary_genre === g ? "selected" : ""}>${esc(g)}</option>`).join("");
                  })()}
                </select>
              </div>
              <div>
                <label>Idioma de lectura</label>
                <select name="language">
                  <option value="">Sin especificar</option>
                  ${(() => {
                    const lOpts = [["es", "Español (ES)"], ["en", "Inglés (EN)"], ["ca", "Catalán (CA)"], ["fr", "Francés (FR)"], ["pt", "Portugués (PT)"]];
                    const curLang = (b.language || "").toLowerCase();
                    if (curLang && !lOpts.some(([code]) => code === curLang)) lOpts.push([curLang, curLang.toUpperCase()]);
                    return lOpts.map(([code, lbl]) => `<option value="${esc(code)}" ${curLang === code ? "selected" : ""}>${esc(lbl)}</option>`).join("");
                  })()}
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
                <input type="date" name="date_started" value="${esc((b.date_started || "").slice(0, 10))}" />
              </div>
              <div>
                <label>Fecha de lectura</label>
                <input type="date" name="date_read" value="${esc((b.date_read || "").slice(0, 10))}" />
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
            <label>Notas privadas</label>
            <textarea name="private_notes" class="textarea-sm" placeholder="Apuntes privados solo visibles para ti…">${esc(b.private_notes || "")}</textarea>
            <div class="row-actions-end">
              <button type="button" class="btn-secondary btn-sm" id="btn-cancel-edit-book">Cancelar</button>
              <button type="submit" class="btn-primary btn-sm">Guardar cambios</button>
            </div>
          </form>` : ""}
        </div>

        <div class="detail-section section-review${!writable && !b.my_review ? " hidden" : ""}" id="bk-s-review" data-toc="Reseña" data-toc-group="mine">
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
          ${(b.my_review || "").trim() ? `<div class="review-text">${esc(b.my_review)}</div>` : `<p class="muted text-sm">Todavía no has escrito nada sobre este libro.</p>`}
        </div>

        ${(progs.length || writable) ? `
          <div class="detail-section section-diary" id="bk-s-diary" data-toc="Diario" data-toc-group="mine">
            <h3>
              <span class="section-heading-with-count">Diario ${progs.length ? `<span class="section-count">${progs.length}</span>` : ""}</span>
              ${writable ? `<button type="button" class="btn-secondary btn-sm" id="btn-toggle-add-prog">Añadir avance</button>` : ""}
            </h3>
            ${writable ? `
            <form id="form-add-prog" class="inline-form hidden">
              ${b.pages ? `
              <div class="prog-range-field">
                <input type="range" class="progress-range" id="prog-range" min="0" max="${b.pages}" step="1" value="${lastProgressPage(b)}" aria-label="Página actual" />
                <div class="progress-range-scale"><span>0</span><span id="prog-range-read">Página ${lastProgressPage(b)} de ${b.pages}</span><span>${b.pages}</span></div>
              </div>` : ""}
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
            ${!progs.length ? `<p class="muted text-sm">Apunta cómo va la lectura: una frase basta.</p>` : ""}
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
            </div>` : ""}
          </div>` : ""}

        <div class="detail-section section-notes${!writable && !hls.length ? " hidden" : ""}" id="bk-s-notes" data-toc="Anotaciones" data-toc-group="mine">
          <h3>
            <span class="section-heading-with-count">Anotaciones <span class="section-count" id="detail-hl-count">${hls.length ? hlCountText : ""}</span></span>
            ${writable ? `<button type="button" class="btn-secondary btn-sm" id="btn-toggle-add-hl">Añadir cita</button>` : ""}
          </h3>

          ${hls.length ? buildHeatmapBar(hls) : ""}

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
                <select id="ocr-lang" class="ocr-lang-select">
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
              <select name="color" aria-label="Marcador">${markerOptions()}</select>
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
                ${["", ...highlightColors].map(c => `
                  <button type="button" class="color-pill detail-col-pill ${state.detailFilterColor === c ? "active" : ""}" data-color="${c}">
                    ${c ? `<span class="dot dot-${c}"></span>${colorLabel(c)}` : "Todos"}
                  </button>`).join("")}
              </div>
              ${!(state.viewingOther && state.profilePrefs && !state.profilePrefs.show_notes)
                ? `<label class="toggle-chip"><input type="checkbox" id="detail-only-notes" ${state.detailOnlyNotes ? "checked" : ""} /> <span>Solo apuntes</span></label>`
                : ""}
            </div>` : ""}

          <div id="detail-hl-list" class="stack-md mt-12">
            ${filteredHls.length ? filteredHls.map(renderHighlightCardInDetail).join("") : hls.length ? `<p class="muted text-sm">Ninguna anotación coincide.</p>` : ""}
          </div>
        </div>

        ${writable ? `
          <div class="detail-section section-private" id="bk-s-private" data-toc="Notas privadas" data-toc-group="mine">
            <h3>
              <span>Notas privadas</span>
              <button type="button" class="btn-ghost btn-sm" id="btn-edit-private-quick">${(b.private_notes || "").trim() ? "Editar" : "Escribir nota"}</button>
            </h3>
            ${(b.private_notes || "").trim()
              ? `<div class="review-text">${esc(b.private_notes)}</div>`
              : `<p class="muted text-sm">Lo que escribas aquí no aparece al compartir.</p>`}
          </div>` : ""}
      </section>
        </div>
      </div>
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
            const inList = state.books.find(x => x.id === b.id);
            if (inList) inList.synopsis = j.synopsis;
            showToast(`Sinopsis guardada (${j.source || "automática"})`);
            if (state.activeBook?.id === b.id) {
              state.activeBook.synopsis = j.synopsis;
              renderBookModal();
            }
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
        if (lbl) lbl.textContent = isNowOpen ? "Ocultar reseñas" : "Reseñas en Goodreads";
        if (isNowOpen) {
          loadGoodreadsReviews(false);
        }
      });
    }

    // Share book / review modal triggers (defaults to review checked, quote optional)
    const openBookShare = () => window.MiLibrotecaFeatures?.openShareBookModal(b);
    $("#btn-share-book-top")?.addEventListener("click", openBookShare);
    $("#btn-share-book-review")?.addEventListener("click", openBookShare);

    $("#btn-bookdive-neighbors")?.addEventListener("click", () => {
      closeBookModal();
      window.BookDive?.openNeighbors(b.id);
    });

    // Quick-edit review button opens the edit form and focuses the review textarea
    const openEditAt = field => {
      const form = $("#form-edit-book");
      if (!form) return;
      form.classList.remove("hidden");
      const ta = form.querySelector(`textarea[name="${field}"]`);
      if (ta) {
        ta.scrollIntoView({ behavior: "smooth", block: "center" });
        setTimeout(() => ta.focus({ preventScroll: true }), 180);
      }
    };
    $("#btn-edit-review-quick")?.addEventListener("click", () => openEditAt("my_review"));
    $("#btn-edit-private-quick")?.addEventListener("click", () => openEditAt("private_notes"));

    bindBookPageChrome(b);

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
            if (state.activeBook?.id === b.id) {
              await openBookDetail(b.id, { skipHash: true });
            }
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

    const progRange = $("#prog-range");
    if (progRange && b.pages) {
      const progForm = $("#form-add-prog");
      const pageIn = progForm.querySelector('[name="page"]');
      const pctIn = progForm.querySelector('[name="percent"]');
      const readout = $("#prog-range-read");
      const paint = page => {
        const pct = Math.round(page / b.pages * 100);
        readout.textContent = `Página ${page} de ${b.pages} · ${pct} %`;
        progRange.setAttribute("aria-valuetext", `Página ${page} de ${b.pages}, ${pct} %`);
        syncRangeFill(progRange);
        return pct;
      };
      paint(Number(progRange.value));
      progRange.addEventListener("input", () => {
        const page = Number(progRange.value);
        pageIn.value = page;
        pctIn.value = paint(page);
      });
      pageIn.addEventListener("input", () => {
        if (pageIn.value === "") return;
        progRange.value = Math.min(b.pages, Number(pageIn.value));
        pctIn.value = paint(Number(progRange.value));
      });
      pctIn.addEventListener("input", () => {
        if (pctIn.value === "") return;
        progRange.value = Math.round(Math.min(100, Number(pctIn.value)) * b.pages / 100);
        pageIn.value = progRange.value;
        paint(Number(progRange.value));
      });
    }
    $("#btn-toggle-add-prog")?.addEventListener("click", () => $("#form-add-prog")?.classList.toggle("hidden"));
    $("#btn-cancel-add-prog")?.addEventListener("click", () => $("#form-add-prog")?.classList.add("hidden"));
    $("#form-add-prog")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const subBtn = e.target.querySelector('button[type="submit"]');
      if (subBtn?.disabled) return;
      if (subBtn) subBtn.disabled = true;
      const fd = new FormData(e.target);
      const payload = {
        page: fd.get("page"),
        percent: fd.get("percent"),
        note_text: fd.get("note_text"),
      };
      try {
        const res = await fetch(`/api/books/${encodeURIComponent(b.id)}/progress`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (res.ok) {
          showToast("Avance guardado en el diario");
          await reloadLibrary();
          if (state.activeBook?.id === b.id) {
            await openBookDetail(b.id, { skipHash: true });
          }
        } else {
          const j = await res.json().catch(() => ({}));
          showToast(j.error || "Indica página, porcentaje o comentario");
        }
      } catch (_) {
        showToast("Error de red al guardar el avance");
      } finally {
        if (subBtn) subBtn.disabled = false;
      }
    });

    $("#btn-delete-book")?.addEventListener("click", async e => {
      if (!canWrite() || !confirm(`¿Eliminar definitivamente «${b.title}» y sus citas manuales?`)) return;
      const btn = e.currentTarget;
      if (btn.disabled) return;
      btn.disabled = true;
      try {
        const res = await fetch(`/api/books/${encodeURIComponent(b.id)}`, { method: "DELETE" });
        if (res.ok) {
          closeBookModal();
          await reloadLibrary();
          showToast("Libro manual eliminado");
        } else {
          const j = await res.json().catch(() => ({}));
          showToast(j.error || "No se pudo eliminar el libro");
          btn.disabled = false;
        }
      } catch (_) {
        showToast("Error de red al eliminar el libro");
        btn.disabled = false;
      }
    });

    $("#btn-pause-book")?.addEventListener("click", async () => {
      const extra = await askStop(b, "pause");
      if (extra) await changeShelf(b, "paused", extra);
    });
    $("#btn-resume-book")?.addEventListener("click", () => resumeBook(b));
    $("#btn-abandon-book")?.addEventListener("click", async () => {
      const extra = await askStop(b, "abandon");
      if (extra) await changeShelf(b, "forgotten", extra);
    });
    const editRating = $("#edit-rating-input");
    if (editRating) mountRatingInput(editRating, editRating.dataset.value);
    $("#btn-toggle-edit-book")?.addEventListener("click", () => $("#form-edit-book")?.classList.toggle("hidden"));
    $("#btn-cancel-edit-book")?.addEventListener("click", () => $("#form-edit-book")?.classList.add("hidden"));
    $("#form-edit-book")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const subBtn = e.target.querySelector('button[type="submit"]');
      if (subBtn?.disabled) return;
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

      // Saving a review must not turn every imported field into a manual override.
      for (const [field, value] of Object.entries(payload)) {
        let previous;
        if (field === "custom_shelves") previous = (b.custom_shelves || []).join(", ");
        else if (field === "date_started" || field === "date_read") previous = (b[field] || "").slice(0, 10);
        else if (field === "language") previous = (b[field] || "").toLowerCase();
        else previous = b[field];
        if ((value ?? "") === (previous ?? "")) delete payload[field];
      }
      if (!Object.keys(payload).length) {
        e.target.classList.add("hidden");
        return;
      }
      if (payload.shelf === "forgotten" || payload.shelf === "paused") {
        const extra = await askStop(b, payload.shelf === "paused" ? "pause" : "abandon");
        if (extra === null) return;
        Object.assign(payload, extra);
      }
      if (subBtn) subBtn.disabled = true;
      try {
        const res = await fetch(`/api/books/${encodeURIComponent(b.id)}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (res.ok) {
          showToast("Ficha guardada");
          await reloadLibrary();
          if (state.activeBook?.id === b.id) {
            await openBookDetail(b.id, { skipHash: true });
          }
        } else {
          const j = await res.json().catch(() => ({}));
          showToast(j.error || "No se pudieron guardar los cambios");
        }
      } catch (_) {
        showToast("Error de red al guardar los cambios");
      } finally {
        if (subBtn) subBtn.disabled = false;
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
      const subBtn = e.target.querySelector('button[type="submit"]');
      if (subBtn?.disabled) return;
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

      if (subBtn) subBtn.disabled = true;
      try {
        const res = await fetch(`/api/books/${encodeURIComponent(b.id)}/highlights`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (res.ok) {
          showToast(chunks.length > 1 ? `${chunks.length} citas guardadas en SQLite y Markdown` : "Subrayado guardado en SQLite y Vault Markdown");
          await reloadLibrary();
          if (state.activeBook?.id === b.id) {
            await openBookDetail(b.id, { skipHash: true });
          }
        } else {
          const j = await res.json().catch(() => ({}));
          showToast(j.error || "Escribe al menos una cita o un apunte");
        }
      } catch (_) {
        showToast("Error de red al guardar el subrayado");
      } finally {
        if (subBtn) subBtn.disabled = false;
      }
    });

    bindDetailHighlightListEvents(b);

    const dSearch = $("#detail-hl-search");
    if (dSearch) {
      dSearch.addEventListener("input", e => {
        state.detailSearch = e.target.value;
        clearTimeout(state.detailSearchTimer);
        state.detailSearchTimer = setTimeout(updateDetailHighlightsList, 120);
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
      if (state.detailFilterColor && markerColor(h.color) !== state.detailFilterColor) return false;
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
    window.MiLibrotecaFeatures?.bindHighlightActions(listEl, async info => {
      if (info?.kind === "favorite" && state.activeBook?.id === b.id) {
        const hl = (state.activeBook.highlights || []).find(x => x.id === info.hlId);
        if (hl) hl.is_favorite = info.is_favorite ? 1 : 0;
        state.quotesOffset = 0;
        return;
      }
      if (info?.kind === "tags" && state.activeBook?.id === b.id) {
        const hl = (state.activeBook.highlights || []).find(x => x.id === info.hlId);
        if (hl) hl.tags = info.tags || [];
        updateDetailHighlightsList();
        await reloadLibrary();
        return;
      }
      await reloadLibrary();
      if (state.activeBook?.id === b.id) {
        await openBookDetail(b.id, { skipHash: true });
      }
    });
    listEl.querySelectorAll(".btn-del-hl").forEach(btn => btn.addEventListener("click", async () => {
      if (btn.disabled || !confirm("¿Eliminar este subrayado manual?")) return;
      btn.disabled = true;
      try {
        const res = await fetch(`/api/highlights/${encodeURIComponent(btn.dataset.hl)}`, { method: "DELETE" });
        if (res.ok) {
          showToast("Subrayado manual eliminado");
          await reloadLibrary();
          if (state.activeBook?.id === b.id) {
            await openBookDetail(b.id, { skipHash: true });
          }
        } else {
          showToast("No se pudo eliminar el subrayado");
          btn.disabled = false;
        }
      } catch (_) {
        showToast("Error de red al eliminar el subrayado");
        btn.disabled = false;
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
      const subBtn = form.querySelector('button[type="submit"]');
      if (subBtn?.disabled) return;
      const hlId = form.dataset.hl;
      const fd = new FormData(form);
      if (subBtn) subBtn.disabled = true;
      try {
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
          if (state.activeBook?.id === b.id) {
            await openBookDetail(b.id, { skipHash: true });
          }
        } else {
          const j = await res.json().catch(() => ({}));
          showToast(j.error || "No se pudo actualizar la cita");
        }
      } catch (_) {
        showToast("Error de red al actualizar la cita");
      } finally {
        if (subBtn) subBtn.disabled = false;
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
      <div class="hl-card hl-color-${markerColor(h.color)}">
        ${isEditing ? `
          <form class="inline-form form-edit-hl" data-hl="${esc(h.id)}" style="margin-top:0">
            <textarea name="quote" required>${esc(h.quote || "")}</textarea>
            <textarea name="note" class="textarea-sm" placeholder="Apunte personal (opcional)">${esc(h.note || "")}</textarea>
            <div class="form-grid-3">
              <input type="number" name="page_number" value="${h.page_number || ""}" placeholder="Página" />
              <input type="text" name="chapter" value="${esc(h.chapter || "")}" placeholder="Capítulo" />
              <select name="color" aria-label="Marcador">${markerOptions(h.color)}</select>
            </div>
            <div class="row-actions-end">
              <button type="button" class="btn-secondary btn-sm btn-cancel-edit-hl">Cancelar</button>
              <button type="submit" class="btn-primary btn-sm">Guardar cita</button>
            </div>
          </form>
        ` : `
          ${editorialQuote(h)}
          ${(h.note || "").trim() ? `
            <div class="hl-note">
              <span class="hl-note-label">Apunte personal</span>
              ${esc(h.note)}
            </div>` : ""}
          <div class="hl-meta">
            <span>${esc(sourceLabel(h.source))}</span>
            ${h.chapter ? `<span>${esc(h.chapter)}</span>` : ""}
            ${pg ? `<span>${pg}</span>` : ""}
            ${pct ? `<span>${pct}</span>` : ""}
            ${dt ? `<span>${esc(dt)}</span>` : ""}
            ${safeHttpUrl(h.source_url) ? `<a class="hl-book-link" target="_blank" rel="noopener noreferrer" href="${esc(safeHttpUrl(h.source_url))}">Play Libros ↗</a>` : ""}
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
        ${editorialQuote(h)}
        ${(h.note || "").trim() ? `<div class="hl-note"><span class="hl-note-label">Apunte personal</span>${esc(h.note)}</div>` : ""}
        <div class="hl-meta">
          ${sourceBook(h)}
          ${h.page_number ? `<span>Pág. ${h.page_number}${h.page_is_estimated ? " (est.)" : ""}</span>` : ""}
          ${h.created_at ? `<span>${esc(h.created_at.slice(0, 10))}</span>` : ""}
        </div>
      `;
    } catch (_) {
      state.serendipityQuote = null;
      if (shareBtn) shareBtn.disabled = true;
    }
  }

  async function loadQuotes(reset = true) {
    if (reset) state.quotesOffset = 0;
    const src = $("#q-source").value;
    const revision = state.quotesRevision = (state.quotesRevision || 0) + 1;
    $("#view-quotes").classList.toggle("showing-diary", src === "goodreads_gdpr");
    $("#q-search").placeholder = src === "goodreads_gdpr" ? "Buscar en el diario" : "Buscar citas o apuntes";

    try {
      if (src === "goodreads_gdpr") {
        const params = new URLSearchParams();
        const q = ($("#q-search").value || "").trim();
        if (q) params.set("q", q);
        if ($("#q-has-note").checked) params.set("has_note", "1");
        const data = await apiGet(`/api/progress?${params.toString()}`);
        if (revision !== state.quotesRevision) return;
        state.quotesTotal = data.total || 0;
        $("#q-count").textContent = `${state.quotesTotal} entrada${state.quotesTotal === 1 ? "" : "s"} de diario`;
        $("#quotes-list").innerHTML = (data.items || []).map(p => `
          <article class="hl-card diary-card">
            <div class="diary-heading">
              <span>${lineIcon("M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM2 7h4m-4 5h4m-4 5h4M10 8h6m-6 4h4")}${state.viewingOther ? "Diario" : "Mi diario"}</span>
              <time>${esc((p.created_at || "").replace("T", " ").slice(0, 16))}</time>
            </div>
            <div class="prog-body">${(p.note_text || "").trim() ? esc(p.note_text) : '<span class="muted">Registro de progreso sin nota</span>'}</div>
            <div class="hl-meta">
              ${sourceBook(p)}
              ${p.page != null ? `<span>Pág. ${p.page}</span>` : ""}
              ${p.percent != null ? `<span>${p.percent} %</span>` : ""}
              ${p.source === "goodreads_gdpr" ? "<span>Goodreads</span>" : ""}
            </div>
          </article>
        `).join("") || `<p class="muted">No hay entradas que coincidan.</p>`;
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
      if (revision !== state.quotesRevision) return;
      state.quotesTotal = data.total || 0;
      $("#q-count").textContent = `${state.quotesTotal.toLocaleString("es-ES")} resultado${state.quotesTotal === 1 ? "" : "s"}`;

      const html = (data.items || []).map(h => {
        const pg = h.page_number ? `Pág. ${h.page_number}${h.page_is_estimated ? " (est.)" : ""}` : "";
        const dt = (h.created_at || "").replace("T", " ").slice(0, 16);
        return `
          <article class="hl-card hl-color-${markerColor(h.color)}">
            ${editorialQuote(h)}
            ${(h.note || "").trim() ? `
              <div class="hl-note">
                <span class="hl-note-label">Apunte personal</span>
                ${esc(h.note)}
              </div>` : ""}
            <div class="hl-meta">
              ${sourceBook(h)}
              ${pg ? `<span>${pg}</span>` : ""}
              ${dt ? `<span>${esc(dt)}</span>` : ""}
              <span>${esc(sourceLabel(h.source))}</span>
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

      window.MiLibrotecaFeatures?.bindHighlightActions($("#quotes-list"), info => {
        if (info?.kind === "favorite" && !$("#q-only-fav")?.checked) return;
        reloadLibrary().catch(() => {});
      });

      state.quotesOffset += (data.items || []).length;
      const moreBtn = $("#btn-quotes-more");
      if (state.quotesOffset < state.quotesTotal) {
        moreBtn.classList.remove("hidden");
        moreBtn.textContent = `Cargar más (${state.quotesTotal - state.quotesOffset} restantes)`;
      } else {
        moreBtn.classList.add("hidden");
      }
    } catch (_) {
      if (revision === state.quotesRevision) {
        showToast("No se pudieron cargar las citas");
      }
    }
  }

  /* ==================== NAVIGATION & EVENTS ==================== */
  function updateNavState() {
    const view = state.activeView;
    const nav = navForView(view);
    $$("#nav-main .nav-tab").forEach(t => {
      const isAct = t.dataset.nav === nav;
      t.classList.toggle("active", isAct);
      if (isAct) t.setAttribute("aria-current", "page");
      else t.removeAttribute("aria-current");
    });
    const subtabs = $$("#profile-subnav .profile-subtab");
    subtabs.forEach(t => {
      if (t.dataset.view === view) t.setAttribute("aria-current", "page");
      else t.removeAttribute("aria-current");
    });
    // Una sola subpestaña visible no aporta nada: se oculta la barra.
    const visibleSubtabs = subtabs.filter(t => !t.classList.contains("hidden")).length;
    $("#profile-subnav").classList.toggle("hidden", nav !== "profile" || visibleSubtabs < 2 || isBookPageOpen());
    moveNavIndicator();
  }

  function switchView(viewName, { skipHash = false, scrollTarget = null, instantScroll = false, skipQuotesLoad = false } = {}) {
    closeAccountMenu(false);
    if (isBookPageOpen()) closeBookModal({ skipHash: true });
    if (viewName === "quotes" && !state.hasQuotes) viewName = "library";
    if (viewName === "discover" && state.viewingOther) viewName = "home";
    if (viewName === "analytics" && !state.hasStats) viewName = "home";
    if (viewName === "year" && !state.hasStats) viewName = "library";
    if (PROFILE_VIEWS.has(viewName)) state.lastProfileView = viewName;
    const prevView = state.activeView;
    if (prevView === "analytics" && viewName !== "analytics" && state.analyticsRenderTimer) {
      clearTimeout(state.analyticsRenderTimer);
      state.analyticsRenderTimer = null;
      state.analyticsRendered = false;
    }
    state.activeView = viewName;
    state.pendingScrollTarget = scrollTarget || null;
    state.pendingScrollInstant = !!instantScroll;
    $$(".view").forEach(v => v.classList.toggle("active", v.id === `view-${viewName}`));
    updateNavState();
    if ((prevView !== viewName || window.innerWidth <= 768) && !scrollTarget) {
      window.scrollTo(0, 0);
    }
    if (viewName === "year") window.BookYear.render();
    else window.BookWrapped.close();
    if (viewName === "discover" && state.discoverVersion !== state.libraryVersion) {
      state.discoverVersion = state.libraryVersion;
      window.MiLibrotecaFeatures?.renderDiscoverView();
      window.BookDive?.refreshIfActive();
    }
    if (viewName === "quotes" && !skipQuotesLoad && state.quotesOffset === 0) {
      if (!state.serendipityQuote && state.highlightCount > 1) loadSerendipityQuote();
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
        if (state.activeView !== "analytics") {
          state.analyticsRendered = false;
          return;
        }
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
    } else if (viewName === "analytics" && state.analyticsRendered) {
      const isCompact = window.innerWidth <= 640;
      if (isCompact !== state.lastAnalyticsCompact) {
        state.lastAnalyticsCompact = isCompact;
        window.LibraryAnalytics?.render(state.books, state.analytics, openBookDetail);
      } else {
        setTimeout(() => window.LibraryAnalytics?.resize(), 20);
      }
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
      if (window.LibraryAccounts.invitationChanged()) return location.reload();
      if (state.auth?.can_read && !document.body.classList.contains("access-pending")) applyRouteFromHash();
    });

    $$("#nav-main .nav-tab").forEach(btn => btn.addEventListener("click", () => {
      const nav = btn.dataset.nav;
      switchView(nav === "profile" ? state.lastProfileView : nav);
    }));
    $$("#profile-subnav .profile-subtab").forEach(btn => btn.addEventListener("click", () => switchView(btn.dataset.view)));
    $("#brand-home").addEventListener("click", () => switchView("home"));
    $("#btn-home-library").addEventListener("click", () => switchView("library"));
    $("#btn-library-start").addEventListener("click", () => switchView("home"));
    document.fonts?.ready.then(moveNavIndicator);

    // Hardcover Diff & Sync modal is handled by MiLibrotecaFeatures on #btn-hc-pull
    bindAccountMenu();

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

    // Delegated click & keyboard open for library grid and table (avoids rebinding hundreds of listeners)
    ["#library-grid", "#home-recent"].forEach(sel => {
      $(sel)?.addEventListener("click", e => {
        const card = e.target.closest(".book-card[data-book]");
        if (card) openBookDetail(card.dataset.book);
      });
      $(sel)?.addEventListener("keydown", e => {
        if (e.key !== "Enter" && e.key !== " ") return;
        const card = e.target.closest(".book-card[data-book]");
        if (card) {
          e.preventDefault();
          openBookDetail(card.dataset.book);
        }
      });
    });
    bindCatalogIndex();
    $("#view-quotes").addEventListener("click", e => {
      const byline = e.target.closest(".book-byline");
      if (byline) openBookDetail(byline.dataset.book);
    });

    // Add book modal
    $("#btn-add-book-open")?.addEventListener("click", openAddBookModal);
    $("#add-book-close")?.addEventListener("click", closeAddBookModal);
    $("#add-book-backdrop")?.addEventListener("click", closeAddBookModal);
    $("#btn-add-book-cancel")?.addEventListener("click", closeAddBookModal);
    $("#form-add-book")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const subBtn = e.target.querySelector('button[type="submit"]');
      if (subBtn?.disabled) return;
      if (subBtn) subBtn.disabled = true;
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
      try {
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
      } catch (_) {
        showToast("Error de red al añadir el libro");
      } finally {
        if (subBtn) subBtn.disabled = false;
      }
    });

    // Reading goal modal
    $("#goal-modal-close")?.addEventListener("click", closeGoalModal);
    $("#goal-modal-backdrop")?.addEventListener("click", closeGoalModal);
    $("#btn-goal-cancel")?.addEventListener("click", closeGoalModal);
    $("#form-goal-modal")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const subBtn = e.target.querySelector('button[type="submit"]');
      if (subBtn?.disabled) return;
      if (subBtn) subBtn.disabled = true;
      const inp = $("#goal-target-input");
      const year = inp?.dataset.year || String(new Date().getFullYear());
      const target = parseInt(inp?.value || "0", 10) || 0;
      try {
        if (await saveGoal(year, target)) closeGoalModal();
      } finally {
        if (subBtn) subBtn.disabled = false;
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
      $("#f-shelf").value = state.books.some(b => b.shelf === "read") ? "read" : "all";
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
      qTimer = setTimeout(() => {
        loadQuotes(true);
        if (state.activeView === "quotes") syncUrlHash(true);
      }, 220);
    });
    $$("#q-color-pills .color-pill").forEach(btn => btn.addEventListener("click", () => {
      $$("#q-color-pills .color-pill").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      state.quotesColor = btn.dataset.color;
      loadQuotes(true);
    }));
    ["#q-source", "#q-genre", "#q-year", "#q-tag", "#q-only-fav", "#q-has-note"].forEach(sel => {
      const el = $(sel);
      if (el) el.addEventListener("change", () => {
        loadQuotes(true);
        if (sel === "#q-tag" && state.activeView === "quotes") syncUrlHash(true);
      });
    });
    $("#btn-quotes-more").addEventListener("click", () => loadQuotes(false));
    $("#btn-random-quote").addEventListener("click", loadSerendipityQuote);
    $("#btn-share-random-quote")?.addEventListener("click", () => {
      if (state.serendipityQuote && window.MiLibrotecaFeatures) {
        window.MiLibrotecaFeatures.openShareQuoteModal(state.serendipityQuote);
      }
    });

    // Ficha de libro: menús, índice que sigue la lectura y J/K para pasar de libro
    document.addEventListener("click", e => {
      if (!e.target.closest?.(".bk-menu-wrap")) closeBookMenus();
    });
    window.addEventListener("scroll", () => {
      if (state.bookTocFrame) return;
      state.bookTocFrame = requestAnimationFrame(() => {
        state.bookTocFrame = 0;
        syncBookToc();
      });
    }, { passive: true });
    document.addEventListener("keydown", e => {
      if (!isBookPageOpen() || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
      if (e.target.closest?.("input, textarea, select, [contenteditable], [role=slider], dialog") || document.querySelector("dialog[open]")) return;
      if (!$("#cmd-modal")?.classList.contains("hidden")) return;
      if (e.key === "j" || e.key === "k") {
        e.preventDefault();
        stepBook(e.key === "j" ? 1 : -1);
      }
    });

    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && !document.querySelector("dialog[open]")) {
        if (closeAccountMenu(true)) return;
        if (window.MiLibrotecaFeatures?.closeTopFeatureModal?.()) return;
        if (!$("#add-book-modal")?.classList.contains("hidden")) closeAddBookModal();
        else if (!$("#goal-modal")?.classList.contains("hidden")) closeGoalModal();
        else closeBookMenus();
      }
    });

    // Resize ECharts cleanly (re-render if crossing mobile/desktop chart layout)
    let resizeTimer;
    window.addEventListener("resize", () => {
      moveNavIndicator();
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
