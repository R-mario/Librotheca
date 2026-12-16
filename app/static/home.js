/* Inicio · paso 1.2: «Leyendo ahora» con velo ambiental de la portada y «Pulso del año». */
window.NivolaHome = (() => {
  const $ = sel => document.querySelector(sel);
  const MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
  const SHORT = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sept", "oct", "nov", "dic"];
  const INITIALS = ["E", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
  const MARKERS = [["blue", "Petróleo"], ["yellow", "Ámbar"], ["green", "Malva"], ["red", "Rosa"], ["none", "Sin marcador"]];
  const fmt = n => Number(n).toLocaleString("es-ES", { useGrouping: "always" });
  const ICON = {
    quote: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7h4v4c0 3-1.5 5-4 6"/><path d="M14 7h4v4c0 3-1.5 5-4 6"/></svg>',
    pen: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/></svg>',
    check: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>',
    alert: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v5"/><path d="M12 16.5v.01"/></svg>',
    arrow: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>',
    none: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 18 18 6"/></svg>',
  };

  let ctx, esc;
  let currentId = null;
  let goalEditing = false;
  let veilFront = "a";
  const ambCache = new Map();
  const saveQueue = new Map();

  /* ---------------- Utilidades ---------------- */
  const today = () => new Date();
  const isoDay = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const parseDay = s => {
    const m = /^(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?/.exec(String(s || ""));
    return m ? new Date(+m[1], +m[2] - 1, +(m[3] || 1)) : null;
  };
  const shortDate = d => `${d.getDate()} ${SHORT[d.getMonth()]}`;
  function relativeDay(s) {
    const d = parseDay(s);
    if (!d) return "";
    const days = Math.round((new Date(today().toDateString()) - new Date(d.toDateString())) / 864e5);
    if (days <= 0) return "hoy";
    if (days === 1) return "ayer";
    if (days < 7) return `hace ${days} días`;
    return `el ${shortDate(d)}`;
  }
  const visitor = () => ctx.state().viewingOther;
  const canWrite = () => ctx.canWrite();

  function splitTitle(b) {
    let title = String(b.title || "");
    const extra = [];
    const series = /\s*\(([^()]+?),?\s*#(\d+(?:\.\d+)?)\)\s*$/.exec(title);
    if (series) {
      title = title.slice(0, series.index);
      extra.push(`${series[1].trim()} ${series[2]}`);
    }
    const colon = title.indexOf(": ");
    if (colon > 0 && colon < title.length - 2) {
      extra.unshift(title.slice(colon + 2));
      title = title.slice(0, colon);
    }
    return { title, sub: [b.author, ...extra].filter(Boolean).join(" · ") };
  }

  function progressOf(b) {
    const pages = b.pages || 0;
    let pct = b.reading_percent ?? b.diary_percent ?? b.kobo_percent_read;
    let page = b.reading_page;
    if (page == null && pct != null && pages) page = Math.round(pages * pct / 100);
    if (pct == null && page != null && pages) pct = 100 * page / pages;
    return { pages, page: page ?? 0, pct: pct ?? 0, known: page != null || pct != null };
  }

  /* ---------------- Color ambiental ---------------- */
  function rgb2hsl(r, g, b) {
    r /= 255; g /= 255; b /= 255;
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
    let h = 0, s = 0;
    const l = (mx + mn) / 2;
    if (mx !== mn) {
      const d = mx - mn;
      s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
      h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      h *= 60;
    }
    return [h, s, l];
  }

  // Tono dominante con color de la portada. Si apenas tiene color (o no se puede leer), niebla petróleo.
  const MIST = { h: 188, s: 0.22 };
  function extractAmbient(img) {
    try {
      const w = 40, h = 60;
      const cv = document.createElement("canvas");
      cv.width = w; cv.height = h;
      const cx = cv.getContext("2d", { willReadFrequently: true });
      cx.drawImage(img, 0, 0, w, h);
      const d = cx.getImageData(0, 0, w, h).data;
      const buckets = Array.from({ length: 24 }, () => ({ w: 0, h: 0, s: 0 }));
      let total = 0;
      for (let i = 0; i < d.length; i += 4) {
        const [hh, s, l] = rgb2hsl(d[i], d[i + 1], d[i + 2]);
        if (l < 0.1 || l > 0.93 || s < 0.18) continue;
        const wt = s * s * (1 - Math.abs(l - 0.5) * 1.4);
        if (wt <= 0) continue;
        const bk = buckets[Math.floor(hh / 15) % 24];
        bk.w += wt; bk.h += hh * wt; bk.s += s * wt; total += wt;
      }
      if (total < w * h * 0.005) return MIST;
      const best = buckets.reduce((a, b) => (b.w > a.w ? b : a));
      return { h: best.h / best.w, s: best.s / best.w };
    } catch (_) {
      return MIST;
    }
  }

  function ambientFor(book) {
    const img = $("#now-cover img");
    const key = `${book.id}|${book.cover_path || book.cover_url || ""}`;
    if (ambCache.has(key)) return Promise.resolve(ambCache.get(key));
    if (!img) return Promise.resolve(MIST);
    return new Promise(resolve => {
      const done = () => {
        const a = img.naturalWidth ? extractAmbient(img) : MIST;
        ambCache.set(key, a);
        resolve(a);
      };
      if (img.complete) done();
      else {
        img.addEventListener("load", done, { once: true });
        img.addEventListener("error", () => resolve(MIST), { once: true });
      }
    });
  }

  function veilCss(a) {
    const paper = document.documentElement.dataset.theme === "paper" || document.documentElement.dataset.theme === "light";
    const s = Math.min(a.s, 0.55);
    const h = a.h.toFixed(0);
    const color = paper ? `hsl(${h} ${Math.min(s * 110, 52).toFixed(0)}% 76%)` : `hsl(${h} ${(s * 85).toFixed(0)}% 30%)`;
    const shadow = paper ? `hsl(${h} ${(s * 60).toFixed(0)}% 28% / .35)` : `hsl(${h} ${(s * 70).toFixed(0)}% 6% / .8)`;
    const peak = paper ? 0.88 : 0.78;
    // Gradiente suavizado de varias paradas, desde la esquina de la portada: nunca un halo
    const stops = [[0, 1], [14, 0.86], [28, 0.66], [42, 0.45], [56, 0.27], [70, 0.13], [84, 0.04], [100, 0]]
      .map(([p, k]) => `color-mix(in srgb, ${color} ${Math.round(peak * k * 100)}%, transparent) ${p}%`).join(", ");
    return { bg: `radial-gradient(130% 115% at 6% 0%, ${stops}), var(--surface)`, shadow };
  }

  async function paintVeil(book, animate) {
    const a = book ? await ambientFor(book) : MIST;
    const now = $("#home-now");
    const front = now?.querySelector(`.now-veil[data-v="${veilFront}"]`);
    const back = now?.querySelector(`.now-veil[data-v="${veilFront === "a" ? "b" : "a"}"]`);
    if (!front || !back) return;
    const v = veilCss(a);
    now.style.setProperty("--amb-shadow", v.shadow);
    if (animate) {
      back.style.background = v.bg;
      back.classList.add("on");
      front.classList.remove("on");
      veilFront = veilFront === "a" ? "b" : "a";
    } else {
      front.style.background = v.bg;
    }
  }

  /* ---------------- Leyendo ahora ---------------- */
  function readingBooks() {
    return ctx.state().books
      .filter(b => b.shelf === "currently-reading")
      .sort((a, b) => String(b.reading_updated_at || b.reading_since || b.date_added || "")
        .localeCompare(String(a.reading_updated_at || a.reading_since || a.date_added || "")));
  }

  function renderNow({ veilFrom = null } = {}) {
    const box = $("#home-now");
    if (!box) return;
    const books = readingBooks();
    if (!books.some(b => b.id === currentId)) currentId = books[0]?.id || null;
    const book = books.find(b => b.id === currentId);
    const veils = '<div class="now-veil on" data-v="a" aria-hidden="true"></div><div class="now-veil" data-v="b" aria-hidden="true"></div>';
    veilFront = "a";
    box.classList.toggle("is-empty", !book);
    box.innerHTML = veils + (book ? nowHtml(book, books) : emptyHtml());
    if (book) bindNow(book);
    else bindEmpty();
    if (veilFrom) box.querySelector('.now-veil[data-v="a"]').style.background = veilFrom;
    paintVeil(book, Boolean(veilFrom));
  }

  function nowHtml(b, books) {
    const { title, sub } = splitTitle(b);
    const since = parseDay(b.reading_since);
    const write = canWrite();
    return `
      <div class="now-inner">
        <button type="button" class="now-cover" id="now-cover" data-book="${esc(b.id)}" aria-label="Abrir la ficha de ${esc(b.title)}">${ctx.buildCoverImgHtml(b)}</button>
        <div class="now-body">
          <div class="now-head">
            <div class="now-eyebrow"><span class="now-dot" aria-hidden="true"></span>Leyendo ahora${since ? `<span class="now-sep" aria-hidden="true">·</span><span>desde el ${shortDate(since)}</span>` : ""}</div>
            <h1 class="now-title" id="now-title"><button type="button" class="now-title-link" data-book="${esc(b.id)}">${esc(title)}</button></h1>
            <p class="now-sub">${esc(sub)}</p>
          </div>
          <div class="now-progress" id="now-progress">${progressHtml(b, write)}</div>
          ${write ? actionsHtml(b) : ""}
          <div class="now-finish hidden" id="now-finish">${ICON.check}<span>Has llegado a la última página</span><button type="button" class="btn-secondary btn-sm" id="now-done">Marcar como leído</button></div>
          ${quoteHtml(b)}
        </div>
      </div>
      ${books.length > 1 ? `
        <div class="now-others" role="tablist" aria-label="Libros en curso">
          <span class="now-others-label">En curso</span>
          ${books.map(o => {
            const p = progressOf(o);
            return `<button type="button" role="tab" class="now-tab" data-book="${esc(o.id)}" aria-selected="${o.id === b.id}">
              <span class="now-tab-cover" aria-hidden="true">${ctx.buildCoverImgHtml(o, { lazy: true })}</span>
              <span class="now-tab-text"><b>${esc(splitTitle(o).title)}</b><small class="mono">${p.known ? `${Math.round(p.pct)} %` : "—"}</small></span>
            </button>`;
          }).join("")}
        </div>` : ""}`;
  }

  function progressHtml(b, write) {
    const p = progressOf(b);
    const byPages = p.pages > 0;
    const value = byPages ? p.page : Math.round(p.pct);
    const max = byPages ? p.pages : 100;
    const left = byPages ? p.pages - p.page : null;
    const upd = b.reading_updated_at
      ? `${byPages ? "Última página apuntada" : "Último avance apuntado"} ${relativeDay(b.reading_updated_at)}`
      : (write ? "Aún no has apuntado por dónde vas" : "");
    return `
      <div class="now-figures">
        <span class="now-page mono" id="now-page">${fmt(value)}</span>
        <span class="now-total mono">${byPages ? `/ ${fmt(p.pages)} págs` : "%"}</span>
        ${byPages ? `<span class="now-pct mono"><b id="now-pct">${Math.round(p.pct)}</b> %</span>` : ""}
      </div>
      ${write
        ? `<input type="range" class="progress-range" id="now-range" min="0" max="${max}" step="1" value="${value}" aria-label="${byPages ? "Página actual" : "Porcentaje leído"}" aria-valuetext="${byPages ? `Página ${value} de ${max}` : `${value} %`}" />`
        : `<div class="now-track" aria-hidden="true"><span style="width:${Math.min(100, p.pct)}%"></span></div>`}
      <div class="now-meta"><span id="now-left">${left == null ? "" : left > 0 ? `${visitor() ? "Le" : "Te"} quedan ${fmt(left)} páginas` : "Sin páginas por delante"}</span><span id="now-upd">${esc(upd)}</span></div>`;
  }

  function actionsHtml(b) {
    const byPages = (b.pages || 0) > 0;
    return `
      <div class="now-actions">
        <button type="button" class="btn-primary" id="now-quote">${ICON.quote}Apuntar cita</button>
        ${byPages ? '<button type="button" class="btn-secondary" id="now-plus"><span class="mono">+10</span> págs</button>' : ""}
        <button type="button" class="btn-secondary" id="now-update" aria-expanded="false" aria-controls="now-pop">${ICON.pen}${byPages ? "Actualizar página" : "Actualizar avance"}</button>
        <div class="now-pop" id="now-pop" role="dialog" aria-label="${byPages ? "Actualizar página" : "Actualizar avance"}">
          <label for="now-pop-input">${byPages ? "¿Por qué página vas?" : "¿Qué porcentaje llevas?"}</label>
          <div class="now-pop-row">
            <input type="number" id="now-pop-input" class="mono" min="0" max="${byPages ? b.pages : 100}" inputmode="numeric" />
            <button type="button" class="btn-secondary" id="now-pop-save">Guardar</button>
          </div>
          <p class="now-pop-hint">Entre 0 y ${fmt(byPages ? b.pages : 100)}. Intro para guardar</p>
        </div>
      </div>`;
  }

  function quoteHtml(b) {
    const q = b.last_highlight;
    if (!q || !q.quote) return "";
    const color = ctx.markerColor(q.color);
    const text = esc(q.quote);
    const count = b.highlight_count || 1;
    const body = color === "none" ? text : `<mark>${text}</mark>`;
    return `
      <div class="now-quote hl-color-${color}">
        <div class="now-quote-label">${visitor() ? "Su última cita" : "Tu última cita"}<span class="mono">${q.page_number ? `p. ${q.page_number} · ` : ""}${count} en este libro</span></div>
        <blockquote class="now-quote-text"><span class="quote-open" aria-hidden="true">«</span>${body}»</blockquote>
      </div>`;
  }

  function emptyHtml() {
    const books = ctx.state().books;
    const pending = books
      .filter(b => b.shelf === "to-read")
      .sort((a, b) => String(b.date_added || "").localeCompare(String(a.date_added || "")));
    const picks = pending.slice(0, 3);
    const other = visitor();
    return `
      <div class="now-empty">
        <div>
          <div class="now-eyebrow"><span class="now-dot is-idle" aria-hidden="true"></span>Leyendo ahora</div>
          <h1 class="now-empty-title" id="now-title">${other ? "No está leyendo nada ahora mismo" : "No tienes ningún libro entre manos"}</h1>
          ${other ? "" : `<p class="now-empty-lead">${picks.length ? "Elige el siguiente entre tus pendientes o busca cualquier libro con" : "Busca cualquier libro con"} <kbd class="kbd-key">Ctrl K</kbd></p>`}
        </div>
        ${picks.length ? `
          <div>
            <p class="now-empty-label">Añadidos hace poco a ${other ? "sus" : "tus"} pendientes</p>
            <div class="now-pendings">
              ${picks.map(b => `
                <button type="button" class="now-pending" data-book="${esc(b.id)}">
                  <span class="now-pending-cover" aria-hidden="true">${ctx.buildCoverImgHtml(b, { lazy: true })}</span>
                  <span class="now-pending-text"><b>${esc(b.title)}</b><small>${esc(b.author || "")}</small>${b.pages ? `<span class="mono">${fmt(b.pages)} págs</span>` : ""}</span>
                </button>`).join("")}
            </div>
          </div>
          <div class="now-empty-foot">
            <button type="button" class="btn-ghost btn-sm" id="now-all-pending">Ver ${pending.length === 1 ? "el pendiente" : `los ${fmt(pending.length)} pendientes`}</button>
            ${other ? "" : '<button type="button" class="btn-ghost btn-sm" id="now-recommend">Que me recomiende uno</button>'}
          </div>` : ""}
      </div>`;
  }

  function bindEmpty() {
    $("#home-now").querySelectorAll(".now-pending").forEach(el => el.addEventListener("click", () => ctx.openBook(el.dataset.book)));
    $("#now-all-pending")?.addEventListener("click", () => ctx.showPending());
    $("#now-recommend")?.addEventListener("click", () => ctx.switchView("discover"));
  }

  function bindNow(b) {
    const box = $("#home-now");
    box.querySelectorAll("[data-book].now-cover, .now-title-link").forEach(el => el.addEventListener("click", () => ctx.openBook(b.id)));
    box.querySelectorAll(".now-tab").forEach(t => t.addEventListener("click", () => {
      if (t.dataset.book === currentId) return;
      currentId = t.dataset.book;
      // El velo anterior se funde con el del libro nuevo
      const prevVeil = box.querySelector(`.now-veil[data-v="${veilFront}"]`)?.style.background || null;
      box.querySelector(".now-inner")?.classList.add("is-leaving");
      setTimeout(() => {
        renderNow({ veilFrom: prevVeil });
        box.querySelector(".now-inner")?.classList.add("is-entering");
        box.querySelector(`.now-tab[data-book="${CSS.escape(currentId)}"]`)?.focus();
      }, 160);
    }));
    box.querySelector(".now-others")?.addEventListener("keydown", e => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      const tabs = [...box.querySelectorAll(".now-tab")];
      const i = tabs.indexOf(document.activeElement);
      if (i < 0) return;
      tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length].focus();
    });
    syncFinish(b);
    if (!canWrite()) return;

    const range = $("#now-range");
    const byPages = (b.pages || 0) > 0;
    let dragFrom = null;
    const syncFill = () => {
      ctx.syncRangeFill(range);
      const v = +range.value;
      $("#now-page").textContent = fmt(v);
      range.setAttribute("aria-valuetext", byPages ? `Página ${v} de ${b.pages}` : `${v} %`);
      if (byPages) {
        $("#now-pct").textContent = Math.round(100 * v / b.pages);
        const left = b.pages - v;
        $("#now-left").textContent = left > 0 ? `Te quedan ${fmt(left)} páginas` : "Sin páginas por delante";
      }
      $("#now-finish").classList.toggle("hidden", !(byPages ? v >= b.pages : v >= 100));
    };
    syncFill();
    range.addEventListener("pointerdown", () => { dragFrom = dragFrom ?? currentValue(b); });
    range.addEventListener("keydown", () => { dragFrom = dragFrom ?? currentValue(b); });
    range.addEventListener("input", syncFill);
    range.addEventListener("change", () => {
      const from = dragFrom ?? currentValue(b);
      dragFrom = null;
      queueSave(b, +range.value, from);
    });
    $("#now-plus")?.addEventListener("click", () => {
      const from = currentValue(b);
      const to = Math.min(b.pages, +range.value + 10);
      range.value = to;
      syncFill();
      queueSave(b, to, saveQueue.get(b.id)?.from ?? from);
    });

    const pop = $("#now-pop"), trigger = $("#now-update"), input = $("#now-pop-input");
    const openPop = open => {
      pop.classList.toggle("open", open);
      trigger.setAttribute("aria-expanded", String(open));
      if (open) {
        input.value = range.value;
        setTimeout(() => input.select(), 30);
        document.addEventListener("pointerdown", outside, true);
      } else {
        document.removeEventListener("pointerdown", outside, true);
      }
    };
    const outside = e => { if (!pop.contains(e.target) && e.target !== trigger && !trigger.contains(e.target)) openPop(false); };
    const commit = () => {
      const max = byPages ? b.pages : 100;
      const v = Math.round(Number(input.value));
      if (!Number.isFinite(v) || v < 0 || v > max) {
        input.setAttribute("aria-invalid", "true");
        input.focus();
        return;
      }
      input.removeAttribute("aria-invalid");
      const from = currentValue(b);
      range.value = v;
      syncFill();
      openPop(false);
      trigger.focus();
      queueSave(b, v, from, 0);
    };
    trigger.addEventListener("click", () => openPop(!pop.classList.contains("open")));
    $("#now-pop-save").addEventListener("click", commit);
    input.addEventListener("keydown", e => {
      if (e.key === "Enter") { e.preventDefault(); commit(); }
      if (e.key === "Escape") { e.preventDefault(); openPop(false); trigger.focus(); }
    });

    $("#now-quote").addEventListener("click", () => openQuoteDialog(b, +range.value));
    $("#now-done")?.addEventListener("click", async e => {
      e.currentTarget.disabled = true;
      const ok = await ctx.changeShelf(b, "read", { date_read: isoDay(today()) });
      if (ok) ctx.toast(`«${splitTitle(b).title}» pasa a leídos`);
      else e.currentTarget.disabled = false;
    });
  }

  function syncFinish(b) {
    const p = progressOf(b);
    $("#now-finish")?.classList.toggle("hidden", !(canWrite() && p.known && (p.pages ? p.page >= p.pages : p.pct >= 100)));
  }

  function currentValue(b) {
    const p = progressOf(b);
    return b.pages ? p.page : Math.round(p.pct);
  }

  /* Guardado del avance: agrupa los toques seguidos de «+10 págs» en una sola entrada del diario. */
  function queueSave(b, value, from, delay = 700) {
    const prev = saveQueue.get(b.id);
    clearTimeout(prev?.timer);
    const origin = prev ? prev.from : from;
    if (value === origin) { saveQueue.delete(b.id); return; }
    const timer = setTimeout(() => {
      saveQueue.delete(b.id);
      saveProgress(b, value, origin);
    }, delay);
    saveQueue.set(b.id, { timer, from: origin });
  }

  async function saveProgress(b, value, from) {
    const byPages = (b.pages || 0) > 0;
    const snapshot = {
      reading_page: b.reading_page, reading_percent: b.reading_percent, reading_updated_at: b.reading_updated_at,
      diary_percent: b.diary_percent, progress_count: b.progress_count,
    };
    const body = byPages ? { page: value } : { percent: value };
    let entry;
    try {
      const res = await fetch(`/api/books/${encodeURIComponent(b.id)}/progress`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      entry = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(entry.error || "No se pudo guardar el avance");
    } catch (err) {
      ctx.toast(err.message || "Error de red al guardar el avance");
      renderNow();
      return;
    }
    const pct = byPages ? 100 * value / b.pages : value;
    Object.assign(b, {
      reading_page: byPages ? value : b.reading_page,
      reading_percent: pct,
      diary_percent: pct,
      reading_updated_at: entry.created_at,
      progress_count: (b.progress_count || 0) + 1,
    });
    if (!b.reading_since) b.reading_since = isoDay(today());
    refreshProgress(b);
    ctx.onBooksChanged();
    ctx.toast(byPages ? `Vas por la página ${fmt(value)}` : `Llevas el ${value} %`, {
      action: "Deshacer",
      onAction: async () => {
        const res = await fetch(`/api/progress/${encodeURIComponent(entry.id)}`, { method: "DELETE" }).catch(() => null);
        if (!res?.ok) { ctx.toast("No se pudo deshacer el avance"); return; }
        Object.assign(b, snapshot);
        refreshProgress(b);
        ctx.onBooksChanged();
        ctx.toast(byPages ? `Vuelves a la página ${fmt(from)}` : `Vuelves al ${from} %`);
      },
    });
  }

  function refreshProgress(b) {
    if (b.id === currentId) renderNow();
  }

  /* ---------------- Apuntar cita ---------------- */
  let quoteBook = null;
  function setupQuoteDialog() {
    const dlg = $("#quote-dialog");
    if (!dlg) return;
    $("#quote-dialog-marker").innerHTML = MARKERS.map(([c, label]) => `
      <button type="button" class="marker-swatch marker-${c}" data-color="${c}" aria-pressed="${c === "yellow"}" aria-label="${label}" title="${label}">${c === "none" ? ICON.none : ""}</button>`).join("");
    $("#quote-dialog-marker").addEventListener("click", e => {
      const btn = e.target.closest(".marker-swatch");
      if (!btn) return;
      $("#quote-dialog-marker").querySelectorAll(".marker-swatch").forEach(x => x.setAttribute("aria-pressed", String(x === btn)));
    });
    const close = () => dlg.close();
    $("#quote-dialog-close").addEventListener("click", close);
    $("#quote-dialog-cancel").addEventListener("click", close);
    dlg.addEventListener("click", e => { if (e.target === dlg) close(); });
    dlg.addEventListener("close", () => $("#now-quote")?.focus());
    $("#quote-form").addEventListener("submit", async e => {
      e.preventDefault();
      const b = quoteBook;
      const text = $("#quote-dialog-text").value.trim();
      if (!b || !text) { $("#quote-dialog-text").focus(); return; }
      const save = $("#quote-dialog-save");
      if (save.disabled) return;
      save.disabled = true;
      const color = $("#quote-dialog-marker [aria-pressed=true]")?.dataset.color || "yellow";
      const page = parseInt($("#quote-dialog-page").value, 10) || null;
      try {
        const res = await fetch(`/api/books/${encodeURIComponent(b.id)}/highlights`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ quote: text, color, page_number: page }),
        });
        const hl = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(hl.error || "No se pudo guardar la cita");
        dlg.close();
        await ctx.reloadLibrary();
        ctx.toast(page ? `Cita guardada en la página ${page}` : "Cita guardada", {
          action: "Deshacer",
          onAction: async () => {
            const del = await fetch(`/api/highlights/${encodeURIComponent(hl.id)}`, { method: "DELETE" }).catch(() => null);
            if (!del?.ok) { ctx.toast("No se pudo deshacer la cita"); return; }
            await ctx.reloadLibrary();
            ctx.toast("Cita eliminada");
          },
        });
      } catch (err) {
        ctx.toast(err.message || "Error de red al guardar la cita");
      } finally {
        save.disabled = false;
      }
    });
  }

  function openQuoteDialog(b, page) {
    quoteBook = b;
    const { title } = splitTitle(b);
    $("#quote-dialog-cover").innerHTML = ctx.buildCoverImgHtml(b);
    $("#quote-dialog-book").textContent = `${title}${b.author ? ` · ${b.author}` : ""}`;
    $("#quote-dialog-text").value = "";
    $("#quote-dialog-page").value = b.pages && page > 0 ? page : "";
    $("#quote-dialog-page").max = b.pages || 100000;
    $("#quote-dialog").showModal();
    $("#quote-dialog-text").focus();
  }

  /* ---------------- Pulso del año ---------------- */
  function yearStats(books, year, upTo) {
    const months = new Array(12).fill(0);
    let pages = 0, ytd = 0, ytdPages = 0;
    for (const b of books) {
      if (b.shelf !== "read") continue;
      const d = parseDay(b.date_read);
      if (!d || d.getFullYear() !== year) continue;
      months[d.getMonth()]++;
      pages += b.pages || 0;
      const same = new Date(year, upTo.getMonth(), upTo.getDate());
      if (d <= same) { ytd++; ytdPages += b.pages || 0; }
    }
    const cum = [];
    months.reduce((n, v, i) => (cum[i] = n + v), 0);
    return { cum, total: cum[11], pages, ytd, ytdPages };
  }

  function renderPulse() {
    const aside = $("#home-pulse");
    if (!aside) return;
    const st = ctx.state();
    const show = st.hasStats && st.books.some(b => b.shelf === "read");
    aside.classList.toggle("hidden", !show);
    $("#home-top")?.classList.toggle("has-pulse", show);
    if (!show) { aside.innerHTML = ""; return; }
    const now = today();
    const year = now.getFullYear();
    const cur = yearStats(st.books, year, now);
    const prev = yearStats(st.books, year - 1, now);
    const endOfYear = new Date(year, 11, 31);
    const daysLeft = Math.round((endOfYear - new Date(now.toDateString())) / 864e5);
    aside.innerHTML = `
      <div class="pulse-head">
        <h2 id="pulse-title">Pulso de ${year}</h2>
        <span class="mono">${shortDate(now)} · ${daysLeft ? `${daysLeft === 1 ? "queda 1 día" : `quedan ${daysLeft} días`}` : "último día"}</span>
      </div>
      <div class="card pulse-card" id="pulse-goal">${goalHtml(cur, prev, year, daysLeft)}</div>
      ${prev.total ? `<div class="card pulse-card">${compareHtml(cur, prev, year, now)}</div>` : ""}
      ${annualHtml(year, cur)}`;
    bindPulse(year, cur);
  }

  function goalHtml(cur, prev, year, daysLeft) {
    const goal = Number(ctx.state().readingGoals?.[String(year)] || 0);
    const read = cur.ytd;
    const write = canWrite();
    const other = visitor();
    if (!goal) {
      return `
        <h3 class="pulse-card-title">Reto de ${year}</h3>
        <p class="pulse-text">${other ? "No tiene reto este año." : "No te has puesto reto este año."} ${other ? "Ha" : "Has"} leído <b class="mono">${fmt(read)}</b> ${read === 1 ? "libro" : "libros"}${prev.total ? `. En ${year - 1} ${other ? "terminó" : "terminaste"} <span class="mono">${fmt(prev.total)}</span>` : ""}</p>
        ${write ? `<button type="button" class="btn-secondary btn-sm" id="goal-set">Ponerme un reto</button>` : ""}
        ${write ? `<div class="goal-edit${goalEditing ? "" : " hidden"}" id="goal-edit">${stepperHtml(Math.max(prev.total || 0, read + 1, 12))}</div>` : ""}`;
    }
    const n = Math.max(goal, read);
    const left = goal - read;
    const dayOfYear = Math.max(1, Math.round((new Date(today().toDateString()) - new Date(year, 0, 1)) / 864e5) + 1);
    const projected = read + (read / dayOfYear) * daysLeft;
    let line;
    if (left <= 0) {
      line = `<span class="goal-ok">${ICON.check}</span><span>Reto cumplido${read > goal ? ` y ${fmt(read - goal)} de propina` : ""}</span>`;
    } else if (projected >= goal) {
      line = `<span class="goal-ok">${ICON.check}</span><span>${left === 1 ? "Falta" : "Faltan"} <span class="mono">${fmt(left)}</span> en <span class="mono">${fmt(daysLeft)}</span> días <span class="muted">· a ${other ? "su" : "tu"} ritmo ${other ? "llega" : "llegas"}</span></span>`;
    } else {
      const every = daysLeft / left;
      line = `<span class="goal-warn">${ICON.alert}</span><span>${left === 1 ? "Falta" : "Faltan"} <span class="mono">${fmt(left)}</span> en <span class="mono">${fmt(daysLeft)}</span> días <span class="muted">· ${every >= 1 ? `uno cada ${every.toLocaleString("es-ES", { maximumFractionDigits: 1 })} días` : `${(left / Math.max(1, daysLeft)).toLocaleString("es-ES", { maximumFractionDigits: 1 })} al día`}</span></span>`;
    }
    const ticks = n <= 60
      ? `<div class="goal-ticks" style="grid-template-columns:repeat(${n > 25 ? Math.ceil(n / 2) : n},1fr)" aria-hidden="true">${Array.from({ length: n }, (_, i) => `<i class="${i < Math.min(read, goal) ? "done" : i < read ? "over" : ""}"></i>`).join("")}</div>`
      : `<div class="now-track goal-track" aria-hidden="true"><span style="width:${Math.min(100, 100 * read / goal)}%"></span></div>`;
    return `
      <h3 class="pulse-card-title">Reto de ${year}${write ? '<button type="button" class="btn-ghost btn-sm" id="goal-change">Cambiar</button>' : ""}</h3>
      <div class="goal-figures" role="img" aria-label="${fmt(read)} de ${fmt(goal)} libros"><span class="goal-read mono">${fmt(read)}</span><span class="goal-of mono">de ${fmt(goal)} libros</span></div>
      ${ticks}
      <div class="goal-line">${line}</div>
      ${write ? `<div class="goal-edit${goalEditing ? "" : " hidden"}" id="goal-edit">${stepperHtml(goal, true)}</div>` : ""}`;
  }

  function stepperHtml(value, canRemove = false) {
    return `
      <div class="goal-stepper" role="group" aria-label="Libros del reto">
        <button type="button" data-step="-1" aria-label="Uno menos">−</button>
        <input type="number" class="mono" id="goal-input" min="1" max="1000" value="${value}" aria-label="Libros del reto" inputmode="numeric" />
        <button type="button" data-step="1" aria-label="Uno más">+</button>
      </div>
      <button type="button" class="btn-secondary btn-sm" id="goal-save">Guardar</button>
      ${canRemove ? '<button type="button" class="btn-ghost btn-sm" id="goal-remove">Quitar reto</button>' : '<button type="button" class="btn-ghost btn-sm" id="goal-cancel">Cancelar</button>'}`;
  }

  function compareHtml(cur, prev, year, now) {
    const diff = cur.ytd - prev.ytd;
    const other = visitor();
    const lead = diff === 0
      ? `${other ? "Va" : "Vas"} al mismo ritmo que en ${year - 1}`
      : `${other ? "Lleva" : "Llevas"} <b class="mono">${fmt(Math.abs(diff))}</b> ${Math.abs(diff) === 1 ? "libro" : "libros"} ${diff > 0 ? "más" : "menos"} que a estas alturas de ${year - 1}`;
    // Último cambio de líder en los meses ya cerrados
    let flip = "";
    const m = now.getMonth();
    for (let i = m - 1; i >= 0; i--) {
      const ahead = cur.cum[i] > prev.cum[i], behind = cur.cum[i] < prev.cum[i];
      if (diff < 0 && ahead) { flip = `${other ? "Iba" : "Ibas"} por delante hasta ${MONTHS[i]}`; break; }
      if (diff > 0 && behind) { flip = `${other ? "Adelantó" : "Adelantaste"} a ${year - 1} en ${MONTHS[i + 1]}`; break; }
    }
    const pagesLine = `Páginas: <span class="mono">${fmt(cur.ytdPages)}</span> frente a <span class="mono">${fmt(prev.ytdPages)}</span>`;
    return `
      <h3 class="pulse-card-title">Frente a ${year - 1}</h3>
      <p class="cmp-lead">${lead}</p>
      <p class="cmp-sub">${flip ? `${flip}. ` : ""}${pagesLine}</p>
      <div class="cmp-chart" id="cmp-chart">${chartSvg(cur, prev, year, now)}</div>
      <div class="cmp-legend" aria-hidden="true"><span><i class="is-now"></i>${year}</span><span><i class="is-prev"></i>${year - 1}</span></div>`;
  }

  function chartSvg(cur, prev, year, now) {
    const W = 320, H = 148, L = 4, R = 30, T = 10, B = 20, iw = W - L - R, ih = H - T - B;
    const top = Math.max(prev.total, cur.ytd, 1);
    const step = top <= 12 ? 4 : top <= 30 ? 10 : top <= 60 ? 20 : top <= 150 ? 50 : 100;
    const max = Math.ceil(top / step) * step;
    const x = mm => L + iw * mm / 12, y = v => T + ih * (1 - v / max);
    const m = now.getMonth();
    const todayX = m + (now.getDate() / new Date(year, m + 1, 0).getDate());
    const pPrev = [[0, 0], ...prev.cum.map((v, i) => [i + 1, v])];
    const pCur = [[0, 0], ...cur.cum.slice(0, m).map((v, i) => [i + 1, v]), [todayX, cur.ytd]];
    const path = pts => pts.map(([a, v], i) => `${i ? "L" : "M"}${x(a).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Libros acumulados por mes: ${year} frente a ${year - 1}">`;
    for (let v = 0; v <= max; v += step) s += `<line class="cmp-grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/>`;
    INITIALS.forEach((t, i) => { s += `<text class="cmp-axis" x="${x(i + 0.5)}" y="${H - 4}" text-anchor="middle">${t}</text>`; });
    s += `<line class="cmp-today" x1="${x(todayX)}" x2="${x(todayX)}" y1="${T}" y2="${T + ih}"/>`;
    s += `<path class="cmp-prev" d="${path(pPrev)}"/><path class="cmp-now" d="${path(pCur)}"/>`;
    s += `<circle class="cmp-dot" cx="${x(todayX)}" cy="${y(cur.ytd)}" r="3.5"/>`;
    const prevY = y(prev.total), curY = y(cur.ytd);
    const near = Math.abs(prevY - curY) < 12 && x(todayX) > x(11);
    s += `<text class="cmp-lab is-prev" x="${x(12) + 6}" y="${prevY + 4}">${fmt(prev.total)}</text>`;
    s += `<text class="cmp-lab is-now" x="${x(todayX) + 6}" y="${curY + (near ? 14 : 4)}">${fmt(cur.ytd)}</text>`;
    s += `<line class="cmp-cursor" id="cmp-cursor" x1="0" x2="0" y1="${T}" y2="${T + ih}"/>`;
    for (let i = 0; i <= m; i++) s += `<rect class="cmp-hit" data-m="${i}" x="${x(i)}" y="${T}" width="${iw / 12}" height="${ih}"/>`;
    return s + '</svg><div class="cmp-tip" id="cmp-tip" aria-hidden="true"></div>';
  }

  function bindChart(year, cur, prev) {
    const box = $("#cmp-chart");
    if (!box) return;
    const svg = box.querySelector("svg"), tip = $("#cmp-tip"), cursor = $("#cmp-cursor");
    const now = today();
    const W = 320, L = 4, iw = 320 - 4 - 30;
    svg.querySelectorAll(".cmp-hit").forEach(r => r.addEventListener("pointerenter", () => {
      const m = +r.dataset.m;
      const isNow = m === now.getMonth();
      const a = isNow ? cur.ytd : cur.cum[m];
      const b = isNow ? prev.ytd : prev.cum[m];
      const label = isNow ? `${MONTHS[m][0].toUpperCase()}${MONTHS[m].slice(1)}, hasta hoy` : `${MONTHS[m][0].toUpperCase()}${MONTHS[m].slice(1)}`;
      tip.innerHTML = `<b>${label}</b><span>${year}<i class="mono">${fmt(a)}</i></span><span>${year - 1}<i class="mono">${fmt(b)}</i></span>`;
      const px = ((L + iw * (m + 1) / 12) / W) * svg.clientWidth;
      tip.style.left = `${Math.min(Math.max(px, 64), svg.clientWidth - 64)}px`;
      tip.classList.add("show");
      cursor.setAttribute("x1", L + iw * (m + 1) / 12);
      cursor.setAttribute("x2", L + iw * (m + 1) / 12);
      cursor.classList.add("show");
    }));
    svg.addEventListener("pointerleave", () => { tip.classList.remove("show"); cursor.classList.remove("show"); });
  }

  function annualHtml(year, cur) {
    const wrapped = ctx.state().analytics?.wrapped;
    const byYear = wrapped?.by_year || {};
    const y = byYear[String(year)]?.books_count ? String(year) : (byYear[String(year - 1)]?.books_count ? String(year - 1) : null);
    if (!y) return "";
    const data = byYear[y];
    const books = ctx.state().coverBooks;
    const fan = (data.top_books || []).map(t => books.get(t.id)).filter(Boolean).slice(0, 3).reverse();
    const fives = (data.finished_ids || []).map(id => books.get(id)).filter(b => b && (b.decimal_rating || b.my_rating) >= 5).length;
    const facts = [`${fmt(data.books_count)} ${data.books_count === 1 ? "libro" : "libros"}`];
    if (fives) facts.push(`${fmt(fives)} de cinco estrellas`);
    if (data.highlights_created) facts.push(`${fmt(data.highlights_created)} ${data.highlights_created === 1 ? "cita" : "citas"}`);
    const list = facts.length > 1 ? `${facts.slice(0, -1).join(", ")} y ${facts.at(-1)}` : facts[0];
    return `
      <div class="card pulse-card pulse-annual">
        ${fan.length ? `<div class="annual-fan" aria-hidden="true">${fan.map(b => `<span>${ctx.buildCoverImgHtml(b, { lazy: true })}</span>`).join("")}</div>` : ""}
        <div>
          <h3 class="annual-title">Anuario Nivola ${y}</h3>
          <p class="pulse-text">${visitor() ? "Su" : "Tu"} año contado como una revista: ${list}</p>
          <button type="button" class="btn-secondary btn-sm" id="pulse-annual" data-year="${y}">Abrir el anuario${ICON.arrow}</button>
        </div>
      </div>`;
  }

  function bindPulse(year, cur) {
    const st = ctx.state();
    const prev = yearStats(st.books, year - 1, today());
    bindChart(year, cur, prev);
    $("#pulse-annual")?.addEventListener("click", e => ctx.openAnnual(e.currentTarget.dataset.year));
    const showEdit = () => { goalEditing = true; renderPulse(); $("#goal-input")?.select(); };
    $("#goal-set")?.addEventListener("click", showEdit);
    $("#goal-change")?.addEventListener("click", () => {
      goalEditing = !goalEditing;
      renderPulse();
      if (goalEditing) $("#goal-input")?.select();
      else $("#goal-change")?.focus();
    });
    const input = $("#goal-input");
    if (!input) return;
    $("#goal-edit").querySelectorAll("[data-step]").forEach(btn => btn.addEventListener("click", () => {
      input.value = Math.max(1, Math.min(1000, (parseInt(input.value, 10) || 0) + Number(btn.dataset.step)));
    }));
    input.addEventListener("keydown", e => {
      if (e.key === "Enter") { e.preventDefault(); saveGoal(year, parseInt(input.value, 10) || 0); }
      if (e.key === "Escape") { goalEditing = false; renderPulse(); }
    });
    $("#goal-save")?.addEventListener("click", () => saveGoal(year, parseInt(input.value, 10) || 0));
    $("#goal-remove")?.addEventListener("click", () => saveGoal(year, 0));
    $("#goal-cancel")?.addEventListener("click", () => { goalEditing = false; renderPulse(); $("#goal-set")?.focus(); });
  }

  async function saveGoal(year, target) {
    if (target < 0 || target > 1000) return;
    const ok = await ctx.saveGoal(String(year), target);
    if (!ok) return;
    goalEditing = false;
    renderPulse();
    ($("#goal-change") || $("#goal-set"))?.focus();
  }

  /* ---------------- API ---------------- */
  function init(config) {
    ctx = config;
    esc = config.esc;
    setupQuoteDialog();
    new MutationObserver(() => {
      const b = readingBooks().find(x => x.id === currentId);
      paintVeil(b, false);
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  function render() {
    renderNow();
    renderPulse();
  }

  // La ficha de libro reutiliza el mismo tono ambiental de la portada
  return { init, render, renderPulse, ambient: img => (img?.naturalWidth ? extractAmbient(img) : MIST) };
})();
