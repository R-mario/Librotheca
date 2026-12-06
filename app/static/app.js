/* Mi Libroteca — Frontend SPA */

(function () {
  const state = {
    books: [],
    analytics: null,
    meta: null,
    activeView: "library",
    viewMode: "grid",
    analyticsRendered: false,
    quotesOffset: 0,
    quotesTotal: 0,
    quotesColor: "",
    activeBook: null,
    detailFilterColor: "",
    detailOnlyNotes: false,
    detailSearch: "",
    coverVersions: {},
    coverTriedUrls: {},
    coversPollTimer: null,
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
        authLbl.textContent = "Admin";
        authBtn.title = "Iniciar sesión como administrador para editar";
      } else if (a.read_only) {
        authBtn.classList.add("hidden");
        badge.classList.remove("hidden");
      } else {
        authBtn.classList.add("hidden");
        badge.classList.add("hidden");
      }
    }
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
        body: JSON.stringify({ password }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {
        if (errEl) {
          errEl.textContent = j.error || "Contraseña incorrecta";
          errEl.classList.remove("hidden");
        }
        return false;
      }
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
        state.auth = await r.json();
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
    return `<img src="${esc(coverSrc)}" alt="${esc(book.title)}"${lazyAttr} onerror="this.outerHTML='<div class=\\'cover-fallback\\'><div class=\\'cover-fallback-title\\'>' + this.alt + '</div></div>'" />`;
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

  async function init() {
    bindEvents();
    const savedTheme = localStorage.getItem("milibroteca_theme");
    const resolvedTheme = (savedTheme === "paper" || savedTheme === "light") ? "paper" : "ink";
    document.documentElement.setAttribute("data-theme", resolvedTheme);

    if (window.MiLibrotecaFeatures) {
      window.MiLibrotecaFeatures.init({
        getBooks: () => state.books,
        getAnalytics: () => state.analytics,
        openBook: openBookDetail,
        reloadLibrary,
        showToast,
        buildCoverSrc,
        canWrite,
      });
    }

    await fetchAuthStatus();
    if (!state.auth.requires_login) {
      await reloadLibrary();
      loadSerendipityQuote();
    } else {
      $("#brand-sub").textContent = "Acceso protegido";
    }
  }

  async function reloadLibrary() {
    const data = await apiGet("/api/library");
    state.books = data.books || [];
    state.analytics = data.analytics || {};
    state.meta = data.meta || {};
    state.analyticsRendered = false;

    const readBooks = state.books.filter(b => b.shelf === "read");

    $("#brand-sub").textContent = `${readBooks.length} leídos`;

    populateFilters();
    updateMissingCoversBadge();
    renderKPIs();
    renderLibrary();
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
    const rated = read.filter(b => b.decimal_rating);
    const avgRating = rated.length ? (rated.reduce((a, b) => a + b.decimal_rating, 0) / rated.length).toFixed(2) : "—";
    const totalPages = read.reduce((a, b) => a + (b.pages || 0), 0);
    const totalHours = state.books.reduce((a, b) => a + (b.reading_seconds || 0), 0) / 3600;
    const totalHl = state.books.reduce((a, b) => a + (b.highlight_count || 0), 0);
    const totalNotes = state.books.reduce((a, b) => a + (b.note_count || 0), 0);
    const reviewed = read.filter(b => (b.my_review || "").trim()).length;

    $("#library-kpis").innerHTML = `
      <div class="kpi-item">
        <div class="kpi-label">Leídos</div>
        <div class="kpi-val">${read.length}</div>
        <div class="kpi-sub">${state.books.filter(b => b.shelf === "to-read").length} por leer, ${state.books.filter(b => b.shelf === "currently-reading").length} en curso</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Páginas</div>
        <div class="kpi-val">${totalPages.toLocaleString("es-ES")}</div>
        <div class="kpi-sub">Media: ${read.length ? Math.round(totalPages / read.length) : 0} págs./libro</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Nota media</div>
        <div class="kpi-val">${avgRating}</div>
        <div class="kpi-sub">${reviewed} reseñas propias</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Subrayados</div>
        <div class="kpi-val">${totalHl.toLocaleString("es-ES")}</div>
        <div class="kpi-sub">${totalNotes} apuntes en ${state.books.filter(b => b.highlight_count > 0).length} libros</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Horas Kobo</div>
        <div class="kpi-val">${totalHours.toFixed(0)} h</div>
        <div class="kpi-sub">${state.analytics?.reading_speed?.avg_pages_per_hour || "—"} págs./hora</div>
      </div>
    `;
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

        const ratingVal = b.decimal_rating || b.my_rating;
        const metaParts = [];
        if (ratingVal) metaParts.push(`<span class="book-rating-inline">${ratingVal}</span>`);
        if (b.primary_genre) metaParts.push(`<span class="book-meta-genre" title="${esc(b.primary_genre)}">${esc(b.primary_genre)}</span>`);
        else if (b.date_read) metaParts.push(`<span>${esc(b.date_read.slice(0, 4))}</span>`);

        const signals = [];
        if (b.highlight_count > 0) signals.push(`${b.highlight_count} ${b.highlight_count === 1 ? "cita" : "citas"}`);
        if (b.note_count > 0) signals.push(`${b.note_count} ${b.note_count === 1 ? "nota" : "notas"}`);
        if ((b.my_review || "").trim()) signals.push("Reseña");
        if (b.date_read && b.primary_genre) signals.push(b.date_read.slice(0, 4));

        return `
          <article class="book-card" data-book="${esc(b.id)}" tabindex="0">
            <div class="cover-wrap">${coverHtml}</div>
            <div class="book-card-body">
              <div class="book-title" title="${esc(b.title)}">${esc(b.title)}</div>
              <div class="book-author" title="${esc(b.author)}">${esc(b.author)}</div>
              ${metaParts.length ? `<div class="book-meta-foot">${metaParts.join("")}</div>` : ""}
              ${signals.length ? `<div class="book-signals">${esc(signals.join(", "))}</div>` : ""}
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
        const deltaHtml = effDelta != null
          ? `<span class="${effDelta >= 0 ? "delta-pos" : "delta-neg"}">${effDelta >= 0 ? "+" : ""}${effDelta.toFixed(2)}</span>`
          : "—";
        const isSel = state.activeBook && state.activeBook.id === b.id;
        return `
          <tr data-book="${esc(b.id)}" tabindex="0" class="${isSel ? "is-selected" : ""}">
            <td class="table-title">${esc(b.title)}</td>
            <td class="muted">${esc(b.author)}</td>
            <td class="table-genre">${esc(b.primary_genre || "—")}</td>
            <td class="muted">${esc(b.platform || "—")}</td>
            <td class="num">${formatRating(b)}</td>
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
  async function openBookDetail(bookId) {
    const book = await apiGet(`/api/books/${encodeURIComponent(bookId)}`);
    state.activeBook = book;
    state.detailFilterColor = "";
    state.detailOnlyNotes = false;
    state.detailSearch = "";
    renderBookModal();
    $("#book-modal").classList.remove("hidden");
    $("#book-modal").setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
  }

  function closeBookModal() {
    $("#book-modal").classList.add("hidden");
    $("#book-modal").setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    state.activeBook = null;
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

  function renderBookModal() {
    const b = state.activeBook;
    if (!b) return;
    const hls = b.highlights || [];
    const coverHtml = buildCoverImgHtml(b);

    const effDelta = getEffectiveDelta(b);
    const deltaStr = effDelta != null
      ? `<span class="${effDelta >= 0 ? "delta-pos" : "delta-neg"}">${effDelta >= 0 ? "+" : ""}${effDelta.toFixed(2)}</span>`
      : "—";

    const filteredHls = hls.filter(h => {
      if (state.detailFilterColor && h.color !== state.detailFilterColor) return false;
      if (state.detailOnlyNotes && !(h.note || "").trim()) return false;
      if (state.detailSearch) {
        const q = state.detailSearch.toLowerCase();
        if (!`${h.quote} ${h.note || ""} ${h.chapter || ""}`.toLowerCase().includes(q)) return false;
      }
      return true;
    });

    const metaItems = [
      `<span>${esc(b.primary_genre || "Sin género")}</span>`,
      `<span>${b.is_fiction === 0 ? "No ficción" : "Ficción"}</span>`,
      `<span>${esc(b.platform || "Físico")}</span>`,
      `<span>${esc(shelfLabel(b.shelf))}</span>`,
    ];
    if (b.language) {
      const srcLbl = { highlights: "subrayados", review: "reseña", manual: "manual", isbn: "ISBN", publisher: "editorial", edition: "edición" }[b.language_source] || b.language_source || "";
      metaItems.push(`<span title="Idioma detectado por: ${esc(srcLbl)}">${esc(b.language.toUpperCase())}${srcLbl ? ` (${esc(srcLbl)})` : ""}</span>`);
    }
    if (b.goodreads_id) {
      metaItems.push(`<a target="_blank" rel="noopener" href="https://www.goodreads.com/book/show/${esc(b.goodreads_id)}">Goodreads ↗</a>`);
    }
    if (b.hc_slug) {
      metaItems.push(`<a target="_blank" rel="noopener" href="https://hardcover.app/books/${esc(b.hc_slug)}">Hardcover ↗</a>`);
    }

    const customTags = (b.custom_shelves || []).map(s => `<span class="tag-neutral">${esc(s)}</span>`);
    const moodTags = (b.hc_moods || []).map(m => `<span class="tag-mood">${esc(m)}</span>`);
    const allTags = [...customTags, ...moodTags];

    const writable = canWrite();

    $("#modal-body").innerHTML = `
      <div class="detail-hero">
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
        <div>
          <h2 class="detail-title">${esc(b.title)}</h2>
          <div class="detail-author">
            ${esc(b.author)}${b.author_country ? `, ${esc(b.author_country)}` : ""}${b.original_pub_year ? ` (${b.original_pub_year})` : ""}
          </div>

          <div class="detail-meta-line">${metaItems.join("")}</div>

          ${allTags.length ? `<div class="detail-tags">${allTags.join("")}</div>` : ""}

          <div class="detail-metrics">
            <div class="metric-box">
              <div class="m-lbl">Tu nota</div>
              <div class="m-val is-accent">${formatRating(b)}</div>
            </div>
            <div class="metric-box">
              <div class="m-lbl">Extensión</div>
              <div class="m-val">${b.pages ? b.pages + " p." : "—"}</div>
            </div>
            <div class="metric-box">
              <div class="m-lbl">Leído</div>
              <div class="m-val text-sm">${esc(b.date_read || "—")}</div>
            </div>
            ${b.reading_seconds > 600 ? `
              <div class="metric-box">
                <div class="m-lbl">Tiempo Kobo</div>
                <div class="m-val">${formatHours(b.reading_seconds)}</div>
              </div>` : ""}
            <div class="metric-box">
              <div class="m-lbl">Citas / Diario</div>
              <div class="m-val">${b.highlight_count || 0} / ${b.progress_count || 0}</div>
            </div>
          </div>

          <div class="multi-ratings-bar">
            <div class="mr-chip">
              <span class="mr-src">Goodreads</span>
              <span class="mr-val">${b.average_rating || "—"}</span>
              <span class="mr-sub">${b.average_rating ? `Δ: ${deltaStr}` : "Sin media en CSV"}</span>
            </div>
            <div class="mr-chip">
              <span class="mr-src">Hardcover</span>
              <span class="mr-val">${b.hc_rating || "—"}</span>
              <span class="mr-sub">${b.hc_ratings_count ? b.hc_ratings_count.toLocaleString("es-ES") + " votos" : "Sin votos"}${b.hc_user_rating ? ` (Tú: ${b.hc_user_rating})` : ""}</span>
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
              <span class="mr-src">Consenso ext.</span>
              <span class="mr-val">${b.consensus_rating || "—"}</span>
              <span class="mr-sub">${!b.average_rating && effDelta != null ? `Δ: ${deltaStr} — ` : ""}${writable && b.hc_book_id ? `<button type="button" class="text-btn" id="btn-hc-sync-book" style="font-size:11px;padding:0;margin:0">Sincronizar @mari0</button>` : (b.hc_book_id ? "Enlazado a HC" : "Sin enlace HC")}</span>
            </div>
          </div>
        </div>
      </div>

      ${(b.progress_updates && b.progress_updates.length) ? `
        <div class="detail-section">
          <h3><span>Diario de lectura (${b.progress_updates.length})</span></h3>
          <div class="progress-timeline">
            ${b.progress_updates.map(p => `
              <div class="prog-item">
                <div class="prog-head">
                  <span>${esc((p.created_at || "").replace("T", " ").slice(0, 16))}</span>
                  ${p.page != null ? `<span>Pág. ${p.page}</span>` : ""}
                  ${p.percent != null ? `<span>${p.percent} %</span>` : ""}
                </div>
                ${(p.note_text || "").trim() ? `<div class="prog-body">${esc(p.note_text)}</div>` : `<div class="muted text-xs">Actualización de progreso registrada</div>`}
              </div>
            `).join("")}
          </div>
        </div>` : ""}

      ${b.synopsis ? `
        <div class="detail-section">
          <h3>Sinopsis</h3>
          <div class="synopsis-text">${esc(b.synopsis)}</div>
        </div>` : ""}

      <div class="detail-section">
        <h3>
          <span>Reseña y metadatos</span>
          ${writable ? `<button type="button" class="btn-secondary btn-sm" id="btn-toggle-edit-book">Editar ficha</button>` : ""}
        </h3>
        <div class="review-text">${(b.my_review || "").trim() ? esc(b.my_review) : (writable ? '<span class="muted">Sin reseña todavía. Pulsa «Editar ficha» para escribir la tuya o ajustar formato y nota.</span>' : '<span class="muted">Sin reseña registrada.</span>')}</div>

        <form id="form-edit-book" class="inline-form hidden">
          <div class="form-grid-3">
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
            <div>
              <label>Fecha de lectura</label>
              <input type="date" name="date_read" value="${(b.date_read || "").slice(0, 10)}" />
            </div>
          </div>
          <div class="form-grid-edit">
            <div>
              <label>Temática principal</label>
              <select name="primary_genre">
                ${[
                  "Ciencia Ficción", "Fantasía", "Terror y Horror Cósmico", "Thriller, Misterio y Policiaca",
                  "Ficción Literaria y Contemporánea", "Clásicos y Literatura Universal", "Relatos y Cuentos",
                  "Filosofía", "Psicología y Ciencia Cognitiva", "Ciencia y Divulgación",
                  "Política, Economía y Sociedad", "Historia y Memorias"
                ].map(g => `<option value="${g}" ${b.primary_genre === g ? "selected" : ""}>${g}</option>`).join("")}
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
          <textarea name="my_review" placeholder="Escribe o actualiza tu reseña personal…">${esc(b.my_review || "")}</textarea>
          <div class="row-actions-end">
            <button type="button" class="btn-secondary btn-sm" id="btn-cancel-edit-book">Cancelar</button>
            <button type="submit" class="btn-primary btn-sm">Guardar cambios</button>
          </div>
        </form>
      </div>

      <div class="detail-section">
        <h3>
          <span>Subrayados y apuntes (${filteredHls.length}${filteredHls.length !== hls.length ? ` de ${hls.length}` : ""})</span>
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
                <div class="muted text-xs">Haz clic para subir foto, arrastra una imagen o pulsa <kbd class="kbd-key">Ctrl V</kbd> con una captura</div>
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
            <button type="submit" class="btn-primary btn-sm">Guardar subrayado</button>
          </div>
        </form>

        ${hls.length ? `
          <div class="filter-row mt-12 mb-12">
            <input type="search" id="detail-hl-search" class="detail-hl-search" value="${esc(state.detailSearch)}" placeholder="Filtrar citas de este libro" />
            <div class="color-pills">
              ${["", "yellow", "green", "blue", "red"].map(c => `
                <button type="button" class="color-pill detail-col-pill ${state.detailFilterColor === c ? "active" : ""}" data-color="${c}">
                  ${c ? `<span class="dot dot-${c}"></span>${colorLabel(c)}` : "Todos"}
                </button>`).join("")}
            </div>
            <label class="toggle-chip"><input type="checkbox" id="detail-only-notes" ${state.detailOnlyNotes ? "checked" : ""} /> <span>Solo apuntes</span></label>
          </div>` : ""}

        <div id="detail-hl-list" class="stack-md mt-12">
          ${filteredHls.length ? filteredHls.map(renderHighlightCardInDetail).join("") : `<p class="muted text-sm">No hay subrayados que coincidan</p>`}
        </div>
      </div>
    `;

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
            showToast(`Sincronizado en Hardcover @mari0 (${j.hc_user_status}${j.hc_user_rating ? ", " + j.hc_user_rating : ""})`);
            await reloadLibrary();
            await openBookDetail(b.id);
          } else {
            showToast("Error Hardcover: " + (j.error || r.status));
            hcSyncBtn.disabled = false;
            hcSyncBtn.textContent = "Sincronizar @mari0";
          }
        } catch (_) {
          showToast("Error de red sincronizando con Hardcover");
          hcSyncBtn.disabled = false;
          hcSyncBtn.textContent = "Sincronizar @mari0";
        }
      });
    }

    $("#btn-toggle-edit-book")?.addEventListener("click", () => $("#form-edit-book")?.classList.toggle("hidden"));
    $("#btn-cancel-edit-book")?.addEventListener("click", () => $("#form-edit-book")?.classList.add("hidden"));
    $("#form-edit-book")?.addEventListener("submit", async e => {
      e.preventDefault();
      if (!canWrite()) return;
      const fd = new FormData(e.target);
      const payload = {
        platform: fd.get("platform"),
        primary_genre: fd.get("primary_genre"),
        language: fd.get("language"),
        my_review: fd.get("my_review"),
        date_read: fd.get("date_read") || b.date_read,
      };
      const dr = fd.get("decimal_rating");
      if (dr) payload.decimal_rating = parseFloat(dr);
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
        await openBookDetail(b.id);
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
        await openBookDetail(b.id);
      } else {
        const j = await res.json().catch(() => ({}));
        showToast(j.error || "Escribe al menos una cita o un apunte");
      }
    });

    window.MiLibrotecaFeatures?.bindHighlightActions($("#detail-hl-list"), async () => {
      await reloadLibrary();
      await openBookDetail(b.id);
    });

    const dSearch = $("#detail-hl-search");
    if (dSearch) {
      dSearch.addEventListener("input", e => {
        state.detailSearch = e.target.value;
        renderBookModal();
        const inp = $("#detail-hl-search");
        if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
      });
    }
    $$(".detail-col-pill").forEach(btn => btn.addEventListener("click", () => {
      state.detailFilterColor = btn.dataset.color;
      renderBookModal();
    }));
    const dNotes = $("#detail-only-notes");
    if (dNotes) {
      dNotes.addEventListener("change", e => {
        state.detailOnlyNotes = e.target.checked;
        renderBookModal();
      });
    }
    $$(".btn-del-hl").forEach(btn => btn.addEventListener("click", async () => {
      if (!confirm("¿Eliminar este subrayado manual?")) return;
      const res = await fetch(`/api/highlights/${encodeURIComponent(btn.dataset.hl)}`, { method: "DELETE" });
      if (res.ok) {
        showToast("Subrayado manual eliminado");
        await reloadLibrary();
        await openBookDetail(b.id);
      }
    }));
  }

  function renderHighlightCardInDetail(h) {
    const pg = h.page_number ? `Pág. ${h.page_number}${h.page_is_estimated ? " (est.)" : ""}` : "";
    const pct = h.book_progress != null ? `${Math.round(h.book_progress * 100)} %` : "";
    const dt = (h.created_at || "").replace("T", " ").slice(0, 16);
    return `
      <div class="hl-card ${hlColorClass(h.color)}">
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
          ${canWrite() && h.source === "manual" ? `<button type="button" class="btn-danger-link btn-del-hl" data-hl="${esc(h.id)}">Borrar</button>` : ""}
        </div>
        ${window.MiLibrotecaFeatures ? window.MiLibrotecaFeatures.renderHighlightActionBar(h) : ""}
      </div>
    `;
  }

  /* ==================== CITAS Y NOTAS ==================== */
  async function loadSerendipityQuote() {
    try {
      const data = await apiGet("/api/highlights?random=1");
      const h = data.items && data.items[0];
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
    } catch (_) {}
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
  function switchView(viewName) {
    state.activeView = viewName;
    $$(".nav-tab").forEach(t => {
      const isAct = t.dataset.view === viewName;
      t.classList.toggle("active", isAct);
      t.setAttribute("aria-selected", String(isAct));
    });
    $$(".view").forEach(v => v.classList.toggle("active", v.id === `view-${viewName}`));
    if (viewName === "discover") {
      window.MiLibrotecaFeatures?.renderDiscoverView();
    }
    if (viewName === "quotes" && state.quotesOffset === 0) {
      loadQuotes(true);
    }
    if (viewName === "analytics" && !state.analyticsRendered) {
      state.analyticsRendered = true;
      setTimeout(() => window.LibraryAnalytics.render(state.books, state.analytics, openBookDetail), 40);
    }
  }

  function bindEvents() {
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
      localStorage.setItem("milibroteca_theme", next);
      if (state.activeView === "analytics") {
        window.LibraryAnalytics.render(state.books, state.analytics, openBookDetail);
      } else {
        state.analyticsRendered = false;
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

    // Library filters
    ["#lib-search", "#f-shelf", "#f-platform", "#f-genre", "#f-fiction", "#f-language", "#f-year", "#f-rating", "#f-custom-shelf", "#f-sort", "#chk-has-hl", "#chk-has-notes", "#chk-has-review", "#chk-no-cover"].forEach(sel => {
      const el = $(sel);
      if (el) el.addEventListener(el.type === "search" ? "input" : "change", renderLibrary);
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

    // Modal close
    $("#modal-close").addEventListener("click", closeBookModal);
    $("#modal-backdrop").addEventListener("click", closeBookModal);

    // Auth controls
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
          showToast(authSt.role === "admin" ? "Bienvenido (modo administrador)" : "Acceso concedido (solo lectura)");
        });
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    document.addEventListener("keydown", e => {
      if (e.key === "Escape") {
        if (!$("#auth-modal")?.classList.contains("hidden")) closeAuthModal();
        else if (!$("#book-modal").classList.contains("hidden")) closeBookModal();
      }
    });

    // Resize ECharts cleanly
    let resizeTimer;
    window.addEventListener("resize", () => {
      if (state.activeView !== "analytics") return;
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (window.LibraryAnalytics && window.LibraryAnalytics.resize) {
          window.LibraryAnalytics.resize();
        }
      }, 160);
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
