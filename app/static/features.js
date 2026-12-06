/* Mi Libroteca — Módulos Avanzados: Repaso/Anki, OCR Físicos, Citas Relacionadas,
   Sagas, Selector "¿Qué leo ahora?", Wrapped, Calendario 365d, Gantt, Ctrl+K,
   Hardcover Diff & Pipeline Runner */

window.MiLibrotecaFeatures = (function () {
  const $ = sel => document.querySelector(sel);
  const $$ = sel => Array.from(document.querySelectorAll(sel));

  let ctx = {
    getBooks: () => [],
    getAnalytics: () => ({}),
    openBook: () => {},
    reloadLibrary: async () => {},
    showToast: () => {},
    buildCoverSrc: (coverPath) => coverPath ? "/" + coverPath.split("/").map(encodeURIComponent).join("/") : "",
    canWrite: () => true,
  };

  let calChart = null;
  let ganttChart = null;
  let tesseractLoaded = false;
  let cmdActiveIdx = 0;
  let cmdResults = [];
  let pipelinePollTimer = null;

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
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
      text: v("--text", isPaper ? "#1a2120" : "#efece6"),
      textSec: v("--text-secondary", isPaper ? "#4c534f" : "#b5b8b1"),
      muted: v("--text-muted", isPaper ? "#5e6560" : "#8a9089"),
      grid: v("--border", isPaper ? "rgba(26,33,32,0.095)" : "rgba(239,236,230,0.085)"),
      primary: v("--accent", isPaper ? "#a64626" : "#d47b5a"),
      secondary: v("--series-2", isPaper ? "#687370" : "#7e8a87"),
      tertiary: v("--series-3", isPaper ? "#8a7c66" : "#9b8d79"),
      positive: v("--positive", isPaper ? "#287050" : "#62ab84"),
      bgCell: v("--bg-elev", isPaper ? "#e9e5dd" : "#1e2322"),
      bgTooltip: v("--bg-card", isPaper ? "#f7f5f0" : "#212725"),
      borderTooltip: v("--border-strong", isPaper ? "rgba(26,33,32,0.20)" : "rgba(239,236,230,0.18)"),
      calRamp: isPaper
        ? ["#e9e5dd", "#dfc4b7", "#cd9782", "#b96d51", "#a64626"]
        : ["#1e2322", "#3a2a24", "#663e30", "#9c5942", "#d47b5a"],
    };
  }

  function init(config) {
    ctx = { ...ctx, ...config };
    bindCommandPalette();
    bindHardcoverModal();
    bindPipelineModal();
    bindDiscoverControls();
    bindFlashbackControls();
  }

  /* =========================================================================
     1. COMMAND PALETTE (Ctrl+K)
     ========================================================================= */
  function openCmdPalette() {
    if (!$("#auth-gate")?.classList.contains("hidden")) return;
    const el = $("#cmd-modal");
    if (!el) return;
    el.classList.remove("hidden");
    el.setAttribute("aria-hidden", "false");
    const inp = $("#cmd-input");
    inp.value = "";
    inp.focus();
    renderCmdResults("");
  }

  function closeCmdPalette() {
    const el = $("#cmd-modal");
    if (!el) return;
    el.classList.add("hidden");
    el.setAttribute("aria-hidden", "true");
  }

  let cmdSearchTimer = null;
  async function renderCmdResults(qRaw) {
    const q = (qRaw || "").trim().toLowerCase();
    const books = ctx.getBooks();
    const series = (ctx.getAnalytics().series || []);
    const items = [];

    // 1. Matching books
    const bHits = books.filter(b => {
      if (!q) return b.shelf === "read";
      return `${b.title} ${b.author} ${b.primary_genre || ""}`.toLowerCase().includes(q);
    }).slice(0, q ? 8 : 6);

    bHits.forEach(b => {
      items.push({
        kind: "Libro",
        title: b.title,
        sub: `${b.author}${b.decimal_rating ? `, ${b.decimal_rating}` : ""}${b.highlight_count ? ` (${b.highlight_count} citas)` : ""}`,
        action: () => { closeCmdPalette(); ctx.openBook(b.id); },
      });
    });

    // 2. Matching series
    if (q) {
      series.filter(s => `${s.name} ${s.author}`.toLowerCase().includes(q)).slice(0, 3).forEach(s => {
        items.push({
          kind: "Saga",
          title: s.name,
          sub: `${s.read}/${s.total} leídos — ${s.author}`,
          action: () => {
            closeCmdPalette();
            document.querySelector('.nav-tab[data-view="discover"]')?.click();
          },
        });
      });
    }

    // 3. FTS5 highlights if query >= 3 chars
    if (q.length >= 3) {
      try {
        const res = await fetch(`/api/highlights?q=${encodeURIComponent(q)}&limit=5`);
        if (res.ok) {
          const data = await res.json();
          (data.items || []).forEach(h => {
            items.push({
              kind: "Cita",
              title: `“${(h.quote || "").slice(0, 95)}${(h.quote || "").length > 95 ? "…" : ""}”`,
              sub: `${h.book_title} — ${h.book_author}${h.page_number ? `, Pág. ${h.page_number}` : ""}`,
              action: () => { closeCmdPalette(); ctx.openBook(h.book_id); },
            });
          });
        }
      } catch (_) {}
    }

    cmdResults = items;
    cmdActiveIdx = 0;
    const listEl = $("#cmd-results");
    if (!items.length) {
      listEl.innerHTML = `<div class="muted" style="padding:18px;text-align:center">Sin resultados para «${esc(qRaw)}»</div>`;
      return;
    }
    listEl.innerHTML = items.map((it, i) => `
      <div class="cmd-item ${i === 0 ? "active" : ""}" data-idx="${i}">
        <span class="cmd-kind">${esc(it.kind)}</span>
        <div class="cmd-text">
          <div class="cmd-title">${esc(it.title)}</div>
          <div class="cmd-sub">${esc(it.sub)}</div>
        </div>
      </div>
    `).join("");
    listEl.querySelectorAll(".cmd-item").forEach(el => {
      el.addEventListener("click", () => {
        const idx = parseInt(el.dataset.idx, 10);
        if (cmdResults[idx]) cmdResults[idx].action();
      });
    });
  }

  function bindCommandPalette() {
    $("#btn-cmd-open")?.addEventListener("click", openCmdPalette);
    $("#cmd-backdrop")?.addEventListener("click", closeCmdPalette);
    document.addEventListener("keydown", e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if ($("#cmd-modal")?.classList.contains("hidden")) openCmdPalette();
        else closeCmdPalette();
      } else if (e.key === "Escape") {
        if (!$("#cmd-modal")?.classList.contains("hidden")) closeCmdPalette();
        else if (!$("#hc-modal")?.classList.contains("hidden")) $("#hc-modal").classList.add("hidden");
        else if (!$("#pipe-modal")?.classList.contains("hidden")) $("#pipe-modal").classList.add("hidden");
      }
    });
    const inp = $("#cmd-input");
    if (!inp) return;
    inp.addEventListener("input", () => {
      clearTimeout(cmdSearchTimer);
      cmdSearchTimer = setTimeout(() => renderCmdResults(inp.value), 120);
    });
    inp.addEventListener("keydown", e => {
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
        cmdResults[cmdActiveIdx]?.action();
      }
    });
  }

  function updateCmdSelection() {
    $$("#cmd-results .cmd-item").forEach((el, idx) => {
      el.classList.toggle("active", idx === cmdActiveIdx);
      if (idx === cmdActiveIdx) el.scrollIntoView({ block: "nearest" });
    });
  }

  /* =========================================================================
     2. HARDCOVER DIFF & BATCH SYNC MODAL
     ========================================================================= */
  function bindHardcoverModal() {
    const btn = $("#btn-hc-pull");
    if (!btn) return;
    btn.addEventListener("click", openHardcoverModal);
    $("#hc-modal-close")?.addEventListener("click", () => $("#hc-modal").classList.add("hidden"));
    $("#hc-modal-backdrop")?.addEventListener("click", () => $("#hc-modal").classList.add("hidden"));

    $("#btn-hc-pull-now")?.addEventListener("click", async () => {
      const b = $("#btn-hc-pull-now");
      b.disabled = true;
      b.textContent = "Descargando de @mari0…";
      try {
        const r = await fetch("/api/hardcover/pull", { method: "POST" });
        const j = await r.json();
        if (r.ok) {
          ctx.showToast(`Hardcover @${j.username}: ${j.books_updated} libros actualizados`);
          await ctx.reloadLibrary();
          await loadHardcoverDiff();
        } else {
          ctx.showToast("Error: " + (j.error || r.status));
        }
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
      b.disabled = true;
      b.textContent = `Enviando ${ids.length}…`;
      try {
        const r = await fetch("/api/hardcover/sync-batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ book_ids: ids }),
        });
        const j = await r.json();
        if (r.ok) {
          ctx.showToast(`Sincronizados ${j.synced} libros en Hardcover @mari0` + (j.errors?.length ? ` (${j.errors.length} errores)` : ""));
          await ctx.reloadLibrary();
          await loadHardcoverDiff();
        } else {
          ctx.showToast("Error: " + (j.error || r.status));
        }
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
    $("#hc-modal")?.classList.remove("hidden");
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
      sub.textContent = `${items.length} libros con diferencias entre Goodreads y tu cuenta @mari0 de Hardcover`;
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
        $("#hc-modal").classList.add("hidden");
        ctx.openBook(a.dataset.book);
      }));
    } catch (_) {
      body.innerHTML = `<tr><td colspan="5" class="muted">Error cargando las diferencias de Hardcover</td></tr>`;
    }
  }

  /* =========================================================================
     3. IN-APP PIPELINE RUNNER MODAL
     ========================================================================= */
  function bindPipelineModal() {
    $("#btn-pipeline-open")?.addEventListener("click", () => {
      if (!ctx.canWrite()) return;
      $("#pipe-modal").classList.remove("hidden");
      pollPipelineStatus();
    });
    $("#pipe-modal-close")?.addEventListener("click", () => $("#pipe-modal").classList.add("hidden"));
    $("#pipe-modal-backdrop")?.addEventListener("click", () => $("#pipe-modal").classList.add("hidden"));

    $("#btn-pipe-start")?.addEventListener("click", async () => {
      const skipDrive = !$("#pipe-opt-drive").checked;
      const skipEnrich = !$("#pipe-opt-enrich").checked;
      const res = await fetch("/api/pipeline/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skip_drive: skipDrive, skip_enrich: skipEnrich }),
      });
      if (res.ok || res.status === 409) {
        startPipelinePolling();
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
      const st = await (await fetch("/api/pipeline/status")).json();
      const logEl = $("#pipe-log");
      const statusEl = $("#pipe-status-text");
      const startBtn = $("#btn-pipe-start");
      if (logEl) {
        logEl.textContent = (st.logs || []).join("\n") || "Listo para ejecutar la actualización de fuentes (Goodreads CSV, Kobo, Play Libros, GDPR, Hardcover).";
        logEl.scrollTop = logEl.scrollHeight;
      }
      if (startBtn) startBtn.disabled = !!st.running;
      if (st.running) {
        statusEl.textContent = `En ejecución desde ${st.started_at || ""}…`;
      } else if (st.finished_at) {
        clearInterval(pipelinePollTimer);
        if (st.exit_code === 0) {
          statusEl.textContent = `Completado con éxito (${st.finished_at}). Recargando biblioteca…`;
          await ctx.reloadLibrary();
          ctx.showToast("Biblioteca actualizada con los últimos datos");
        } else {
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
    if (!tesseractLoaded) {
      tesseractLoaded = true;
      await new Promise((resolve, reject) => {
        const s = document.createElement("script");
        s.src = "https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js";
        s.onload = resolve;
        s.onerror = reject;
        document.head.appendChild(s);
      });
    }
    return window.Tesseract;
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
     5. HIGHLIGHT INTERACTIONS (Fav, #Tags, Related Quotes, Flashbacks, Anki)
     ========================================================================= */
  function renderHighlightActionBar(h) {
    const tags = Array.isArray(h.tags) ? h.tags : [];
    const fav = !!h.is_favorite;
    const writable = ctx.canWrite();
    return `
      <div class="hl-actions">
        ${writable ? `
        <button type="button" class="hl-act-btn btn-hl-fav ${fav ? "is-fav" : ""}" data-hl="${esc(h.id)}" title="${fav ? "Quitar de favoritas" : "Marcar como favorita"}">
          ${fav ? ICONS.starFill : ICONS.star}<span>Favorita</span>
        </button>
        <button type="button" class="hl-act-btn btn-hl-tag" data-hl="${esc(h.id)}" data-tags="${esc(tags.join(", "))}" title="Añadir o editar etiquetas conceptuales">
          ${ICONS.tag}<span>Etiquetas${tags.length ? ` (${tags.length})` : ""}</span>
        </button>` : (fav ? `<span class="hl-act-btn is-fav" style="cursor:default">${ICONS.starFill}<span>Favorita</span></span>` : "")}
        <button type="button" class="hl-act-btn btn-hl-ctx" data-hl="${esc(h.id)}" title="Ver los párrafos anteriores y posteriores en el libro">
          ${ICONS.context}<span>Contexto</span>
        </button>
        <button type="button" class="hl-act-btn btn-hl-rel" data-hl="${esc(h.id)}" title="Buscar citas relacionadas en otros libros">
          ${ICONS.link}<span>Relacionadas</span>
        </button>
        ${tags.map(t => `<span class="concept-tag" data-tag="${esc(t)}">#${esc(t)}</span>`).join("")}
      </div>
      <div class="hl-context-box hidden" id="ctx-${esc(h.id)}"></div>
      <div class="hl-related-box hidden" id="rel-${esc(h.id)}"></div>
    `;
  }

  function bindHighlightActions(containerEl, onUpdated) {
    if (!containerEl) return;

    containerEl.querySelectorAll(".btn-hl-fav").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", async () => {
        const hlId = btn.dataset.hl;
        const nextFav = !btn.classList.contains("is-fav");
        const r = await fetch(`/api/highlights/${encodeURIComponent(hlId)}/meta`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_favorite: nextFav }),
        });
        if (r.ok) {
          btn.classList.toggle("is-fav", nextFav);
          btn.innerHTML = `${nextFav ? ICONS.starFill : ICONS.star}<span>Favorita</span>`;
          ctx.showToast(nextFav ? "Cita marcada como favorita" : "Quitada de favoritas");
          if (onUpdated) onUpdated();
        }
      });
    });

    containerEl.querySelectorAll(".btn-hl-tag").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", async () => {
        const hlId = btn.dataset.hl;
        const cur = btn.dataset.tags || "";
        const val = prompt("Etiquetas conceptuales separadas por comas (ej. conciencia, lenguaje, capitalismo):", cur);
        if (val === null) return;
        const r = await fetch(`/api/highlights/${encodeURIComponent(hlId)}/meta`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ tags: val }),
        });
        if (r.ok) {
          const j = await r.json();
          ctx.showToast(`Etiquetas guardadas (${(j.tags || []).length})`);
          if (onUpdated) onUpdated();
        }
      });
    });

    async function fetchAndRenderContext(box, hlId, radius) {
      box.innerHTML = `<div class="muted text-xs">Localizando pasaje en el libro…</div>`;
      try {
        const res = await fetch(`/api/highlights/${encodeURIComponent(hlId)}/context?radius=${radius}`);
        const data = await res.json();
        if (!res.ok) {
          box.innerHTML = `<div class="muted text-xs">${esc(data.error || "No se pudo cargar el contexto")}</div>`;
          return;
        }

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
          const beforeHtml = (data.before || []).map(p => `<p class="ctx-para ctx-surrounding">${esc(p)}</p>`).join("");
          const matchedHtml = (data.matched || []).map(m => {
            const hlPart = m.highlight ? `<mark class="ctx-mark">${esc(m.highlight)}</mark>` : "";
            return `<p class="ctx-para ctx-matched">${esc(m.before || "")}${hlPart}${esc(m.after || "")}</p>`;
          }).join("");
          const afterHtml = (data.after || []).map(p => `<p class="ctx-para ctx-surrounding">${esc(p)}</p>`).join("");
          bodyHtml += `<div class="ctx-prose">${beforeHtml}${matchedHtml}${afterHtml}</div>`;
        } else {
          bodyHtml += `<div class="ctx-notice">${esc(data.message || "No hay texto completo local para este libro.")}${data.source_url ? ` <a class="hl-book-link" target="_blank" rel="noopener" href="${esc(data.source_url)}">Abrir en Play Libros ↗</a>` : ""}</div>`;
          const prev = data.neighbors?.prev;
          const next = data.neighbors?.next;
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
      } catch (_) {
        box.innerHTML = `<div class="muted text-xs">Error de red al buscar el contexto del pasaje</div>`;
      }
    }

    containerEl.querySelectorAll(".btn-hl-ctx").forEach(btn => {
      if (btn._b) return;
      btn._b = true;
      btn.addEventListener("click", () => {
        const hlId = btn.dataset.hl;
        const box = containerEl.querySelector(`#ctx-${CSS.escape(hlId)}`);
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
        const box = containerEl.querySelector(`#rel-${CSS.escape(hlId)}`);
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
        const sel = $("#q-tag");
        if (sel) {
          sel.value = tagEl.dataset.tag;
          sel.dispatchEvent(new Event("change"));
        }
      });
    });
  }

  function bindFlashbackControls() {
    $("#btn-flashbacks")?.addEventListener("click", loadFlashbacks);
    $("#btn-flashbacks-close")?.addEventListener("click", () => $("#flashbacks-panel")?.classList.add("hidden"));
    $("#btn-export-anki")?.addEventListener("click", () => {
      const params = new URLSearchParams();
      const q = ($("#q-search")?.value || "").trim();
      if (q) params.set("q", q);
      const src = $("#q-source")?.value || "";
      if (src && src !== "goodreads_gdpr") params.set("source", src);
      const gen = $("#q-genre")?.value || "";
      if (gen) params.set("genre", gen);
      const tag = $("#q-tag")?.value || "";
      if (tag) params.set("tag", tag);
      if ($("#q-has-note")?.checked) params.set("has_note", "1");
      if ($("#q-only-fav")?.checked) params.set("favorite", "1");
      params.set("format", "anki");
      window.location.href = `/api/highlights?${params.toString()}`;
      ctx.showToast("Descargando archivo milibroteca_anki_citas.tsv para Anki");
    });
  }

  async function loadFlashbacks() {
    const panel = $("#flashbacks-panel");
    const grid = $("#flashbacks-grid");
    if (!panel || !grid) return;
    panel.classList.remove("hidden");
    grid.innerHTML = `<div class="muted">Seleccionando 5 citas para repasar hoy…</div>`;
    try {
      const data = await (await fetch("/api/highlights?review_mode=1")).json();
      const items = data.items || [];
      grid.innerHTML = items.map((h, i) => `
        <div class="flashback-card">
          <div class="fb-num"><span class="hl-dot-inline" style="background:${esc(h.color_hex || "var(--accent)")}"></span><span>Cita ${i + 1}/5${h.is_favorite ? " (Favorita)" : ""}</span></div>
          <div class="hl-quote">«${esc(h.quote)}»</div>
          ${(h.note || "").trim() ? `<div class="hl-note"><span class="hl-note-label">Apunte personal</span>${esc(h.note)}</div>` : ""}
          <div class="hl-meta">
            <a class="hl-book-link" data-book="${esc(h.book_id)}">${esc(h.book_title)}</a>
            <span>— ${esc(h.book_author)}</span>
            ${h.page_number ? `<span>Pág. ${h.page_number}</span>` : ""}
          </div>
          ${renderHighlightActionBar(h)}
        </div>
      `).join("");
      grid.querySelectorAll(".hl-book-link").forEach(a => a.addEventListener("click", () => ctx.openBook(a.dataset.book)));
      bindHighlightActions(grid);
    } catch (_) {
      grid.innerHTML = `<div class="muted">No se pudieron cargar las citas de repaso</div>`;
    }
  }

  /* =========================================================================
     6. SAGAS & "¿QUÉ LEO AHORA?" DISCOVER VIEW
     ========================================================================= */
  function bindDiscoverControls() {
    ["#pick-max-pages", "#pick-genre", "#pick-lang", "#pick-mood", "#pick-min-rating", "#pick-min-months"].forEach(sel => {
      $(sel)?.addEventListener("change", renderDiscoverPicker);
    });
    $("#btn-pick-roulette")?.addEventListener("click", () => renderDiscoverPicker(true));
  }

  function renderDiscoverView() {
    const books = ctx.getBooks();
    const tbr = books.filter(b => b.shelf === "to-read");

    // Populate filter selects once
    const genres = Array.from(new Set(tbr.map(b => b.primary_genre).filter(Boolean))).sort();
    const moods = Array.from(new Set(tbr.flatMap(b => b.hc_moods || []))).sort();
    fillSelectOnce("#pick-genre", genres, "Cualquier temática");
    fillSelectOnce("#pick-mood", moods, "Cualquier tono (Hardcover)");

    renderDiscoverPicker(false);
    renderSeriesGrid();
  }

  function fillSelectOnce(sel, values, placeholder) {
    const el = $(sel);
    if (!el) return;
    const prev = el.value;
    el.innerHTML = `<option value="">${esc(placeholder)}</option>` + values.map(v => `<option value="${esc(v)}">${esc(v.charAt(0).toUpperCase() + v.slice(1))}</option>`).join("");
    if (values.includes(prev)) el.value = prev;
  }

  function renderDiscoverPicker(pickRandom = false) {
    const books = ctx.getBooks();
    const avgPph = ctx.getAnalytics()?.reading_speed?.avg_pages_per_hour || 30;
    const maxPages = parseInt($("#pick-max-pages")?.value || "0", 10);
    const genre = $("#pick-genre")?.value || "";
    const lang = $("#pick-lang")?.value || "";
    const mood = $("#pick-mood")?.value || "";
    const minR = parseFloat($("#pick-min-rating")?.value || "0");
    const minMonths = parseInt($("#pick-min-months")?.value || "0", 10);

    const now = new Date();
    const tbr = books.filter(b => {
      if (b.shelf !== "to-read") return false;
      if (maxPages && b.pages && b.pages > maxPages) return false;
      if (genre && b.primary_genre !== genre) return false;
      if (lang && (b.language || "es") !== lang) return false;
      if (mood && !(b.hc_moods || []).includes(mood)) return false;
      const extR = b.consensus_rating || b.hc_rating || b.average_rating || 0;
      if (minR && extR < minR) return false;
      if (minMonths && b.date_added) {
        const dt = new Date(b.date_added);
        const diffM = (now - dt) / (1000 * 60 * 60 * 24 * 30.4);
        if (diffM < minMonths) return false;
      }
      return true;
    });

    tbr.sort((a, b) => (b.consensus_rating || b.average_rating || 0) - (a.consensus_rating || a.average_rating || 0));
    const countEl = $("#pick-count");
    if (countEl) countEl.textContent = `${tbr.length} candidatos en tu lista pendiente`;

    const spotEl = $("#pick-spotlight");
    if (pickRandom && tbr.length && spotEl) {
      const winner = tbr[Math.floor(Math.random() * tbr.length)];
      const hrs = winner.pages ? (winner.pages / avgPph).toFixed(1) : "?";
      const cover = winner.cover_path
        ? `<img src="${esc(ctx.buildCoverSrc(winner.cover_path, winner.id))}" alt="${esc(winner.title)}" />`
        : `<div class="cover-fallback"><div class="cover-fallback-title">${esc(winner.title)}</div></div>`;
      spotEl.classList.remove("hidden");
      spotEl.innerHTML = `
        <div class="spotlight-inner">
          <div class="spotlight-cover">${cover}</div>
          <div>
            <div class="section-label">Elección al azar</div>
            <h3 class="spotlight-title">${esc(winner.title)}</h3>
            <div class="muted text-sm mb-12">${esc(winner.author)}${winner.primary_genre ? `, ${esc(winner.primary_genre)}` : ""} — ${winner.pages || "?"} págs. (≈ ${hrs} h a tu ritmo)</div>
            ${winner.synopsis ? `<p class="muted text-sm clamp-3 mb-12">${esc(winner.synopsis)}</p>` : ""}
            <div class="row-actions mt-12">
              <button type="button" class="btn-primary btn-sm" id="btn-spot-open">Abrir ficha</button>
              <span class="muted mono text-xs">GR ${winner.average_rating || "—"}, HC ${winner.hc_rating || "—"}, desde ${esc(winner.date_added || "—")}</span>
            </div>
          </div>
        </div>
      `;
      $("#btn-spot-open")?.addEventListener("click", () => ctx.openBook(winner.id));
    } else if (!pickRandom && spotEl) {
      spotEl.classList.add("hidden");
    }

    const grid = $("#pick-results");
    if (!grid) return;
    grid.innerHTML = tbr.slice(0, 18).map(b => {
      const hrs = b.pages ? (b.pages / avgPph).toFixed(1) + " h" : "—";
      const extR = b.consensus_rating || b.average_rating || "—";
      return `
        <div class="tbr-mini" data-book="${esc(b.id)}" tabindex="0">
          <div class="tbr-mini-title">${esc(b.title)}</div>
          <div class="muted text-xs">${esc(b.author)}</div>
          <div class="tbr-mini-meta">
            <span>${b.pages ? b.pages + " p." : "?"} (≈ ${hrs})</span>
            <span>Nota ${extR}</span>
            <span>${esc(langLabel(b.language || "es"))}</span>
          </div>
          ${(b.hc_moods && b.hc_moods.length) ? `<div class="row-actions mt-8">${b.hc_moods.slice(0, 3).map(m => `<span class="tag-mood">${esc(m)}</span>`).join("")}</div>` : ""}
        </div>
      `;
    }).join("") || `<div class="muted">Ningún libro pendiente cumple todos esos filtros</div>`;

    grid.querySelectorAll(".tbr-mini").forEach(el => el.addEventListener("click", () => ctx.openBook(el.dataset.book)));
  }

  function renderSeriesGrid() {
    const grid = $("#series-grid");
    if (!grid) return;
    const series = ctx.getAnalytics().series || [];
    $("#series-count").textContent = `${series.length} sagas detectadas`;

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
              <div class="muted mono text-xs">${s.avg_rating ? `Media ${s.avg_rating}` : "Sin puntuar"}</div>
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
          ${s.next_unread ? `<div class="series-next">Siguiente pendiente: <a class="hl-book-link" data-book="${esc(s.next_unread.id)}">#${s.next_unread.num} ${esc(s.next_unread.title)}</a></div>` : `<div class="series-next"><span class="series-complete">${ICONS.check}<span>Saga al día</span></span></div>`}
        </div>
      `;
    }).join("") || `<div class="muted">No se detectaron sagas con múltiples entregas</div>`;

    grid.querySelectorAll("[data-book]").forEach(el => el.addEventListener("click", () => ctx.openBook(el.dataset.book)));
  }

  /* =========================================================================
     7. TEMPORAL ANALYTICS: WRAPPED + 365-DAY GITHUB CALENDAR + PARALLEL GANTT
     ========================================================================= */
  function renderTemporalStats(analytics) {
    const T = themeTokens();
    renderWrapped(analytics.wrapped || { years: [], by_year: {} });
    renderActivityCalendar(analytics.activity_calendar || { years: [], by_year: {} }, T);
    renderGanttReads(analytics.gantt_reads || [], T);
  }

  function renderWrapped(wrapped) {
    const sel = $("#wrapped-year-select");
    const box = $("#wrapped-body");
    if (!sel || !box) return;
    const years = wrapped.years || [];
    if (!years.length) {
      box.innerHTML = `<div class="muted">Sin libros con fecha de lectura</div>`;
      return;
    }
    const prev = sel.value;
    sel.innerHTML = years.map(y => `<option value="${y}">${y}</option>`).join("");
    sel.value = years.includes(prev) ? prev : (years.includes("2026") && (wrapped.by_year["2026"]?.books_count >= 5) ? "2026" : years[0]);

    function draw(yr) {
      const w = wrapped.by_year[yr];
      if (!w) return;
      const yoy = w.prev_year_count
        ? `${w.books_count >= w.prev_year_count ? "+" : ""}${w.books_count - w.prev_year_count} vs. ${Number(yr) - 1}`
        : "Primer año registrado";

      box.innerHTML = `
        <div class="wrapped-kpis">
          <div class="wkpi"><span class="m-lbl">Libros en ${yr}</span><span class="m-val is-accent">${w.books_count}</span><span class="m-sub">${yoy}</span></div>
          <div class="wkpi"><span class="m-lbl">Páginas</span><span class="m-val">${w.total_pages.toLocaleString("es-ES")}</span><span class="m-sub">Media ${w.avg_pages} p.</span></div>
          <div class="wkpi"><span class="m-lbl">Nota media</span><span class="m-val">${w.avg_rating || "—"}</span><span class="m-sub">${w.top_genre || "—"}</span></div>
          <div class="wkpi"><span class="m-lbl">Subrayados / Kobo</span><span class="m-val">${w.highlights_created.toLocaleString("es-ES")}</span><span class="m-sub">${w.kobo_hours ? w.kobo_hours + " h en Kobo" : "Tono: " + (w.top_mood || "—")}</span></div>
        </div>
        <div class="wrapped-grid">
          <div>
            <div class="section-label mb-12">Podio de ${yr}</div>
            <div class="wrapped-podium">
              ${(w.top_books || []).map((b, i) => `
                <div class="podium-card" data-book="${esc(b.id)}" tabindex="0">
                  <div class="podium-cover">
                    ${b.cover_path ? `<img src="${esc(ctx.buildCoverSrc(b.cover_path, b.id))}" alt="${esc(b.title)}" />` : `<div class="cover-fallback"><div class="cover-fallback-title text-xs">${esc(b.title)}</div></div>`}
                    <span class="podium-rank">#${i + 1}</span>
                  </div>
                  <div class="podium-title">${esc(b.title)}</div>
                  <div class="muted mono text-xs">${b.decimal_rating} — ${esc(b.author)}</div>
                </div>
              `).join("")}
            </div>
          </div>
          <div class="wrapped-extremes">
            <div class="section-label mb-12">Récords del año</div>
            ${w.longest_book ? `<div class="ext-row" data-book="${esc(w.longest_book.id)}" tabindex="0"><span class="muted">Más extenso</span><span class="ext-row-title truncate">${esc(w.longest_book.title)}</span><span class="ext-row-val">${w.longest_book.pages} p.</span></div>` : ""}
            ${w.shortest_book ? `<div class="ext-row" data-book="${esc(w.shortest_book.id)}" tabindex="0"><span class="muted">Más breve</span><span class="ext-row-title truncate">${esc(w.shortest_book.title)}</span><span class="ext-row-val">${w.shortest_book.pages} p.</span></div>` : ""}
            ${w.most_highlighted ? `<div class="ext-row" data-book="${esc(w.most_highlighted.id)}" tabindex="0"><span class="muted">Más subrayado</span><span class="ext-row-title truncate">${esc(w.most_highlighted.title)}</span><span class="ext-row-val">${w.most_highlighted.highlight_count} citas</span></div>` : ""}
            ${w.lowest_books && w.lowest_books[0] ? `<div class="ext-row" data-book="${esc(w.lowest_books[0].id)}" tabindex="0"><span class="muted">Más flojo</span><span class="ext-row-title truncate">${esc(w.lowest_books[0].title)}</span><span class="ext-row-val is-neg">${w.lowest_books[0].decimal_rating}</span></div>` : ""}
          </div>
        </div>
      `;
      box.querySelectorAll("[data-book]").forEach(el => el.addEventListener("click", () => ctx.openBook(el.dataset.book)));
    }

    sel.onchange = () => draw(sel.value);
    draw(sel.value);
  }

  function renderActivityCalendar(cal, T) {
    const sel = $("#cal-year-select");
    const div = $("#ec-calendar");
    const statsEl = $("#cal-stats-line");
    if (!sel || !div || typeof echarts === "undefined") return;
    const years = cal.years || [];
    if (!years.length) return;
    const prev = sel.value;
    sel.innerHTML = years.map(y => `<option value="${y}">${y}</option>`).join("");
    sel.value = years.includes(prev) ? prev : years[0];

    function draw(yr) {
      const info = cal.by_year[yr];
      if (!info) return;
      if (statsEl) {
        const busy = info.busiest_day ? `${info.busiest_day.date} (${info.busiest_day.highlights} citas, ${info.busiest_day.finished} terminados)` : "—";
        statsEl.textContent = `${info.active_days} días activos, racha máx. ${info.longest_streak} días, ${info.total_highlights} citas, ${info.total_finished} terminados. Día pico: ${busy}`;
      }
      const dataPts = Object.entries(info.days || {}).map(([d, v]) => [d, v.total, v.highlights, v.progress, v.finished]);
      const maxV = Math.max(8, ...dataPts.map(x => Math.min(x[1], 40)));

      if (calChart) { try { calChart.dispose(); } catch (_) {} }
      calChart = echarts.init(div);
      calChart.setOption({
        tooltip: {
          backgroundColor: T.bgTooltip,
          borderColor: T.borderTooltip,
          textStyle: { color: T.text, fontSize: 12 },
          formatter: p => {
            const d = p.data;
            return `<strong>${d[0]}</strong><br/>Subrayados: <b>${d[2]}</b>, Updates: <b>${d[3]}</b>, Terminados: <b>${d[4]}</b>`;
          },
        },
        visualMap: {
          min: 1,
          max: maxV,
          show: false,
          inRange: { color: T.calRamp },
        },
        calendar: {
          top: 28,
          left: 34,
          right: 14,
          bottom: 8,
          range: yr,
          cellSize: ["auto", 15],
          splitLine: { lineStyle: { color: T.grid } },
          itemStyle: { color: T.bgCell, borderColor: "transparent", borderWidth: 3 },
          yearLabel: { show: false },
          dayLabel: { color: T.muted, firstDay: 1, nameMap: ["D", "L", "M", "X", "J", "V", "S"], fontSize: 11, fontFamily: "IBM Plex Mono, monospace" },
          monthLabel: { color: T.muted, nameMap: ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"], fontSize: 11, fontFamily: "IBM Plex Mono, monospace" },
        },
        series: [{ type: "heatmap", coordinateSystem: "calendar", data: dataPts }],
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
      if (sub) sub.textContent = "Sin libros con fecha de inicio y fin registradas";
      return;
    }
    const items = gantt.slice(0, 28).reverse();
    const avgDur = (gantt.reduce((a, b) => a + b.duration_days, 0) / gantt.length).toFixed(1);
    if (sub) sub.textContent = `${gantt.length} libros con fecha de inicio y fin (duración media: ${avgDur} días)`;

    if (ganttChart) { try { ganttChart.dispose(); } catch (_) {} }
    ganttChart = echarts.init(div);
    const categories = items.map(it => it.title.length > 26 ? it.title.slice(0, 24) + "…" : it.title);

    ganttChart.setOption({
      tooltip: {
        backgroundColor: T.bgTooltip,
        borderColor: T.borderTooltip,
        textStyle: { color: T.text, fontSize: 12 },
        formatter: p => {
          const it = items[p.dataIndex];
          return `<strong>${esc(it.title)}</strong><br/>${esc(it.author)}<br/>${it.start} → ${it.end} (<b>${it.duration_days} días</b>)<br/>${esc(it.platform)}${it.decimal_rating ? `, nota ${it.decimal_rating}` : ""}`;
        },
      },
      grid: { left: 176, right: 20, top: 12, bottom: 28 },
      xAxis: { type: "time", axisLabel: { color: T.muted, fontSize: 11, fontFamily: "IBM Plex Mono, monospace" }, splitLine: { lineStyle: { color: T.grid } } },
      yAxis: { type: "category", data: categories, axisLabel: { color: T.textSec, fontSize: 11 }, splitLine: { show: false } },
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
    try { calChart?.resize(); } catch (_) {}
    try { ganttChart?.resize(); } catch (_) {}
  }

  return {
    init,
    bindOcrInModal,
    renderHighlightActionBar,
    bindHighlightActions,
    renderDiscoverView,
    renderTemporalStats,
    resizeTemporal,
  };
})();
