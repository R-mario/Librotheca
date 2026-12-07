/* Librotheca — Módulos Avanzados: Compartir Citas, OCR Físicos, Citas Relacionadas,
   Sagas, Selector "¿Qué leo ahora?", Wrapped, Cronología Mensual, Gantt, Ctrl+K,
   Hardcover Diff & Pipeline Runner */

window.MiLibrotecaFeatures = (function () {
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
      text: v("--text", isPaper ? "#1a2120" : "#efece6"),
      textSec: v("--text-secondary", isPaper ? "#4c534f" : "#b5b8b1"),
      muted: v("--text-muted", isPaper ? "#5e6560" : "#8a9089"),
      grid: v("--border", isPaper ? "rgba(26,33,32,0.095)" : "rgba(239,236,230,0.085)"),
      primary: v("--accent", isPaper ? "#a64626" : "#d47b5a"),
      secondary: v("--series-2", isPaper ? "#687370" : "#7e8a87"),
      tertiary: v("--series-3", isPaper ? "#8a7c66" : "#9b8d79"),
      positive: v("--positive", isPaper ? "#287050" : "#62ab84"),
      bgTooltip: v("--bg-card", isPaper ? "#f7f5f0" : "#212725"),
      borderTooltip: v("--border-strong", isPaper ? "rgba(26,33,32,0.20)" : "rgba(239,236,230,0.18)"),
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
    $("#btn-cmd-close")?.addEventListener("click", closeCmdPalette);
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
      const hcUser = ctx.getHcUsername ? ctx.getHcUsername() : "";
      b.disabled = true;
      b.textContent = hcUser ? `Descargando de @${hcUser}…` : "Descargando de Hardcover…";
      try {
        const r = await fetch("/api/hardcover/pull", { method: "POST" });
        const j = await r.json();
        if (r.ok) {
          ctx.showToast(`Hardcover${j.username ? ` @${j.username}` : ""}: ${j.books_updated} libros actualizados`);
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
      const hcUser = ctx.getHcUsername ? ctx.getHcUsername() : "";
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
          ctx.showToast(`Sincronizados ${j.synced} libros en Hardcover${hcUser ? ` @${hcUser}` : ""}` + (j.errors?.length ? ` (${j.errors.length} errores)` : ""));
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
     5. HIGHLIGHT INTERACTIONS (Fav, #Tags, Context, Related Quotes, Share Studio)
     ========================================================================= */
  function renderHighlightActionBar(h) {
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
        <button type="button" class="hl-act-btn btn-hl-ctx" data-hl="${esc(h.id)}" title="Ver los párrafos anteriores y posteriores en el libro">
          ${ICONS.context}<span>Contexto</span>
        </button>
        <button type="button" class="hl-act-btn btn-hl-rel" data-hl="${esc(h.id)}" title="Buscar citas relacionadas en otros libros">
          ${ICONS.link}<span>Relacionadas</span>
        </button>
        <button type="button" class="hl-act-btn btn-hl-share" data-share="${esc(sharePayload)}" title="Compartir cita en redes o descargar imagen">
          ${ICONS.share}<span>Compartir</span>
        </button>
        ${tags.map(t => `<span class="concept-tag" data-tag="${esc(t)}">#${esc(t)}</span>`).join("")}
      </div>
      <div class="hl-tag-editor hidden" id="taged-${esc(h.id)}"></div>
      <div class="hl-context-box hidden" id="ctx-${esc(h.id)}"></div>
      <div class="hl-related-box hidden" id="rel-${esc(h.id)}"></div>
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
      canvas: "#171b1a",
      card: "#212725",
      elev: "#1b201f",
      pageBg: "#1c2120",
      border: "rgba(239, 236, 230, 0.10)",
      borderStrong: "rgba(239, 236, 230, 0.18)",
      text: "#efece6",
      textSec: "#b5b8b1",
      muted: "#8a9089",
      fadedRgb: "239, 236, 230",
      accent: "#d47b5a",
      swatches: {
        accent: { solid: "#d47b5a", mark: "rgba(212, 123, 90, 0.27)", tint: "rgba(212, 123, 90, 0.085)", borderTint: "rgba(212, 123, 90, 0.28)" },
        yellow: { solid: "#d6bd72", mark: "rgba(214, 189, 114, 0.24)", tint: "rgba(214, 189, 114, 0.08)", borderTint: "rgba(214, 189, 114, 0.26)" },
        green:  { solid: "#7eb085", mark: "rgba(126, 176, 133, 0.23)", tint: "rgba(126, 176, 133, 0.08)", borderTint: "rgba(126, 176, 133, 0.26)" },
        blue:   { solid: "#75a6ba", mark: "rgba(117, 166, 186, 0.24)", tint: "rgba(117, 166, 186, 0.08)", borderTint: "rgba(117, 166, 186, 0.26)" },
        red:    { solid: "#cf827a", mark: "rgba(207, 130, 122, 0.24)", tint: "rgba(207, 130, 122, 0.08)", borderTint: "rgba(207, 130, 122, 0.26)" },
      },
      starEmpty: "rgba(239, 236, 230, 0.18)",
      shadow: "rgba(0, 0, 0, 0.36)",
    },
    paper: {
      canvas: "#f1eee8",
      card: "#f7f5f0",
      elev: "#ebe7df",
      pageBg: "#f8f6f0",
      border: "rgba(26, 33, 32, 0.11)",
      borderStrong: "rgba(26, 33, 32, 0.20)",
      text: "#1a2120",
      textSec: "#4c534f",
      muted: "#646b66",
      fadedRgb: "26, 33, 32",
      accent: "#a64626",
      swatches: {
        accent: { solid: "#a64626", mark: "rgba(196, 108, 72, 0.20)", tint: "rgba(166, 70, 38, 0.06)", borderTint: "rgba(166, 70, 38, 0.24)" },
        yellow: { solid: "#b89335", mark: "rgba(222, 192, 92, 0.38)", tint: "rgba(184, 147, 53, 0.08)", borderTint: "rgba(184, 147, 53, 0.26)" },
        green:  { solid: "#4d8556", mark: "rgba(120, 178, 128, 0.28)", tint: "rgba(77, 133, 86, 0.07)", borderTint: "rgba(77, 133, 86, 0.25)" },
        blue:   { solid: "#3e7d96", mark: "rgba(114, 174, 198, 0.28)", tint: "rgba(62, 125, 150, 0.07)", borderTint: "rgba(62, 125, 150, 0.25)" },
        red:    { solid: "#b85c52", mark: "rgba(210, 122, 114, 0.24)", tint: "rgba(184, 92, 82, 0.07)", borderTint: "rgba(184, 92, 82, 0.25)" },
      },
      starEmpty: "rgba(26, 33, 32, 0.16)",
      shadow: "rgba(26, 33, 32, 0.12)",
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
    const titleFont = `600 ${titleSize}px Inter, -apple-system, sans-serif`;
    const titleLines = shareClampLines(c, shareWrapPlain(c, data.book_title || "Librotheca", titleFont, textMaxW), 2, titleFont, textMaxW);

    const authorSize = isLandscape ? 24 : (isStory ? 32 : 29);
    const authorLineH = Math.round(authorSize * 1.3);
    const authorFont = `400 ${authorSize}px Inter, -apple-system, sans-serif`;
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
      c.font = `500 ${isLandscape ? 17 : (isStory ? 20 : 19)}px "IBM Plex Mono", monospace`;
      const brandY = baseY + Math.round((hasCover ? coverH : Math.max(totalTextH, 60)) / 2);
      c.fillText("LIBROTHECA", right, brandY);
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
    if (!canvas || !shareState.data) return;
    try {
      if (document.fonts) {
        await Promise.all([
          document.fonts.ready,
          document.fonts.load('400 38px "Caveat"').catch(() => {}),
          document.fonts.load('400 54px "Newsreader"').catch(() => {}),
        ]);
      }
    } catch (_) {}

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
      const tLines = shareClampLines(c, shareWrapPlain(c, data.book_title || "Librotheca", tFont, bodyW * 0.88), 3, tFont, bodyW * 0.88);
      const aFont = `400 ${isLandscape ? 20 : 24}px Inter, -apple-system, sans-serif`;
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
        c.font = `500 ${isLandscape ? 15.5 : 17}px "IBM Plex Mono", monospace`;
        c.fillText("LIBROTHECA", cx, innerB);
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
        const rFont = `400 ${secSize}px Inter, -apple-system, sans-serif`;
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
    const hasCover = !!(d.cover_path && !d.cover_missing);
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
    if (!data.cover_path || data.cover_missing) return;
    const img = new Image();
    img.crossOrigin = "anonymous";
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
    const books = ctx.getBooks() || [];
    const book = books.find(b => b.id === rawInfo.book_id) || null;

    const data = {
      id: rawInfo.id || "",
      book_id: rawInfo.book_id || book?.id || "",
      quote: (rawInfo.quote || "").trim(),
      note: (rawInfo.note || "").trim(),
      book_title: book?.title || rawInfo.book_title || "Librotheca",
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
    shareState.includeCover = !!(data.cover_path && !data.cover_missing);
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
    const hls = Array.isArray(book.highlights)
      ? [...book.highlights].filter(h => (h.quote || "").trim()).sort((a, b) => (b.is_favorite ? 1 : 0) - (a.is_favorite ? 1 : 0))
      : [];
    const firstHl = hls[0] || null;

    const data = {
      id: firstHl?.id || "",
      book_id: book.id || "",
      quote: (firstHl?.quote || "").trim(),
      note: (firstHl?.note || "").trim(),
      book_title: book.title || "Librotheca",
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
    shareState.includeCover = !!(data.cover_path && !data.cover_missing);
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
      const title = shareState.data?.book_title || "Cita de Librotheca";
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
      btn.addEventListener("click", () => {
        const hlId = btn.dataset.hl;
        const box = containerEl.querySelector(`#taged-${CSS.escape(hlId)}`);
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

        function renderTagEditor() {
          const inpVal = (box.querySelector(".tag-ed-input")?.value || "").trim().replace(/^#/, "").toLowerCase();
          const suggestions = allKnown
            .filter(t => !working.includes(t) && (!inpVal || t.includes(inpVal)))
            .slice(0, 8);
          box.innerHTML = `
            <div class="tag-ed-chips">
              ${working.map(t => `<span class="tag-ed-chip">#${esc(t)}<button type="button" class="tag-ed-rm" data-t="${esc(t)}" aria-label="Quitar ${esc(t)}">×</button></span>`).join("")}
              <input type="text" class="tag-ed-input" value="${esc(inpVal)}" placeholder="Añadir etiqueta (Enter)…" autocomplete="off" />
            </div>
            ${suggestions.length ? `
              <div class="tag-ed-sug">
                <span class="muted text-xs">Existentes:</span>
                ${suggestions.map(t => `<button type="button" class="tag-ed-sug-btn" data-t="${esc(t)}">#${esc(t)}</button>`).join("")}
              </div>` : ""}
            <div class="row-actions-end mt-8">
              <button type="button" class="btn-ghost btn-sm tag-ed-cancel">Cancelar</button>
              <button type="button" class="btn-primary btn-sm tag-ed-save">Guardar etiquetas</button>
            </div>
          `;
          const inp = box.querySelector(".tag-ed-input");
          if (inp) {
            inp.focus();
            inp.setSelectionRange(inp.value.length, inp.value.length);
            inp.addEventListener("input", () => renderTagEditor());
            inp.addEventListener("keydown", e => {
              if (e.key === "Enter" || e.key === ",") {
                e.preventDefault();
                const nv = inp.value.trim().replace(/^#/, "").toLowerCase();
                if (nv && !working.includes(nv)) working.push(nv);
                inp.value = "";
                renderTagEditor();
              } else if (e.key === "Backspace" && !inp.value && working.length) {
                working.pop();
                renderTagEditor();
              }
            });
          }
          box.querySelectorAll(".tag-ed-rm").forEach(b => b.addEventListener("click", () => {
            working = working.filter(x => x !== b.dataset.t);
            renderTagEditor();
          }));
          box.querySelectorAll(".tag-ed-sug-btn").forEach(b => b.addEventListener("click", () => {
            if (!working.includes(b.dataset.t)) working.push(b.dataset.t);
            const curInp = box.querySelector(".tag-ed-input");
            if (curInp) curInp.value = "";
            renderTagEditor();
          }));
          box.querySelector(".tag-ed-cancel")?.addEventListener("click", () => box.classList.add("hidden"));
          box.querySelector(".tag-ed-save")?.addEventListener("click", async () => {
            const pending = (box.querySelector(".tag-ed-input")?.value || "").trim().replace(/^#/, "").toLowerCase();
            if (pending && !working.includes(pending)) working.push(pending);
            const r = await fetch(`/api/highlights/${encodeURIComponent(hlId)}/meta`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ tags: working }),
            });
            if (r.ok) {
              const j = await r.json();
              box.classList.add("hidden");
              ctx.showToast(`Etiquetas guardadas (${(j.tags || []).length})`);
              if (onUpdated) onUpdated();
            }
          });
        }

        box.classList.remove("hidden");
        renderTagEditor();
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
        bodyHtml += `<div class="ctx-notice">${esc(data.message || "No hay texto completo local para este libro.")}${data.source_url ? ` <a class="hl-book-link" target="_blank" rel="noopener" href="${esc(data.source_url)}">Abrir en Play Libros ↗</a>` : ""}</div>`;
        if ((data.can_download_zlibrary || data.can_retry_zlibrary) && ctx.canWrite()) {
          if (data.zlibrary_configured) {
            const btnLabel = data.can_download_zlibrary ? "Buscar EPUB en Z-Library" : "Probar otra edición en Z-Library";
            bodyHtml += `
              <div class="ctx-zlib-cta">
                <button type="button" class="hl-act-btn btn-ctx-zlib-search">
                  ${ICONS.download}<span>${btnLabel}</span>
                </button>
                <span class="ctx-zlib-hint">Busca sin gastar descargas; te pedirá confirmación antes de descargar.</span>
              </div>
              <div class="ctx-zlib-panel hidden"></div>
            `;
          } else if (data.can_download_zlibrary) {
            bodyHtml += `<div class="ctx-zlib-hint">Para descargar este EPUB al vuelo desde Z-Library, configura <code>zlibrary_remix_userid</code> y <code>zlibrary_remix_userkey</code> (o email/contraseña) en <code>config/secrets.json</code>.</div>`;
          }
        }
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

  /* =========================================================================
     6. SAGAS & "¿QUÉ LEO AHORA?" SOPHISTICATED DISCOVER VIEW
     ========================================================================= */
  const recState = {
    mode: "balanced",
    dismissed: new Set(),
    heroIndex: 0,
    visibleCount: 18,
    lastData: null,
    reqSeq: 0,
    showFavoritesDrawer: false,
    rouletteActive: false,
  };

  function bindDiscoverControls() {
    [
      "#pick-max-pages",
      "#pick-genre",
      "#pick-fiction",
      "#pick-lang",
      "#pick-mood",
      "#pick-min-rating",
      "#pick-min-months",
      "#pick-sort",
    ].forEach(sel => {
      $(sel)?.addEventListener("change", () => {
        recState.heroIndex = 0;
        recState.visibleCount = 18;
        recState.rouletteActive = false;
        fetchAndRenderRecommendations();
      });
    });

    $$("#pick-mode-pills .rec-mode-pill").forEach(btn => {
      btn.addEventListener("click", () => {
        const nextMode = btn.dataset.mode || "balanced";
        if (nextMode === recState.mode && !recState.rouletteActive) return;
        recState.mode = nextMode;
        recState.heroIndex = 0;
        recState.visibleCount = 18;
        recState.rouletteActive = false;
        $$("#pick-mode-pills .rec-mode-pill").forEach(b => {
          const active = b.dataset.mode === nextMode;
          b.classList.toggle("active", active);
          b.setAttribute("aria-selected", String(active));
        });
        fetchAndRenderRecommendations();
      });
    });

    $("#btn-pick-roulette")?.addEventListener("click", pickWeightedRoulette);

    $("#btn-pick-restore")?.addEventListener("click", () => {
      recState.dismissed.clear();
      recState.heroIndex = 0;
      recState.rouletteActive = false;
      ctx.showToast("Candidatos descartados restaurados");
      fetchAndRenderRecommendations();
    });

    $("#btn-pick-reset-filters")?.addEventListener("click", () => {
      ["#pick-max-pages", "#pick-min-rating", "#pick-min-months"].forEach(s => { if ($(s)) $(s).value = "0"; });
      ["#pick-genre", "#pick-fiction", "#pick-lang", "#pick-mood"].forEach(s => { if ($(s)) $(s).value = ""; });
      if ($("#pick-sort")) $("#pick-sort").value = "score";
      recState.heroIndex = 0;
      recState.visibleCount = 18;
      recState.rouletteActive = false;
      fetchAndRenderRecommendations();
    });

    $("#btn-pick-more")?.addEventListener("click", () => {
      recState.visibleCount += 18;
      if (recState.lastData) renderRecommendationGrid(recState.lastData);
    });
  }

  function renderDiscoverView() {
    const books = ctx.getBooks();
    const tbr = books.filter(b => b.shelf === "to-read");

    const genres = Array.from(new Set(tbr.map(b => b.primary_genre).filter(Boolean))).sort();
    const moods = Array.from(new Set(tbr.flatMap(b => b.hc_moods || []))).sort();
    fillSelectOnce("#pick-genre", genres, "Cualquier temática");
    fillSelectOnce("#pick-mood", moods, "Cualquier tono (Hardcover)");

    fetchAndRenderRecommendations();
    renderSeriesGrid();
  }

  function fillSelectOnce(sel, values, placeholder) {
    const el = $(sel);
    if (!el) return;
    const prev = el.value;
    el.innerHTML = `<option value="">${esc(placeholder)}</option>` + values.map(v => `<option value="${esc(v)}">${esc(v.charAt(0).toUpperCase() + v.slice(1))}</option>`).join("");
    if (values.includes(prev)) el.value = prev;
  }

  function hasActiveDiscoverFilters() {
    return (
      parseInt($("#pick-max-pages")?.value || "0", 10) > 0 ||
      Boolean($("#pick-genre")?.value) ||
      Boolean($("#pick-fiction")?.value) ||
      Boolean($("#pick-lang")?.value) ||
      Boolean($("#pick-mood")?.value) ||
      parseFloat($("#pick-min-rating")?.value || "0") > 0 ||
      parseInt($("#pick-min-months")?.value || "0", 10) > 0 ||
      ($("#pick-sort")?.value || "score") !== "score"
    );
  }

  async function fetchAndRenderRecommendations() {
    const seq = ++recState.reqSeq;
    const params = new URLSearchParams();
    params.set("mode", recState.mode);
    params.set("limit", "120");
    const maxPages = $("#pick-max-pages")?.value || "0";
    const genre = $("#pick-genre")?.value || "";
    const fiction = $("#pick-fiction")?.value || "";
    const lang = $("#pick-lang")?.value || "";
    const mood = $("#pick-mood")?.value || "";
    const minR = $("#pick-min-rating")?.value || "0";
    const minM = $("#pick-min-months")?.value || "0";
    const sortBy = $("#pick-sort")?.value || "score";

    if (maxPages && maxPages !== "0") params.set("max_pages", maxPages);
    if (genre) params.set("genre", genre);
    if (fiction !== "") params.set("fiction", fiction);
    if (lang) params.set("language", lang);
    if (mood) params.set("mood", mood);
    if (minR && minR !== "0") params.set("min_rating", minR);
    if (minM && minM !== "0") params.set("min_months", minM);
    if (sortBy && sortBy !== "score") params.set("sort", sortBy);
    if (recState.dismissed.size) {
      params.set("exclude", Array.from(recState.dismissed).join(","));
    }

    $("#btn-pick-reset-filters")?.classList.toggle("hidden", !hasActiveDiscoverFilters());
    const restoreBtn = $("#btn-pick-restore");
    if (restoreBtn) {
      restoreBtn.classList.toggle("hidden", recState.dismissed.size === 0);
      if (recState.dismissed.size > 0) {
        restoreBtn.textContent = `Restaurar descartados (${recState.dismissed.size})`;
      }
    }

    try {
      const res = await fetch(`/api/recommendations?${params.toString()}`);
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      if (seq !== recState.reqSeq) return;
      recState.lastData = data;
      renderRecommendationsAll(data);
    } catch (_) {
      if (seq !== recState.reqSeq) return;
      const grid = $("#pick-results");
      if (grid) grid.innerHTML = `<div class="muted">No se pudieron calcular las recomendaciones ahora mismo.</div>`;
    }
  }

  function renderRecommendationsAll(data) {
    const profile = data.profile || {};
    const modeInfo = (data.modes || {})[data.mode] || {};
    const descEl = $("#pick-mode-desc");
    if (descEl) descEl.textContent = modeInfo.description || "";

    const countEl = $("#pick-count");
    if (countEl) {
      const favLabel = profile.favorites_source === "goodreads_shelf"
        ? `${profile.favorites_count} favoritos en Goodreads`
        : `${profile.favorites_count} libros mejor valorados`;
      const dupNote = data.excluded_duplicates
        ? ` · ${data.excluded_duplicates} ya leído${data.excluded_duplicates === 1 ? "" : "s"} omitido${data.excluded_duplicates === 1 ? "" : "s"}`
        : "";
      countEl.textContent = `${data.total_candidates} candidatos en tu TBR · perfil basado en ${favLabel} y tus lecturas recientes${dupNote}`;
    }

    renderContextPanel(profile);

    const items = data.items || [];
    if (recState.heroIndex >= items.length) recState.heroIndex = 0;
    const heroItem = items[recState.heroIndex] || null;
    renderHeroSpotlight(heroItem, items.length, false);

    renderCuratedAngles(data);
    renderRecommendationGrid(data);
  }

  function renderContextPanel(profile) {
    const panel = $("#rec-context-panel");
    if (!panel) return;
    const insights = profile.insights || [];
    const favBooks = profile.favorites_books || [];
    const favMoods = profile.top_favorite_moods || [];
    const droughts = profile.drought_genres || [];

    if (!insights.length && !favBooks.length) {
      panel.classList.add("hidden");
      return;
    }

    const favTitle = profile.favorites_source === "goodreads_shelf"
      ? `Base: ${profile.favorites_count} favoritos de Goodreads`
      : `Base: ${profile.favorites_count} títulos mejor puntuados`;

    const insightChipsHtml = insights.map(ins => {
      const kindCls = ins.kind === "saturation" || ins.kind === "slump"
        ? "is-warm"
        : (ins.kind === "drought" || ins.kind === "nonfiction_gap" ? "is-positive" : "");
      return `
        <div class="rec-insight-item ${kindCls}">
          <div class="rec-insight-title">${esc(ins.title)}</div>
          <div class="rec-insight-detail">${esc(ins.detail)}</div>
        </div>
      `;
    }).join("");

    const droughtQuickHtml = droughts.length ? `
      <div class="rec-quick-row">
        <span class="muted text-xs">Filtrar género en pausa:</span>
        ${droughts.slice(0, 4).map(d => `
          <button type="button" class="rec-quick-chip" data-pick-genre="${esc(d.genre)}">${esc(d.genre)} <span class="mono">(${d.tbr_count})</span></button>
        `).join("")}
      </div>
    ` : "";

    const favDrawerHtml = favBooks.length ? `
      <div class="rec-fav-drawer ${recState.showFavoritesDrawer ? "" : "hidden"}" id="rec-fav-drawer">
        <div class="rec-fav-strip">
          ${favBooks.map(fb => `
            <button type="button" class="rec-fav-chip" data-open-book="${esc(fb.id)}" title="${esc(fb.title)} — ${esc(fb.author)}">
              <span class="rec-fav-chip-title">${esc(fb.title)}</span>
              <span class="rec-fav-chip-sub">${esc(fb.author)}</span>
            </button>
          `).join("")}
        </div>
        <div class="muted text-xs mt-8">Puedes añadir o quitar la etiqueta <span class="mono">favoritos</span> en Goodreads o desde la ficha de cualquier libro leído.</div>
      </div>
    ` : "";

    panel.classList.remove("hidden");
    panel.innerHTML = `
      <div class="rec-context-top">
        <div class="rec-fav-summary">
          <div class="rec-fav-head">
            <span class="rec-fav-badge">${ICONS.starFill}<span>${esc(favTitle)}</span></span>
            ${favMoods.length ? `<span class="rec-fav-dna">ADN: ${favMoods.slice(0, 5).map(m => `<span class="tag-mood">${esc(m.label)}</span>`).join("")}</span>` : ""}
          </div>
          ${favBooks.length ? `<button type="button" class="text-btn text-xs" id="btn-toggle-fav-drawer">${recState.showFavoritesDrawer ? "Ocultar favoritos" : "Ver libros base"}</button>` : ""}
        </div>
        ${favDrawerHtml}
      </div>
      ${insights.length ? `<div class="rec-insights-grid">${insightChipsHtml}</div>` : ""}
      ${droughtQuickHtml}
    `;

    $("#btn-toggle-fav-drawer")?.addEventListener("click", () => {
      recState.showFavoritesDrawer = !recState.showFavoritesDrawer;
      $("#rec-fav-drawer")?.classList.toggle("hidden", !recState.showFavoritesDrawer);
      const b = $("#btn-toggle-fav-drawer");
      if (b) b.textContent = recState.showFavoritesDrawer ? "Ocultar favoritos" : "Ver libros base";
    });

    panel.querySelectorAll("[data-open-book]").forEach(el => {
      el.addEventListener("click", () => ctx.openBook(el.dataset.openBook));
    });

    panel.querySelectorAll("[data-pick-genre]").forEach(btn => {
      btn.addEventListener("click", () => {
        const gSel = $("#pick-genre");
        if (gSel) {
          gSel.value = btn.dataset.pickGenre;
          recState.heroIndex = 0;
          recState.visibleCount = 18;
          recState.rouletteActive = false;
          fetchAndRenderRecommendations();
        }
      });
    });
  }

  function renderHeroSpotlight(item, totalCount, isRoulette) {
    const spotEl = $("#pick-spotlight");
    if (!spotEl) return;
    if (!item) {
      spotEl.classList.add("hidden");
      return;
    }

    const cover = item.cover_path
      ? `<img src="${esc(ctx.buildCoverSrc(item.cover_path, item.id))}" alt="${esc(item.title)}" data-cover-fallback="1" data-author="${esc(item.author || "")}" />`
      : `<div class="cover-fallback"><div class="cover-fallback-title">${esc(item.title)}</div><div class="cover-fallback-author">${esc(item.author || "")}</div></div>`;

    const hrsText = item.est_hours != null ? `≈ ${item.est_hours} h a tu ritmo` : "";
    const metaParts = [
      item.author,
      item.primary_genre,
      item.pages ? `${item.pages} págs.${hrsText ? ` (${hrsText})` : ""}` : "",
      langLabel(item.language || "es"),
      item.original_pub_year ? String(item.original_pub_year) : "",
    ].filter(Boolean);

    const extBits = [];
    if (item.hc_rating) extBits.push(`HC ${item.hc_rating}${item.hc_ratings_count ? ` (${item.hc_ratings_count})` : ""}`);
    else if (item.ext_rating) extBits.push(`Consenso ${item.ext_rating}`);
    if (item.date_added) extBits.push(`en TBR desde ${item.date_added.slice(0, 7)}`);

    const bd = item.breakdown || {};
    const bars = [
      { lbl: "ADN Favoritos", val: bd.favorites_dna ?? 0 },
      { lbl: "Momento lector", val: bd.recent_balance ?? 0 },
      { lbl: "Historial y gusto", val: bd.personal_taste ?? 0 },
      { lbl: "Consenso y TBR", val: bd.quality_readiness ?? 0 },
    ];

    const reasonsHtml = (item.reasons || []).map(r => `
      <li class="rec-reason-li">
        <span class="rec-reason-dot kind-${esc(r.kind || "taste")}"></span>
        <span>${esc(r.text)}</span>
      </li>
    `).join("");

    const cautionsHtml = (item.cautions || []).length ? `
      <div class="rec-cautions">
        ${item.cautions.map(c => `<span class="rec-caution-pill">Nota: ${esc(c)}</span>`).join("")}
      </div>
    ` : "";

    const anchorsHtml = (item.similar_favorites || []).length ? `
      <div class="rec-anchors">
        <span class="muted text-xs">Puente con tus favoritos:</span>
        ${item.similar_favorites.map(a => `<button type="button" class="hl-book-link rec-anchor-link" data-open-book="${esc(a.id)}">${esc(a.title)}</button>`).join('<span class="muted">·</span>')}
      </div>
    ` : "";

    const kicker = isRoulette
      ? `Elección ponderada`
      : (recState.heroIndex === 0 ? `Recomendación principal` : `Propuesta #${recState.heroIndex + 1}`);

    const writable = ctx.canWrite();

    spotEl.classList.remove("hidden");
    spotEl.innerHTML = `
      <div class="spotlight-inner rec-hero-inner">
        <div class="spotlight-cover" data-open-book="${esc(item.id)}" role="button" tabindex="0">${cover}</div>
        <div class="rec-hero-body">
          <div class="rec-hero-kicker-row">
            <span class="section-label">${esc(kicker)}</span>
            <span class="rec-score-pill" title="Puntuación compuesta sobre 100 según tu perfil">${Math.round(item.score)} % afinidad</span>
            ${item.owned_ready ? `<span class="rec-ready-pill">En tu colección</span>` : ""}
          </div>
          <h3 class="spotlight-title rec-hero-title" data-open-book="${esc(item.id)}">${esc(item.title)}</h3>
          <div class="muted text-sm mb-12">${esc(metaParts.join(" · "))}</div>

          <ul class="rec-reasons-list">${reasonsHtml}</ul>
          ${cautionsHtml}
          ${anchorsHtml}

          <div class="rec-breakdown-grid">
            ${bars.map(b => `
              <div class="rec-bd-item">
                <div class="rec-bd-head"><span>${esc(b.lbl)}</span><span class="mono">${b.val}</span></div>
                <div class="rec-bd-track"><div class="rec-bd-fill" style="width:${Math.max(4, Math.min(100, b.val))}%"></div></div>
              </div>
            `).join("")}
          </div>

          <div class="rec-hero-actions">
            <button type="button" class="btn-primary btn-sm" id="btn-spot-open">Abrir ficha</button>
            ${writable ? `<button type="button" class="btn-secondary btn-sm" id="btn-spot-start">Empezar a leer</button>` : ""}
            ${totalCount > 1 ? `<button type="button" class="btn-ghost btn-sm" id="btn-spot-next">Siguiente propuesta</button>` : ""}
            <button type="button" class="btn-ghost btn-sm" id="btn-spot-dismiss" title="Ocultar temporalmente durante esta sesión">Hoy no</button>
            ${extBits.length ? `<span class="muted mono text-xs rec-hero-ext">${esc(extBits.join(" · "))}</span>` : ""}
          </div>
        </div>
      </div>
    `;

    spotEl.querySelectorAll("[data-open-book]").forEach(el => {
      el.addEventListener("click", () => ctx.openBook(el.dataset.openBook));
    });
    $("#btn-spot-open")?.addEventListener("click", () => ctx.openBook(item.id));
    $("#btn-spot-next")?.addEventListener("click", () => {
      const items = recState.lastData?.items || [];
      if (!items.length) return;
      recState.rouletteActive = false;
      recState.heroIndex = (recState.heroIndex + 1) % Math.min(items.length, 15);
      renderHeroSpotlight(items[recState.heroIndex], items.length, false);
    });
    $("#btn-spot-dismiss")?.addEventListener("click", () => {
      recState.dismissed.add(item.id);
      recState.heroIndex = 0;
      recState.rouletteActive = false;
      ctx.showToast(`«${item.title}» descartado por hoy`);
      fetchAndRenderRecommendations();
    });
    $("#btn-spot-start")?.addEventListener("click", async () => {
      const btn = $("#btn-spot-start");
      if (!btn) return;
      btn.disabled = true;
      btn.textContent = "Guardando…";
      const todayIso = new Date().toISOString().slice(0, 10);
      try {
        const r = await fetch(`/api/books/${encodeURIComponent(item.id)}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ shelf: "currently-reading", date_started: todayIso }),
        });
        if (r.ok) {
          ctx.showToast(`«${item.title}» pasado a Leyendo ahora`);
          await ctx.reloadLibrary();
        } else {
          ctx.showToast("No se pudo actualizar el estado del libro");
          btn.disabled = false;
          btn.textContent = "Empezar a leer";
        }
      } catch (_) {
        ctx.showToast("Error de red al actualizar");
        btn.disabled = false;
        btn.textContent = "Empezar a leer";
      }
    });
  }

  function pickWeightedRoulette() {
    const items = recState.lastData?.items || [];
    if (!items.length) {
      ctx.showToast("No hay candidatos con los filtros actuales");
      return;
    }
    const pool = items.slice(0, Math.min(24, items.length));
    const currentId = items[recState.heroIndex]?.id;
    const filteredPool = pool.length > 1 ? pool.filter(x => x.id !== currentId) : pool;
    const weights = filteredPool.map(x => Math.pow(Math.max(10, x.score), 3));
    const totalW = weights.reduce((a, b) => a + b, 0);
    let rnd = Math.random() * totalW;
    let chosen = filteredPool[0];
    for (let i = 0; i < filteredPool.length; i++) {
      rnd -= weights[i];
      if (rnd <= 0) {
        chosen = filteredPool[i];
        break;
      }
    }
    recState.rouletteActive = true;
    const idx = items.findIndex(x => x.id === chosen.id);
    if (idx >= 0) recState.heroIndex = idx;
    renderHeroSpotlight(chosen, items.length, true);
    $("#pick-spotlight")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderCuratedAngles(data) {
    const wrap = $("#rec-angles-wrap");
    const grid = $("#rec-angles-grid");
    if (!wrap || !grid) return;
    const angles = data.curated_angles || [];
    if (!angles.length || hasActiveDiscoverFilters()) {
      wrap.classList.add("hidden");
      return;
    }
    wrap.classList.remove("hidden");
    grid.innerHTML = angles.map(a => {
      const it = a.item;
      const cover = it.cover_path
        ? `<img src="${esc(ctx.buildCoverSrc(it.cover_path, it.id))}" alt="${esc(it.title)}" loading="lazy" data-cover-fallback="1" data-author="${esc(it.author || "")}" />`
        : `<div class="cover-fallback"><div class="cover-fallback-title text-xs">${esc(it.title)}</div></div>`;
      const topReason = (it.reasons && it.reasons[0]) ? it.reasons[0].text : a.subtitle;
      return `
        <div class="rec-angle-card" data-book="${esc(it.id)}" tabindex="0">
          <div class="rec-angle-top">
            <span class="rec-angle-kicker">${esc(a.label)}</span>
            <span class="rec-score-mini mono">${Math.round(it.score)}%</span>
          </div>
          <div class="rec-angle-main">
            <div class="rec-mini-cover">${cover}</div>
            <div class="rec-angle-info">
              <div class="rec-angle-title">${esc(it.title)}</div>
              <div class="muted text-xs">${esc(it.author)}</div>
              <div class="muted mono text-xs mt-4">${esc(it.primary_genre || "")}${it.pages ? ` · ${it.pages} p.` : ""}</div>
            </div>
          </div>
          <div class="rec-angle-reason">${esc(topReason)}</div>
        </div>
      `;
    }).join("");

    grid.querySelectorAll(".rec-angle-card").forEach(el => {
      el.addEventListener("click", () => ctx.openBook(el.dataset.book));
      el.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          ctx.openBook(el.dataset.book);
        }
      });
    });
  }

  function renderRecommendationGrid(data) {
    const grid = $("#pick-results");
    const moreBtn = $("#btn-pick-more");
    if (!grid) return;

    const items = data.items || [];
    const shown = items.slice(0, recState.visibleCount);

    grid.innerHTML = shown.map((b, idx) => {
      const hrs = b.est_hours != null ? `${b.est_hours} h` : "—";
      const extR = b.ext_rating != null ? b.ext_rating.toFixed(2) : "—";
      const topReason = (b.reasons && b.reasons[0]) ? b.reasons[0].text : "";
      const cover = b.cover_path
        ? `<img src="${esc(ctx.buildCoverSrc(b.cover_path, b.id))}" alt="${esc(b.title)}" loading="lazy" data-cover-fallback="1" data-author="${esc(b.author || "")}" />`
        : `<div class="cover-fallback"><div class="cover-fallback-title text-xs">${esc(b.title)}</div></div>`;
      return `
        <div class="tbr-mini rec-card" data-book="${esc(b.id)}" tabindex="0">
          <div class="rec-card-top">
            <div class="rec-mini-cover">${cover}</div>
            <div class="rec-card-head">
              <div class="rec-card-badges">
                <span class="rec-rank-num mono">#${idx + 1}</span>
                <span class="rec-score-mini mono">${Math.round(b.score)}%</span>
                ${b.primary_badge ? `<span class="rec-badge-pill">${esc(b.primary_badge)}</span>` : ""}
              </div>
              <div class="tbr-mini-title">${esc(b.title)}</div>
              <div class="muted text-xs">${esc(b.author)}</div>
            </div>
            <button type="button" class="rec-card-dismiss" data-dismiss="${esc(b.id)}" data-title="${esc(b.title)}" title="Descartar por hoy" aria-label="Descartar ${esc(b.title)}">${ICONS.close}</button>
          </div>
          ${topReason ? `<div class="rec-card-reason">${esc(topReason)}</div>` : ""}
          <div class="tbr-mini-meta">
            <span>${esc(b.primary_genre || "Sin género")}</span>
            <span>${b.pages ? `${b.pages} p. (≈ ${hrs})` : "?"}</span>
            <span>Nota ${extR}</span>
            <span>${esc(langLabel(b.language || "es"))}</span>
          </div>
          ${(b.hc_moods && b.hc_moods.length) ? `<div class="row-actions mt-8">${b.hc_moods.slice(0, 3).map(m => `<span class="tag-mood">${esc(m)}</span>`).join("")}</div>` : ""}
        </div>
      `;
    }).join("") || `<div class="muted">Ningún libro pendiente cumple todos esos filtros</div>`;

    grid.querySelectorAll(".rec-card").forEach(el => {
      el.addEventListener("click", e => {
        if (e.target.closest(".rec-card-dismiss")) return;
        ctx.openBook(el.dataset.book);
      });
      el.addEventListener("keydown", e => {
        if ((e.key === "Enter" || e.key === " ") && !e.target.closest(".rec-card-dismiss")) {
          e.preventDefault();
          ctx.openBook(el.dataset.book);
        }
      });
    });

    grid.querySelectorAll(".rec-card-dismiss").forEach(btn => {
      btn.addEventListener("click", e => {
        e.stopPropagation();
        recState.dismissed.add(btn.dataset.dismiss);
        ctx.showToast(`«${btn.dataset.title}» descartado por hoy`);
        fetchAndRenderRecommendations();
      });
    });

    if (moreBtn) {
      const rem = items.length - shown.length;
      moreBtn.classList.toggle("hidden", rem <= 0);
      if (rem > 0) moreBtn.textContent = `Ver más candidatos (${rem} restantes)`;
    }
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
    }).join("") || `<div class="muted">No se detectaron sagas</div>`;

    grid.querySelectorAll("[data-book]").forEach(el => el.addEventListener("click", () => ctx.openBook(el.dataset.book)));
  }

  /* =========================================================================
     7. TEMPORAL ANALYTICS: WRAPPED + MONTHLY COVER TIMELINE + PARALLEL GANTT
     ========================================================================= */
  function renderTemporalStats(analytics) {
    const T = themeTokens();
    renderWrapped(analytics.wrapped || { years: [], by_year: {} });
    renderMonthlyTimeline(analytics.monthly_timeline || { years: [], by_year: {} });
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
                    ${b.cover_path ? `<img src="${esc(ctx.buildCoverSrc(b.cover_path, b.id))}" alt="${esc(b.title)}" data-cover-fallback="1" data-author="${esc(b.author || "")}" />` : `<div class="cover-fallback"><div class="cover-fallback-title text-xs">${esc(b.title)}</div></div>`}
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
        if (info.best_month) {
          const bmName = MONTH_NAMES[info.best_month.month - 1].toLowerCase();
          const bmLbl = info.best_month.books_count === 1 ? "libro" : "libros";
          const bmPages = info.best_month.pages ? `, ${info.best_month.pages.toLocaleString("es-ES")} págs.` : "";
          parts.push(`Mes pico: ${bmName} (${info.best_month.books_count} ${bmLbl}${bmPages})`);
        }
        statsEl.textContent = parts.join(" · ");
      }

      const months = info.months || [];
      const maxPages = Math.max(0, ...months.map(m => m.pages || 0));
      const maxBooks = Math.max(1, ...months.map(m => m.books_count || 0));

      wrap.innerHTML = `
        <div class="mt-grid">
          ${months.map(m => {
            const mName = MONTH_NAMES[m.month - 1] || `Mes ${m.month}`;
            const isEmpty = !m.books_count;
            const ratio = maxPages > 0 ? (m.pages || 0) / maxPages : (m.books_count || 0) / maxBooks;
            const barPct = isEmpty ? 0 : Math.max(6, Math.round(ratio * 100));
            const countLbl = m.books_count === 1 ? "1 libro" : `${m.books_count} libros`;
            const metaBits = [];
            if (!isEmpty) {
              metaBits.push(`<span class="mt-count">${countLbl}</span>`);
              if (m.pages > 0) metaBits.push(`${m.pages.toLocaleString("es-ES")} p.`);
              if (m.avg_rating != null) metaBits.push(`media ${m.avg_rating}`);
            }

            const coversHtml = isEmpty
              ? `<div class="mt-empty">Sin lecturas terminadas</div>`
              : `<div class="mt-covers">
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
                          ${b.cover_path
                            ? `<img src="${esc(ctx.buildCoverSrc(b.cover_path, b.id))}" alt="" loading="lazy" data-cover-fallback="1" data-author="${esc(b.author || "")}" />`
                            : `<span class="cover-fallback"><span class="cover-fallback-title mt-fallback-title">${esc(b.title)}</span></span>`}
                          ${rating != null ? `<span class="mt-rating">${esc(rating)}</span>` : ""}
                        </span>
                      </button>
                    `;
                  }).join("")}
                </div>`;

            return `
              <div class="mt-month${isEmpty ? " is-empty" : ""}">
                <div class="mt-month-head">
                  <span class="mt-month-name">${esc(mName)}</span>
                  <span class="mt-month-meta">${isEmpty ? "—" : metaBits.join(" · ")}</span>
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
          return `<strong>${esc(it.title)}</strong><br/>${esc(it.author)}<br/>${it.start} → ${it.end} (<b>${it.duration_days} días</b>)<br/>${esc(it.platform)}${it.decimal_rating ? `, nota ${it.decimal_rating}` : ""}`;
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

  return {
    init,
    bindOcrInModal,
    renderHighlightActionBar,
    bindHighlightActions,
    openShareQuoteModal,
    openShareBookModal,
    closeShareQuoteModal,
    renderDiscoverView,
    renderTemporalStats,
    resizeTemporal,
  };
})();
