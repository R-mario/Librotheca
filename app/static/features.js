/* Librotheca — Módulos Avanzados: Compartir Citas, OCR Físicos, Citas Relacionadas,
   Sagas, Selector "¿Qué leo ahora?", Wrapped, Cronología Mensual, Gantt, búsqueda Ctrl K,
   Hardcover Diff & Pipeline Runner */

window.MiLibrotecaFeatures = (function () {
  const fetch = window.LibraryAccounts.fetch;
  const $ = sel => document.querySelector(sel);
  const $$ = sel => Array.from(document.querySelectorAll(sel));

  let ctx = {
    getBooks: () => [],
    getAnalytics: () => ({}),
    getMeta: () => ({}),
    getHcUsername: () => "",
    openBook: () => {},
    reloadLibrary: async () => {},
    showToast: () => {},
    buildCoverSrc: (coverPath) => coverPath ? "/" + coverPath.split("/").map(encodeURIComponent).join("/") : "",
    canWrite: () => true,
    navigateToQuotesByTag: () => {},
  };

  let ganttChart = null;
  let tesseractPromise = null;
  let shareFontsPromise = null;
  let shareRenderSeq = 0;
  let cmdActiveIdx = 0;
  let cmdResults = [];
  let cmdSeq = 0;
  let pipelinePollTimer = null;
  let pipelineWasRunning = false;

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function safeHttpUrl(u) {
    const s = String(u ?? "").trim();
    return /^https?:\/\//i.test(s) ? s : "";
  }

  const ICONS = {
    star: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m8 2.25 1.8 3.65 4.03.58-2.92 2.84.69 4.02L8 11.45 4.4 13.34l.69-4.02-2.92-2.84 4.03-.58L8 2.25Z" /></svg>`,
    starFill: `<svg class="ico-sm" viewBox="0 0 16 16" fill="currentColor" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m8 2.25 1.8 3.65 4.03.58-2.92 2.84.69 4.02L8 11.45 4.4 13.34l.69-4.02-2.92-2.84 4.03-.58L8 2.25Z" /></svg>`,
    tag: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.5 2.5 4 13.5M12 2.5l-1.5 11M2.75 6h10.5M2.25 10h10.5" /></svg>`,
    context: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M2.5 4h11M2.5 8h11M2.5 12h7" /></svg>`,
    link: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.75 9.25a3 3 0 0 0 4.24 0l1.76-1.76a3 3 0 0 0-4.24-4.24l-1 1M9.25 6.75a3 3 0 0 0-4.24 0L3.25 8.51a3 3 0 0 0 4.24 4.24l1-1" /></svg>`,
    close: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>`,
    refresh: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 8a5.5 5.5 0 1 1-1.35-3.6M13.5 2.5v2.75H10.75" /></svg>`,
    check: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3.25 8.5 3 3 6.5-7" /></svg>`,
    download: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2.5v7.25M5.25 7.25 8 10l2.75-2.75M2.75 12.25h10.5" /></svg>`,
    share: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2.25v7.5M5 5.25 8 2.25l3 3M3 9.75v2.5A1.5 1.5 0 0 0 4.5 13.75h7a1.5 1.5 0 0 0 1.5-1.5v-2.5" /></svg>`,
  };

  function langLabel(code) {
    return { es: "Español", en: "Inglés", ca: "Catalán", fr: "Francés", pt: "Portugués" }[code] || code;
  }

  function themeTokens() {
    const theme = document.documentElement.getAttribute("data-theme") || "ink";
    const isPaper = theme === "paper" || theme === "light";
    const css = getComputedStyle(document.documentElement);
    const v = (name, fallback) => (css.getPropertyValue(name) || "").trim() || fallback;
    return {
      isPaper,
      text: v("--text", isPaper ? "#121418" : "#eef0f4"),
      textSec: v("--text-secondary", isPaper ? "#4b5260" : "#a7aebc"),
      muted: v("--text-muted", isPaper ? "#656d7d" : "#788090"),
      grid: v("--border", isPaper ? "rgba(18, 20, 24,0.095)" : "rgba(238, 240, 244,0.085)"),
      primary: v("--accent", isPaper ? "#117885" : "#26a6b5"),
      secondary: v("--series-2", isPaper ? "#6b7383" : "#7d8696"),
      tertiary: v("--series-3", isPaper ? "#4f7f88" : "#5f8d96"),
      positive: v("--positive", isPaper ? "#1c7d52" : "#3eb87f"),
      bgTooltip: v("--surface", isPaper ? "#ffffff" : "#181b20"),
      borderTooltip: v("--border-strong", isPaper ? "rgba(18, 20, 24,0.20)" : "rgba(238, 240, 244,0.18)"),
    };
  }

  function init(config) {
    ctx = { ...ctx, ...config };
    bindCommandPalette();
    bindHardcoverModal();
    bindPipelineModal();
    bindDiscoverControls();
    bindShareQuoteModal();
  }

  /* =========================================================================
     1. BÚSQUEDA RÁPIDA (Ctrl K) — paso 1.1
     Resultados agrupados en Libros, Autores, Citas y Acciones. Sin distinguir tildes.
     ========================================================================= */
  const CMD_ICONS = {
    author: '<path d="M14.5 3.5 6 12l-1.5 4 4-1.5L17 6a1.77 1.77 0 0 0-2.5-2.5Z"/>',
    quote: '<path d="M5.25 3.5h9.5v13.25L10 13.5l-4.75 3.25V3.5Z"/>',
    home: '<path d="M3.5 9 10 3.75 16.5 9v7a1 1 0 0 1-1 1H12.5v-4.5h-5V17H4.5a1 1 0 0 1-1-1V9Z"/>',
    discover: '<circle cx="10" cy="10" r="7.25"/><path d="m13 7-1.6 4.4L7 13l1.6-4.4L13 7Z"/>',
    stats: '<path d="M3.5 16.5h13"/><path d="M6 16.5v-5.5M10 16.5v-10M14 16.5v-7.5"/>',
    books: '<path d="M4 3.5h3.5v13H4zM9.5 3.5H13v13H9.5zM14.75 4.25l2.9.8-2.5 11.6-2.9-.8z"/>',
    year: '<rect x="3" y="4.25" width="14" height="13" rx="2"/><path d="M3 8h14M6.5 2.5V6m7-3.5V6"/>',
    plus: '<path d="M10 4v12M4 10h12"/>',
    import: '<path d="M10 3v9.5M6.5 9 10 12.5 13.5 9M3.5 14.5v1a1.5 1.5 0 0 0 1.5 1.5h10a1.5 1.5 0 0 0 1.5-1.5v-1"/>',
    covers: '<rect x="3.5" y="3.5" width="13" height="13" rx="2"/><circle cx="7.75" cy="7.75" r="1.25"/><path d="m16.5 12.5-3.5-3.5-7.5 7.5"/>',
    refresh: '<path d="M16.5 10a6.5 6.5 0 1 1-1.9-4.6M16.5 3.5v3.25h-3.25"/>',
    sync: '<path d="M4 7.5h11.5l-3-3M16 12.5H4.5l3 3"/>',
    ink: '<path d="M10 2.75 5.3 9.2a5.3 5.3 0 1 0 9.4 0L10 2.75Z"/>',
    paper: '<path d="M5 3h6.9l3.6 3.75V17H5V3Z"/><path d="M11.9 3v3.75h3.6"/>',
    settings: '<path d="M3.5 6h7M14.5 6h2M3.5 14h2M9.5 14h7"/><circle cx="12.5" cy="6" r="2"/><circle cx="7.5" cy="14" r="2"/>',
    people: '<circle cx="7.75" cy="7" r="2.75"/><path d="M2.75 16c.5-2.6 2.5-4 5-4s4.5 1.4 5 4"/><circle cx="14" cy="7.75" r="2.1"/><path d="M13.5 12.3c1.6.3 3 1.3 3.6 3.2"/>',
    help: '<circle cx="10" cy="10" r="7.25"/><path d="M7.9 7.8a2.2 2.2 0 0 1 4.25.8c0 1.45-2.15 1.85-2.15 3.2"/><circle cx="10" cy="14.4" r=".6" fill="currentColor" stroke="none"/>',
  };
  const cmdIcon = name => `<span class="cmd-ic" aria-hidden="true"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${CMD_ICONS[name]}</svg></span>`;
  const SHELF_LABELS = {
    read: "Leído", "currently-reading": "Leyendo", "to-read": "Pendiente",
    paused: "Pausado", forgotten: "Abandonado", "did-not-finish": "Abandonado",
  };
  const ratingFmt = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

  // Normaliza carácter a carácter para que los índices coincidan con el texto original.
  const fold = s => Array.from(String(s ?? ""), ch => ch.normalize("NFD").replace(/[̀-ͯ]/g, "").toLocaleLowerCase("es")[0] || ch).join("");

  function markMatch(text, q) {
    const raw = String(text ?? "");
    if (!q) return esc(raw);
    const chars = Array.from(raw);
    const i = Array.from(fold(raw)).join("").indexOf(q);
    if (i < 0) return esc(raw);
    const folded = Array.from(fold(raw));
    // Convierte el índice sobre la cadena normalizada a índice de caracteres.
    let pos = 0, start = -1;
    for (let c = 0; c < folded.length; c++) {
      if (pos === i) { start = c; break; }
      pos += folded[c].length;
    }
    if (start < 0) return esc(raw);
    const len = Array.from(q).length;
    return esc(chars.slice(0, start).join("")) + `<span class="cmd-hit">${esc(chars.slice(start, start + len).join(""))}</span>` + esc(chars.slice(start + len).join(""));
  }

  function quoteSnippet(text, q) {
    const raw = String(text ?? "");
    const i = fold(raw).indexOf(q);
    if (i < 60) return markMatch(raw, q);
    const cut = raw.lastIndexOf(" ", i - 24);
    return "…" + markMatch(raw.slice(cut + 1), q);
  }

  // Una acción solo aparece si su botón está disponible para quien mira la biblioteca.
  const available = sel => {
    const el = $(sel);
    return !!el && el.getClientRects().length > 0;
  };
  const clickAction = sel => () => $(sel)?.click();

  function cmdActions() {
    const theme = ctx.getTheme?.() || "ink";
    const books = ctx.getBooks();
    const hasQuotes = !$('.profile-subtab[data-view="quotes"]')?.classList.contains("hidden");
    const hasStats = !$('.nav-tab[data-nav="analytics"]')?.classList.contains("hidden");
    return [
      { icon: "home", label: "Ir a Inicio", keys: "inicio portada", run: () => ctx.navigate("home") },
      available('.nav-tab[data-nav="discover"]') && { icon: "discover", label: "Ir a Descubrir", keys: "descubrir recomendaciones que leer bookdive", run: () => ctx.navigate("discover") },
      hasStats && { icon: "stats", label: "Ir a Estadísticas", keys: "estadisticas graficos datos", run: () => ctx.navigate("analytics") },
      { icon: "books", label: "Ver la biblioteca", keys: "mi perfil biblioteca libros catalogo", run: () => ctx.navigate("library") },
      hasQuotes && { icon: "quote", label: $("#subtab-quotes-label")?.textContent === "Diario" ? "Ver el diario" : "Ver las citas", keys: "citas subrayados notas diario", run: () => ctx.navigate("quotes") },
      hasStats && { icon: "year", label: "Abrir " + ($("#subtab-year-label")?.textContent || "Tu año"), keys: "tu año su año wrapped anuario resumen", run: () => ctx.navigate("year") },
      ctx.canWrite() && { icon: "plus", label: "Añadir libro", keys: "añadir nuevo libro manual", run: clickAction("#btn-add-book-open") },
      available("#btn-import") && { icon: "import", label: "Importar lecturas", keys: "importar goodreads storygraph csv kobo kindle", run: clickAction("#btn-import") },
      available("#btn-refresh-covers") && books.some(b => b.cover_missing) && { icon: "covers", label: "Buscar portadas", keys: "portadas buscar descargar", run: clickAction("#btn-refresh-covers") },
      available("#btn-pipeline-open") && { icon: "refresh", label: "Actualizar fuentes", keys: "actualizar fuentes kobo sincronizar", run: clickAction("#btn-pipeline-open") },
      available("#btn-hc-pull") && { icon: "sync", label: "Sincronizar con Hardcover", keys: "hardcover sincronizar", run: clickAction("#btn-hc-pull") },
      {
        icon: theme === "ink" ? "paper" : "ink",
        label: theme === "ink" ? "Cambiar a Papel" : "Cambiar a Tinta",
        keys: "tema modo claro oscuro tinta papel",
        run: () => ctx.setTheme?.(theme === "ink" ? "paper" : "ink"),
      },
      available("#btn-account") && { icon: "settings", label: "Ajustes de la cuenta", keys: "cuenta ajustes privacidad perfil publico contraseña", run: clickAction("#btn-account") },
      available("#btn-profiles") && { icon: "people", label: "Perfiles públicos", keys: "perfiles publicos amigos lectores", run: clickAction("#btn-profiles") },
      { icon: "help", label: "Guía de Nivola", keys: "guia ayuda goodreads", run: clickAction("#btn-guide-open") },
    ].filter(Boolean);
  }

  function bookOption(b, q = "") {
    const rating = b.decimal_rating || b.my_rating;
    const meta = [esc(SHELF_LABELS[b.shelf] || "")];
    if (rating) meta.push(`<span class="cmd-num">${ratingFmt.format(rating)}</span>`);
    return {
      html: `<span class="cmd-cover" aria-hidden="true">${ctx.buildCoverImgHtml ? ctx.buildCoverImgHtml(b, { lazy: true }) : ""}</span>
        <span class="cmd-text"><span class="cmd-title">${markMatch(b.title, q)}</span>
        <span class="cmd-sub">${markMatch(b.author, q)} · ${meta.filter(Boolean).join(" · ")}</span></span>`,
      hint: "Abrir ficha",
      label: b.title,
      run: () => ctx.openBook(b.id),
    };
  }

  function actionOption(a) {
    return {
      html: `${cmdIcon(a.icon)}<span class="cmd-text"><span class="cmd-title">${esc(a.label)}</span></span>`,
      hint: "Ir",
      label: a.label,
      run: a.run,
    };
  }

  function openCmdPalette() {
    if (!$("#auth-gate")?.classList.contains("hidden")) return;
    const el = $("#cmd-modal");
    if (!el) return;
    ctx.closeAccountMenu?.(false);
    cmdOpener = document.activeElement;
    el.classList.remove("hidden");
    el.setAttribute("aria-hidden", "false");
    const inp = $("#cmd-input");
    inp.value = "";
    inp.focus();
    renderCmdResults("");
  }

  function closeCmdPalette({ restoreFocus = true } = {}) {
    const el = $("#cmd-modal");
    if (!el || el.classList.contains("hidden")) return;
    el.classList.add("hidden");
    el.setAttribute("aria-hidden", "true");
    cmdSeq++;
    if (restoreFocus && cmdOpener?.isConnected && cmdOpener !== document.body) cmdOpener.focus({ preventScroll: true });
  }

  let cmdSearchTimer = null;
  let cmdOpener = null;
  async function renderCmdResults(qRaw) {
    const seq = ++cmdSeq;
    const raw = (qRaw || "").trim();
    const q = fold(raw);
    const books = ctx.getBooks();
    const groups = [];

    if (!q) {
      const reading = books.filter(b => b.shelf === "currently-reading").slice(0, 4);
      const recent = books.filter(b => b.shelf === "read" && b.date_read)
        .sort((a, b) => String(b.date_read).localeCompare(String(a.date_read))).slice(0, 3);
      if (reading.length) groups.push(["Leyendo ahora", reading.map(b => bookOption(b))]);
      if (recent.length) groups.push(["Terminados hace poco", recent.map(b => bookOption(b))]);
      const suggested = new Set(["Añadir libro", "Importar lecturas", "Ver las citas", "Ver el diario", "Ir a Descubrir", "Ir a Estadísticas"]);
      groups.push(["Acciones", cmdActions().filter(a => suggested.has(a.label)).slice(0, 4).map(actionOption)]);
    } else {
      const bookHits = books
        .map(b => ({ b, title: fold(b.title), hay: fold(`${b.title} ${b.author} ${b.series_name || ""}`) }))
        .filter(x => x.hay.includes(q))
        .sort((x, y) => (y.title.startsWith(q) - x.title.startsWith(q)) || (y.title.includes(q) - x.title.includes(q)))
        .slice(0, 5)
        .map(x => bookOption(x.b, q));
      if (bookHits.length) groups.push(["Libros", bookHits]);

      const authors = new Map();
      books.forEach(b => {
        if (!b.author) return;
        const a = authors.get(b.author) || { name: b.author, total: 0, read: 0 };
        a.total++;
        if (b.shelf === "read") a.read++;
        authors.set(b.author, a);
      });
      const authorHits = [...authors.values()].filter(a => fold(a.name).includes(q))
        .sort((x, y) => y.total - x.total).slice(0, 3)
        .map(a => ({
          html: `${cmdIcon("author")}<span class="cmd-text"><span class="cmd-title">${markMatch(a.name, q)}</span>
            <span class="cmd-sub"><span class="cmd-num">${a.total} ${a.total === 1 ? "libro" : "libros"} · ${a.read} ${a.read === 1 ? "leído" : "leídos"}</span></span></span>`,
          hint: "Ver sus libros",
          label: a.name,
          run: () => ctx.filterByAuthor?.(a.name),
        }));
      if (authorHits.length) groups.push(["Autores", authorHits]);

      const actionHits = cmdActions().filter(a => fold(`${a.label} ${a.keys}`).includes(q)).slice(0, 4).map(actionOption);

      if (q.length >= 3 && books.some(b => b.highlight_count)) {
        try {
          const res = await fetch(`/api/highlights?q=${encodeURIComponent(raw)}&limit=3`);
          if (seq !== cmdSeq) return;
          if (res.ok) {
            const data = await res.json();
            if (seq !== cmdSeq) return;
            const quoteHits = (data.items || []).map(h => ({
              html: `${cmdIcon("quote")}<span class="cmd-text"><span class="cmd-quote">${quoteSnippet(h.quote, q)}</span>
                <span class="cmd-sub">${esc(h.book_title)}${h.page_number ? ` · <span class="cmd-num">pág. ${esc(h.page_number)}</span>` : ""}</span></span>`,
              hint: "Abrir",
              label: h.quote,
              run: () => ctx.openBook(h.book_id),
            }));
            if (quoteHits.length) groups.push(["Citas", quoteHits]);
          }
        } catch (_) {}
      }
      if (actionHits.length) groups.push(["Acciones", actionHits]);
    }

    if (seq !== cmdSeq) return;
    cmdResults = groups.flatMap(([, items]) => items);
    cmdActiveIdx = 0;
    const listEl = $("#cmd-results");
    $("#cmd-count").textContent = raw ? `${cmdResults.length} ${cmdResults.length === 1 ? "resultado" : "resultados"}` : "";
    if (!cmdResults.length) {
      listEl.innerHTML = `<div class="cmd-empty"><strong>Nada para «${esc(raw)}»</strong>Prueba con el título, el autor o una frase de una cita.</div>`;
      $("#cmd-input").removeAttribute("aria-activedescendant");
      return;
    }
    let n = 0;
    listEl.innerHTML = groups.map(([title, items], g) => `
      <div class="cmd-group" role="group" aria-labelledby="cmd-g${g}">
        <div class="cmd-group-title" id="cmd-g${g}">${esc(title)}</div>
        ${items.map(it => {
          const i = n++;
          return `<div class="cmd-item" role="option" id="cmd-opt-${i}" data-idx="${i}" aria-selected="false">
            ${it.html}<span class="cmd-hint" aria-hidden="true">${esc(it.hint)}<kbd class="kbd-key">↵</kbd></span></div>`;
        }).join("")}
      </div>`).join("");
    listEl.querySelectorAll(".cmd-item").forEach(el => {
      el.addEventListener("click", () => runCmd(parseInt(el.dataset.idx, 10)));
      el.addEventListener("mousemove", () => {
        const idx = parseInt(el.dataset.idx, 10);
        if (idx !== cmdActiveIdx) {
          cmdActiveIdx = idx;
          updateCmdSelection(false);
        }
      });
    });
    updateCmdSelection(false);
  }

  function runCmd(idx) {
    const item = cmdResults[idx];
    if (!item) return;
    // El foco vuelve al botón que abrió la búsqueda; si la acción abre un diálogo, este lo toma.
    closeCmdPalette();
    item.run();
  }

  function closeTopFeatureModal() {
    if (!$("#cmd-modal")?.classList.contains("hidden")) {
      closeCmdPalette();
      return true;
    }
    if (!$("#share-quote-modal")?.classList.contains("hidden")) {
      closeShareQuoteModal();
      return true;
    }
    if (!$("#hc-modal")?.classList.contains("hidden")) {
      closeHardcoverModal();
      return true;
    }
    if (!$("#pipe-modal")?.classList.contains("hidden")) {
      closePipelineModal();
      return true;
    }
    return false;
  }

  function bindCommandPalette() {
    $("#btn-cmd-open")?.addEventListener("click", openCmdPalette);
    $("#btn-cmd-close")?.addEventListener("click", () => closeCmdPalette());
    $("#btn-cmd-cancel")?.addEventListener("click", () => closeCmdPalette());
    $("#cmd-backdrop")?.addEventListener("click", () => closeCmdPalette());
    document.addEventListener("keydown", e => {
      if ($("dialog[open]") || document.body.classList.contains("access-pending")) return;
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if ($("#cmd-modal")?.classList.contains("hidden")) openCmdPalette();
        else closeCmdPalette();
      }
    });
    const inp = $("#cmd-input");
    if (!inp) return;
    inp.addEventListener("input", () => {
      clearTimeout(cmdSearchTimer);
      cmdSearchTimer = setTimeout(() => {
        cmdSearchTimer = null;
        renderCmdResults(inp.value);
      }, 120);
    });
    inp.addEventListener("keydown", e => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeCmdPalette();
        return;
      }
      if (e.key === "Enter" && cmdSearchTimer) {
        // Intro antes de que termine la espera: se busca ya y se abre el primer resultado.
        e.preventDefault();
        clearTimeout(cmdSearchTimer);
        cmdSearchTimer = null;
        renderCmdResults(inp.value).then(() => runCmd(0));
        return;
      }
      if (!cmdResults.length) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        cmdActiveIdx = (cmdActiveIdx + 1) % cmdResults.length;
        updateCmdSelection();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        cmdActiveIdx = (cmdActiveIdx - 1 + cmdResults.length) % cmdResults.length;
        updateCmdSelection();
      } else if (e.key === "Enter") {
        e.preventDefault();
        runCmd(cmdActiveIdx);
      }
    });
  }

  function updateCmdSelection(scroll = true) {
    $$("#cmd-results .cmd-item").forEach((el, idx) => {
      const isAct = idx === cmdActiveIdx;
      el.classList.toggle("active", isAct);
      el.setAttribute("aria-selected", String(isAct));
      if (isAct && scroll) el.scrollIntoView({ block: "nearest" });
    });
    $("#cmd-input").setAttribute("aria-activedescendant", `cmd-opt-${cmdActiveIdx}`);
  }

  /* =========================================================================
     2. HARDCOVER DIFF & BATCH SYNC MODAL
     ========================================================================= */
  function closeHardcoverModal() {
    const el = $("#hc-modal");
    if (!el) return;
    el.classList.add("hidden");
    el.setAttribute("aria-hidden", "true");
  }

  function bindHardcoverModal() {
    const btn = $("#btn-hc-pull");
    if (!btn) return;
    btn.addEventListener("click", openHardcoverModal);
    $("#hc-modal-close")?.addEventListener("click", closeHardcoverModal);
    $("#hc-modal-backdrop")?.addEventListener("click", closeHardcoverModal);

    $("#btn-hc-pull-now")?.addEventListener("click", async () => {
      const b = $("#btn-hc-pull-now");
      const hcUser = ctx.getHcUsername ? ctx.getHcUsername() : "";
      b.disabled = true;
      b.textContent = hcUser ? `Descargando de @${hcUser}…` : "Descargando de Hardcover…";
      try {
        const r = await fetch("/api/hardcover/pull", { method: "POST" });
        const j = await r.json().catch(() => ({}));
        if (r.ok) {
          ctx.showToast(`Hardcover${j.username ? ` @${j.username}` : ""}: ${j.books_updated} libros actualizados`);
          await ctx.reloadLibrary();
          await loadHardcoverDiff();
        } else {
          ctx.showToast("Error: " + (j.error || r.status));
        }
      } catch (_) {
        ctx.showToast("Error de red al conectar con Hardcover");
      } finally {
        b.disabled = false;
        b.innerHTML = `${ICONS.refresh}<span>Traer cambios desde Hardcover</span>`;
      }
    });

    $("#btn-hc-push-selected")?.addEventListener("click", async () => {
      const ids = $$("#hc-diff-body input.hc-chk:checked").map(c => c.value);
      if (!ids.length) {
        ctx.showToast("Selecciona al menos un libro para sincronizar");
        return;
      }
      const b = $("#btn-hc-push-selected");
      const hcUser = ctx.getHcUsername ? ctx.getHcUsername() : "";
      b.disabled = true;
      b.textContent = `Enviando ${ids.length}…`;
      try {
        const r = await fetch("/api/hardcover/sync-batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ book_ids: ids }),
        });
        const j = await r.json().catch(() => ({}));
        if (r.ok) {
          ctx.showToast(`Sincronizados ${j.synced} libros en Hardcover${hcUser ? ` @${hcUser}` : ""}` + (j.errors?.length ? ` (${j.errors.length} errores)` : ""));
          await ctx.reloadLibrary();
          await loadHardcoverDiff();
        } else {
          ctx.showToast("Error: " + (j.error || r.status));
        }
      } catch (_) {
        ctx.showToast("Error de red al sincronizar con Hardcover");
      } finally {
        b.disabled = false;
        b.textContent = "Enviar seleccionados a Hardcover";
      }
    });

    $("#hc-select-all")?.addEventListener("change", e => {
      $$("#hc-diff-body input.hc-chk").forEach(c => { c.checked = e.target.checked; });
    });
  }

  async function openHardcoverModal() {
    if (!ctx.canWrite()) return;
    const el = $("#hc-modal");
    if (el) {
      el.classList.remove("hidden");
      el.setAttribute("aria-hidden", "false");
    }
    await loadHardcoverDiff();
  }

  async function loadHardcoverDiff() {
    const body = $("#hc-diff-body");
    const sub = $("#hc-diff-sub");
    if (!body) return;
    body.innerHTML = `<tr><td colspan="5" class="muted" style="text-align:center;padding:18px">Calculando diferencias Goodreads ↔ Hardcover…</td></tr>`;
    try {
      const data = await (await fetch("/api/hardcover/diff")).json();
      const items = data.items || [];
      const hcUser = ctx.getHcUsername ? ctx.getHcUsername() : "";
      sub.textContent = `${items.length} libros con diferencias entre Goodreads y ${hcUser ? `tu cuenta @${hcUser} de Hardcover` : "tu cuenta de Hardcover"}`;
      if (!items.length) {
        body.innerHTML = `<tr><td colspan="5" class="muted text-center">Todo está sincronizado entre Goodreads y Hardcover</td></tr>`;
        return;
      }
      body.innerHTML = items.map(it => `
        <tr>
          <td><input type="checkbox" class="hc-chk" value="${esc(it.id)}" /></td>
          <td>
            <a class="hl-book-link hc-open-bk" data-book="${esc(it.id)}">${esc(it.title)}</a>
            <div class="muted text-xs">${esc(it.author)}</div>
          </td>
          <td class="mono text-xs">${esc(it.gr_shelf)} (${it.gr_rating != null ? it.gr_rating : "—"})</td>
          <td class="mono text-xs">${esc(it.hc_status || "No añadido")} (${it.hc_rating != null ? it.hc_rating : "—"})</td>
          <td class="text-xs muted">${esc(it.reasons.join(", "))}</td>
        </tr>
      `).join("");
      body.querySelectorAll(".hc-open-bk").forEach(a => a.addEventListener("click", () => {
        closeHardcoverModal();
        ctx.openBook(a.dataset.book);
      }));
    } catch (_) {
      body.innerHTML = `<tr><td colspan="5" class="muted">Error cargando las diferencias de Hardcover</td></tr>`;
    }
  }

  /* =========================================================================
     3. IN-APP PIPELINE RUNNER MODAL
     ========================================================================= */
  function closePipelineModal() {
    clearInterval(pipelinePollTimer);
    pipelinePollTimer = null;
    const el = $("#pipe-modal");
    if (!el) return;
    el.classList.add("hidden");
    el.setAttribute("aria-hidden", "true");
  }

  function bindPipelineModal() {
    $("#btn-pipeline-open")?.addEventListener("click", () => {
      if (!ctx.canWrite()) return;
      pipelineWasRunning = false;
      const el = $("#pipe-modal");
      if (el) {
        el.classList.remove("hidden");
        el.setAttribute("aria-hidden", "false");
      }
      pollPipelineStatus();
    });
    $("#pipe-modal-close")?.addEventListener("click", closePipelineModal);
    $("#pipe-modal-backdrop")?.addEventListener("click", closePipelineModal);

    $("#btn-pipe-start")?.addEventListener("click", async () => {
      const startBtn = $("#btn-pipe-start");
      const skipDrive = !$("#pipe-opt-drive").checked;
      const skipEnrich = !$("#pipe-opt-enrich").checked;
      if (startBtn) startBtn.disabled = true;
      try {
        const res = await fetch("/api/pipeline/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ skip_drive: skipDrive, skip_enrich: skipEnrich }),
        });
        if (res.ok || res.status === 409) {
          pipelineWasRunning = true;
          startPipelinePolling();
        } else {
          const j = await res.json().catch(() => ({}));
          ctx.showToast(j.error || "No se pudo iniciar la actualización");
          if (startBtn) startBtn.disabled = false;
        }
      } catch (_) {
        ctx.showToast("Error de red al iniciar la actualización");
        if (startBtn) startBtn.disabled = false;
      }
    });
  }

  function startPipelinePolling() {
    clearInterval(pipelinePollTimer);
    pollPipelineStatus();
    pipelinePollTimer = setInterval(pollPipelineStatus, 1200);
  }

  async function pollPipelineStatus() {
    try {
      const r = await fetch("/api/pipeline/status");
      if (!r.ok) return;
      const st = await r.json();
      const logEl = $("#pipe-log");
      const statusEl = $("#pipe-status-text");
      const startBtn = $("#btn-pipe-start");
      if (logEl) {
        logEl.textContent = (st.logs || []).join("\n") || "Listo para ejecutar la actualización de fuentes (Goodreads CSV, Kobo, Play Libros, GDPR, Hardcover).";
        logEl.scrollTop = logEl.scrollHeight;
      }
      if (startBtn) startBtn.disabled = !!st.running;
      if (st.running) {
        pipelineWasRunning = true;
        if (!pipelinePollTimer && !$("#pipe-modal")?.classList.contains("hidden")) {
          pipelinePollTimer = setInterval(pollPipelineStatus, 1200);
        }
        statusEl.textContent = `En ejecución desde ${st.started_at || ""}…`;
      } else if (st.finished_at) {
        clearInterval(pipelinePollTimer);
        pipelinePollTimer = null;
        if (st.exit_code === 0) {
          if (pipelineWasRunning) {
            pipelineWasRunning = false;
            statusEl.textContent = `Completado con éxito (${st.finished_at}). Recargando biblioteca…`;
            await ctx.reloadLibrary();
            ctx.showToast("Biblioteca actualizada con los últimos datos");
          } else {
            statusEl.textContent = `Última ejecución completada (${st.finished_at}).`;
          }
        } else {
          pipelineWasRunning = false;
          statusEl.textContent = `Finalizado con código ${st.exit_code} (${st.finished_at}).`;
        }
      } else {
        statusEl.textContent = "Inactivo";
      }
    } catch (_) {}
  }

  /* =========================================================================
     4. PHYSICAL BOOK OCR CAPTURE (Tesseract.js lazy-loaded + Ctrl+V paste)
     ========================================================================= */
  async function ensureTesseract() {
    if (window.Tesseract) return window.Tesseract;
    if (!tesseractPromise) {
      tesseractPromise = new Promise((resolve, reject) => {
        const s = document.createElement("script");
        s.src = "https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js";
        s.onload = () => resolve(window.Tesseract);
        s.onerror = err => {
          tesseractPromise = null;
          s.remove();
          reject(err || new Error("No se pudo cargar el motor OCR"));
        };
        document.head.appendChild(s);
      });
    }
    return tesseractPromise;
  }

  function cleanOcrText(raw) {
    if (!raw) return "";
    return raw
      .replace(/-\s*\n\s*/g, "")          // join hyphenated line-breaks
      .replace(/[ \t]*\n[ \t]*(?=[a-záéíóúñ,.;:])/g, " ")  // unwrap mid-sentence linebreaks
      .replace(/\n{3,}/g, "\n\n")
      .replace(/[ \t]{2,}/g, " ")
      .trim();
  }

  function bindOcrInModal(formEl) {
    if (!formEl) return;
    const drop = formEl.querySelector("#ocr-dropzone");
    const fileInput = formEl.querySelector("#ocr-file");
    const statusEl = formEl.querySelector("#ocr-status");
    const langSel = formEl.querySelector("#ocr-lang");
    const quoteArea = formEl.querySelector('textarea[name="quote"]');
    if (!drop || !fileInput || !quoteArea) return;
    langSel?.addEventListener("click", e => e.stopPropagation());

    async function processImageBlob(file) {
      if (!file) return;
      statusEl.textContent = "Cargando motor OCR (primera vez ~5 s)…";
      statusEl.classList.remove("hidden");
      try {
        const T = await ensureTesseract();
        const lang = langSel?.value || "spa+eng";
        const { data } = await T.recognize(file, lang, {
          logger: m => {
            if (m.status === "recognizing text") {
              statusEl.textContent = `Extrayendo texto de la página: ${Math.round((m.progress || 0) * 100)} %`;
            } else if (m.status) {
              statusEl.textContent = `OCR: ${m.status}…`;
            }
          },
        });
        const cleaned = cleanOcrText(data.text || "");
        if (cleaned) {
          quoteArea.value = quoteArea.value.trim()
            ? `${quoteArea.value.trim()}\n---\n${cleaned}`
            : cleaned;
          statusEl.textContent = `Texto extraído (${cleaned.length} caracteres). Revísalo y pulsa Guardar.`;
        } else {
          statusEl.textContent = "No se detectó texto legible en la imagen.";
        }
      } catch (err) {
        statusEl.textContent = "No se pudo ejecutar OCR (comprueba tu conexión para cargar Tesseract.js).";
      }
    }

    drop.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files[0]) processImageBlob(fileInput.files[0]);
    });
    drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("drag-over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("drag-over"));
    drop.addEventListener("drop", e => {
      e.preventDefault();
      drop.classList.remove("drag-over");
      const f = e.dataTransfer?.files?.[0];
      if (f && f.type.startsWith("image/")) processImageBlob(f);
    });

    // Ctrl+V paste screenshot directly when the form is open!
    formEl.addEventListener("paste", e => {
      const items = e.clipboardData?.items || [];
      for (const it of items) {
        if (it.type && it.type.startsWith("image/")) {
          e.preventDefault();
          processImageBlob(it.getAsFile());
          return;
        }
      }
    });
  }

  /* =========================================================================
     5. HIGHLIGHT INTERACTIONS (Fav, #Tags, Context, Related Quotes, Share Studio)
     ========================================================================= */
  function renderHighlightActionBar(h) {
    const { local, adjacent, related } = ctx.quoteOptions(h.book_id);
    const tags = Array.isArray(h.tags) ? h.tags : [];
    const fav = !!h.is_favorite;
    const writable = ctx.canWrite();
    const sharePayload = encodeURIComponent(JSON.stringify({
      id: h.id || "",
      book_id: h.book_id || "",
      quote: h.quote || "",
      note: h.note || "",
      book_title: h.book_title || "",
      book_author: h.book_author || "",
      page_number: h.page_number || null,
      chapter: h.chapter || "",
      color: h.color || "yellow",
      cover_path: h.cover_path || "",
    }));
    return `
      <div class="hl-actions">
        ${writable ? `
        <button type="button" class="hl-act-btn btn-hl-fav ${fav ? "is-fav" : ""}" data-hl="${esc(h.id)}" title="${fav ? "Quitar de favoritas" : "Marcar como favorita"}">
          ${fav ? ICONS.starFill : ICONS.star}<span>Favorita</span>
        </button>
        <button type="button" class="hl-act-btn btn-hl-tag" data-hl="${esc(h.id)}" data-tags="${esc(tags.join(", "))}" title="Añadir o editar etiquetas conceptuales">
          ${ICONS.tag}<span>Etiquetas${tags.length ? ` (${tags.length})` : ""}</span>
        </button>` : (fav ? `<span class="hl-act-btn is-fav" style="cursor:default">${ICONS.starFill}<span>Favorita</span></span>` : "")}
        ${local || adjacent ? `
        <button type="button" class="hl-act-btn btn-hl-ctx" data-hl="${esc(h.id)}" title="${local ? "Ver el contexto en el libro" : "Ver la cita anterior y la siguiente"}">
          ${ICONS.context}<span>${local ? "Contexto" : "Citas cercanas"}</span>
        </button>` : ""}
        ${related ? `
        <button type="button" class="hl-act-btn btn-hl-rel" data-hl="${esc(h.id)}" title="Buscar citas relacionadas en otros libros">
          ${ICONS.link}<span>Relacionadas</span>
        </button>` : ""}
        <button type="button" class="hl-act-btn btn-hl-share" data-share="${esc(sharePayload)}" title="Compartir cita en redes o descargar imagen">
          ${ICONS.share}<span>Compartir</span>
        </button>
        ${tags.map(t => `<span class="concept-tag" data-tag="${esc(t)}">#${esc(t)}</span>`).join("")}
      </div>
      <div class="hl-tag-editor hidden" data-hl-panel="taged" data-hl="${esc(h.id)}"></div>
      <div class="hl-context-box hidden" data-hl-panel="ctx" data-hl="${esc(h.id)}"></div>
      <div class="hl-related-box hidden" data-hl-panel="rel" data-hl="${esc(h.id)}"></div>
    `;
  }

  /* =========================================================================
     5b. QUOTE SHARE STUDIO (Editorial, Book Page Subrayado & Minimal)
     ========================================================================= */
  const SHARE_FORMATS = {
    portrait:  { w: 1080, h: 1350, label: "1080 × 1350 px" },
    square:    { w: 1080, h: 1080, label: "1080 × 1080 px" },
    story:     { w: 1080, h: 1920, label: "1080 × 1920 px" },
    landscape: { w: 1200, h: 675,  label: "1200 × 675 px" },
  };

  const SHARE_PALETTES = {
    ink: {
      canvas: "#121418",
      card: "#181b20",
      elev: "#1d2026",
      pageBg: "#1b1e24",
      border: "rgba(238, 240, 244, 0.10)",
      borderStrong: "rgba(238, 240, 244, 0.18)",
      text: "#eef0f4",
      textSec: "#a7aebc",
      muted: "#788090",
      fadedRgb: "238, 240, 244",
      accent: "#26a6b5",
      swatches: {
        accent: { solid: "#26a6b5", mark: "rgba(38, 166, 181, 0.27)", tint: "rgba(38, 166, 181, 0.085)", borderTint: "rgba(38, 166, 181, 0.28)" },
        yellow: { solid: "#e0b25e", mark: "#554326", tint: "rgba(224, 178, 94, 0.08)", borderTint: "rgba(224, 178, 94, 0.26)" },
        green:  { solid: "#a897d6", mark: "#3f3659", tint: "rgba(168, 151, 214, 0.08)", borderTint: "rgba(168, 151, 214, 0.26)" },
        blue:   { solid: "#6cc3cc", mark: "#21525a", tint: "rgba(108, 195, 204, 0.08)", borderTint: "rgba(108, 195, 204, 0.26)" },
        red:    { solid: "#db8fa2", mark: "#56343e", tint: "rgba(219, 143, 162, 0.08)", borderTint: "rgba(219, 143, 162, 0.26)" },
      },
      starEmpty: "rgba(238, 240, 244, 0.18)",
      shadow: "rgba(0, 0, 0, 0.36)",
    },
    paper: {
      canvas: "#f4f5f7",
      card: "#ffffff",
      elev: "#eceef2",
      pageBg: "#fafbfc",
      border: "rgba(18, 20, 24, 0.11)",
      borderStrong: "rgba(18, 20, 24, 0.20)",
      text: "#121418",
      textSec: "#4b5260",
      muted: "#656d7d",
      fadedRgb: "18, 20, 24",
      accent: "#117885",
      swatches: {
        accent: { solid: "#117885", mark: "rgba(17, 120, 133, 0.16)", tint: "rgba(17, 120, 133, 0.06)", borderTint: "rgba(17, 120, 133, 0.24)" },
        yellow: { solid: "#a86f12", mark: "#f8e3a9", tint: "rgba(168, 111, 18, 0.07)", borderTint: "rgba(168, 111, 18, 0.25)" },
        green:  { solid: "#6e5ba6", mark: "#e2d6f6", tint: "rgba(110, 91, 166, 0.07)", borderTint: "rgba(110, 91, 166, 0.25)" },
        blue:   { solid: "#1f7f8a", mark: "#bfe7e8", tint: "rgba(31, 127, 138, 0.07)", borderTint: "rgba(31, 127, 138, 0.25)" },
        red:    { solid: "#b04d68", mark: "#f7d3db", tint: "rgba(176, 77, 104, 0.07)", borderTint: "rgba(176, 77, 104, 0.25)" },
      },
      starEmpty: "rgba(18, 20, 24, 0.16)",
      shadow: "rgba(18, 20, 24, 0.12)",
    },
  };

  const shareState = {
    open: false,
    mode: "quote", // "quote" | "book"
    reqSeq: 0,
    ctxSeq: 0,
    data: null,
    bookHighlights: [],
    selectedQuoteId: "",
    coverImg: null,
    contextData: null,
    contextLoading: false,
    style: "editorial",
    theme: "ink",
    format: "portrait",
    color: "yellow",
    includeQuote: true,
    includeCover: true,
    includeContext: true,
    includeNote: true,
    includeReview: false,
    reviewText: "",
    includeRating: true,
    includePage: true,
    includeBrand: true,
  };

  function shareRoundRect(c, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    c.beginPath();
    c.moveTo(x + rr, y);
    c.lineTo(x + w - rr, y);
    c.quadraticCurveTo(x + w, y, x + w, y + rr);
    c.lineTo(x + w, y + h - rr);
    c.quadraticCurveTo(x + w, y + h, x + w - rr, y + h);
    c.lineTo(x + rr, y + h);
    c.quadraticCurveTo(x, y + h, x, y + h - rr);
    c.lineTo(x, y + rr);
    c.quadraticCurveTo(x, y, x + rr, y);
    c.closePath();
  }

  function shareWrapPlain(c, text, font, maxW) {
    c.font = font;
    const out = [];
    const paras = String(text || "").split(/\n+/);
    for (let pIdx = 0; pIdx < paras.length; pIdx++) {
      const words = paras[pIdx].trim().split(/\s+/).filter(Boolean);
      if (!words.length) continue;
      let line = "";
      for (const word of words) {
        const cand = line ? `${line} ${word}` : word;
        if (c.measureText(cand).width <= maxW || !line) {
          line = cand;
        } else {
          out.push(line);
          line = word;
        }
      }
      if (line) out.push(line);
    }
    return out;
  }

  function shareClampLines(c, lines, maxLines, font, maxW) {
    if (lines.length <= maxLines) return lines;
    if (maxLines <= 0) return [];
    c.font = font;
    const sliced = lines.slice(0, maxLines);
    let last = sliced[maxLines - 1].replace(/[.,;:!?¿¡\s]+$/, "");
    while (last.length > 4 && c.measureText(last + "…").width > maxW) {
      last = last.replace(/\s+\S*$/, "").trim() || last.slice(0, -1);
    }
    sliced[maxLines - 1] = last + "…";
    return sliced;
  }

  function shareTrimStartWords(text, maxChars) {
    const t = String(text || "").trim().replace(/\s+/g, " ");
    if (!t) return "";
    if (t.length <= maxChars) return t;
    const tail = t.slice(t.length - maxChars);
    const sp = tail.indexOf(" ");
    const clean = (sp > 0 && sp < 28 ? tail.slice(sp + 1) : tail).trim();
    return "… " + clean;
  }

  function shareTrimEndWords(text, maxChars) {
    const t = String(text || "").trim().replace(/\s+/g, " ");
    if (!t) return "";
    if (t.length <= maxChars) return t;
    const head = t.slice(0, maxChars);
    const sp = head.lastIndexOf(" ");
    const clean = (sp > maxChars * 0.55 ? head.slice(0, sp) : head).replace(/[.,;:!?¿¡\s]+$/, "").trim();
    return clean + " …";
  }

  function shareWrapRichParagraphs(c, paragraphs, font, maxW, firstLineIndent) {
    c.font = font;
    const spaceW = c.measureText(" ").width;
    const allLines = [];

    paragraphs.forEach((para, pIdx) => {
      const tokens = [];
      let prevEndedWithSpace = true;
      for (const seg of para.segments) {
        const raw = String(seg.text || "");
        if (!raw.trim()) {
          if (/\s/.test(raw)) prevEndedWithSpace = true;
          continue;
        }
        const startsWithSpace = /^\s/.test(raw);
        const endsWithSpace = /\s$/.test(raw);
        const words = raw.replace(/\s+/g, " ").trim().split(" ").filter(Boolean);
        words.forEach((w, wIdx) => {
          const isClosingPunct = /^[.,;:!?»”’)\]]/.test(w);
          const attachToPrev = wIdx === 0 && tokens.length > 0 && (
            (!startsWithSpace && !prevEndedWithSpace) || isClosingPunct
          );
          tokens.push({ word: w, hl: !!seg.hl, attach: attachToPrev });
        });
        prevEndedWithSpace = endsWithSpace;
      }
      if (!tokens.length) return;

      const indent = (para.indent && pIdx > 0) ? firstLineIndent : 0;
      let curX = indent;
      let curRuns = [];
      let isFirstInPara = true;

      for (const tok of tokens) {
        const ww = c.measureText(tok.word).width;
        const needSpace = curRuns.length > 0 && !tok.attach;
        const nextX = curX + (needSpace ? spaceW : 0);
        if (curRuns.length > 0 && nextX + ww > maxW) {
          allLines.push({ runs: curRuns, paraIdx: pIdx, hasHl: curRuns.some(r => r.hl), isFirstInPara });
          isFirstInPara = false;
          curRuns = [{ text: tok.word, x: 0, w: ww, hl: tok.hl }];
          curX = ww;
        } else {
          if (needSpace) {
            const prevHl = curRuns[curRuns.length - 1].hl;
            curRuns.push({ text: " ", x: curX, w: spaceW, hl: prevHl && tok.hl, isSpace: true });
            curX += spaceW;
          }
          curRuns.push({ text: tok.word, x: curX, w: ww, hl: tok.hl });
          curX += ww;
        }
      }
      if (curRuns.length) {
        allLines.push({ runs: curRuns, paraIdx: pIdx, hasHl: curRuns.some(r => r.hl), isFirstInPara });
      }
    });

    return allLines;
  }

  function shareDrawStarPath(c, cx, cy, outerR, innerR) {
    c.beginPath();
    for (let i = 0; i < 10; i++) {
      const r = i % 2 === 0 ? outerR : innerR;
      const ang = (Math.PI / 5) * i - Math.PI / 2;
      const x = cx + Math.cos(ang) * r;
      const y = cy + Math.sin(ang) * r;
      if (i === 0) c.moveTo(x, y);
      else c.lineTo(x, y);
    }
    c.closePath();
  }

  function shareDrawStars(c, x, y, rating, size, fillCol, emptyCol) {
    const gap = Math.round(size * 0.22);
    const outerR = size / 2;
    const innerR = outerR * 0.44;
    for (let i = 0; i < 5; i++) {
      const cx = x + outerR + i * (size + gap);
      const cy = y + outerR;
      const frac = Math.max(0, Math.min(1, rating - i));

      shareDrawStarPath(c, cx, cy, outerR, innerR);
      c.fillStyle = emptyCol;
      c.fill();

      if (frac > 0.05) {
        c.save();
        c.beginPath();
        c.rect(cx - outerR, cy - outerR, size * frac, size);
        c.clip();
        shareDrawStarPath(c, cx, cy, outerR, innerR);
        c.fillStyle = fillCol;
        c.fill();
        c.restore();
      }
    }
    return 5 * size + 4 * gap;
  }

  function shareDrawCover(c, img, x, y, w, h, radius, shadowCol, borderCol) {
    if (!img || !img.naturalWidth || !img.naturalHeight) return;
    c.save();
    c.shadowColor = shadowCol;
    c.shadowBlur = 16;
    c.shadowOffsetX = 0;
    c.shadowOffsetY = 6;
    shareRoundRect(c, x, y, w, h, radius);
    c.fillStyle = "#111";
    c.fill();
    c.restore();

    c.save();
    shareRoundRect(c, x, y, w, h, radius);
    c.clip();
    const imgRatio = img.naturalWidth / img.naturalHeight;
    const boxRatio = w / h;
    let sx = 0, sy = 0, sw = img.naturalWidth, sh = img.naturalHeight;
    if (imgRatio > boxRatio) {
      sw = img.naturalHeight * boxRatio;
      sx = (img.naturalWidth - sw) / 2;
    } else {
      sh = img.naturalWidth / boxRatio;
      sy = (img.naturalHeight - sh) / 2;
    }
    c.drawImage(img, sx, sy, sw, sh, x, y, w, h);
    c.restore();

    c.save();
    shareRoundRect(c, x + 0.5, y + 0.5, w - 1, h - 1, radius);
    c.strokeStyle = borderCol;
    c.lineWidth = 1;
    c.stroke();
    c.restore();
  }

  function shareHasValidContext() {
    const d = shareState.contextData;
    return !!(d && d.found && !d.approximate && Array.isArray(d.matched) && d.matched.length > 0);
  }

  function shareDrawFooter(c, opts) {
    const { P, sw, left, right, topY, coverImg, showCover, showRating, showPage, showBrand, isLandscape, isStory, data } = opts;

    // Hairline divider
    c.strokeStyle = P.border;
    c.lineWidth = 1;
    c.beginPath();
    c.moveTo(left, topY);
    c.lineTo(right, topY);
    c.stroke();

    const footPadTop = isLandscape ? 22 : (isStory ? 36 : 30);
    const baseY = topY + footPadTop;
    const coverH = isLandscape ? 132 : (isStory ? 204 : 176);
    const coverW = Math.round(coverH * 0.66);
    const coverGap = isLandscape ? 26 : (isStory ? 34 : 30);
    const coverRadius = isLandscape ? 7 : 10;
    const hasCover = showCover && coverImg && coverImg.naturalWidth > 0;
    const textX = hasCover ? left + coverW + coverGap : left;
    const brandReserve = showBrand ? (isLandscape ? 175 : (isStory ? 205 : 192)) : 0;
    const textMaxW = Math.max(240, right - textX - brandReserve);

    if (hasCover) {
      shareDrawCover(c, coverImg, left, baseY, coverW, coverH, coverRadius, P.shadow, P.borderStrong);
    }

    const titleSize = isLandscape ? 32 : (isStory ? 44 : 40);
    const titleLineH = Math.round(titleSize * 1.18);
    const titleFont = `600 ${titleSize}px "Hanken Grotesk", -apple-system, sans-serif`;
    const titleLines = shareClampLines(c, shareWrapPlain(c, data.book_title || "Nivola", titleFont, textMaxW), 2, titleFont, textMaxW);

    const authorSize = isLandscape ? 24 : (isStory ? 32 : 29);
    const authorLineH = Math.round(authorSize * 1.3);
    const authorFont = `400 ${authorSize}px "Hanken Grotesk", -apple-system, sans-serif`;
    const authorText = (data.book_author || "").trim();

    const metaBits = [];
    if (showPage) {
      if (data.chapter) metaBits.push(data.chapter.slice(0, 28));
      if (data.page_number) metaBits.push(`Pág. ${data.page_number}`);
    }
    const metaStr = metaBits.join(" · ");
    const hasRating = showRating && data.rating != null && Number(data.rating) > 0;

    // Vertically center text block relative to cover if cover is shown
    const titleH = titleLines.length * titleLineH;
    const authorH = authorText ? authorLineH : 0;
    const ratingRowH = (hasRating || metaStr) ? (isLandscape ? 36 : (isStory ? 46 : 42)) : 0;
    const totalTextH = titleH + authorH + ratingRowH;
    let ty = hasCover ? baseY + Math.max(0, Math.round((coverH - totalTextH) / 2)) : baseY;

    c.textAlign = "left";
    c.textBaseline = "top";
    c.fillStyle = P.text;
    c.font = titleFont;
    titleLines.forEach(line => {
      c.fillText(line, textX, ty);
      ty += titleLineH;
    });

    if (authorText) {
      c.fillStyle = P.textSec;
      c.font = authorFont;
      const aLine = shareClampLines(c, [authorText], 1, authorFont, textMaxW)[0] || "";
      c.fillText(aLine, textX, ty + 4);
      ty += authorH;
    }

    if (hasRating || metaStr) {
      let mx = textX;
      const my = ty + (isLandscape ? 8 : 11);
      if (hasRating) {
        const starSz = isLandscape ? 22 : (isStory ? 30 : 27);
        const swWidth = shareDrawStars(c, mx, my + 1, Number(data.rating), starSz, sw.solid, P.starEmpty);
        mx += swWidth + 11;
        c.fillStyle = P.textSec;
        const rFontSize = isLandscape ? 20 : (isStory ? 26 : 24);
        c.font = `500 ${rFontSize}px "IBM Plex Mono", monospace`;
        const rStr = Number(data.rating).toFixed(Number(data.rating) % 1 === 0 ? 0 : 1);
        c.fillText(rStr, mx, my + 1);
        mx += c.measureText(rStr).width + 18;
      }
      if (metaStr) {
        c.fillStyle = P.muted;
        const mFontSize = isLandscape ? 19 : (isStory ? 24 : 22);
        c.font = `400 ${mFontSize}px "IBM Plex Mono", monospace`;
        const availMeta = Math.max(60, right - brandReserve - mx);
        const mLine = shareClampLines(c, [metaStr], 1, c.font, availMeta)[0] || "";
        c.fillText(mLine, mx, my + 1);
      }
    }

    if (showBrand) {
      c.save();
      c.textAlign = "right";
      c.textBaseline = "middle";
      c.fillStyle = P.muted;
      c.font = `500 ${isLandscape ? 20 : (isStory ? 24 : 22)}px "MuseoModerno", "Hanken Grotesk", sans-serif`;
      const brandY = baseY + Math.round((hasCover ? coverH : Math.max(totalTextH, 60)) / 2);
      c.fillText("Nivola", right, brandY);
      c.restore();
    }
  }

  function shareDrawKicker(c, { x, y, label, dotColor, textColor, hollow, pillBg }) {
    c.save();
    c.textAlign = "left";
    c.textBaseline = "middle";
    c.font = `500 17.5px "IBM Plex Mono", monospace`;
    if (pillBg) {
      const tw = c.measureText(label).width;
      const pw = tw + 24;
      const ph = 32;
      shareRoundRect(c, x, y, pw, ph, 6);
      c.fillStyle = pillBg;
      c.fill();
      c.fillStyle = textColor;
      c.fillText(label, x + 12, y + ph / 2 + 0.5);
    } else {
      const cy = y + 11;
      c.beginPath();
      c.arc(x + 5, cy, 4.5, 0, Math.PI * 2);
      if (hollow) {
        c.strokeStyle = dotColor;
        c.lineWidth = 1.6;
        c.stroke();
      } else {
        c.fillStyle = dotColor;
        c.fill();
      }
      c.fillStyle = textColor;
      c.fillText(label, x + 19, cy + 0.5);
    }
    c.restore();
  }

  function shareDrawMarginArrow(c, { noteX, noteY, lineH, strokeColor, isLandscape, isStory }) {
    // Organic hand-drawn curved ink arrow swooping from the margin note up toward the quote/highlight above
    const scale = isLandscape ? 0.82 : (isStory ? 1.12 : 1.0);
    const tailX = noteX - Math.round(16 * scale);
    const tailY = noteY + Math.round(lineH * 0.48);
    const cp1X = tailX - Math.round(32 * scale);
    const cp1Y = tailY + Math.round(3 * scale);
    const cp2X = tailX - Math.round(44 * scale);
    const cp2Y = noteY - Math.round(12 * scale);
    const tipX = tailX - Math.round(14 * scale);
    const tipY = noteY - Math.round(30 * scale);

    c.save();
    c.strokeStyle = strokeColor;
    c.globalAlpha = 0.86;
    c.lineWidth = isLandscape ? 2.2 : (isStory ? 3.1 : 2.7);
    c.lineCap = "round";
    c.lineJoin = "round";

    // Curved hand-drawn stem
    c.beginPath();
    c.moveTo(tailX, tailY);
    c.bezierCurveTo(cp1X, cp1Y, cp2X, cp2Y, tipX, tipY);
    c.stroke();

    // Open hand-drawn V arrowhead with subtle natural asymmetry
    const ang = Math.atan2(tipY - cp2Y, tipX - cp2X);
    const wingA = Math.round(14 * scale);
    const wingB = Math.round(12 * scale);
    const a1 = ang - 2.48;
    const a2 = ang + 2.58;

    c.beginPath();
    c.moveTo(tipX + Math.cos(a1) * wingA, tipY + Math.sin(a1) * wingA);
    c.quadraticCurveTo(
      tipX + Math.cos(a1) * wingA * 0.42,
      tipY + Math.sin(a1) * wingA * 0.42 + 1,
      tipX,
      tipY
    );
    c.quadraticCurveTo(
      tipX + Math.cos(a2) * wingB * 0.44,
      tipY + Math.sin(a2) * wingB * 0.44 - 0.5,
      tipX + Math.cos(a2) * wingB,
      tipY + Math.sin(a2) * wingB
    );
    c.stroke();
    c.restore();
  }

  function shareDrawSecondaryBlocks(c, { P, sw, style, x, y, maxW, blocks, gapBetween, isLandscape, isStory }) {
    let curY = y;
    c.textAlign = "left";
    c.textBaseline = "top";

    blocks.forEach((blk, idx) => {
      if (!blk.lines || !blk.lines.length) return;
      const isAccent = blk.kind === "review";
      const isQuoteBlk = blk.kind === "quote";
      const isNoteBlk = blk.kind === "note";
      const bodyH = blk.lines.length * blk.lineH;

      if (isNoteBlk) {
        // Handwritten margin note with a curved hand-drawn ink arrow pointing up to the quote — NO "APUNTE PERSONAL" label!
        const arrowTop = isLandscape ? 12 : (isStory ? 22 : 18);
        const noteIndent = blk.indent || 76;
        const noteX = x + noteIndent;
        const noteY = curY + arrowTop;

        shareDrawMarginArrow(c, {
          noteX,
          noteY,
          lineH: blk.lineH,
          strokeColor: sw.solid,
          isLandscape,
          isStory,
        });

        c.save();
        c.fillStyle = P.text;
        c.globalAlpha = 0.86;
        c.font = blk.font;
        let ty = noteY;
        blk.lines.forEach(line => {
          c.fillText(line, noteX, ty);
          ty += blk.lineH;
        });
        c.restore();
        curY = ty;
      } else if (style === "editorial") {
        // Uniform 4-sided card (never a left bar): neutral elevated card for quote, soft accent tint for review
        const padX = 26;
        const padY = 20;
        const labelH = 32;
        const blockH = padY * 2 + labelH + bodyH;

        shareRoundRect(c, x, curY, maxW, blockH, 14);
        c.fillStyle = isAccent ? sw.tint : P.elev;
        c.fill();
        c.strokeStyle = isAccent ? sw.borderTint : P.border;
        c.lineWidth = 1;
        c.stroke();

        shareDrawKicker(c, {
          x: x + padX,
          y: curY + padY,
          label: blk.label,
          dotColor: isAccent || isQuoteBlk ? sw.solid : P.muted,
          textColor: isAccent ? sw.solid : P.muted,
          hollow: !isAccent && !isQuoteBlk,
        });

        c.fillStyle = isQuoteBlk ? P.text : P.textSec;
        c.font = blk.font;
        let ty = curY + padY + labelH;
        blk.lines.forEach(line => {
          c.fillText(line, x + padX, ty);
          ty += blk.lineH;
        });
        curY += blockH;
      } else if (style === "bookpage") {
        // Clean full-width horizontal hairline divider + soft highlighter pill label (zero left bar)
        const topPad = 20;
        const labelH = isAccent ? 40 : 30;
        c.strokeStyle = P.border;
        c.lineWidth = 1;
        c.beginPath();
        c.moveTo(x, curY);
        c.lineTo(x + maxW, curY);
        c.stroke();

        shareDrawKicker(c, {
          x,
          y: curY + topPad,
          label: blk.label,
          dotColor: isAccent || isQuoteBlk ? sw.solid : P.muted,
          textColor: isAccent ? P.text : P.muted,
          hollow: !isAccent && !isQuoteBlk,
          pillBg: isAccent ? sw.mark : null,
        });

        c.fillStyle = isQuoteBlk ? P.text : P.textSec;
        c.font = blk.font;
        let ty = curY + topPad + labelH;
        blk.lines.forEach(line => {
          c.fillText(line, x, ty);
          ty += blk.lineH;
        });
        curY = ty;
      } else {
        // Minimal: quiet short horizontal rule above block + dot label (zero left bar)
        const ruleGap = 18;
        const labelH = 30;
        c.fillStyle = isAccent ? sw.solid : P.borderStrong;
        c.globalAlpha = isAccent ? 0.65 : 1;
        c.fillRect(x, curY, 48, 2);
        c.globalAlpha = 1;

        shareDrawKicker(c, {
          x,
          y: curY + ruleGap,
          label: blk.label,
          dotColor: isAccent || isQuoteBlk ? sw.solid : P.muted,
          textColor: isAccent ? sw.solid : P.muted,
          hollow: !isAccent && !isQuoteBlk,
        });

        c.fillStyle = isQuoteBlk ? P.text : P.textSec;
        c.font = blk.font;
        let ty = curY + ruleGap + labelH;
        blk.lines.forEach(line => {
          c.fillText(line, x, ty);
          ty += blk.lineH;
        });
        curY = ty;
      }

      if (idx < blocks.length - 1) curY += gapBetween;
    });

    return curY;
  }

  function shareMeasureSecondaryBlock(style, kind, lineCount, lineH, isLandscape, isStory) {
    if (!lineCount) return 0;
    if (kind === "note") {
      const arrowTop = isLandscape ? 12 : (isStory ? 22 : 18);
      return arrowTop + lineCount * lineH;
    }
    const isAccent = kind === "review";
    if (style === "editorial") return 20 * 2 + 32 + lineCount * lineH;
    if (style === "bookpage") return 20 + (isAccent ? 40 : 30) + lineCount * lineH;
    return 18 + 30 + lineCount * lineH;
  }

  function shareActiveQuoteText() {
    if (!shareState.includeQuote || !shareState.data) return "";
    return (shareState.data.quote || "").trim();
  }

  function shareActiveNoteText() {
    if (!shareState.includeQuote || !shareState.includeNote || !shareState.data) return "";
    return (shareState.data.note || "").trim();
  }

  function shareActiveReviewText() {
    if (!shareState.includeReview) return "";
    return (shareState.reviewText || "").trim();
  }

  async function renderShareCanvas() {
    const canvas = $("#share-preview-canvas");
    if (!canvas || !shareState.data || !shareState.open) return;
    const myRenderSeq = ++shareRenderSeq;
    try {
      if (document.fonts) {
        if (!shareFontsPromise) {
          shareFontsPromise = Promise.all([
            document.fonts.ready,
            document.fonts.load('400 38px "Caveat"').catch(() => {}),
            document.fonts.load('400 54px "Newsreader"').catch(() => {}),
            document.fonts.load('500 22px "MuseoModerno"').catch(() => {}),
            document.fonts.load('400 24px "Hanken Grotesk"').catch(() => {}),
          ]).catch(() => {});
        }
        await shareFontsPromise;
      }
    } catch (_) {}
    if (myRenderSeq !== shareRenderSeq || !shareState.open || !shareState.data) return;

    const fmt = SHARE_FORMATS[shareState.format] || SHARE_FORMATS.portrait;
    const W = fmt.w;
    const H = fmt.h;
    const isLandscape = shareState.format === "landscape";
    const isStory = shareState.format === "story";
    const P = SHARE_PALETTES[shareState.theme] || SHARE_PALETTES.ink;
    const sw = P.swatches[shareState.color] || P.swatches.yellow;
    const data = shareState.data;
    const style = shareState.style;

    canvas.width = W;
    canvas.height = H;
    const c = canvas.getContext("2d");
    if (!c) return;

    const dimsEl = $("#share-preview-dims");
    if (dimsEl) dimsEl.textContent = fmt.label;

    const quoteRaw = shareActiveQuoteText();
    const noteText = shareActiveNoteText();
    const reviewText = shareActiveReviewText();
    const hasQuote = !!quoteRaw;
    const hasReview = !!reviewText;
    const hasNote = !!noteText;

    // Determine hero content:
    // - In bookpage ("Subrayado") with a quote, quote is hero so book-page highlighter shines
    // - In book mode (Editorial/Minimal) with a review, review is hero and optional quote sits cleanly below
    // - Otherwise quote is hero if present, else review is hero, else clean book spotlight
    let heroKind = "spotlight";
    if (hasQuote && hasReview) {
      heroKind = (shareState.mode === "book" && style !== "bookpage") ? "review" : "quote";
    } else if (hasQuote) {
      heroKind = "quote";
    } else if (hasReview) {
      heroKind = "review";
    }

    const hasCover = shareState.includeCover && shareState.coverImg && shareState.coverImg.naturalWidth > 0;
    const footerH = heroKind === "spotlight"
      ? (shareState.includeBrand ? 52 : 16)
      : (isLandscape
        ? (hasCover ? 164 : 130)
        : (isStory ? (hasCover ? 248 : 186) : (hasCover ? 216 : 164)));

    // 1. Base Canvas & Frame (uniform 4-sided borders, zero left bars)
    c.fillStyle = P.canvas;
    c.fillRect(0, 0, W, H);

    let innerL, innerR, innerT, innerB;
    if (style === "editorial") {
      const mX = isLandscape ? 28 : 32;
      const mY = isStory ? 56 : (isLandscape ? 24 : 32);
      const cardW = W - mX * 2;
      const cardH = H - mY * 2;
      shareRoundRect(c, mX, mY, cardW, cardH, 22);
      c.fillStyle = P.card;
      c.fill();
      c.strokeStyle = P.border;
      c.lineWidth = 1.5;
      c.stroke();

      const padX = isLandscape ? 48 : 54;
      const padY = isLandscape ? 34 : (isStory ? 60 : 46);
      innerL = mX + padX;
      innerR = mX + cardW - padX;
      innerT = mY + padY;
      innerB = mY + cardH - padY;
    } else if (style === "bookpage") {
      const mX = isLandscape ? 24 : 28;
      const mY = isStory ? 52 : (isLandscape ? 22 : 28);
      const sheetW = W - mX * 2;
      const sheetH = H - mY * 2;

      c.save();
      c.shadowColor = P.shadow;
      c.shadowBlur = 28;
      c.shadowOffsetY = 10;
      shareRoundRect(c, mX, mY, sheetW, sheetH, 10);
      c.fillStyle = P.pageBg;
      c.fill();
      c.restore();

      shareRoundRect(c, mX + 0.5, mY + 0.5, sheetW - 1, sheetH - 1, 10);
      c.strokeStyle = P.border;
      c.lineWidth = 1;
      c.stroke();

      const padX = isLandscape ? 48 : 56;
      const padY = isLandscape ? 32 : (isStory ? 56 : 42);
      innerL = mX + padX;
      innerR = mX + sheetW - padX;
      innerT = mY + padY;
      innerB = mY + sheetH - padY;

      // Running book header
      c.textBaseline = "top";
      c.font = `500 ${isLandscape ? 17 : (isStory ? 22 : 20)}px "IBM Plex Mono", monospace`;
      c.fillStyle = P.muted;
      c.textAlign = "left";
      const runTitle = (data.book_title || "").toUpperCase();
      let rightLabel = "";
      if (hasQuote && shareState.includePage) {
        rightLabel = data.page_number ? `PÁG. ${data.page_number}` : (data.chapter ? data.chapter.toUpperCase().slice(0, 26) : "");
      } else if (heroKind === "review") {
        rightLabel = "MI RESEÑA";
      } else {
        rightLabel = (data.book_author || "").toUpperCase().slice(0, 26);
      }
      const rightW = rightLabel ? c.measureText(rightLabel).width + 26 : 0;
      const truncRun = shareClampLines(c, [runTitle], 1, c.font, Math.max(120, (innerR - innerL) - rightW))[0] || "";
      c.fillText(truncRun, innerL, innerT);
      if (rightLabel) {
        c.textAlign = "right";
        c.fillText(rightLabel, innerR, innerT);
      }
      const runRuleOff = isLandscape ? 30 : 36;
      c.strokeStyle = P.border;
      c.lineWidth = 1;
      c.beginPath();
      c.moveTo(innerL, innerT + runRuleOff);
      c.lineTo(innerR, innerT + runRuleOff);
      c.stroke();

      innerT += isLandscape ? 46 : 60;
    } else {
      // Minimal: frameless matte canvas
      const padX = isLandscape ? 64 : 64;
      const padY = isStory ? 96 : (isLandscape ? 42 : 64);
      innerL = padX;
      innerR = W - padX;
      innerT = padY;
      innerB = H - padY;
    }

    const bodyW = innerR - innerL;
    const footerTopY = innerB - footerH;
    const bodyBottom = footerTopY - (isLandscape ? 22 : 34);
    const availH = Math.max(180, bodyBottom - innerT);

    // Book Spotlight fallback when neither review nor quote is active
    if (heroKind === "spotlight") {
      const cx = (innerL + innerR) / 2;
      const covH = hasCover ? (isLandscape ? 230 : (isStory ? 440 : 340)) : 0;
      const covW = Math.round(covH * 0.66);
      const tSize = isLandscape ? 32 : 40;
      const tFont = `400 ${tSize}px Newsreader, Georgia, serif`;
      const tLines = shareClampLines(c, shareWrapPlain(c, data.book_title || "Nivola", tFont, bodyW * 0.88), 3, tFont, bodyW * 0.88);
      const aFont = `400 ${isLandscape ? 20 : 24}px "Hanken Grotesk", -apple-system, sans-serif`;
      const hasRating = shareState.includeRating && data.rating != null && Number(data.rating) > 0;
      const blockH = (hasCover ? covH + 34 : 0) + tLines.length * Math.round(tSize * 1.24) + (data.book_author ? 40 : 0) + (hasRating ? 44 : 0);
      let sy = innerT + Math.max(0, Math.round((availH - blockH) * 0.48));

      if (hasCover) {
        shareDrawCover(c, shareState.coverImg, cx - covW / 2, sy, covW, covH, 10, P.shadow, P.borderStrong);
        sy += covH + 34;
      }
      c.textAlign = "center";
      c.textBaseline = "top";
      c.fillStyle = P.text;
      c.font = tFont;
      tLines.forEach(line => {
        c.fillText(line, cx, sy);
        sy += Math.round(tSize * 1.24);
      });
      if (data.book_author) {
        sy += 8;
        c.fillStyle = P.textSec;
        c.font = aFont;
        c.fillText(data.book_author, cx, sy);
        sy += 34;
      }
      if (hasRating) {
        sy += 10;
        const starSz = isLandscape ? 18 : 22;
        const rStr = Number(data.rating).toFixed(Number(data.rating) % 1 === 0 ? 0 : 1);
        c.font = `500 ${isLandscape ? 17 : 20}px "IBM Plex Mono", monospace`;
        const starsTotalW = 5 * starSz + 4 * Math.round(starSz * 0.22);
        const fullRatingW = starsTotalW + 12 + c.measureText(rStr).width;
        const rx = cx - fullRatingW / 2;
        shareDrawStars(c, rx, sy + 1, Number(data.rating), starSz, sw.solid, P.starEmpty);
        c.textAlign = "left";
        c.fillStyle = P.textSec;
        c.fillText(rStr, rx + starsTotalW + 12, sy);
      }
      if (shareState.includeBrand) {
        c.textAlign = "center";
        c.textBaseline = "bottom";
        c.fillStyle = P.muted;
        c.font = `500 ${isLandscape ? 18 : 20}px "MuseoModerno", "Hanken Grotesk", sans-serif`;
        c.fillText("Nivola", cx, innerB);
      }
      return;
    }

    // Build secondary blocks list (in display order)
    const secSize = isLandscape ? 22 : (isStory ? 30 : 27);
    const secLineH = Math.round(secSize * 1.44);
    const secQuoteSize = isLandscape ? 24 : (isStory ? 34 : 30);
    const secQuoteLineH = Math.round(secQuoteSize * 1.44);
    const noteHandSize = isLandscape ? 30 : (isStory ? 44 : 38);
    const noteHandLineH = Math.round(noteHandSize * 1.24);
    const noteIndent = isLandscape ? 66 : (isStory ? 86 : 78);
    const extrasGap = isLandscape ? 16 : 24;
    const heroToExtrasGap = isLandscape ? 20 : 30;
    const secInnerW = style === "editorial" ? bodyW - 52 : bodyW;
    const noteInnerW = Math.max(220, bodyW - noteIndent);

    const secSpecs = [];
    if (heroKind === "review") {
      if (hasQuote) {
        const qLbl = (shareState.includePage && data.page_number) ? `CITA · PÁG. ${data.page_number}` : "CITA DESTACADA";
        const qFont = `400 ${secQuoteSize}px Newsreader, Georgia, serif`;
        secSpecs.push({
          kind: "quote",
          label: qLbl,
          font: qFont,
          lineH: secQuoteLineH,
          wrapW: secInnerW,
          rawLines: shareWrapPlain(c, `«${quoteRaw}»`, qFont, secInnerW),
          maxCap: isLandscape ? 3 : (isStory ? 8 : 5),
        });
      }
      if (hasNote) {
        const nFont = `400 ${noteHandSize}px "Caveat", "Newsreader", Georgia, serif`;
        secSpecs.push({
          kind: "note",
          label: "",
          font: nFont,
          lineH: noteHandLineH,
          indent: noteIndent,
          wrapW: noteInnerW,
          rawLines: shareWrapPlain(c, noteText, nFont, noteInnerW),
          maxCap: isLandscape ? 2 : (isStory ? 6 : 4),
        });
      }
    } else {
      if (hasNote) {
        const nFont = `400 ${noteHandSize}px "Caveat", "Newsreader", Georgia, serif`;
        secSpecs.push({
          kind: "note",
          label: "",
          font: nFont,
          lineH: noteHandLineH,
          indent: noteIndent,
          wrapW: noteInnerW,
          rawLines: shareWrapPlain(c, noteText, nFont, noteInnerW),
          maxCap: isLandscape ? 3 : (isStory ? 8 : 5),
        });
      }
      if (hasReview) {
        const rFont = `400 ${secSize}px "Hanken Grotesk", -apple-system, sans-serif`;
        secSpecs.push({
          kind: "review",
          label: "MI RESEÑA",
          font: rFont,
          lineH: secLineH,
          wrapW: secInnerW,
          rawLines: shareWrapPlain(c, reviewText, rFont, secInnerW),
          maxCap: isLandscape ? 4 : (isStory ? 10 : 6),
        });
      }
    }

    function measureSecCounts(counts) {
      let h = 0;
      let active = 0;
      counts.forEach((cnt, idx) => {
        if (cnt > 0) {
          h += shareMeasureSecondaryBlock(style, secSpecs[idx].kind, cnt, secSpecs[idx].lineH, isLandscape, isStory);
          active++;
        }
      });
      if (active > 1) h += (active - 1) * extrasGap;
      return h;
    }

    function shrinkSecCounts(counts, budgetForHeroAndGap, minHeroH) {
      let exH = measureSecCounts(counts);
      while (exH > 0 && (budgetForHeroAndGap - heroToExtrasGap - exH) < minHeroH) {
        let bestIdx = -1;
        let bestVal = 1;
        counts.forEach((cnt, idx) => {
          if (cnt > bestVal) { bestVal = cnt; bestIdx = idx; }
        });
        if (bestIdx < 0) break;
        counts[bestIdx]--;
        exH = measureSecCounts(counts);
      }
      return exH;
    }

    // 2. Render Hero + Secondary Blocks per Style
    if (style === "bookpage" && heroKind === "quote") {
      const useContext = shareState.includeContext && shareHasValidContext();
      const paragraphs = [];

      if (useContext) {
        const ctxData = shareState.contextData;
        const maxCtxChars = isLandscape ? 95 : (isStory ? 210 : 145);
        const beforeArr = Array.isArray(ctxData.before) ? ctxData.before : [];
        if (beforeArr.length) {
          const prevTxt = shareTrimStartWords(beforeArr[beforeArr.length - 1], maxCtxChars);
          if (prevTxt) paragraphs.push({ segments: [{ text: prevTxt, hl: false }], indent: false });
        }
        ctxData.matched.forEach((m, idx) => {
          const segs = [];
          const rawBefore = String(m.before || "");
          const rawHl = String(m.highlight || "");
          const rawAfter = String(m.after || "");
          const bTxt = idx === 0 && !beforeArr.length
            ? (shareTrimStartWords(rawBefore, maxCtxChars) + (/\s$/.test(rawBefore) ? " " : ""))
            : rawBefore;
          if (bTxt.trim()) segs.push({ text: bTxt, hl: false });
          if (rawHl.trim()) segs.push({ text: rawHl, hl: true });
          const isLastM = idx === ctxData.matched.length - 1;
          const aTxt = isLastM && !(Array.isArray(ctxData.after) && ctxData.after.length)
            ? ((/^\s/.test(rawAfter) ? " " : "") + shareTrimEndWords(rawAfter, maxCtxChars))
            : rawAfter;
          if (aTxt.trim()) segs.push({ text: aTxt, hl: false });
          if (segs.length) paragraphs.push({ segments: segs, indent: idx > 0 || beforeArr.length > 0 });
        });
        const afterArr = Array.isArray(ctxData.after) ? ctxData.after : [];
        if (afterArr.length) {
          const nextTxt = shareTrimEndWords(afterArr[0], maxCtxChars);
          if (nextTxt) paragraphs.push({ segments: [{ text: nextTxt, hl: false }], indent: true });
        }
      } else {
        const cleanParas = quoteRaw.split(/\n+/).filter(Boolean);
        cleanParas.forEach((p, idx) => {
          paragraphs.push({ segments: [{ text: p.trim(), hl: true }], indent: idx > 0 });
        });
      }

      const maxQ = isLandscape ? 44 : (isStory ? 62 : 56);
      const minQ = isLandscape ? 24 : (isStory ? 30 : 28);
      let chosen = null;

      for (let qSize = maxQ; qSize >= minQ; qSize -= 2) {
        const qFont = `400 ${qSize}px Newsreader, Georgia, serif`;
        const qLineH = Math.round(qSize * 1.56);
        const lines = shareWrapRichParagraphs(c, paragraphs, qFont, bodyW, Math.round(qSize * 1.4));
        let paraBreaks = 0;
        for (let i = 1; i < lines.length; i++) if (lines[i].paraIdx !== lines[i - 1].paraIdx) paraBreaks++;
        const proseH = lines.length * qLineH + paraBreaks * Math.round(qSize * 0.42);
        const counts = secSpecs.map(s => Math.min(s.rawLines.length, s.maxCap));
        const exH = measureSecCounts(counts);
        const totalH = proseH + (exH > 0 ? heroToExtrasGap + exH : 0);
        if (totalH <= availH) {
          chosen = { qSize, qFont, qLineH, lines, paraGap: Math.round(qSize * 0.42), counts, proseH, exH, totalH };
          break;
        }
      }

      if (!chosen) {
        const qSize = minQ;
        const qFont = `400 ${qSize}px Newsreader, Georgia, serif`;
        const qLineH = Math.round(qSize * 1.54);
        const paraGap = Math.round(qSize * 0.36);
        let lines = shareWrapRichParagraphs(c, paragraphs, qFont, bodyW, Math.round(qSize * 1.35));
        const counts = secSpecs.map(s => Math.min(s.rawLines.length, isLandscape ? 2 : 3));
        const exH = shrinkSecCounts(counts, availH, qLineH * 3);
        const maxProseH = Math.max(qLineH * 2, availH - (exH > 0 ? heroToExtrasGap + exH : 0));

        const calcH = (arr) => {
          let pb = 0;
          for (let i = 1; i < arr.length; i++) if (arr[i].paraIdx !== arr[i - 1].paraIdx) pb++;
          return arr.length * qLineH + pb * paraGap;
        };
        while (calcH(lines) > maxProseH && lines.length > 2) {
          const firstHlIdx = lines.findIndex(l => l.hasHl);
          let lastHlIdx = -1;
          for (let i = lines.length - 1; i >= 0; i--) { if (lines[i].hasHl) { lastHlIdx = i; break; } }
          if (firstHlIdx > 0 && (lines.length - 1 - lastHlIdx) <= firstHlIdx) {
            lines.shift();
          } else if (lastHlIdx >= 0 && lastHlIdx < lines.length - 1) {
            lines.pop();
          } else {
            lines.pop();
          }
        }
        const proseH = calcH(lines);
        chosen = { qSize, qFont, qLineH, lines, paraGap, counts, proseH, exH, totalH: proseH + (exH > 0 ? heroToExtrasGap + exH : 0) };
      }

      const startY = innerT + Math.max(0, Math.round((availH - chosen.totalH) * 0.45));
      let firstHlLine = chosen.lines.findIndex(l => l.hasHl);
      let lastHlLine = -1;
      for (let i = chosen.lines.length - 1; i >= 0; i--) if (chosen.lines[i].hasHl) { lastHlLine = i; break; }
      if (firstHlLine < 0) { firstHlLine = 0; lastHlLine = chosen.lines.length - 1; }

      c.font = chosen.qFont;
      c.textAlign = "left";
      c.textBaseline = "top";
      let cy = startY;

      chosen.lines.forEach((line, idx) => {
        if (idx > 0 && line.paraIdx !== chosen.lines[idx - 1].paraIdx) cy += chosen.paraGap;

        let spanStart = null;
        let spanEnd = null;
        const flushSpan = () => {
          if (spanStart == null || spanEnd == null) return;
          const padH = Math.round(chosen.qSize * 0.16);
          const padV = Math.round(chosen.qSize * 0.10);
          shareRoundRect(c, innerL + spanStart - padH, cy - padV, (spanEnd - spanStart) + padH * 2, Math.round(chosen.qSize * 1.18) + padV * 2, 5);
          c.fillStyle = sw.mark;
          c.fill();
          spanStart = null;
          spanEnd = null;
        };

        for (const r of line.runs) {
          if (r.hl) {
            if (spanStart == null) spanStart = r.x;
            spanEnd = r.x + r.w;
          } else {
            flushSpan();
          }
        }
        flushSpan();

        const distFromHl = idx < firstHlLine ? (firstHlLine - idx) : (idx > lastHlLine ? (idx - lastHlLine) : 0);
        const contextAlpha = Math.max(0.14, 0.36 - Math.max(0, distFromHl - 1) * 0.055);
        for (const r of line.runs) {
          if (r.isSpace) continue;
          c.fillStyle = r.hl ? P.text : `rgba(${P.fadedRgb}, ${contextAlpha.toFixed(3)})`;
          c.fillText(r.text, innerL + r.x, cy);
        }
        cy += chosen.qLineH;
      });

      const finalBlocks = secSpecs.map((s, idx) => ({
        ...s,
        lines: shareClampLines(c, s.rawLines, chosen.counts[idx], s.font, s.wrapW || secInnerW),
      })).filter(b => b.lines.length > 0);
      if (finalBlocks.length) {
        shareDrawSecondaryBlocks(c, { P, sw, style, x: innerL, y: cy + heroToExtrasGap, maxW: bodyW, blocks: finalBlocks, gapBetween: extrasGap, isLandscape, isStory });
      }
    } else {
      // Editorial, Minimal, or Bookpage (review-only) — ZERO left bars!
      const heroText = heroKind === "quote" ? `«${quoteRaw}»` : reviewText;
      const kickerLabel = heroKind === "review"
        ? "MI RESEÑA"
        : ((shareState.includePage && data.page_number && style !== "bookpage") ? `CITA · PÁG. ${data.page_number}` : "CITA");
      const kickerH = style === "bookpage" ? 44 : 38;

      const maxQ = isLandscape
        ? (heroKind === "review" ? 42 : 48)
        : (isStory
          ? (heroKind === "review" ? 58 : 70)
          : (heroKind === "review" ? 52 : (style === "minimal" ? 66 : 62)));
      const minQ = isLandscape ? 24 : (isStory ? 30 : 28);
      let chosen = null;

      for (let qSize = maxQ; qSize >= minQ; qSize -= 2) {
        const qFont = `400 ${qSize}px Newsreader, Georgia, serif`;
        const qLineH = Math.round(qSize * 1.48);
        const qLines = shareWrapPlain(c, heroText, qFont, bodyW);
        const heroH = qLines.length * qLineH;
        const counts = secSpecs.map(s => Math.min(s.rawLines.length, s.maxCap));
        const exH = measureSecCounts(counts);
        const totalH = kickerH + heroH + (exH > 0 ? heroToExtrasGap + exH : 0);
        if (totalH <= availH) {
          chosen = { qSize, qFont, qLineH, qLines, heroH, counts, exH, totalH };
          break;
        }
      }

      if (!chosen) {
        const qSize = minQ;
        const qFont = `400 ${qSize}px Newsreader, Georgia, serif`;
        const qLineH = Math.round(qSize * 1.46);
        const counts = secSpecs.map(s => Math.min(s.rawLines.length, isLandscape ? 2 : 3));
        const exH = shrinkSecCounts(counts, availH - kickerH, qLineH * 3);
        const maxHeroH = Math.max(qLineH * 2, availH - kickerH - (exH > 0 ? heroToExtrasGap + exH : 0));
        const maxLines = Math.max(2, Math.floor(maxHeroH / qLineH));
        const qLines = shareClampLines(c, shareWrapPlain(c, heroText, qFont, bodyW), maxLines, qFont, bodyW);
        const heroH = qLines.length * qLineH;
        chosen = { qSize, qFont, qLineH, qLines, heroH, counts, exH, totalH: kickerH + heroH + (exH > 0 ? heroToExtrasGap + exH : 0) };
      }

      const startY = innerT + Math.max(0, Math.round((availH - chosen.totalH) * 0.45));
      let y = startY;

      // Top editorial kicker (dot + mono label, or soft highlighter pill in bookpage — NO left bars!)
      shareDrawKicker(c, {
        x: innerL,
        y,
        label: kickerLabel,
        dotColor: sw.solid,
        textColor: style === "bookpage" ? P.text : (heroKind === "review" ? sw.solid : P.muted),
        hollow: false,
        pillBg: style === "bookpage" ? sw.mark : null,
      });
      y += kickerH;

      c.fillStyle = P.text;
      c.font = chosen.qFont;
      c.textAlign = "left";
      c.textBaseline = "top";
      chosen.qLines.forEach(line => {
        c.fillText(line, innerL, y);
        y += chosen.qLineH;
      });

      const finalBlocks = secSpecs.map((s, idx) => ({
        ...s,
        lines: shareClampLines(c, s.rawLines, chosen.counts[idx], s.font, s.wrapW || secInnerW),
      })).filter(b => b.lines.length > 0);
      if (finalBlocks.length) {
        shareDrawSecondaryBlocks(c, { P, sw, style, x: innerL, y: y + heroToExtrasGap, maxW: bodyW, blocks: finalBlocks, gapBetween: extrasGap, isLandscape, isStory });
      }
    }

    // 3. Footer (Book cover, title, author, rating, page, brand)
    shareDrawFooter(c, {
      P, sw,
      left: innerL,
      right: innerR,
      topY: footerTopY,
      coverImg: shareState.coverImg,
      showCover: shareState.includeCover,
      showRating: shareState.includeRating,
      showPage: hasQuote && shareState.includePage && style !== "bookpage" && heroKind === "quote",
      showBrand: shareState.includeBrand,
      isLandscape,
      isStory,
      data,
    });
  }

  function buildShareCaption(maxChars = 0) {
    const d = shareState.data;
    if (!d) return "";
    const quote = shareActiveQuoteText();
    const note = shareActiveNoteText();
    const review = shareActiveReviewText();
    const title = (d.book_title || "").trim();
    const author = (d.book_author || "").trim();
    const ratingPart = (shareState.includeRating && d.rating) ? ` (${d.rating}/5 ★)` : "";
    const pagePart = (quote && shareState.includePage && d.page_number) ? ` · Pág. ${d.page_number}` : "";
    const attr = `— ${title}${author ? `, ${author}` : ""}${ratingPart}${pagePart}`;

    const parts = [];
    if (shareState.mode === "book") {
      if (review) parts.push(review);
      if (quote) parts.push(`«${quote}»`);
      if (note) parts.push(`Apunte: ${note}`);
      parts.push(attr);
    } else {
      if (quote) parts.push(`«${quote}»`);
      parts.push(attr);
      if (note) parts.push(`Apunte: ${note}`);
      if (review) parts.push(`Reseña: ${review}`);
    }

    let full = parts.join("\n\n");
    if (maxChars > 0 && full.length > maxChars) {
      const primary = (shareState.mode === "book" && review) ? review : (quote ? `«${quote}»` : title);
      const budget = Math.max(40, maxChars - attr.length - 8);
      const shortP = primary.length > budget ? primary.slice(0, budget - 1).trimEnd() + "…" : primary;
      full = `${shortP}\n\n${attr}`;
    }
    return full;
  }

  function shareCanvasToBlob() {
    const canvas = $("#share-preview-canvas");
    if (!canvas) return Promise.resolve(null);
    return new Promise(resolve => {
      canvas.toBlob(blob => resolve(blob), "image/png");
    });
  }

  function shareFilename() {
    const slug = (shareState.data?.book_title || "librotheca")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_|_$/g, "")
      .slice(0, 34) || "librotheca";
    const prefix = (shareState.mode === "book" && !shareActiveQuoteText()) ? "resena" : "cita";
    return `${prefix}_${slug}.png`;
  }

  async function copyShareImageToClipboard(silent = false) {
    try {
      if (!navigator.clipboard || typeof ClipboardItem === "undefined") {
        if (!silent) ctx.showToast("Tu navegador no permite copiar imágenes directamente; usa «Descargar PNG»");
        return false;
      }
      const blob = await shareCanvasToBlob();
      if (!blob) return false;
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      if (!silent) ctx.showToast("Imagen copiada al portapapeles");
      return true;
    } catch (_) {
      if (!silent) ctx.showToast("No se pudo copiar la imagen; usa «Descargar PNG»");
      return false;
    }
  }

  function fetchShareContextForQuote(hlId) {
    const cSeq = ++shareState.ctxSeq;
    shareState.contextData = null;
    shareState.contextLoading = false;
    if (!hlId) {
      syncShareModalControls();
      return;
    }
    shareState.contextLoading = true;
    syncShareModalControls();
    fetch(`/api/highlights/${encodeURIComponent(hlId)}/context?radius=1`)
      .then(r => (r.ok ? r.json() : null))
      .then(ctxData => {
        if (shareState.ctxSeq !== cSeq) return;
        shareState.contextLoading = false;
        shareState.contextData = ctxData;
        syncShareModalControls();
        if (shareState.style === "bookpage" && shareState.includeQuote) renderShareCanvas();
      })
      .catch(() => {
        if (shareState.ctxSeq !== cSeq) return;
        shareState.contextLoading = false;
        syncShareModalControls();
      });
  }

  function applySelectedBookQuote(hlId) {
    const hl = shareState.bookHighlights.find(h => h.id === hlId) || shareState.bookHighlights[0] || null;
    shareState.selectedQuoteId = hl ? hl.id : "";
    if (!shareState.data) return;
    if (hl) {
      shareState.data.id = hl.id || "";
      shareState.data.quote = (hl.quote || "").trim();
      shareState.data.note = (hl.note || "").trim();
      shareState.data.page_number = hl.page_number || null;
      shareState.data.chapter = (hl.chapter || "").trim();
      shareState.data.color = hl.color || "yellow";
      if (shareState.includeQuote) {
        fetchShareContextForQuote(hl.id);
      }
    } else {
      shareState.data.id = "";
      shareState.data.quote = "";
      shareState.data.note = "";
      shareState.data.page_number = null;
      shareState.data.chapter = "";
      shareState.contextData = null;
      shareState.contextLoading = false;
    }
  }

  function populateBookQuotePicker() {
    const sel = $("#share-quote-picker");
    if (!sel) return;
    sel.innerHTML = shareState.bookHighlights.map((h, i) => {
      const qShort = (h.quote || "").trim().replace(/\s+/g, " ");
      const clip = qShort.length > 74 ? qShort.slice(0, 73) + "…" : qShort;
      const prefix = [h.is_favorite ? "★" : "", h.page_number ? `Pág. ${h.page_number}` : ""].filter(Boolean).join(" ");
      const label = prefix ? `${prefix} · «${clip}»` : `«${clip}»`;
      return `<option value="${esc(h.id)}" ${h.id === shareState.selectedQuoteId || (i === 0 && !shareState.selectedQuoteId) ? "selected" : ""}>${esc(label)}</option>`;
    }).join("");
  }

  function syncShareModalControls() {
    const d = shareState.data;
    if (!d) return;

    const titleEl = $("#share-modal-title");
    if (titleEl) {
      titleEl.textContent = shareState.mode === "book" ? "Compartir reseña" : "Compartir cita";
    }

    $$("#share-style-seg .share-seg-btn").forEach(b => {
      const act = b.dataset.style === shareState.style;
      b.classList.toggle("active", act);
      b.setAttribute("aria-pressed", act ? "true" : "false");
    });
    $$("#share-theme-seg .share-seg-btn").forEach(b => {
      const act = b.dataset.theme === shareState.theme;
      b.classList.toggle("active", act);
      b.setAttribute("aria-pressed", act ? "true" : "false");
    });
    $$("#share-format-seg .share-seg-btn").forEach(b => {
      const act = b.dataset.format === shareState.format;
      b.classList.toggle("active", act);
      b.setAttribute("aria-pressed", act ? "true" : "false");
    });
    $$("#share-accent-swatches .share-swatch").forEach(b => {
      b.classList.toggle("active", b.dataset.color === shareState.color);
    });

    const hasAnyQuote = shareState.mode === "book"
      ? shareState.bookHighlights.length > 0
      : !!(d.quote || "").trim();
    const quoteActive = hasAnyQuote && shareState.includeQuote;
    const hasCover = !!ctx.buildCoverSrc(d.cover_path, d.book_id);
    const hasNote = quoteActive && !!(d.note || "").trim();
    const hasSavedReview = !!(d.my_review || "").trim();
    const canToggleReview = hasSavedReview || shareState.mode === "book";
    const hasRating = d.rating != null && Number(d.rating) > 0;
    const hasPage = quoteActive && !!(d.page_number || d.chapter);
    const hasCtx = quoteActive && shareHasValidContext();

    const setCheck = (id, wrapId, checked, enabled, hintId, hintText) => {
      const inp = $(id);
      const wrap = $(wrapId);
      if (inp) {
        inp.checked = enabled && checked;
        inp.disabled = !enabled;
      }
      if (wrap) wrap.classList.toggle("is-disabled", !enabled);
      if (hintId) {
        const hEl = $(hintId);
        if (hEl) hEl.textContent = hintText || "";
      }
    };

    const quoteHint = hasAnyQuote
      ? (shareState.mode === "book" ? `(${shareState.bookHighlights.length})` : "")
      : "(sin citas)";
    setCheck("#share-opt-quote", "#share-opt-quote-wrap", shareState.includeQuote, hasAnyQuote, "#share-opt-quote-hint", quoteHint);
    setCheck("#share-opt-review", "#share-opt-review-wrap", shareState.includeReview, canToggleReview, "#share-opt-review-hint", hasSavedReview ? "" : (shareState.mode === "book" ? "(escribir)" : "(sin reseña)"));
    setCheck("#share-opt-note", "#share-opt-note-wrap", shareState.includeNote, hasNote, "#share-opt-note-hint", quoteActive ? (hasNote ? "" : "(sin apunte)") : "");
    setCheck("#share-opt-cover", "#share-opt-cover-wrap", shareState.includeCover, hasCover);
    setCheck("#share-opt-rating", "#share-opt-rating-wrap", shareState.includeRating, hasRating, "#share-opt-rating-hint", hasRating ? `(${d.rating})` : "(sin nota)");
    setCheck("#share-opt-page", "#share-opt-page-wrap", shareState.includePage, hasPage);

    // Hide note/page toggles cleanly if not relevant in book-review-only view
    $("#share-opt-note-wrap")?.classList.toggle("hidden", shareState.mode === "book" && !quoteActive);
    $("#share-opt-page-wrap")?.classList.toggle("hidden", shareState.mode === "book" && !quoteActive);

    // Quote picker visible in Book mode whenever "Cita" is checked and there are highlights
    const pickerWrap = $("#share-quote-picker-wrap");
    if (pickerWrap) {
      pickerWrap.classList.toggle("hidden", !(shareState.mode === "book" && quoteActive && shareState.bookHighlights.length > 0));
    }

    // Context checkbox is only relevant in Subrayado (bookpage) style when a quote is active
    const ctxWrap = $("#share-opt-context-wrap");
    if (ctxWrap) {
      ctxWrap.classList.toggle("hidden", !(shareState.style === "bookpage" && quoteActive));
    }
    const ctxHint = shareState.contextLoading
      ? "(cargando…)"
      : (hasCtx ? "" : "(sin EPUB)");
    setCheck("#share-opt-context", "#share-opt-context-wrap", shareState.includeContext, hasCtx, "#share-opt-context-hint", ctxHint);

    const brandInp = $("#share-opt-brand");
    if (brandInp) brandInp.checked = shareState.includeBrand;

    const revEditor = $("#share-review-editor");
    if (revEditor) {
      revEditor.classList.toggle("hidden", !(canToggleReview && shareState.includeReview));
    }

    const statusEl = $("#share-preview-status");
    if (statusEl) {
      if (shareState.style === "bookpage" && quoteActive && shareState.contextLoading) {
        statusEl.textContent = "Cargando pasaje del libro…";
      } else if (shareState.style === "bookpage" && quoteActive && hasCtx && shareState.includeContext) {
        statusEl.textContent = "Con contexto real del libro";
      } else {
        statusEl.textContent = "Lista para compartir";
      }
    }
  }

  function loadShareCover(data, seq) {
    if (!ctx.buildCoverSrc(data.cover_path, data.book_id)) return;
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.referrerPolicy = "no-referrer";
    img.onload = () => {
      if (shareState.reqSeq !== seq) return;
      shareState.coverImg = img;
      renderShareCanvas();
    };
    img.src = ctx.buildCoverSrc(data.cover_path, data.book_id);
  }

  function openShareQuoteModal(rawInfo) {
    const modal = $("#share-quote-modal");
    if (!modal || !rawInfo) return;

    const seq = ++shareState.reqSeq;
    shareState.ctxSeq++;
    const books = ctx.getBooks() || [];
    const book = books.find(b => b.id === rawInfo.book_id) || null;

    const data = {
      id: rawInfo.id || "",
      book_id: rawInfo.book_id || book?.id || "",
      quote: (rawInfo.quote || "").trim(),
      note: (rawInfo.note || "").trim(),
      book_title: book?.title || rawInfo.book_title || "Nivola",
      book_author: book?.author || rawInfo.book_author || "",
      page_number: rawInfo.page_number || null,
      chapter: (rawInfo.chapter || "").trim(),
      color: rawInfo.color || "yellow",
      cover_path: (book && !book.cover_missing && book.cover_path) ? book.cover_path : (rawInfo.cover_path || ""),
      cover_missing: !!(book && book.cover_missing),
      my_review: (book?.my_review || "").trim(),
      rating: book?.decimal_rating || book?.my_rating || null,
    };

    const pageTheme = (document.documentElement.getAttribute("data-theme") || "ink");
    shareState.open = true;
    shareState.mode = "quote";
    shareState.data = data;
    shareState.bookHighlights = [];
    shareState.selectedQuoteId = data.id;
    shareState.coverImg = null;
    shareState.contextData = null;
    shareState.contextLoading = false;
    shareState.theme = (pageTheme === "paper" || pageTheme === "light") ? "paper" : "ink";
    shareState.color = ["yellow", "green", "blue", "red"].includes(data.color) ? data.color : "accent";
    shareState.includeQuote = true;
    shareState.includeCover = !!ctx.buildCoverSrc(data.cover_path, data.book_id);
    shareState.includeContext = true;
    shareState.includeNote = !!data.note;
    shareState.includeReview = false; // In quote mode, review is opt-in
    shareState.reviewText = data.my_review;
    shareState.includeRating = !!(data.rating && Number(data.rating) > 0);
    shareState.includePage = !!(data.page_number || data.chapter);

    const revTextarea = $("#share-review-text");
    if (revTextarea) revTextarea.value = shareState.reviewText;

    const subEl = $("#share-quote-sub");
    if (subEl) subEl.textContent = [data.book_title, data.book_author].filter(Boolean).join(" — ");

    const nativeBtn = $("#btn-share-native");
    if (nativeBtn) nativeBtn.classList.toggle("hidden", typeof navigator.share !== "function");

    modal.classList.remove("hidden");
    modal.setAttribute("aria-hidden", "false");
    syncShareModalControls();
    renderShareCanvas();

    loadShareCover(data, seq);
    if (data.id) fetchShareContextForQuote(data.id);
  }

  function openShareBookModal(book) {
    const modal = $("#share-quote-modal");
    if (!modal || !book) return;

    const seq = ++shareState.reqSeq;
    shareState.ctxSeq++;
    const hls = Array.isArray(book.highlights)
      ? [...book.highlights].filter(h => (h.quote || "").trim()).sort((a, b) => (b.is_favorite ? 1 : 0) - (a.is_favorite ? 1 : 0))
      : [];
    const firstHl = hls[0] || null;

    const data = {
      id: firstHl?.id || "",
      book_id: book.id || "",
      quote: (firstHl?.quote || "").trim(),
      note: (firstHl?.note || "").trim(),
      book_title: book.title || "Nivola",
      book_author: book.author || "",
      page_number: firstHl?.page_number || null,
      chapter: (firstHl?.chapter || "").trim(),
      color: firstHl?.color || "accent",
      cover_path: (!book.cover_missing && book.cover_path) ? book.cover_path : "",
      cover_missing: !!book.cover_missing,
      my_review: (book.my_review || "").trim(),
      rating: book.decimal_rating || book.my_rating || null,
    };

    const pageTheme = (document.documentElement.getAttribute("data-theme") || "ink");
    shareState.open = true;
    shareState.mode = "book";
    shareState.data = data;
    shareState.bookHighlights = hls;
    shareState.selectedQuoteId = firstHl?.id || "";
    shareState.coverImg = null;
    shareState.contextData = null;
    shareState.contextLoading = false;
    shareState.theme = (pageTheme === "paper" || pageTheme === "light") ? "paper" : "ink";
    shareState.color = "accent";
    shareState.includeReview = true;  // In book mode, review is checked by default!
    shareState.includeQuote = false;  // In book mode, quote is opt-in!
    shareState.includeCover = !!ctx.buildCoverSrc(data.cover_path, data.book_id);
    shareState.includeContext = true;
    shareState.includeNote = !!(firstHl && (firstHl.note || "").trim());
    shareState.reviewText = data.my_review;
    shareState.includeRating = !!(data.rating && Number(data.rating) > 0);
    shareState.includePage = !!(firstHl && (firstHl.page_number || firstHl.chapter));

    populateBookQuotePicker();

    const revTextarea = $("#share-review-text");
    if (revTextarea) revTextarea.value = shareState.reviewText;

    const subEl = $("#share-quote-sub");
    if (subEl) subEl.textContent = [data.book_title, data.book_author].filter(Boolean).join(" — ");

    const nativeBtn = $("#btn-share-native");
    if (nativeBtn) nativeBtn.classList.toggle("hidden", typeof navigator.share !== "function");

    modal.classList.remove("hidden");
    modal.setAttribute("aria-hidden", "false");
    syncShareModalControls();
    renderShareCanvas();

    loadShareCover(data, seq);
  }

  function closeShareQuoteModal() {
    const modal = $("#share-quote-modal");
    if (!modal) return;
    shareState.open = false;
    shareState.ctxSeq++;
    shareRenderSeq++;
    modal.classList.add("hidden");
    modal.setAttribute("aria-hidden", "true");
  }

  function bindShareQuoteModal() {
    $("#share-quote-backdrop")?.addEventListener("click", closeShareQuoteModal);
    $("#share-quote-close")?.addEventListener("click", closeShareQuoteModal);

    $$("#share-style-seg .share-seg-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        shareState.style = btn.dataset.style || "editorial";
        syncShareModalControls();
        renderShareCanvas();
      });
    });

    $$("#share-theme-seg .share-seg-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        shareState.theme = btn.dataset.theme || "ink";
        syncShareModalControls();
        renderShareCanvas();
      });
    });

    $$("#share-format-seg .share-seg-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        shareState.format = btn.dataset.format || "portrait";
        syncShareModalControls();
        renderShareCanvas();
      });
    });

    $$("#share-accent-swatches .share-swatch").forEach(btn => {
      btn.addEventListener("click", () => {
        shareState.color = btn.dataset.color || "accent";
        syncShareModalControls();
        renderShareCanvas();
      });
    });

    $("#share-opt-quote")?.addEventListener("change", e => {
      shareState.includeQuote = !!e.target.checked;
      if (shareState.mode === "book" && shareState.includeQuote && shareState.bookHighlights.length) {
        applySelectedBookQuote(shareState.selectedQuoteId || shareState.bookHighlights[0].id);
        shareState.includeNote = !!(shareState.data?.note || "").trim();
        shareState.includePage = !!(shareState.data?.page_number || shareState.data?.chapter);
      }
      syncShareModalControls();
      renderShareCanvas();
    });

    $("#share-quote-picker")?.addEventListener("change", e => {
      applySelectedBookQuote(e.target.value);
      shareState.includeNote = !!(shareState.data?.note || "").trim();
      shareState.includePage = !!(shareState.data?.page_number || shareState.data?.chapter);
      syncShareModalControls();
      renderShareCanvas();
    });

    $("#share-opt-cover")?.addEventListener("change", e => {
      shareState.includeCover = !!e.target.checked;
      renderShareCanvas();
    });
    $("#share-opt-context")?.addEventListener("change", e => {
      shareState.includeContext = !!e.target.checked;
      syncShareModalControls();
      renderShareCanvas();
    });
    $("#share-opt-note")?.addEventListener("change", e => {
      shareState.includeNote = !!e.target.checked;
      renderShareCanvas();
    });
    $("#share-opt-review")?.addEventListener("change", e => {
      shareState.includeReview = !!e.target.checked;
      syncShareModalControls();
      renderShareCanvas();
    });
    $("#share-opt-rating")?.addEventListener("change", e => {
      shareState.includeRating = !!e.target.checked;
      renderShareCanvas();
    });
    $("#share-opt-page")?.addEventListener("change", e => {
      shareState.includePage = !!e.target.checked;
      renderShareCanvas();
    });
    $("#share-opt-brand")?.addEventListener("change", e => {
      shareState.includeBrand = !!e.target.checked;
      renderShareCanvas();
    });

    let revTimer = null;
    $("#share-review-text")?.addEventListener("input", e => {
      shareState.reviewText = e.target.value || "";
      clearTimeout(revTimer);
      revTimer = setTimeout(() => renderShareCanvas(), 90);
    });

    $("#btn-share-download")?.addEventListener("click", async () => {
      const canvas = $("#share-preview-canvas");
      if (!canvas) return;
      const a = document.createElement("a");
      a.download = shareFilename();
      a.href = canvas.toDataURL("image/png");
      a.click();
      ctx.showToast("Imagen PNG descargada");
    });

    $("#btn-share-copy-img")?.addEventListener("click", () => {
      copyShareImageToClipboard(false);
    });

    $("#btn-share-native")?.addEventListener("click", async () => {
      if (typeof navigator.share !== "function") return;
      const caption = buildShareCaption();
      const title = shareState.data?.book_title || "Cita de Nivola";
      try {
        const blob = await shareCanvasToBlob();
        if (blob) {
          const file = new File([blob], shareFilename(), { type: "image/png" });
          if (navigator.canShare && navigator.canShare({ files: [file] })) {
            await navigator.share({ files: [file], title, text: caption });
            return;
          }
        }
        await navigator.share({ title, text: caption });
      } catch (err) {
        if (err && err.name !== "AbortError") {
          ctx.showToast("No se pudo abrir el menú de compartir");
        }
      }
    });

    $$(".share-social-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        const net = btn.dataset.net;
        if (net === "copy-text") {
          const text = buildShareCaption();
          try {
            await navigator.clipboard.writeText(text);
            ctx.showToast("Texto de la cita copiado al portapapeles");
          } catch (_) {
            ctx.showToast("No se pudo copiar el texto");
          }
          return;
        }

        const isShort = net === "x" || net === "bluesky";
        const caption = buildShareCaption(isShort ? 275 : 0);
        const enc = encodeURIComponent(caption);
        const urls = {
          x: `https://twitter.com/intent/tweet?text=${enc}`,
          bluesky: `https://bsky.app/intent/compose?text=${enc}`,
          threads: `https://www.threads.net/intent/post?text=${enc}`,
          whatsapp: `https://wa.me/?text=${enc}`,
          telegram: `https://t.me/share/url?url=${encodeURIComponent(" ")}&text=${enc}`,
        };
        const names = { x: "X", bluesky: "Bluesky", threads: "Threads", whatsapp: "WhatsApp", telegram: "Telegram" };
        const targetUrl = urls[net];
        if (!targetUrl) return;

        const copied = await copyShareImageToClipboard(true);
        window.open(targetUrl, "_blank", "noopener");
        ctx.showToast(
          copied
            ? `Abriendo ${names[net]} · Imagen copiada al portapapeles (Ctrl+V para pegarla)`
            : `Abriendo ${names[net]} · Descarga el PNG para adjuntarlo`
        );
      });
    });
  }

  function bindHighlightActions(containerEl, onUpdated) {
    if (!containerEl) return;

    function findPanelForBtn(btn, kind, hlId) {
      const card = btn.closest(".hl-card");
      if (card) {
        const direct = card.querySelector(`[data-hl-panel="${kind}"]`);
        if (direct) return direct;
      }
      return containerEl.querySelector(`[data-hl-panel="${kind}"][data-hl="${CSS.escape(hlId)}"]`);
    }

    containerEl.querySelectorAll(".btn-hl-fav").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", async () => {
        if (btn.disabled) return;
        const hlId = btn.dataset.hl;
        const nextFav = !btn.classList.contains("is-fav");
        btn.disabled = true;
        try {
          const r = await fetch(`/api/highlights/${encodeURIComponent(hlId)}/meta`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_favorite: nextFav }),
          });
          if (r.ok) {
            btn.classList.toggle("is-fav", nextFav);
            btn.innerHTML = `${nextFav ? ICONS.starFill : ICONS.star}<span>Favorita</span>`;
            ctx.showToast(nextFav ? "Cita marcada como favorita" : "Quitada de favoritas");
            if (onUpdated) onUpdated({ kind: "favorite", hlId, is_favorite: nextFav });
          } else {
            ctx.showToast("No se pudo actualizar la cita");
          }
        } catch (_) {
          ctx.showToast("Error de red al guardar la favorita");
        } finally {
          btn.disabled = false;
        }
      });
    });

    containerEl.querySelectorAll(".btn-hl-tag").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", () => {
        const hlId = btn.dataset.hl;
        const box = findPanelForBtn(btn, "taged", hlId);
        if (!box) return;
        if (!box.classList.contains("hidden")) {
          box.classList.add("hidden");
          return;
        }
        const initialTags = (btn.dataset.tags || "")
          .split(/[,;\s]+/)
          .map(t => t.trim().replace(/^#/, "").toLowerCase())
          .filter(Boolean);
        let working = Array.from(new Set(initialTags));
        const allKnown = ctx.getAnalytics()?.concept_tags || [];

        function renderSuggestions() {
          const sugEl = box.querySelector(".tag-ed-sug-wrap");
          const inp = box.querySelector(".tag-ed-input");
          if (!sugEl) return;
          const inpVal = (inp?.value || "").trim().replace(/^#/, "").toLowerCase();
          const suggestions = allKnown
            .filter(t => !working.includes(t) && (!inpVal || t.includes(inpVal)))
            .slice(0, 8);
          sugEl.innerHTML = suggestions.length ? `
            <div class="tag-ed-sug">
              <span class="muted text-xs">Existentes:</span>
              ${suggestions.map(t => `<button type="button" class="tag-ed-sug-btn" data-t="${esc(t)}">#${esc(t)}</button>`).join("")}
            </div>` : "";
          sugEl.querySelectorAll(".tag-ed-sug-btn").forEach(b => b.addEventListener("click", () => {
            if (!working.includes(b.dataset.t)) working.push(b.dataset.t);
            const curInp = box.querySelector(".tag-ed-input");
            if (curInp) curInp.value = "";
            renderChips();
            renderSuggestions();
            box.querySelector(".tag-ed-input")?.focus();
          }));
        }

        function renderChips() {
          const chipsWrap = box.querySelector(".tag-ed-chips-list");
          if (!chipsWrap) return;
          chipsWrap.innerHTML = working.map(t =>
            `<span class="tag-ed-chip">#${esc(t)}<button type="button" class="tag-ed-rm" data-t="${esc(t)}" aria-label="Quitar ${esc(t)}">×</button></span>`
          ).join("");
          chipsWrap.querySelectorAll(".tag-ed-rm").forEach(b => b.addEventListener("click", () => {
            working = working.filter(x => x !== b.dataset.t);
            renderChips();
            renderSuggestions();
            box.querySelector(".tag-ed-input")?.focus();
          }));
        }

        box.innerHTML = `
          <div class="tag-ed-chips">
            <span class="tag-ed-chips-list" style="display:contents"></span>
            <input type="text" class="tag-ed-input" value="" placeholder="Añadir etiqueta (Enter)…" aria-label="Añadir etiqueta" autocomplete="off" />
          </div>
          <div class="tag-ed-sug-wrap"></div>
          <div class="row-actions-end mt-8">
            <button type="button" class="btn-ghost btn-sm tag-ed-cancel">Cancelar</button>
            <button type="button" class="btn-primary btn-sm tag-ed-save">Guardar etiquetas</button>
          </div>
        `;
        renderChips();
        renderSuggestions();

        const inp = box.querySelector(".tag-ed-input");
        if (inp) {
          inp.focus();
          inp.addEventListener("input", renderSuggestions);
          inp.addEventListener("keydown", e => {
            if (e.key === "Enter" || e.key === ",") {
              e.preventDefault();
              const nv = inp.value.trim().replace(/^#/, "").toLowerCase();
              if (nv && !working.includes(nv)) working.push(nv);
              inp.value = "";
              renderChips();
              renderSuggestions();
            } else if (e.key === "Backspace" && !inp.value && working.length) {
              working.pop();
              renderChips();
              renderSuggestions();
            }
          });
        }
        box.querySelector(".tag-ed-cancel")?.addEventListener("click", () => box.classList.add("hidden"));
        const saveBtn = box.querySelector(".tag-ed-save");
        saveBtn?.addEventListener("click", async () => {
          if (saveBtn.disabled) return;
          const pending = (box.querySelector(".tag-ed-input")?.value || "").trim().replace(/^#/, "").toLowerCase();
          if (pending && !working.includes(pending)) working.push(pending);
          saveBtn.disabled = true;
          try {
            const r = await fetch(`/api/highlights/${encodeURIComponent(hlId)}/meta`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ tags: working }),
            });
            if (r.ok) {
              const j = await r.json();
              box.classList.add("hidden");
              ctx.showToast(`Etiquetas guardadas (${(j.tags || []).length})`);
              if (onUpdated) onUpdated({ kind: "tags", hlId, tags: j.tags || [] });
            } else {
              ctx.showToast("No se pudieron guardar las etiquetas");
            }
          } catch (_) {
            ctx.showToast("Error de red al guardar etiquetas");
          } finally {
            saveBtn.disabled = false;
          }
        });

        box.classList.remove("hidden");
      });
    });

    containerEl.querySelectorAll(".btn-hl-share").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", () => {
        try {
          const info = JSON.parse(decodeURIComponent(btn.dataset.share || ""));
          openShareQuoteModal(info);
        } catch (_) {
          ctx.showToast("No se pudo abrir el editor para compartir");
        }
      });
    });

    function formatQuotaText(quota) {
      if (!quota) return "";
      const rem = quota.remaining;
      const lim = quota.limit;
      if (rem != null && lim != null) {
        return `Cuota diaria Z-Library: ${rem} / ${lim} descargas restantes${quota.reset_at ? ` (reinicio: ${quota.reset_at})` : ""}`;
      }
      if (rem != null) {
        return `Cuota diaria Z-Library: ${rem} descargas restantes hoy`;
      }
      return "Cuota diaria de Z-Library no informada por la API";
    }

    async function runZLibrarySearch(panelEl, box, hlId, radius, bookId, customQuery) {
      panelEl.classList.remove("hidden");
      panelEl.innerHTML = `<div class="muted text-xs">Buscando ediciones EPUB en Z-Library y comprobando cuota diaria…</div>`;
      try {
        const res = await fetch(`/api/books/${encodeURIComponent(bookId)}/zlibrary/search`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(customQuery ? { query: customQuery } : {}),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) {
          panelEl.innerHTML = `<div class="ctx-zlib-err">${esc(data.error || "No se pudo buscar en Z-Library.")}</div>`;
          return;
        }

        const quota = data.quota || {};
        const exhausted = quota.remaining != null && quota.remaining <= 0;
        const results = data.results || [];
        const quotaCls = exhausted ? "ctx-zlib-quota is-empty" : "ctx-zlib-quota";

        const itemsHtml = results.length
          ? results.map((item, idx) => {
              const metaParts = [
                item.extension ? item.extension.toUpperCase() : "EPUB",
                item.language || "",
                item.year || "",
                item.filesize_str || "",
                item.publisher || "",
              ].filter(Boolean);
              return `
                <div class="ctx-zlib-item" data-idx="${idx}">
                  <div class="ctx-zlib-item-info">
                    <div class="ctx-zlib-item-title">${esc(item.title || "Sin título")}</div>
                    <div class="ctx-zlib-item-meta">${esc(item.author || "Autor desconocido")}${metaParts.length ? ` · ${esc(metaParts.join(" · "))}` : ""}</div>
                  </div>
                  <button type="button" class="hl-act-btn btn-zlib-pick" data-idx="${idx}" ${exhausted ? "disabled" : ""}>
                    ${ICONS.download}<span>Descargar</span>
                  </button>
                </div>
              `;
            }).join("")
          : `<div class="muted text-xs">No se encontraron ediciones EPUB para «${esc(data.query || "")}». Prueba ajustando la búsqueda (por ejemplo, título original o autor).</div>`;

        panelEl.innerHTML = `
          <div class="ctx-zlib-top">
            <span class="${quotaCls}">${esc(formatQuotaText(quota))}</span>
          </div>
          <form class="ctx-zlib-search-form">
            <input type="text" class="ctx-zlib-input" value="${esc(data.query || "")}" placeholder="Buscar por título, autor o ISBN…" aria-label="Búsqueda en Z-Library" />
            <button type="submit" class="hl-act-btn">Buscar</button>
          </form>
          <div class="ctx-zlib-confirm hidden"></div>
          <div class="ctx-zlib-list">${itemsHtml}</div>
        `;

        const form = panelEl.querySelector(".ctx-zlib-search-form");
        form?.addEventListener("submit", (ev) => {
          ev.preventDefault();
          const qVal = (panelEl.querySelector(".ctx-zlib-input")?.value || "").trim();
          if (!qVal) return;
          runZLibrarySearch(panelEl, box, hlId, radius, bookId, qVal);
        });

        const confirmBox = panelEl.querySelector(".ctx-zlib-confirm");
        panelEl.querySelectorAll(".btn-zlib-pick").forEach(pickBtn => {
          pickBtn.addEventListener("click", () => {
            const item = results[Number(pickBtn.dataset.idx)];
            if (!item || !confirmBox) return;
            const rem = quota.remaining;
            const lim = quota.limit;
            const afterText = (rem != null && lim != null)
              ? `Te quedarán <strong>${Math.max(0, rem - 1)} de ${lim}</strong> descargas hoy.`
              : (rem != null ? `Te quedarán <strong>${Math.max(0, rem - 1)}</strong> descargas hoy.` : "Consumirá 1 descarga de tu límite diario.");
            const spec = [item.language, item.year, item.filesize_str].filter(Boolean).join(" · ");

            confirmBox.classList.remove("hidden");
            confirmBox.innerHTML = `
              <div class="ctx-zlib-confirm-text">
                <strong>¿Gastar 1 descarga diaria de Z-Library?</strong>
                <div>«${esc(item.title)}»${spec ? ` (${esc(spec)})` : ""}. ${afterText}</div>
              </div>
              <div class="ctx-zlib-confirm-actions">
                <button type="button" class="ctx-zlib-btn-confirm">Confirmar y descargar (-1 diaria)</button>
                <button type="button" class="hl-act-btn ctx-zlib-btn-cancel">Cancelar</button>
              </div>
            `;

            confirmBox.querySelector(".ctx-zlib-btn-cancel")?.addEventListener("click", () => {
              confirmBox.classList.add("hidden");
              confirmBox.innerHTML = "";
            });

            confirmBox.querySelector(".ctx-zlib-btn-confirm")?.addEventListener("click", async () => {
              panelEl.querySelectorAll("button, input").forEach(el => { el.disabled = true; });
              confirmBox.innerHTML = `<div class="muted text-xs">Descargando EPUB desde Z-Library y actualizando el contexto del pasaje…</div>`;
              try {
                const dlRes = await fetch(`/api/books/${encodeURIComponent(bookId)}/zlibrary/download`, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    zl_id: item.id,
                    zl_hash: item.hash,
                    title: item.title,
                    author: item.author,
                    confirmed: true,
                    highlight_id: hlId,
                    radius,
                  }),
                });
                const dlData = await dlRes.json();
                if (!dlRes.ok || !dlData.ok) {
                  panelEl.querySelectorAll("button, input").forEach(el => { el.disabled = false; });
                  confirmBox.innerHTML = `<div class="ctx-zlib-err">${esc(dlData.error || "No se pudo descargar el EPUB.")}</div>`;
                  return;
                }
                const qa = dlData.quota_after;
                const qSuffix = (qa && qa.remaining != null && qa.limit != null) ? ` (${qa.remaining}/${qa.limit} descargas hoy)` : "";
                ctx.showToast(`EPUB descargado: ${dlData.filename}${qSuffix}`);
                if (dlData.context) {
                  renderContextPayload(box, hlId, radius, dlData.context);
                } else {
                  fetchAndRenderContext(box, hlId, radius);
                }
              } catch (_) {
                panelEl.querySelectorAll("button, input").forEach(el => { el.disabled = false; });
                confirmBox.innerHTML = `<div class="ctx-zlib-err">Error de red al descargar el EPUB desde Z-Library.</div>`;
              }
            });
          });
        });
      } catch (_) {
        panelEl.innerHTML = `<div class="ctx-zlib-err">Error de red al consultar Z-Library.</div>`;
      }
    }

    function renderContextPayload(box, hlId, radius, data) {
      const nextRadius = radius < 5 ? 5 : (radius < 9 ? 9 : 12);
      const canExpand = data.found && data.can_expand && radius < 12;

      let headerTitle = "Contexto en el libro";
      if (data.found) {
        const approxTag = data.approximate ? "aprox. " : "";
        headerTitle = `Contexto (${data.source_file || "EPUB"}, ${approxTag}${data.position_pct}%)`;
      } else if (data.neighbors && (data.neighbors.prev || data.neighbors.next)) {
        headerTitle = "Citas vecinas en el libro";
      }

      let bodyHtml = "";
      if (data.found) {
        if (data.note) {
          bodyHtml += `<div class="ctx-notice">${esc(data.note)}</div>`;
        }
        if (data.can_retry_zlibrary && ctx.canWrite()) {
          bodyHtml += `
            <div class="ctx-zlib-cta">
              <button type="button" class="hl-act-btn btn-ctx-zlib-search">
                ${ICONS.download}<span>Probar otra edición en Z-Library</span>
              </button>
              <span class="ctx-zlib-hint">Si esta traducción/edición no coincide con la tuya, puedes buscar otra.</span>
            </div>
            <div class="ctx-zlib-panel hidden"></div>
          `;
        }
        const beforeHtml = (data.before || []).map(p => `<p class="ctx-para ctx-surrounding">${esc(p)}</p>`).join("");
        const matchedHtml = (data.matched || []).map(m => {
          const hlPart = m.highlight ? `<mark class="ctx-mark">${esc(m.highlight)}</mark>` : "";
          return `<p class="ctx-para ctx-matched">${esc(m.before || "")}${hlPart}${esc(m.after || "")}</p>`;
        }).join("");
        const afterHtml = (data.after || []).map(p => `<p class="ctx-para ctx-surrounding">${esc(p)}</p>`).join("");
        bodyHtml += `<div class="ctx-prose">${beforeHtml}${matchedHtml}${afterHtml}</div>`;
      } else {
        const prev = data.neighbors?.prev;
        const next = data.neighbors?.next;
        const safeSrcUrl = safeHttpUrl(data.source_url);
        if (!(prev || next) || safeSrcUrl) {
          bodyHtml += `<div class="ctx-notice">${esc(data.message || "No hay texto completo local para este libro.")}${safeSrcUrl ? ` <a class="hl-book-link" target="_blank" rel="noopener noreferrer" href="${esc(safeSrcUrl)}">Abrir en Play Libros ↗</a>` : ""}</div>`;
        }
        if (data.zlibrary_configured && (data.can_download_zlibrary || data.can_retry_zlibrary) && ctx.canWrite()) {
          const btnLabel = data.can_download_zlibrary ? "Buscar EPUB en Z-Library" : "Probar otra edición en Z-Library";
          bodyHtml += `
            <div class="ctx-zlib-cta">
              <button type="button" class="hl-act-btn btn-ctx-zlib-search">
                ${ICONS.download}<span>${btnLabel}</span>
              </button>
            </div>
            <div class="ctx-zlib-panel hidden"></div>
          `;
        }
        if (prev || next) {
          bodyHtml += `<div class="ctx-neighbors">`;
          if (prev) {
            const pMeta = [prev.chapter, prev.page_number ? `Pág. ${prev.page_number}` : "", prev.book_progress != null ? `${Math.round(prev.book_progress * 100)} %` : ""].filter(Boolean).join(", ");
            bodyHtml += `<div class="ctx-nb-item"><span class="ctx-nb-lbl">Cita anterior${pMeta ? ` (${esc(pMeta)})` : ""}</span><div class="ctx-nb-quote">«${esc(prev.quote)}»</div></div>`;
          }
          if (next) {
            const nMeta = [next.chapter, next.page_number ? `Pág. ${next.page_number}` : "", next.book_progress != null ? `${Math.round(next.book_progress * 100)} %` : ""].filter(Boolean).join(", ");
            bodyHtml += `<div class="ctx-nb-item"><span class="ctx-nb-lbl">Cita siguiente${nMeta ? ` (${esc(nMeta)})` : ""}</span><div class="ctx-nb-quote">«${esc(next.quote)}»</div></div>`;
          }
          bodyHtml += `</div>`;
        }
      }

      box.innerHTML = `
        <div class="ctx-head">
          <span class="ctx-title">${esc(headerTitle)}</span>
          <div class="ctx-head-actions">
            ${canExpand ? `<button type="button" class="hl-act-btn btn-ctx-more">Ampliar texto</button>` : ""}
            <button type="button" class="hl-act-btn btn-ctx-close" title="Cerrar contexto" aria-label="Cerrar contexto">${ICONS.close}</button>
          </div>
        </div>
        ${bodyHtml}
      `;

      box.querySelector(".btn-ctx-more")?.addEventListener("click", () => {
        fetchAndRenderContext(box, hlId, nextRadius);
      });
      box.querySelector(".btn-ctx-close")?.addEventListener("click", () => {
        box.classList.add("hidden");
      });
      box.querySelector(".btn-ctx-zlib-search")?.addEventListener("click", () => {
        const panel = box.querySelector(".ctx-zlib-panel");
        if (!panel || !data.book_id) return;
        runZLibrarySearch(panel, box, hlId, radius, data.book_id, null);
      });
    }

    async function fetchAndRenderContext(box, hlId, radius) {
      box.innerHTML = `<div class="muted text-xs">Localizando pasaje en el libro…</div>`;
      try {
        const res = await fetch(`/api/highlights/${encodeURIComponent(hlId)}/context?radius=${radius}`);
        const data = await res.json();
        if (!res.ok) {
          box.innerHTML = `<div class="muted text-xs">${esc(data.error || "No se pudo cargar el contexto")}</div>`;
          return;
        }
        renderContextPayload(box, hlId, radius, data);
      } catch (_) {
        box.innerHTML = `<div class="muted text-xs">Error de red al buscar el contexto del pasaje</div>`;
      }
    }

    containerEl.querySelectorAll(".btn-hl-ctx").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", () => {
        const hlId = btn.dataset.hl;
        const box = findPanelForBtn(btn, "ctx", hlId);
        if (!box) return;
        if (!box.classList.contains("hidden")) {
          box.classList.add("hidden");
          return;
        }
        box.classList.remove("hidden");
        fetchAndRenderContext(box, hlId, 2);
      });
    });

    containerEl.querySelectorAll(".btn-hl-rel").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", async () => {
        const hlId = btn.dataset.hl;
        const box = findPanelForBtn(btn, "rel", hlId);
        if (!box) return;
        if (!box.classList.contains("hidden")) {
          box.classList.add("hidden");
          return;
        }
        box.classList.remove("hidden");
        box.innerHTML = `<div class="muted text-xs">Buscando ecos en otros libros…</div>`;
        try {
          const data = await (await fetch(`/api/highlights/${encodeURIComponent(hlId)}/related`)).json();
          const items = data.items || [];
          if (!items.length) {
            box.innerHTML = `<div class="muted text-xs">No se encontraron citas relacionadas en otros libros</div>`;
            return;
          }
          box.innerHTML = `
            <div class="rel-title">Citas relacionadas en otros libros</div>
            ${items.map(it => `
              <div class="rel-item">
                <div class="rel-quote">“${esc((it.quote || "").slice(0, 220))}${(it.quote || "").length > 220 ? "…" : ""}”</div>
                <div class="rel-meta">
                  <a class="hl-book-link" data-book="${esc(it.book_id)}">${esc(it.book_title)}</a>
                  <span>— ${esc(it.book_author)}</span>
                  ${it.page_number ? `<span>Pág. ${it.page_number}</span>` : ""}
                </div>
              </div>
            `).join("")}
          `;
          box.querySelectorAll(".hl-book-link").forEach(a => a.addEventListener("click", () => ctx.openBook(a.dataset.book)));
        } catch (_) {
          box.innerHTML = `<div class="muted text-xs">Error buscando citas relacionadas</div>`;
        }
      });
    });

    containerEl.querySelectorAll(".concept-tag").forEach(tagEl => {
      if (tagEl._b) return;
      tagEl._b = true;
      tagEl.addEventListener("click", () => {
        const tag = tagEl.dataset.tag;
        if (!tag) return;
        if (ctx.navigateToQuotesByTag) {
          ctx.navigateToQuotesByTag(tag);
        } else {
          const sel = $("#q-tag");
          if (sel) {
            sel.value = tag;
            sel.dispatchEvent(new Event("change"));
          }
        }
      });
    });
  }

  /* 6. BookDive. Separar siempre los pendientes de los descubrimientos. */
  const recState = {
    scope: null, request: 0, dismissed: new Set(), data: null, visible: 9, searchTimer: null,
    catalogLanguages: ["es", "en"],
  };
  const filterNames = {
    "pick-query": "q", "pick-genre": "genre", "pick-max-pages": "max_pages", "pick-fiction": "fiction",
    "pick-lang": "language", "pick-mood": "mood", "pick-min-rating": "min_rating",
    "pick-min-months": "min_months", "pick-sort": "sort", "pick-mode": "mode",
  };
  const fmt = n => Number(n).toLocaleString("es-ES", { useGrouping: "always" });

  function bindDiscoverControls() {
    $$(".recommend-tab").forEach(el => el.onclick = () => selectSource(el.dataset.source));
    $("#pick-filters-toggle").onclick = e => {
      const hidden = $("#pick-filters").classList.toggle("hidden");
      e.currentTarget.setAttribute("aria-expanded", String(!hidden));
    };
    $$("#pick-filters select, #pick-mode").forEach(el => el.onchange = () => fetchRecommendations());
    $("#pick-query").oninput = () => {
      clearTimeout(recState.searchTimer);
      recState.searchTimer = setTimeout(fetchRecommendations, 220);
    };
    $("#btn-pick-reset-filters").onclick = () => {
      clearRecommendations();
      fetchRecommendations();
    };
    $("#btn-pick-restore").onclick = () => {
      recState.dismissed.clear();
      fetchRecommendations();
    };
    $("#btn-pick-more").onclick = () => {
      recState.visible += 9;
      if (recState.visible > recState.data.items.length) fetchRecommendations(true);
      else renderPicks();
    };
    $("#btn-pick-roulette").onclick = () => {
      const data = recState.data;
      if (!data || data.items.length < 2) return;
      const i = 1 + Math.floor(Math.random() ** 1.65 * Math.min(data.items.length - 1, 16));
      data.items.unshift(data.items.splice(i, 1)[0]);
      renderPicks();
    };
    $("#suggestion-close").onclick = () => $("#book-suggestion").close();
    $("#book-suggestion").onclick = e => { if (e.target === e.currentTarget) e.target.close(); };
    $("#suggestion-body").addEventListener("click", recommendationAction);
    $("#pick-results").addEventListener("click", recommendationAction);
  }

  function clearRecommendations() {
    for (const id of Object.keys(filterNames)) {
      const field = $("#" + id);
      if (field.tagName === "SELECT") field.selectedIndex = 0;
      else field.value = "";
    }
  }

  function selectSource(scope) {
    if (scope === recState.scope) return;
    recState.scope = scope;
    clearRecommendations();
    renderDiscoverView();
  }

  function setOptions(id, values, placeholder, labels = {}) {
    const el = $("#" + id);
    const prev = el.value;
    el.replaceChildren(new Option(placeholder, ""), ...values.map(v => new Option(labels[v] || v, v)));
    if (values.includes(prev)) el.value = prev;
    el.classList.toggle("hidden", !values.length);
  }

  function renderDiscoverView() {
    const books = ctx.getBooks();
    const tbr = books.filter(b => b.shelf === "to-read");
    const read = books.filter(b => b.shelf === "read");
    if (!recState.scope) recState.scope = tbr.length ? "to-read" : "general";
    const general = recState.scope === "general";
    $$(".recommend-tab").forEach(el => el.setAttribute("aria-pressed", String(recState.scope === el.dataset.source)));
    $("#pick-tbr-count").textContent = fmt(tbr.length);
    $("#pick-min-months").classList.toggle("hidden", general || !tbr.some(b => b.date_added));
    $("#pick-query").placeholder = general ? "Buscar libros" : "Buscar pendientes";
    $("#pick-mode option[value=balanced]").textContent = !books.length ? "Selección inicial" : "Según tus gustos";
    $("#pick-mode option[value=rescue]").hidden = general || !tbr.some(b => b.date_added);
    $("#pick-mode option[value=favorites]").hidden = !read.some(b => (b.decimal_rating || b.my_rating) >= 4
      || b.custom_shelves?.some(s => /^(?:favorit[oa]s?|favourites?|favorites?)$/i.test(s)));
    $("#pick-mode option[value=change_pace]").hidden = !read.length;
    if ($("#pick-mode").selectedOptions[0]?.hidden) $("#pick-mode").value = "balanced";
    $$("#pick-sort option").forEach(opt => {
      opt.hidden = general && ["oldest", "favorites_dna", "recent_balance"].includes(opt.value);
    });
    const unique = arr => Array.from(new Set(arr.filter(Boolean))).sort((a, b) => a.localeCompare(b, "es"));
    setOptions("pick-genre", general ? ctx.getGenres() : unique(tbr.map(b => b.primary_genre)), "Cualquier temática");
    setOptions("pick-mood", general ? [] : unique(tbr.flatMap(b => b.hc_moods || [])), "Cualquier tono");
    languageOptions(general ? recState.catalogLanguages : unique(tbr.map(b => b.language)));
    if ($("#discover-mode").value === "foryou") fetchRecommendations();
    renderSeriesGrid();
  }

  function languageOptions(codes) {
    const labels = { es: "Español", en: "Inglés", ca: "Catalán", fr: "Francés", pt: "Portugués", it: "Italiano",
      de: "Alemán", ar: "Árabe", id: "Indonesio", ja: "Japonés", pl: "Polaco", fa: "Persa", no: "Noruego",
      sv: "Sueco", da: "Danés", fil: "Filipino", nl: "Neerlandés", vi: "Vietnamita", ru: "Ruso", ro: "Rumano",
      tr: "Turco", mul: "Varios idiomas" };
    setOptions("pick-lang", codes, "Idioma de la edición", labels);
  }

  async function fetchRecommendations(more = false) {
    clearTimeout(recState.searchTimer);
    const seq = ++recState.request;
    if (!more) recState.visible = 9;
    const params = new URLSearchParams({ scope: recState.scope, limit: String(Math.max(36, recState.visible)) });
    let count = 0;
    for (const [id, name] of Object.entries(filterNames)) {
      const field = $("#" + id);
      const value = field.value.trim();
      if (value && !field.classList.contains("hidden") && value !== "score" && value !== "balanced") {
        params.set(name, value);
        count++;
      }
    }
    if (recState.dismissed.size) params.set("exclude", [...recState.dismissed].join(","));
    $("#btn-pick-reset-filters").classList.toggle("hidden", !count);
    $("#btn-pick-restore").classList.toggle("hidden", !recState.dismissed.size);
    $("#btn-pick-roulette").disabled = true;
    $("#btn-pick-more").disabled = true;
    $("#pick-count").textContent = "";
    const target = $("#pick-results");
    target.setAttribute("aria-busy", "true");
    if (!more && recState.data?.scope !== recState.scope) target.innerHTML = "";
    const loading = setTimeout(() => {
      if (seq === recState.request) $("#pick-count").textContent = "Buscando lecturas…";
    }, 350);
    try {
      const res = await fetch(`/api/recommendations?${params}`);
      if (!res.ok) throw new Error();
      const data = await res.json();
      if (seq !== recState.request) return;
      recState.data = data;
      if (data.scope === "general" && data.languages) {
        recState.catalogLanguages = data.languages;
        languageOptions(data.languages);
      }
      $("#pick-catalog-count").textContent = fmt(data.catalog_total);
      if (data.genres?.length) setOptions("pick-genre", data.genres, "Cualquier temática");
      $("#pick-count").textContent = count && data.total_candidates ?
        `${fmt(data.total_candidates)} ${data.total_candidates === 1 ? "resultado" : "resultados"}` : "";
      renderPicks();
    } catch (_) {
      if (seq !== recState.request) return;
      $("#pick-count").textContent = "";
      $("#btn-pick-more").classList.add("hidden");
      target.innerHTML = '<div class="recommend-empty">No se pudieron cargar las recomendaciones. <button type="button" class="text-btn" data-action="retry">Reintentar</button></div>';
    } finally {
      clearTimeout(loading);
      if (seq === recState.request) {
        target.removeAttribute("aria-busy");
        $("#btn-pick-more").disabled = false;
      }
    }
  }

  function reasonFor(b) {
    const reasons = b.reasons || [];
    const key = { rescue: "vintage", quick_read: "pace", change_pace: "contrast", safe_bet: "author" }[$("#pick-mode").value];
    const reason = reasons.find(r => key && r.kind === key) || reasons.find(r => !/sin clasificar|ADN|Hardcover|\bTBR\b/i.test(r.text));
    if (reason) return reason.text;
    return b.date_added && !Number.isNaN(Date.parse(b.date_added + "T12:00:00")) ? "En tu lista desde " + new Intl.DateTimeFormat("es", {
      month: "long", year: "numeric",
    }).format(new Date(b.date_added + "T12:00:00")) + "." : "";
  }

  function facts(b) {
    return [b.graphic_novel ? "Novela gráfica" : b.primary_genre, b.pages ? `${fmt(b.pages)}\u00a0págs.` : "", b.original_pub_year || b.year_published,
      b.ext_rating ? "★\u00a0" + fmt(b.ext_rating) : ""].filter(Boolean).map(esc).join(" · ");
  }

  function pickButtons(b, primary) {
    const save = b.is_external && ctx.canWrite();
    const purpose = b.is_external ? "Ver detalles" : "Abrir ficha";
    if (!primary) return save ?
      `<button type="button" class="pick-save" data-action="save" aria-label="Añadir ${esc(b.title)} a pendientes" title="Añadir a mis pendientes">+</button>` : "";
    return `<div class="pick-actions">
      <button type="button" class="btn-primary btn-sm" data-action="${save ? "save" : "open"}">${save ? "+ A pendientes" : purpose}</button>
      <button type="button" class="btn-secondary btn-sm" data-action="similar">Similares</button>
      <button type="button" class="text-btn" data-action="dismiss" title="Ocultar durante esta sesión">Descartar</button>
    </div>`;
  }

  function pickRow(b, large = false) {
    const reason = reasonFor(b);
    return `<article class="pick-row${large ? " pick-lead" : ""}" data-id="${esc(b.id)}">
      <button type="button" class="pick-cover" data-action="open" aria-label="Ver ${esc(b.title)}">${ctx.buildCoverImgHtml(b, { lazy: !large })}</button>
      <div class="pick-info">
        <h2><button type="button" data-action="open">${esc(b.title)}</button></h2>
        <span class="pick-author">${esc(b.author)}</span>
        ${large && facts(b) ? `<div class="pick-info-line">${facts(b)}</div>` : ""}
        <p>${esc(reason || facts(b))}</p>
        ${large ? pickButtons(b, true) : ""}
      </div>
      ${large ? "" : pickButtons(b, false)}
    </article>`;
  }

  function renderPicks() {
    const data = recState.data;
    const list = data.items.slice(0, recState.visible);
    const grid = $("#pick-results");
    $("#btn-pick-roulette").disabled = list.length < 2;
    $("#btn-pick-more").classList.toggle("hidden", list.length >= Math.min(data.total_candidates, 200));
    if (!list.length) {
      const emptyQueue = data.scope === "to-read" && !data.total_tbr;
      const onlyDups = data.scope === "to-read" && data.excluded_duplicates === data.total_tbr;
      grid.innerHTML = `<div class="recommend-empty">
        <h2>${emptyQueue ? "Tu lista de pendientes está vacía" : onlyDups ? "Ya has leído estos títulos" : "No hay coincidencias"}</h2>
        ${emptyQueue || onlyDups ? '<button type="button" class="btn-secondary" data-action="general">Explorar el catálogo</button>' :
         '<button type="button" class="text-btn" data-action="clear">Ver todos los libros</button>'}
      </div>`;
      return;
    }
    grid.innerHTML = `<div class="pick-front">
      ${pickRow(list[0], true)}
      ${list.length > 1 ? `<div class="pick-alternatives">${list.slice(1, 3).map(b => pickRow(b)).join("")}</div>` : ""}
    </div>
    ${list.length > 3 ? `<div class="pick-list">${list.slice(3).map(b => pickRow(b)).join("")}</div>` : ""}`;
  }

  function suggestion(b) {
    const url = b.goodreads_id ? "https://www.goodreads.com/book/show/" + encodeURIComponent(b.goodreads_id) :
      "https://www.goodreads.com/search?q=" + encodeURIComponent(b.title + " " + b.author);
    $("#suggestion-title").textContent = b.title;
    $("#suggestion-body").innerHTML = `<div data-id="${esc(b.id)}">
      <div class="suggestion-detail">
        <div class="pick-cover">${ctx.buildCoverImgHtml(b)}</div>
        <div>
          <strong>${esc(b.author)}</strong>
          ${b.original_title && b.original_title !== b.title ? `<p><em>${esc(b.original_title)}</em></p>` : ""}
          ${b.series_name ? `<p>${esc(b.series_name)}${b.series_position ? " · " + esc(b.series_position) : ""}</p>` : ""}
          <p>${facts(b)}</p>
          <a class="text-btn" target="_blank" rel="noopener noreferrer" href="${esc(url)}">Ver en Goodreads ↗</a>
        </div>
      </div>
      <p>${esc(reasonFor(b))}</p>
      ${b.synopsis ? `<p>${esc(b.synopsis)}</p>` : ""}
      <div class="pick-actions">
        ${ctx.canWrite() ? '<button type="button" class="btn-primary btn-sm" data-action="save">+ A pendientes</button>' : ""}
        <button type="button" class="btn-secondary btn-sm" data-action="similar">Similares</button>
        <button type="button" class="text-btn" data-action="map">Ver mapa</button>
        <button type="button" class="text-btn" data-action="dismiss">Descartar</button>
      </div>
    </div>`;
    $("#book-suggestion").showModal();
  }

  function recommendationAction(e) {
    const button = e.target.closest("[data-action]");
    if (!button) return;
    const action = button.dataset.action;
    if (action === "general") return selectSource("general");
    if (action === "retry") return fetchRecommendations();
    if (action === "clear") {
      clearRecommendations();
      recState.dismissed.clear();
      return fetchRecommendations();
    }
    const b = recState.data?.items.find(b => b.id === button.closest("[data-id]")?.dataset.id);
    if (!b) return;
    if ($("#book-suggestion").open) $("#book-suggestion").close();
    if (action === "open") return b.is_external ? suggestion(b) : ctx.openBook(b.id);
    if (action === "save") return window.BookDive.addCatalogBookToTbr(b.id, button);
    if (action === "map") return window.BookDive.openNeighbors(b.id);
    if (action === "similar") return window.BookDive.addSeedAndOpen(b);
    if (action === "dismiss") {
      recState.dismissed.add(b.id);
      fetchRecommendations();
    }
  }


  function renderSeriesGrid() {
    const grid = $("#series-grid");
    if (!grid) return;
    const series = ctx.getAnalytics().series || [];
    $("#series-heading").classList.toggle("hidden", !series.length);
    grid.classList.toggle("hidden", !series.length);
    $("#series-count").textContent = fmt(series.length);

    grid.innerHTML = series.map(s => {
      const trendPts = s.books.filter(b => b.decimal_rating).map(b => `#${b.num}: ${b.decimal_rating}`).join(" → ");
      return `
        <div class="series-card">
          <div class="series-head">
            <div>
              <h3 class="series-title">${esc(s.name)}</h3>
              <div class="muted text-xs">${esc(s.author)}</div>
            </div>
            <div class="text-right">
              <div class="mono text-sm fw-500">${s.read}/${s.total} leídos</div>
              <div class="muted mono text-xs">${s.avg_rating ? `Media ${s.avg_rating}` : "Sin puntuar"}${s.in_library != null && s.in_library < s.total ? ` · ${s.in_library} en tu biblioteca` : ""}</div>
            </div>
          </div>
          <div class="series-progress-track"><div class="series-progress-fill" style="width:${s.pct}%"></div></div>
          ${trendPts ? `<div class="series-trend muted">${esc(trendPts)}</div>` : ""}
          <div class="series-books">
            ${s.books.map(b => `
              <button type="button" class="series-chip ${b.shelf === "read" ? "is-read" : ""}" data-book="${esc(b.id)}" title="${esc(b.title)}">
                <span class="s-num">#${b.num}</span>
                <span class="s-name">${esc(b.title.replace(/\s*\([^)]*\)\s*$/, ""))}</span>
                ${b.decimal_rating ? `<span class="s-rat">${b.decimal_rating}</span>` : `<span class="s-rat muted">${b.shelf === "read" ? ICONS.check : "—"}</span>`}
              </button>
            `).join("")}
          </div>
          ${s.next_unread
            ? `<div class="series-next">Siguiente pendiente: <a class="hl-book-link" data-book="${esc(s.next_unread.id)}">#${s.next_unread.num} ${esc(s.next_unread.title)}</a></div>`
            : (s.read < s.total && s.next_missing != null)
              ? `<div class="series-next">Siguiente: <span class="mono">#${s.next_missing}</span>${s.next_missing_title ? ` ${esc(s.next_missing_title)}` : ""} <span class="muted">(no está en tu biblioteca)</span></div>`
              : `<div class="series-next"><span class="series-complete">${ICONS.check}<span>Saga al día</span></span></div>`}
        </div>
      `;
    }).join("");

    grid.querySelectorAll("[data-book]").forEach(el => el.addEventListener("click", () => ctx.openBook(el.dataset.book)));
  }

  /* =========================================================================
     7. TEMPORAL ANALYTICS: MONTHLY COVER TIMELINE + PARALLEL GANTT
     ========================================================================= */
  function renderTemporalStats(analytics) {
    const T = themeTokens();
    if (analytics.monthly_timeline?.years?.length) renderMonthlyTimeline(analytics.monthly_timeline);
    renderGanttReads(analytics.gantt_reads || [], T);
  }

  function renderMonthlyTimeline(timeline) {
    const sel = $("#timeline-year-select");
    const wrap = $("#monthly-timeline");
    const statsEl = $("#timeline-stats-line");
    if (!sel || !wrap) return;

    const years = timeline.years || [];
    if (!years.length) {
      sel.innerHTML = "";
      if (statsEl) statsEl.textContent = "Sin libros con fecha de finalización registrada";
      wrap.innerHTML = `<div class="muted">Sin lecturas con fecha de finalización</div>`;
      return;
    }

    const MONTH_NAMES = [
      "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
      "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
    ];
    const MONTH_SHORT = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

    const prev = sel.value;
    sel.innerHTML = years.map(y => `<option value="${esc(y)}">${esc(y)}</option>`).join("");
    sel.value = years.includes(prev) ? prev : years[0];

    function formatShortDate(dateStr) {
      if (!dateStr || dateStr.length < 10) return "";
      const mIdx = parseInt(dateStr.slice(5, 7), 10) - 1;
      const day = parseInt(dateStr.slice(8, 10), 10);
      if (Number.isNaN(day) || mIdx < 0 || mIdx > 11) return dateStr;
      return `${day} ${MONTH_SHORT[mIdx]}`;
    }

    function draw(yr) {
      const info = timeline.by_year?.[yr];
      if (!info) return;

      if (statsEl) {
        const bLbl = info.total_books === 1 ? "libro" : "libros";
        const parts = [
          `${info.total_books} ${bLbl} en ${info.active_months} de 12 meses`,
        ];
        if (info.total_pages > 0) {
          parts.push(`${info.total_pages.toLocaleString("es-ES")} págs.`);
        }
        statsEl.textContent = parts.join(" · ");
      }

      const months = (info.months || []).filter(m => m.books_count);
      const maxPages = Math.max(0, ...months.map(m => m.pages || 0));
      const maxBooks = Math.max(1, ...months.map(m => m.books_count || 0));

      wrap.innerHTML = `
        <div class="mt-grid">
          ${months.map(m => {
            const mName = MONTH_NAMES[m.month - 1] || `Mes ${m.month}`;
            const ratio = maxPages > 0 ? (m.pages || 0) / maxPages : (m.books_count || 0) / maxBooks;
            const barPct = Math.max(6, Math.round(ratio * 100));
            const countLbl = m.books_count === 1 ? "1 libro" : `${m.books_count} libros`;
            const metaBits = [`<span class="mt-count">${countLbl}</span>`];
            if (m.pages > 0) metaBits.push(`${m.pages.toLocaleString("es-ES")} p.`);
            const coversHtml = `<div class="mt-covers">
                  ${m.books.map(b => {
                    const rating = b.decimal_rating ?? (b.my_rating > 0 ? b.my_rating : null);
                    const dateTxt = formatShortDate(b.date_read);
                    const tipBits = [
                      dateTxt,
                      b.pages ? `${b.pages.toLocaleString("es-ES")} p.` : "",
                      rating != null ? `nota ${rating}` : "",
                    ].filter(Boolean);
                    const tipMeta = tipBits.join(" · ");
                    const ariaText = [b.title, b.author, tipMeta].filter(Boolean).join(" — ");
                    return `
                      <button type="button" class="mt-book" data-book="${esc(b.id)}"
                        data-tip-title="${esc(b.title)}"
                        data-tip-author="${esc(b.author || "")}"
                        data-tip-meta="${esc(tipMeta)}"
                        aria-label="${esc(ariaText)}">
                        <span class="mt-cover">
                          ${ctx.buildCoverImgHtml(b, { lazy: true })}
                          ${rating != null ? `<span class="mt-rating">${esc(rating)}</span>` : ""}
                        </span>
                      </button>
                    `;
                  }).join("")}
                </div>`;

            return `
              <div class="mt-month">
                <div class="mt-month-head">
                  <span class="mt-month-name">${esc(mName)}</span>
                  <span class="mt-month-meta">${metaBits.join(" · ")}</span>
                </div>
                <div class="mt-bar" aria-hidden="true">
                  <span class="mt-bar-fill" style="width:${barPct}%"></span>
                </div>
                ${coversHtml}
              </div>
            `;
          }).join("")}
        </div>
        <div class="mt-tooltip" role="tooltip" hidden></div>
      `;

      const tip = wrap.querySelector(".mt-tooltip");

      function showTip(btn) {
        if (!tip) return;
        const title = btn.dataset.tipTitle || "";
        const author = btn.dataset.tipAuthor || "";
        const meta = btn.dataset.tipMeta || "";
        tip.innerHTML = `
          <div class="mt-tip-title">${esc(title)}</div>
          ${author ? `<div class="mt-tip-author">${esc(author)}</div>` : ""}
          ${meta ? `<div class="mt-tip-meta">${esc(meta)}</div>` : ""}
        `;
        tip.hidden = false;

        const wrapRect = wrap.getBoundingClientRect();
        const btnRect = btn.getBoundingClientRect();
        const tipRect = tip.getBoundingClientRect();
        const pad = 8;

        let left = (btnRect.left - wrapRect.left) + (btnRect.width / 2) - (tipRect.width / 2);
        left = Math.max(pad, Math.min(left, wrapRect.width - tipRect.width - pad));

        let top = (btnRect.top - wrapRect.top) - tipRect.height - 8;
        if (top < 4) {
          top = (btnRect.bottom - wrapRect.top) + 8;
        }

        tip.style.left = `${Math.round(left)}px`;
        tip.style.top = `${Math.round(top)}px`;
      }

      function hideTip() {
        if (tip) tip.hidden = true;
      }

      wrap.querySelectorAll(".mt-book").forEach(btn => {
        btn.addEventListener("click", () => {
          hideTip();
          ctx.openBook(btn.dataset.book);
        });
        btn.addEventListener("mouseenter", () => showTip(btn));
        btn.addEventListener("mouseleave", hideTip);
        btn.addEventListener("focus", () => showTip(btn));
        btn.addEventListener("blur", hideTip);
      });
    }

    sel.onchange = () => draw(sel.value);
    draw(sel.value);
  }

  function renderGanttReads(gantt, T) {
    const div = $("#ec-gantt");
    const sub = $("#gantt-sub");
    if (!div || typeof echarts === "undefined") return;
    if (!gantt.length) {
      ganttChart?.dispose();
      ganttChart = null;
      if (sub) sub.textContent = "Sin libros con fecha de inicio y fin registradas";
      return;
    }
    const items = gantt.slice(0, 28).reverse();
    const avgDur = (gantt.reduce((a, b) => a + b.duration_days, 0) / gantt.length).toFixed(1);
    if (sub) sub.textContent = `${gantt.length} libros con fecha de inicio y fin (duración media: ${avgDur} días)`;

    if (ganttChart) { try { ganttChart.dispose(); } catch (_) {} }
    ganttChart = echarts.init(div);
    const isMobile = window.innerWidth <= 640;
    const maxTitleLen = isMobile ? 16 : 26;
    const categories = items.map(it => it.title.length > maxTitleLen ? it.title.slice(0, maxTitleLen - 2) + "…" : it.title);

    ganttChart.setOption({
      tooltip: {
        confine: true,
        backgroundColor: T.bgTooltip,
        borderColor: T.borderTooltip,
        textStyle: { color: T.text, fontSize: 12 },
        formatter: p => {
          const it = items[p.dataIndex];
          return `<strong>${esc(it.title)}</strong><br/>${esc(it.author)}<br/>${esc(it.start)} → ${esc(it.end)} (<b>${it.duration_days} días</b>)<br/>${esc(it.platform)}${it.decimal_rating ? `, nota ${it.decimal_rating}` : ""}`;
        },
      },
      grid: { left: isMobile ? 112 : 176, right: isMobile ? 12 : 20, top: 12, bottom: 28 },
      xAxis: { type: "time", axisLabel: { color: T.muted, fontSize: isMobile ? 10 : 11, fontFamily: "IBM Plex Mono, monospace" }, splitLine: { lineStyle: { color: T.grid } } },
      yAxis: { type: "category", data: categories, axisLabel: { color: T.textSec, fontSize: isMobile ? 10 : 11 }, splitLine: { show: false } },
      series: [{
        type: "custom",
        renderItem: (params, api) => {
          const yIdx = api.value(0);
          const startCoord = api.coord([api.value(1), yIdx]);
          const endCoord = api.coord([api.value(2), yIdx]);
          const height = Math.max(8, api.size([0, 1])[1] * 0.56);
          const width = Math.max(6, endCoord[0] - startCoord[0]);
          const it = items[yIdx];
          const col = it.platform.includes("Kobo") ? T.primary : (it.platform.includes("Play") ? T.tertiary : T.secondary);
          return {
            type: "rect",
            shape: { x: startCoord[0], y: startCoord[1] - height / 2, width, height, r: 4 },
            style: { fill: col, opacity: 0.9 },
          };
        },
        encode: { x: [1, 2], y: 0 },
        data: items.map((it, idx) => [idx, new Date(it.start).getTime(), new Date(it.end).getTime() + 86400000]),
      }],
    });
    ganttChart.on("click", p => {
      const it = items[p.dataIndex];
      if (it) ctx.openBook(it.id);
    });
  }

  function resizeTemporal() {
    try { ganttChart?.resize(); } catch (_) {}
  }

  function disposeTemporal() {
    if (ganttChart) {
      try { ganttChart.dispose(); } catch (_) {}
      ganttChart = null;
    }
  }

  return {
    init,
    bindOcrInModal,
    renderHighlightActionBar,
    bindHighlightActions,
    openShareQuoteModal,
    openShareBookModal,
    closeShareQuoteModal,
    closeTopFeatureModal,
    renderDiscoverView,
    renderTemporalStats,
    resizeTemporal,
    disposeTemporal,
  };
})();
