/* Estadísticas de Lectura — Chart.js & ECharts */

window.LibraryAnalytics = (function () {
  const chartInstances = [];
  const echartInstances = [];

  let renderSeq = 0;

  function clearCharts() {
    while (chartInstances.length) {
      try { chartInstances.pop().destroy(); } catch (_) {}
    }
    while (echartInstances.length) {
      try { echartInstances.pop().dispose(); } catch (_) {}
    }
    window.MiLibrotecaFeatures?.disposeTemporal?.();
  }

  function bindCardActivate(el, fn) {
    el.addEventListener("click", fn);
    el.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fn();
      }
    });
  }

  function resize() {
    echartInstances.forEach(ec => {
      try { ec.resize(); } catch (_) {}
    });
    window.MiLibrotecaFeatures?.resizeTemporal();
  }

  function themeTokens() {
    const theme = document.documentElement.getAttribute("data-theme") || "ink";
    const isLight = theme === "paper" || theme === "light";
    const css = getComputedStyle(document.documentElement);
    const v = (name, fallback) => (css.getPropertyValue(name) || "").trim() || fallback;

    return {
      isLight,
      text: v("--text", isLight ? "#121418" : "#eef0f4"),
      textSec: v("--text-secondary", isLight ? "#4b5260" : "#a7aebc"),
      muted: v("--text-muted", isLight ? "#656d7d" : "#788090"),
      mutedSoft: isLight ? "rgba(101, 109, 125, 0.32)" : "rgba(120, 128, 144, 0.34)",
      grid: v("--border", isLight ? "rgba(18, 20, 24,0.095)" : "rgba(238, 240, 244,0.085)"),
      primary: v("--accent", isLight ? "#117885" : "#26a6b5"),
      primarySoft: isLight ? "rgba(17, 120, 133, 0.14)" : "rgba(38, 166, 181, 0.18)",
      secondary: v("--series-2", isLight ? "#6b7383" : "#7d8696"),
      secondarySoft: isLight ? "rgba(107, 115, 131, 0.36)" : "rgba(125, 134, 150, 0.38)",
      positive: v("--positive", isLight ? "#1c7d52" : "#3eb87f"),
      negative: v("--negative", isLight ? "#b82e2e" : "#e05252"),
      indigo: v("--series-3", isLight ? "#4f7f88" : "#5f8d96"),
      neutralMid: isLight ? "#a3a9b4" : "#4a515d",
      neutralSoft: isLight ? "#cdd1d8" : "#2c313a",
      hlYellow: v("--hl-yellow", isLight ? "#a86f12" : "#e0b25e"),
      hlGreen: v("--hl-green", isLight ? "#6e5ba6" : "#a897d6"),
      hlBlue: v("--hl-blue", isLight ? "#1f7f8a" : "#6cc3cc"),
      hlRed: v("--hl-red", isLight ? "#b04d68" : "#db8fa2"),
      bgTooltip: v("--bg-card", isLight ? "#ffffff" : "#181b20"),
      borderTooltip: v("--border-strong", isLight ? "rgba(18, 20, 24,0.20)" : "rgba(238, 240, 244,0.18)"),
      heatRamp: isLight
        ? ["#eceef2", "#b5d0d7", "#7eb3bc", "#4896a0", "#117885"]
        : ["#21252c", "#22454e", "#246670", "#258693", "#26a6b5"],
    };
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function mkChart(canvasId, config) {
    const el = document.getElementById(canvasId);
    if (!el || el.closest(".hidden") || typeof Chart === "undefined") return null;
    const c = new Chart(el.getContext("2d"), config);
    chartInstances.push(c);
    return c;
  }

  function mkEChart(divId, option, onClick) {
    const el = document.getElementById(divId);
    if (!el || el.closest(".hidden") || typeof echarts === "undefined") return null;
    const ec = echarts.init(el);
    ec.setOption(option);
    if (onClick) ec.on("click", onClick);
    echartInstances.push(ec);
    return ec;
  }

  // Filter before Chart.js/ECharts measure their containers. A missing source
  // removes its card, its empty grid and the corresponding section link.
  function showAvailableCharts(books, read, data) {
    const byId = id => document.getElementById(id);
    const dated = read.some(b => b.date_read);
    const rated = read.some(b => b.decimal_rating || b.my_rating);
    const compared = read.filter(b => (b.decimal_rating || b.my_rating) && (b.average_rating || b.consensus_rating || b.hc_rating));
    const langs = data.language_comparison?.summary || [];
    const multi = data.multi_ratings || {};
    const anti = data.anti_library || {};
    const available = {
      "monthly-timeline": data.monthly_timeline?.years?.length,
      "ec-gantt": data.gantt_reads?.length,
      "ch-years": dated,
      "ch-ratings": rated,
      "ec-length-rating": read.some(b => b.pages && (b.decimal_rating || b.my_rating)),
      "ch-genres": read.some(b => b.primary_genre),
      "ch-platforms": new Set(read.map(b => b.platform).filter(Boolean)).size > 1,
      "ch-length-buckets": read.some(b => b.pages),
      "ch-months": dated,
      "ec-contrarian": compared.length,
      "contrarian-highlights": compared.some(b => (b.decimal_rating || b.my_rating) !== (b.average_rating || b.consensus_rating || b.hc_rating)),
      "ec-circadian": data.circadian?.timestamped_highlights,
      "ch-progress-deciles": data.progress_deciles?.some(Boolean),
      "dnf-stats": data.dnf?.count || data.dnf?.paused,
      "ch-colors": Object.keys(data.colors?.counts || {}).length,
      "ch-speed": data.reading_speed?.measured_books,
      "ch-density": books.some(b => b.highlight_count >= 3 && b.highlight_density > 0),
      "ch-decades": read.some(b => b.original_pub_year),
      "ch-countries": read.some(b => b.author_country),
      "author-diversity-box": read.length,
      "ch-languages": langs.length > 1,
      "ec-constellation": data.constellation?.some(item => item.genre !== "Otros"),
      "ch-tbr-vs-read": anti.count && read.length && books.some(b => b.primary_genre),
      "tbr-oldest-grid": anti.oldest_waiting?.length,
      "ch-multi-ratings": Object.entries(multi.counts || {}).filter(([k, v]) => k !== "me" && v).length > 1,
      "ch-hc-moods": multi.moods?.length,
      "hc-gr-divergences": multi.hc_vs_gr_divergences?.length,
      "lang-comparison-table": langs.length > 1,
      "ch-lang-years": langs.length > 1 && dated,
      "ch-lang-metrics": langs.filter(l => l.count >= 2 && l.avg_rating).length > 1,
      "ch-lang-genres": langs.length > 1 && read.some(b => b.primary_genre),
    };
    for (const [id, visible] of Object.entries(available)) {
      byId(id)?.closest(".chart-card")?.classList.toggle("hidden", !visible);
    }
    const root = byId("view-analytics");
    root.querySelectorAll(".charts-grid").forEach(grid => {
      const n = grid.querySelectorAll(".chart-card:not(.hidden)").length;
      grid.classList.toggle("hidden", !n);
      grid.classList.toggle("single-chart", n === 1);
      grid.classList.toggle("two-charts", n === 2 && grid.classList.contains("three-col"));
    });
    let groups = 0;
    for (const heading of root.querySelectorAll(".an-section-title")) {
      let visible = false;
      for (let el = heading.nextElementSibling; el && !el.matches("h2"); el = el.nextElementSibling) {
        if (el.matches(".chart-card:not(.hidden),.charts-grid:not(.hidden)")) visible = true;
      }
      if (visible) groups++;
      heading.classList.toggle("hidden", !visible);
      root.querySelector(`a[href="#${heading.id}"]`)?.classList.toggle("hidden", !visible);
    }
    root.querySelector(".analytics-anchors").classList.toggle("hidden", groups < 2);
    byId("analytics-empty").classList.toggle("hidden", groups > 0);
    return groups > 0;
  }

  async function render(books, analytics, openBookFn) {
    const seq = ++renderSeq;
    clearCharts();
    if ((typeof Chart === "undefined" || typeof echarts === "undefined") && window.ensureChartLibs) {
      try {
        await window.ensureChartLibs("both");
      } catch (_) {}
      if (seq !== renderSeq) return;
      const view = document.getElementById("view-analytics");
      if (!view || !view.classList.contains("active")) return;
    }
    const T = themeTokens();
    const isMobile = window.innerWidth <= 640;
    const shortLbl = (s, max) => {
      const str = String(s ?? "");
      return str.length > max ? str.slice(0, max - 1) + "…" : str;
    };

    if (typeof Chart !== "undefined") {
      Chart.defaults.font.family = '"IBM Plex Mono", ui-monospace, SFMono-Regular, monospace';
      Chart.defaults.font.size = isMobile ? 10.5 : 11.5;
      Chart.defaults.color = T.muted;
    }

    const readBooks = books.filter(b => b.shelf === "read");

    const scopeEl = document.getElementById("an-scope-badge");
    if (scopeEl) {
      const totalPages = readBooks.reduce((a, b) => a + (b.pages || 0), 0);
      scopeEl.textContent = readBooks.length ? `${readBooks.length} ${readBooks.length === 1 ? "leído" : "leídos"}` + (totalPages ? ` · ${totalPages.toLocaleString("es-ES")} páginas` : "") : "";
    }

    if (!showAvailableCharts(books, readBooks, analytics)) return;

    const tooltipCommon = {
      confine: true,
      backgroundColor: T.bgTooltip,
      borderColor: T.borderTooltip,
      borderWidth: 1,
      textStyle: { color: T.text, fontSize: 12 },
      extraCssText: T.isLight ? "box-shadow: 0 4px 14px rgba(18, 20, 24,0.08);" : "box-shadow: none;",
    };

    if (window.MiLibrotecaFeatures) {
      window.MiLibrotecaFeatures.renderTemporalStats(analytics);
    }

    // 1. Evolución anual (libros + páginas)
    const byYear = {};
    readBooks.forEach(b => {
      const y = b.date_read ? b.date_read.slice(0, 4) : null;
      if (!y || !/^\d{4}$/.test(y)) return;
      byYear[y] = byYear[y] || { books: 0, pages: 0 };
      byYear[y].books += 1;
      byYear[y].pages += (b.pages || 0);
    });
    const years = Object.keys(byYear).sort();
    const hasPages = years.some(y => byYear[y].pages > 0);
    mkChart("ch-years", {
      type: "bar",
      data: {
        labels: years,
        datasets: [
          {
            label: "Libros leídos",
            data: years.map(y => byYear[y].books),
            backgroundColor: T.primary,
            borderRadius: 3,
            yAxisID: "y",
          },
          ...(hasPages ? [{
            label: "Páginas",
            data: years.map(y => byYear[y].pages || null),
            type: "line",
            borderColor: T.positive,
            backgroundColor: T.positive,
            tension: 0.25,
            pointRadius: 3.5,
            borderWidth: 2,
            yAxisID: "y1",
          }] : []),
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: hasPages, labels: { color: T.muted, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { ticks: { color: T.muted, precision: 0 }, grid: { color: T.grid }, title: { display: true, text: "Libros", color: T.muted } },
          y1: { display: hasPages, position: "right", ticks: { color: T.positive }, grid: { drawOnChartArea: false }, title: { display: true, text: "Páginas", color: T.positive } },
        },
      },
    });

    // 2. Distribución de puntuaciones (Estrellas vs Decimal)
    const decBuckets = ["1", "1.5", "2", "2.5", "3", "3.5", "4", "4.5", "5"];
    const decCounts = Object.fromEntries(decBuckets.map(k => [k, 0]));
    const grCounts = Object.fromEntries(decBuckets.map(k => [k, 0]));
    readBooks.forEach(b => {
      if (b.my_rating > 0) grCounts[String(b.my_rating)] = (grCounts[String(b.my_rating)] || 0) + 1;
      if (b.decimal_rating) {
        const rounded = Math.round(b.decimal_rating * 2) / 2;
        const k = String(rounded);
        if (k in decCounts) decCounts[k] += 1;
      }
    });
    mkChart("ch-ratings", {
      type: "bar",
      data: {
        labels: decBuckets,
        datasets: [
          { label: "Nota decimal", data: decBuckets.map(k => decCounts[k]), backgroundColor: T.primary, borderRadius: 3 },
          { label: "Estrellas Goodreads", data: decBuckets.map(k => grCounts[k]), backgroundColor: T.secondarySoft, borderRadius: 3 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: T.muted, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    // 3. Temáticas + nota media por género
    const genreAgg = Object.create(null);
    readBooks.forEach(b => {
      if (!b.primary_genre) return;
      const g = b.primary_genre;
      genreAgg[g] = genreAgg[g] || { count: 0, ratingSum: 0, rated: 0, fiction: b.is_fiction };
      genreAgg[g].count += 1;
      const rVal = b.decimal_rating || b.my_rating;
      if (rVal) {
        genreAgg[g].ratingSum += rVal;
        genreAgg[g].rated += 1;
      }
    });
    const genreEntries = Object.entries(genreAgg).sort((a, b) => b[1].count - a[1].count);
    mkChart("ch-genres", {
      type: "bar",
      data: {
        labels: genreEntries.map(([g]) => isMobile ? shortLbl(g, 18) : g),
        datasets: [
          {
            label: "Libros leídos",
            data: genreEntries.map(([, v]) => v.count),
            backgroundColor: genreEntries.map(([, v]) => (v.fiction === 0 ? T.secondary : T.primary)),
            borderRadius: 3,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              afterLabel: ctx => {
                const v = genreEntries[ctx.dataIndex][1];
                const avg = v.rated ? (v.ratingSum / v.rated).toFixed(2) : "—";
                return `Media: ${avg} (${v.fiction === 0 ? "No ficción" : "Ficción"})`;
              },
            },
          },
        },
        scales: {
          x: { ticks: { color: T.muted }, grid: { color: T.grid } },
          y: { ticks: { color: T.textSec, font: { size: 11.5 } }, grid: { display: false } },
        },
      },
    });

    // 4. Longitud vs Puntuación (ECharts scatter clickable)
    const lrPoints = readBooks
      .filter(b => b.pages && (b.decimal_rating || b.my_rating))
      .map(b => ({
        value: [b.pages, b.decimal_rating || b.my_rating, b.highlight_count || 0],
        name: b.title,
        author: b.author,
        genre: b.primary_genre,
        bookId: b.id,
        itemStyle: { color: b.is_fiction === 0 ? T.secondary : T.primary, opacity: 0.82 },
      }));
    mkEChart(
      "ec-length-rating",
      {
        tooltip: {
          ...tooltipCommon,
          formatter: p => {
            const d = p.data;
            return `<strong>${esc(d.name)}</strong><br/>${esc(d.author)}<br/>${d.value[0]} págs., nota <b>${d.value[1]}</b><br/><span style="opacity:.7">${esc(d.genre)}</span>`;
          },
        },
        grid: { left: isMobile ? 38 : 46, right: isMobile ? 14 : 20, top: 18, bottom: 40 },
        xAxis: {
          name: "Páginas",
          nameLocation: "middle",
          nameGap: 24,
          type: "value",
          axisLabel: { color: T.muted },
          nameTextStyle: { color: T.muted },
          splitLine: { lineStyle: { color: T.grid } },
        },
        yAxis: {
          name: "Nota",
          min: 0.5,
          max: 5.2,
          axisLabel: { color: T.muted },
          nameTextStyle: { color: T.muted },
          splitLine: { lineStyle: { color: T.grid } },
        },
        series: [
          {
            type: "scatter",
            symbolSize: d => Math.max(8, Math.min(24, 8 + Math.sqrt(d[2] || 0) * 1.05)),
            data: lrPoints,
          },
        ],
      },
      p => { if (p.data && p.data.bookId) openBookFn(p.data.bookId); }
    );

    // 5. Formatos de lectura
    const platCounts = {};
    readBooks.forEach(b => {
      const p = b.platform || "Físico";
      platCounts[p] = (platCounts[p] || 0) + 1;
    });
    const platKeys = Object.keys(platCounts);
    const catPalette = [T.primary, T.secondary, T.indigo, T.neutralMid, T.neutralSoft];
    mkChart("ch-platforms", {
      type: "doughnut",
      data: {
        labels: platKeys,
        datasets: [{
          data: platKeys.map(k => platCounts[k]),
          backgroundColor: catPalette,
          borderWidth: 0,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: { legend: { position: "bottom", labels: { color: T.muted, boxWidth: 10 } } },
      },
    });

    // 6. Distribución por extensión
    const lenBuckets = [
      { label: "< 180 p", fn: p => p < 180 },
      { label: "180–320 p", fn: p => p >= 180 && p < 320 },
      { label: "320–500 p", fn: p => p >= 320 && p < 500 },
      { label: "500–750 p", fn: p => p >= 500 && p < 750 },
      { label: "≥ 750 p", fn: p => p >= 750 },
    ];
    mkChart("ch-length-buckets", {
      type: "bar",
      data: {
        labels: lenBuckets.map(x => x.label),
        datasets: [{
          label: "Libros",
          data: lenBuckets.map(x => readBooks.filter(b => b.pages && x.fn(b.pages)).length),
          backgroundColor: T.secondary,
          borderRadius: 3,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    // 7. Estacionalidad por meses
    const mNames = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
    const mCounts = new Array(12).fill(0);
    readBooks.forEach(b => {
      if (b.date_read && b.date_read.length >= 7) {
        const m = parseInt(b.date_read.slice(5, 7), 10);
        if (m >= 1 && m <= 12) mCounts[m - 1] += 1;
      }
    });
    mkChart("ch-months", {
      type: "bar",
      data: {
        labels: mNames,
        datasets: [{ label: "Libros terminados", data: mCounts, backgroundColor: T.primary, borderRadius: 3 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    // 8. Criterio personal vs comunidad (Goodreads o consenso externo Hardcover/Open Library)
    const hasGR = readBooks.some(b => b.average_rating);
    const refLabel = hasGR ? "Media Goodreads" : "Consenso externo";
    const refShort = hasGR ? "GR" : "Media";
    const cSub = document.getElementById("contrarian-chart-sub");
    if (cSub) {
      cSub.textContent = hasGR
        ? "Por encima de la diagonal: valorados más alto que Goodreads; por debajo: más crítico"
        : "Comparado frente al consenso externo (Hardcover y Open Library). Por encima: más entusiasta; por debajo: más crítico";
    }
    const cListSub = document.getElementById("contrarian-list-sub");
    if (cListSub) {
      cListSub.textContent = hasGR
        ? "Desviaciones más amplias respecto a la media de Goodreads"
        : "Desviaciones más amplias respecto al consenso externo";
    }

    const contrarianBooks = readBooks
      .map(b => {
        const ref = b.average_rating || b.consensus_rating || b.hc_rating || null;
        const mine = b.decimal_rating || b.my_rating || null;
        if (!mine || !ref) return null;
        const delta = b.rating_delta != null ? b.rating_delta : +(mine - ref).toFixed(2);
        return { ...b, _mine: mine, _ref: ref, _delta: delta };
      })
      .filter(Boolean);

    const xVals = contrarianBooks.map(b => b._ref);
    const xMin = xVals.length ? Math.max(1.5, Math.min(3.2, Math.floor((Math.min(...xVals) - 0.1) * 5) / 5)) : 3.2;
    const xMax = xVals.length ? Math.min(5.0, Math.max(4.8, Math.ceil((Math.max(...xVals) + 0.1) * 5) / 5)) : 4.8;

    const contrarianPts = contrarianBooks.map(b => ({
      value: [b._ref, b._mine, b._delta],
      name: b.title,
      author: b.author,
      bookId: b.id,
      itemStyle: { color: b._delta >= 0.4 ? T.positive : (b._delta <= -0.5 ? T.negative : T.primary), opacity: 0.84 },
    }));
    mkEChart(
      "ec-contrarian",
      {
        tooltip: {
          ...tooltipCommon,
          formatter: p => {
            const d = p.data;
            if (!d || !d.name) return "";
            const sign = d.value[2] >= 0 ? "+" : "";
            return `<strong>${esc(d.name)}</strong><br/>${esc(d.author)}<br/>${refLabel}: <b>${d.value[0]}</b>, Tu nota: <b>${d.value[1]}</b><br/>Diferencia: <b>${sign}${d.value[2]}</b>`;
          },
        },
        grid: { left: isMobile ? 38 : 48, right: isMobile ? 14 : 24, top: 34, bottom: 42 },
        xAxis: {
          name: refLabel,
          nameLocation: "middle",
          nameGap: 26,
          min: xMin,
          max: xMax,
          axisLabel: { color: T.muted },
          nameTextStyle: { color: T.muted },
          splitLine: { lineStyle: { color: T.grid } },
        },
        yAxis: {
          name: "Tu nota",
          nameGap: 14,
          min: 0.5,
          max: 5.2,
          axisLabel: { color: T.muted },
          nameTextStyle: { color: T.muted },
          splitLine: { lineStyle: { color: T.grid } },
        },
        series: [
          {
            type: "line",
            symbol: "none",
            silent: true,
            animation: false,
            lineStyle: { type: "dashed", color: T.muted, width: 1.2 },
            data: [[xMin, xMin], [xMax, xMax]],
          },
          {
            type: "scatter",
            symbolSize: d => Math.max(8, Math.min(18, 8 + Math.abs(d[2] || 0) * 5.5)),
            data: contrarianPts,
          },
        ],
      },
      p => { if (p.data && p.data.bookId) openBookFn(p.data.bookId); }
    );

    const topPos = contrarianBooks.filter(b => b._delta > 0).sort((a, b) => b._delta - a._delta).slice(0, 4);
    const topNeg = contrarianBooks.filter(b => b._delta < 0).sort((a, b) => a._delta - b._delta).slice(0, 4);
    const chEl = document.getElementById("contrarian-highlights");
    if (chEl) {
      chEl.innerHTML = contrarianBooks.length ? `
        ${topPos.length ? '<div class="contrarian-group-title is-pos">Por encima de la media</div>' : ""}
        ${topPos.map(b => `
          <div class="contrarian-item" data-book="${esc(b.id)}" tabindex="0" role="button">
            <div><div style="font-weight:500;font-size:13px">${esc(b.title)}</div><div class="muted" style="font-size:11.5px">${esc(b.author)} — Tú ${b._mine} vs. ${refShort} ${b._ref}</div></div>
            <span class="delta-pos">+${b._delta.toFixed(2)}</span>
          </div>`).join("")}
        ${topNeg.length ? '<div class="contrarian-group-title is-neg mt-12">Por debajo de la media</div>' : ""}
        ${topNeg.map(b => `
          <div class="contrarian-item" data-book="${esc(b.id)}" tabindex="0" role="button">
            <div><div style="font-weight:500;font-size:13px">${esc(b.title)}</div><div class="muted" style="font-size:11.5px">${esc(b.author)} — Tú ${b._mine} vs. ${refShort} ${b._ref}</div></div>
            <span class="delta-neg">${b._delta.toFixed(2)}</span>
          </div>`).join("")}
      ` : `<p class="muted" style="font-size:13px">Sin suficientes libros con nota propia y media externa para comparar.</p>`;
      chEl.querySelectorAll(".contrarian-item").forEach(el => {
        bindCardActivate(el, () => openBookFn(el.dataset.book));
      });
    }

    // 9. Actividad por día y hora (ECharts Heatmap 7x24 — escala azul cobalto)
    const circ = analytics.circadian || { matrix: [], timestamped_highlights: 0 };
    const circSub = document.getElementById("circadian-sub");
    if (circSub) circSub.textContent = `${circ.timestamped_highlights.toLocaleString("es-ES")} subrayados con hora`;
    const days = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
    const hours = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, "0") + "h");
    const heatData = [];
    let maxVal = 1;
    for (let d = 0; d < 7; d++) {
      for (let h = 0; h < 24; h++) {
        const v = (circ.matrix[d] && circ.matrix[d][h]) || 0;
        if (v > maxVal) maxVal = v;
        heatData.push([h, d, v]);
      }
    }
    mkEChart("ec-circadian", {
      tooltip: {
        ...tooltipCommon,
        formatter: p => `${days[p.data[1]]}, <b>${hours[p.data[0]]}</b><br/>${p.data[2]} subrayados`,
      },
      grid: { left: isMobile ? 34 : 42, right: isMobile ? 10 : 16, top: 14, bottom: 48 },
      xAxis: { type: "category", data: hours, axisLabel: { color: T.muted, interval: isMobile ? 3 : 1, fontSize: 10 }, splitArea: { show: false } },
      yAxis: { type: "category", data: days, axisLabel: { color: T.muted } },
      visualMap: {
        min: 0,
        max: maxVal,
        orient: "horizontal",
        left: "center",
        bottom: 4,
        itemHeight: 120,
        itemWidth: 10,
        textStyle: { color: T.textSec, fontSize: 11 },
        inRange: { color: T.heatRamp },
      },
      series: [{ type: "heatmap", data: heatData, itemStyle: { borderRadius: 2, borderColor: "transparent", borderWidth: 2 } }],
    });

    // 10. Progreso en el libro (Deciles 0-100%)
    const deciles = analytics.progress_deciles || new Array(10).fill(0);
    mkChart("ch-progress-deciles", {
      type: "line",
      data: {
        labels: ["0–10%", "10–20%", "20–30%", "30–40%", "40–50%", "50–60%", "60–70%", "70–80%", "80–90%", "90–100%"],
        datasets: [{
          label: "Subrayados",
          data: deciles,
          borderColor: T.primary,
          backgroundColor: T.primarySoft,
          fill: true,
          tension: 0.3,
          pointRadius: 3.5,
          borderWidth: 2,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    // Abandonos y pausas
    const dnfEl = document.getElementById("dnf-stats");
    if (dnfEl) {
      const d = analytics.dnf || {};
      const labels = { momento: "No era el momento", ritmo: "El ritmo", estilo: "El estilo", tema: "El tema no me interesa", otro: "Otro motivo" };
      const lines = [];
      if (d.median_percent != null) {
        const where = d.median_page ? `la página ${d.median_page} (${Math.round(d.median_percent)} %)` : `el ${Math.round(d.median_percent)} %`;
        lines.push(`<p class="dnf-lead">Sueles abandonar hacia ${where}.</p>`);
      }
      if (d.count) lines.push(`<p>${d.count} abandonado${d.count === 1 ? "" : "s"}${d.with_position < d.count ? `, ${d.with_position} con punto de parada` : ""}.</p>`);
      const reasons = Object.entries(d.reasons || {}).sort((a, b) => b[1] - a[1]);
      if (reasons.length) lines.push(`<ul class="dnf-reasons">${reasons.map(([k, n]) => `<li><span>${esc(labels[k] || k)}</span><strong class="mono">${n}</strong></li>`).join("")}</ul>`);
      if (d.paused) lines.push(`<p>${d.paused} pausado${d.paused === 1 ? "" : "s"} ahora mismo.</p>`);
      dnfEl.innerHTML = lines.join("");
    }

    // 11. Colores y apuntes
    const colStats = analytics.colors || { counts: {}, notes: {} };
    const colOrder = [
      { key: "yellow", label: "Ámbar", hex: T.hlYellow },
      { key: "green", label: "Malva", hex: T.hlGreen },
      { key: "blue", label: "Petróleo", hex: T.hlBlue },
      { key: "red", label: "Rosa", hex: T.hlRed },
    ];
    mkChart("ch-colors", {
      type: "bar",
      data: {
        labels: colOrder.map(c => c.label),
        datasets: [
          {
            label: "Total subrayados",
            data: colOrder.map(c => colStats.counts[c.key] || 0),
            backgroundColor: colOrder.map(c => c.hex),
            borderRadius: 3,
          },
          {
            label: "Con apunte personal",
            data: colOrder.map(c => colStats.notes[c.key] || 0),
            backgroundColor: T.primary,
            borderRadius: 3,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: T.muted, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    // 12. Velocidad lectora real (Kobo) por género
    const sp = analytics.reading_speed || { avg_pages_per_hour: 30, measured_books: 0, by_genre: {} };
    const spSub = document.getElementById("speed-sub");
    if (spSub) spSub.textContent = `Media en Kobo: ${sp.avg_pages_per_hour} págs./hora (${sp.measured_books} libros medidos)`;
    const spGenres = Object.entries(sp.by_genre || {}).sort((a, b) => b[1] - a[1]);
    mkChart("ch-speed", {
      type: "bar",
      data: {
        labels: spGenres.map(([g]) => isMobile ? shortLbl(g, 18) : g),
        datasets: [{
          label: "Páginas / hora",
          data: spGenres.map(([, v]) => v),
          backgroundColor: T.secondary,
          borderRadius: 3,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { color: T.grid } },
          y: { ticks: { color: T.textSec, font: { size: 11 } }, grid: { display: false } },
        },
      },
    });

    // 13. Mayor densidad de subrayados (Top 14 por 100 págs)
    const denseBooks = books
      .filter(b => b.highlight_count >= 3 && b.highlight_density > 0)
      .sort((a, b) => b.highlight_density - a.highlight_density)
      .slice(0, 14);
    mkChart("ch-density", {
      type: "bar",
      data: {
        labels: denseBooks.map(b => shortLbl(b.title, isMobile ? 20 : 34)),
        datasets: [{
          label: "Subrayados / 100 páginas",
          data: denseBooks.map(b => b.highlight_density),
          backgroundColor: denseBooks.map(b => (b.is_fiction === 0 ? T.primary : T.secondary)),
          borderRadius: 3,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        onClick: (_, elems) => {
          if (elems.length) openBookFn(denseBooks[elems[0].index].id);
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              afterLabel: ctx => {
                const b = denseBooks[ctx.dataIndex];
                return `${b.highlight_count} subrayados, ${b.note_count} notas (${b.pages || "?"} págs.)`;
              },
            },
          },
        },
        scales: {
          x: { ticks: { color: T.muted }, grid: { color: T.grid } },
          y: { ticks: { color: T.textSec, font: { size: 11.5 } }, grid: { display: false } },
        },
      },
    });

    // 14. Década de publicación original
    const decMap = {};
    readBooks.forEach(b => {
      const y = b.original_pub_year;
      if (!y) return;
      const dec = y < 1900 ? "< 1900" : `${Math.floor(y / 10) * 10}s`;
      decMap[dec] = (decMap[dec] || 0) + 1;
    });
    const decKeys = Object.keys(decMap).sort((a, b) => {
      if (a.startsWith("<")) return -1;
      if (b.startsWith("<")) return 1;
      return parseInt(a, 10) - parseInt(b, 10);
    });
    mkChart("ch-decades", {
      type: "bar",
      data: {
        labels: decKeys,
        datasets: [{ label: "Libros leídos", data: decKeys.map(k => decMap[k]), backgroundColor: T.primary, borderRadius: 3 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    // 15. Países de origen de los autores
    const countryMap = {};
    readBooks.forEach(b => {
      const c = b.author_country || "Sin dato";
      if (c === "Sin dato") return;
      countryMap[c] = (countryMap[c] || 0) + 1;
    });
    const topCountries = Object.entries(countryMap).sort((a, b) => b[1] - a[1]).slice(0, 12);
    mkChart("ch-countries", {
      type: "bar",
      data: {
        labels: topCountries.map(([c]) => c),
        datasets: [{ label: "Libros leídos", data: topCountries.map(([, v]) => v), backgroundColor: T.secondary, borderRadius: 3 }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { color: T.grid } },
          y: { ticks: { color: T.textSec }, grid: { display: false } },
        },
      },
    });

    // 16. Idiomas de lectura
    const langLabels = { es: "Español", en: "Inglés", ca: "Catalán", fr: "Francés", la: "Latín", pt: "Portugués" };
    const langMap = {};
    readBooks.forEach(b => {
      const l = langLabels[b.language] || (b.language || "Otros").toUpperCase();
      langMap[l] = (langMap[l] || 0) + 1;
    });
    const lKeys = Object.keys(langMap);
    mkChart("ch-languages", {
      type: "doughnut",
      data: {
        labels: lKeys,
        datasets: [{ data: lKeys.map(k => langMap[k]), backgroundColor: catPalette, borderWidth: 0 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: { legend: { position: "bottom", labels: { color: T.muted, boxWidth: 10 } } },
      },
    });

    // 17. Autoría + Top Autores
    const divBox = document.getElementById("author-diversity-box");
    if (divBox) {
      const gCounts = {};
      const authCounts = Object.create(null);
      readBooks.forEach(b => {
        if (b.author_gender) gCounts[b.author_gender] = (gCounts[b.author_gender] || 0) + 1;
        authCounts[b.author] = (authCounts[b.author] || 0) + 1;
      });
      const totalG = Object.values(gCounts).reduce((a, b) => a + b, 0) || 1;
      const topAuth = Object.entries(authCounts).sort((a, b) => b[1] - a[1]).slice(0, 6);
      const maxA = topAuth[0] ? topAuth[0][1] : 1;
      divBox.innerHTML = `
        <div class="diversity-list">
          ${Object.keys(gCounts).length ? '<div class="div-group-label">Autoría</div>' : ""}
          ${Object.entries(gCounts).sort((a, b) => b[1] - a[1]).map(([g, n]) => `
            <div class="div-bar-row">
              <span>${esc(g)}</span>
              <div class="div-track"><div class="div-fill" style="width:${Math.round(n / totalG * 100)}%;background:${g === "Mujer" ? "var(--positive)" : "var(--accent)"}"></div></div>
              <span class="num" style="text-align:right;color:var(--text-muted)">${Math.round(n / totalG * 100)} %</span>
            </div>`).join("")}
          <div class="div-group-label" style="margin-top:8px">Autores más leídos</div>
          ${topAuth.map(([a, n]) => `
            <div class="div-bar-row">
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(a)}">${esc(a)}</span>
              <div class="div-track"><div class="div-fill" style="width:${Math.round(n / maxA * 100)}%;background:var(--series-2)"></div></div>
              <span class="num" style="text-align:right;color:var(--text-muted)">${n}</span>
            </div>`).join("")}
        </div>
      `;
    }

    // 18. Pendientes vs Leídos por género
    const anti = analytics.anti_library || { count: 0, total_pages: 0, estimated_hours: 0, tbr_genres: {}, read_genres: {}, oldest_waiting: [] };
    const tbrSub = document.getElementById("tbr-summary-sub");
    if (tbrSub) tbrSub.textContent = `${anti.count} pendientes` + (anti.total_pages ? ` · ${anti.total_pages.toLocaleString("es-ES")} págs.` : "");
    const allG = Array.from(new Set([...Object.keys(anti.tbr_genres || {}), ...Object.keys(anti.read_genres || {})]));
    const totalRead = readBooks.length || 1;
    const totalTbr = anti.count || 1;
    allG.sort((a, b) => ((anti.read_genres[b] || 0) + (anti.tbr_genres[b] || 0)) - ((anti.read_genres[a] || 0) + (anti.tbr_genres[a] || 0)));
    const topAllG = allG.slice(0, 10);
    mkChart("ch-tbr-vs-read", {
      type: "bar",
      data: {
        labels: topAllG.map(g => isMobile ? shortLbl(g, 18) : g),
        datasets: [
          { label: "% en leídos", data: topAllG.map(g => +((anti.read_genres[g] || 0) / totalRead * 100).toFixed(1)), backgroundColor: T.primary, borderRadius: 3 },
          { label: "% en pendientes", data: topAllG.map(g => +((anti.tbr_genres[g] || 0) / totalTbr * 100).toFixed(1)), backgroundColor: T.secondarySoft, borderRadius: 3 },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: T.muted, boxWidth: 10 } } },
        scales: {
          x: { ticks: { color: T.muted, callback: v => v + "%" }, grid: { color: T.grid } },
          y: { ticks: { color: T.textSec, font: { size: 11 } }, grid: { display: false } },
        },
      },
    });

    // 19. Etiquetas -> Temáticas (Sankey ECharts, sin emoji y sin colisiones de ID)
    const constLinks = (analytics.constellation || []).filter(x => x.count > 0);
    if (constLinks.length > 0) {
      const stripPrefix = name => String(name || "").replace(/^shelf::/, "");
      const nodeNames = Array.from(new Set([
        ...constLinks.map(x => "shelf::" + x.shelf),
        ...constLinks.map(x => x.genre),
      ]));
      mkEChart("ec-constellation", {
        tooltip: {
          ...tooltipCommon,
          trigger: "item",
          formatter: p => {
            if (p.dataType === "edge") {
              return `${esc(stripPrefix(p.data.source))} → ${esc(stripPrefix(p.data.target))}: <b>${p.data.value}</b>`;
            }
            return `${esc(stripPrefix(p.name))}: <b>${p.value}</b>`;
          },
        },
        series: [{
          type: "sankey",
          left: 10,
          right: isMobile ? 112 : 205,
          top: 10,
          bottom: 10,
          emphasis: { focus: "adjacency" },
          nodeGap: isMobile ? 8 : 12,
          label: {
            color: T.textSec,
            fontSize: isMobile ? 10 : 11,
            width: isMobile ? 104 : 190,
            overflow: "truncate",
            formatter: p => stripPrefix(p.name),
          },
          lineStyle: { color: T.secondary, curveness: 0.48, opacity: 0.24 },
          data: nodeNames.map(n => ({
            name: n,
            itemStyle: { color: n.startsWith("shelf::") ? T.primary : T.secondary },
          })),
          links: constLinks.map(x => ({ source: "shelf::" + x.shelf, target: x.genre, value: x.count })),
        }],
      });
    }

    // 20. Pendientes más antiguos
    const tbrCallout = document.getElementById("tbr-hours-callout");
    if (tbrCallout) tbrCallout.textContent = anti.estimated_hours ? `Unas ${anti.estimated_hours} h a tu ritmo de lectura` : "";
    const tbrGrid = document.getElementById("tbr-oldest-grid");
    if (tbrGrid) {
      tbrGrid.innerHTML = (anti.oldest_waiting || []).map(b => `
        <div class="tbr-mini" data-book="${esc(b.id)}" tabindex="0" role="button">
          <div class="tbr-mini-title">${esc(b.title)}</div>
          <div class="muted text-xs">${esc(b.author)}</div>
          <div class="tbr-mini-meta">
            <span>Desde ${esc(b.date_added)}</span>
            ${b.pages ? `<span>${b.pages} págs.</span>` : ""}
          </div>
        </div>
      `).join("");
      tbrGrid.querySelectorAll(".tbr-mini").forEach(el => {
        bindCardActivate(el, () => openBookFn(el.dataset.book));
      });
    }

    // 21. Comparativa Multi-Plataforma y Tonos Hardcover
    const mr = analytics.multi_ratings || { averages: {}, counts: {}, hc_vs_gr_divergences: [], moods: [] };
    const mrLabels = [
      { k: "me", label: "Tú (decimal)", color: T.primary },
      { k: "goodreads", label: "Goodreads", color: T.secondary },
      { k: "hardcover", label: "Hardcover", color: T.indigo },
      { k: "openlibrary", label: "Open Library", color: T.neutralMid },
      { k: "googlebooks", label: "Google Books", color: T.neutralSoft },
    ].filter(x => (mr.counts[x.k] || 0) > 0);
    const mrSub = document.getElementById("multi-ratings-sub");
    if (mrSub) {
      mrSub.textContent = "Cobertura en leídos: " + mrLabels.map(x => `${x.label}: ${mr.counts[x.k]}`).join(", ");
    }
    const mrVals = mrLabels.map(x => mr.averages[x.k] || 0).filter(v => v > 0);
    const mrMin = mrVals.length ? Math.max(0, Math.floor((Math.min(...mrVals) - 0.4) * 2) / 2) : 0;
    const mrMax = mrVals.length ? Math.min(5, Math.ceil((Math.max(...mrVals) + 0.3) * 2) / 2) : 5;
    mkChart("ch-multi-ratings", {
      type: "bar",
      data: {
        labels: mrLabels.map(x => `${x.label} (${mr.counts[x.k] || 0})`),
        datasets: [{
          label: "Nota media",
          data: mrLabels.map(x => mr.averages[x.k] || 0),
          backgroundColor: mrLabels.map(x => x.color),
          borderRadius: 3,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { min: mrMin, max: Math.max(mrMin + 0.5, mrMax), ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    const moods = mr.moods || [];
    mkChart("ch-hc-moods", {
      type: "bar",
      data: {
        labels: moods.map(m => m.mood.charAt(0).toUpperCase() + m.mood.slice(1)),
        datasets: [{
          label: "Libros",
          data: moods.map(m => m.count),
          backgroundColor: T.secondary,
          borderRadius: 3,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              afterLabel: ctx => {
                const m = moods[ctx.dataIndex];
                return m.avg_rating ? `Tu media en este tono: ${m.avg_rating}` : "";
              },
            },
          },
        },
        scales: {
          x: { ticks: { color: T.muted }, grid: { color: T.grid } },
          y: { ticks: { color: T.textSec, font: { size: 11.5 } }, grid: { display: false } },
        },
      },
    });

    const divEl = document.getElementById("hc-gr-divergences");
    if (divEl) {
      const divs = mr.hc_vs_gr_divergences || [];
      divEl.innerHTML = divs.length ? divs.map(d => `
        <div class="tbr-mini" data-book="${esc(d.id)}" tabindex="0" role="button">
          <div class="tbr-mini-title">${esc(d.title)}</div>
          <div class="muted text-xs">${esc(d.author)}</div>
          <div class="tbr-mini-meta">
            <span>GR <b>${d.gr}</b></span>
            <span>HC <b>${d.hc}</b></span>
            ${d.me ? `<span style="color:var(--accent)">Tú <b>${d.me}</b></span>` : ""}
            <span class="${d.diff >= 0 ? "delta-pos" : "delta-neg"}">HC−GR: ${d.diff >= 0 ? "+" : ""}${d.diff.toFixed(2)}</span>
          </div>
        </div>
      `).join("") : `<span class="muted">Sin suficientes libros con 15 o más votos en Hardcover para comparar</span>`;
      divEl.querySelectorAll(".tbr-mini").forEach(el => {
        bindCardActivate(el, () => openBookFn(el.dataset.book));
      });
    }

    // 22. Bloque 8: Comparativa por idioma de lectura
    const lc = analytics.language_comparison || { summary: [], by_year: {}, by_genre: {} };
    const langName = l => ({ es: "Español", en: "Inglés", ca: "Catalán", fr: "Francés", pt: "Portugués", la: "Latín" }[l] || l.toUpperCase());
    const langColor = { es: T.primary, en: T.secondary, ca: T.indigo, fr: T.neutralMid, pt: T.neutralSoft };

    const lcTable = document.getElementById("lang-comparison-table");
    if (lcTable) {
      const rows = lc.summary || [];
      const speed = rows.some(r => r.pph_books);
      const density = rows.some(r => r.avg_density);
      lcTable.innerHTML = `
        <table class="book-table">
          <thead>
            <tr>
              <th>Idioma</th>
              <th class="num">Leídos</th>
              <th class="num">Confirmados*</th>
              <th class="num">Páginas (media)</th>
              <th class="num">Tu nota media</th>
              <th class="num">Δ vs. GR</th>
              ${speed ? '<th class="num">Págs./h</th>' : ""}
              ${density ? '<th class="num">Citas / 100 p.</th>' : ""}
              <th class="num">% No ficción</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map(r => {
              const dHtml = r.avg_delta != null
                ? `<span class="${r.avg_delta >= 0 ? "delta-pos" : "delta-neg"}">${r.avg_delta >= 0 ? "+" : ""}${r.avg_delta.toFixed(2)}</span>`
                : "—";
              return `
                <tr>
                  <td><span class="lang-dot-cell"><span class="dot" style="background:${langColor[r.lang] || T.text}"></span>${esc(langName(r.lang))}</span></td>
                  <td class="num"><strong>${r.count}</strong> (${r.pct} %)</td>
                  <td class="num muted">${r.confirmed}/${r.count}</td>
                  <td class="num">${(r.total_pages || 0).toLocaleString("es-ES")} (${r.avg_pages || "—"} p.)</td>
                  <td class="num" style="color:var(--accent)"><strong>${r.avg_rating != null ? r.avg_rating : "—"}</strong></td>
                  <td class="num">${dHtml}</td>
                  ${speed ? `<td class="num">${r.avg_pph ? `${r.avg_pph} p/h (${r.pph_books})` : "—"}</td>` : ""}
                  ${density ? `<td class="num">${r.avg_density != null ? r.avg_density : "—"}</td>` : ""}
                  <td class="num">${r.nonfiction_pct} %</td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
        <div class="table-footnote">*Confirmados: idioma detectado por subrayados reales, reseña o ajuste manual (los restantes proceden de ISBN o editorial)</div>
      `;
    }

    const activeLangs = (lc.summary || []).map(r => r.lang).slice(0, 4);
    const lYears = Object.keys(lc.by_year || {}).sort();
    mkChart("ch-lang-years", {
      type: "bar",
      data: {
        labels: lYears,
        datasets: activeLangs.map(lg => ({
          label: langName(lg),
          data: lYears.map(y => (lc.by_year[y] && lc.by_year[y][lg]) || 0),
          backgroundColor: langColor[lg] || T.muted,
          borderRadius: 3,
        })),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: T.muted } } },
        scales: {
          x: { stacked: true, ticks: { color: T.muted }, grid: { display: false } },
          y: { stacked: true, ticks: { color: T.muted }, grid: { color: T.grid } },
        },
      },
    });

    const sumRows = (lc.summary || []).filter(r => r.count >= 2);
    mkChart("ch-lang-metrics", {
      type: "bar",
      data: {
        labels: sumRows.map(r => langName(r.lang)),
        datasets: [
          {
            label: "Tu nota media",
            data: sumRows.map(r => r.avg_rating || 0),
            backgroundColor: T.primary,
            borderRadius: 3,
            yAxisID: "y",
          },
          {
            label: "Media Goodreads",
            data: sumRows.map(r => r.avg_gr_rating || 0),
            backgroundColor: T.mutedSoft,
            borderRadius: 3,
            yAxisID: "y",
          },
          ...(sumRows.some(r => r.avg_pph) ? [{
            label: "Págs./h",
            data: sumRows.map(r => r.avg_pph || 0),
            type: "line",
            borderColor: T.secondary,
            backgroundColor: T.secondary,
            pointRadius: 5,
            tension: 0.2,
            yAxisID: "y1",
          }] : []),
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: T.muted } } },
        scales: {
          x: { ticks: { color: T.muted }, grid: { display: false } },
          y: { min: 0, max: 5.0, ticks: { color: T.muted }, grid: { color: T.grid }, title: { display: true, text: "Nota", color: T.muted } },
          y1: { display: sumRows.some(r => r.avg_pph), position: "right", min: 0, ticks: { color: T.secondary }, grid: { drawOnChartArea: false }, title: { display: true, text: "Págs./h", color: T.secondary } },
        },
      },
    });

    const lGenres = Object.keys(lc.by_genre || {}).slice(0, 12);
    mkChart("ch-lang-genres", {
      type: "bar",
      data: {
        labels: lGenres.map(g => isMobile ? shortLbl(g, 18) : g),
        datasets: activeLangs.map(lg => ({
          label: langName(lg),
          data: lGenres.map(g => (lc.by_genre[g] && lc.by_genre[g][lg]) || 0),
          backgroundColor: langColor[lg] || T.muted,
          borderRadius: 3,
        })),
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: T.muted } } },
        scales: {
          x: { stacked: true, ticks: { color: T.muted }, grid: { color: T.grid } },
          y: { stacked: true, ticks: { color: T.textSec, font: { size: 11.5 } }, grid: { display: false } },
        },
      },
    });
  }

  return { render, resize };
})();
