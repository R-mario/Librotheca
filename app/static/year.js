/* Resumen anual. Las portadas y las reseñas proceden de la biblioteca activa. */
window.BookYear = (() => {
  const $ = sel => document.querySelector(sel);
  const months = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"];
  const number = n => Number(n).toLocaleString("es-ES", { maximumFractionDigits: 2, useGrouping: "always" });
  const count = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;
  const rating = b => b.decimal_rating || b.my_rating;
  let ctx, esc, current, data;
  let reviewIndex = 0;

  function init(config) {
    ctx = config;
    esc = config.esc;
    window.BookWrapped.init({ ...config, months, number, count });
    $("#annual-year").onchange = e => {
      current = e.target.value;
      render();
      ctx.onChange();
    };
    $("#annual-play").onclick = () => window.BookWrapped.open(data);
    $("#annual-share").onclick = () => window.BookWrapped.open(data, true);
    $("#annual-content").addEventListener("click", e => {
      const btn = e.target.closest("button");
      if (!btn) return;
      if (btn.dataset.book) ctx.openBook(btn.dataset.book);
      if (btn.hasAttribute("data-month")) chooseMonth(Number(btn.dataset.month));
      if (btn.id === "annual-library") ctx.goLibrary();
      if (btn.id === "annual-next-review") {
        reviewIndex = (reviewIndex + 1) % data.reviews.length;
        data.review = data.reviews[reviewIndex];
        $("#annual-excerpt").innerHTML = excerpt();
      }
    });
  }

  function undatedList(books) {
    const dated = new Set(Object.values(ctx.getData().wrapped?.by_year || {}).flatMap(y => y.finished_ids));
    const undated = books.filter(b => b.shelf === "read" && !dated.has(b.id));
    if (!undated.length) return "";
    return `<details class="annual-undated">
      <summary>${count(undated.length, "libro sin fecha de lectura", "libros sin fecha de lectura")}</summary>
      <div>${undated.map(b => `<button type="button" class="annual-link" data-book="${esc(b.id)}">${esc(b.title)} <span>${esc(b.author)}</span></button>`).join("")}</div>
    </details>`;
  }

  function fan(picks) {
    const offsets = [[0], [-0.62, 0.62], [0, -1.12, 1.12], [-0.5, 0.5, -1.5, 1.5], [0, -0.94, 0.94, -1.88, 1.88]][picks.length - 1];
    if (!offsets) return "";
    return `<figure class="annual-fan" data-size="${picks.length}">
      <div class="annual-covers">${picks.map((b, i) => {
        const d = offsets[i];
        const description = [b.title, b.author, rating(b) ? number(rating(b)) + " / 5" : ""].filter(Boolean).join(" · ");
        return `<button type="button" class="annual-cover" aria-label="${esc(description)}" title="${esc(description)}"
          style="--dx:${d * 75}%; --dy:${d * d * 3}%; --angle:${d * 6}deg; --depth:${6 - i}"
          data-book="${esc(b.id)}">${ctx.buildCoverImgHtml(b)}</button>`;
      }).join("")}</div>
      <figcaption>${data.rated_count ? (picks.length === 1 ? "Tu mejor puntuación" : "Tus mejores puntuaciones") :
        (picks.length === 1 ? "Tu lectura del año" : "Tus últimas lecturas")}</figcaption>
    </figure>`;
  }

  function totals() {
    const stats = [];
    if (data.books_with_pages) stats.push([number(data.total_pages), data.books_with_pages < data.books_count ? "páginas registradas" : "páginas"]);
    if (data.authors_count) stats.push([number(data.authors_count), data.authors_count === 1 ? "autor" : "autores"]);
    if (data.avg_rating) stats.push([number(data.avg_rating) + " ★", "nota media"]);
    if (data.kobo_hours > 0) stats.push([number(data.kobo_hours), "horas en Kobo"]);
    if (!data.avg_rating && data.highlights_created) stats.push([number(data.highlights_created), "anotaciones"]);
    const delta = data.books_count - data.prev_year_count;
    const comparison = delta ? `${Math.abs(delta)} ${delta > 0 ? "más" : "menos"} que en ${Number(current) - 1}` :
      `Tantos como en ${Number(current) - 1}`;
    const { books_count: n, goal } = data;
    return `<div class="annual-totals">
      <div class="annual-number"><strong class="${n > 999 ? "annual-large-count" : ""}">${number(n)}</strong><span>${n === 1 ? "libro leído" : "libros leídos"}</span></div>
      <dl class="annual-metrics">${stats.map(([value, name]) => `<div><dt>${name}</dt><dd>${value}</dd></div>`).join("")}</dl>
      ${goal || data.prev_year_count ? `<p class="annual-comparison">
        ${goal ? `<span>${n >= goal ? "Reto cumplido" : "Reto anual"} · ${n} de ${goal}</span>` : ""}
        ${data.prev_year_count ? `<span>${comparison}</span>` : ""}
      </p>` : ""}
    </div>`;
  }

  function calendar() {
    const max = Math.max(1, ...(data.months || []));
    return `<section class="annual-calendar">
      <div class="annual-subhead"><h2>Mes a mes</h2><span>${count(data.active_months, "mes de lectura", "meses de lectura")}</span></div>
      <div class="annual-bars">${data.months.map((n, i) => `<button type="button" data-month="${i}" aria-pressed="false"
        ${n ? "" : "disabled"} aria-label="${months[i]}, ${count(n, "libro", "libros")}" aria-controls="annual-month-detail">
        <span class="annual-bar" style="--height:${n * 100 / max}%"><span>${n || ""}</span></span>
        <span class="annual-month-name">${months[i].slice(0, 3)}</span>
      </button>`).join("")}</div>
      <div id="annual-month-detail" aria-live="polite"></div>
    </section>`;
  }

  function chooseMonth(index) {
    $("#annual-content").querySelectorAll("[data-month]").forEach(btn =>
      btn.setAttribute("aria-pressed", String(Number(btn.dataset.month) === index)));
    const list = data.finished.filter(b => Number((b.date_read || "").slice(5, 7)) === index + 1);
    $("#annual-month-detail").innerHTML = `<strong>${months[index]}</strong><div>${list.map(b =>
      `<button type="button" class="annual-link" data-book="${esc(b.id)}">${esc(b.title)}</button>`).join("")}</div>`;
  }

  function excerpt() {
    const b = data.review;
    const text = b.my_review.trim().replace(/\s+/g, " ");
    const copy = text.length > 205 ? text.slice(0, 202).replace(/\s+\S*$/, "") + "…" : text;
    return `<blockquote>«${esc(copy)}»</blockquote>
      <button type="button" class="annual-link" data-book="${esc(b.id)}"><em>${esc(b.title)}</em> <span>${esc(b.author)}</span></button>`;
  }

  function spotlight(b, title, fact) {
    return `<section class="annual-spotlight">
      <h2>${title}</h2>
      <button type="button" class="annual-feature" data-book="${esc(b.id)}">
        <span class="annual-small-cover">${ctx.buildCoverImgHtml(b, { lazy: true })}</span>
        <span><strong>${esc(b.title)}</strong><span>${esc(b.author)}</span><small>${esc(fact)}</small></span>
      </button>
    </section>`;
  }

  function details() {
    const blocks = [];
    if (data.review) blocks.push(`<section class="annual-review">
      <div class="annual-subhead"><h2>En tus palabras</h2>
        ${data.reviews.length > 1 ? '<button type="button" class="text-btn" id="annual-next-review">Otra reseña →</button>' : ""}
      </div>
      <div id="annual-excerpt" aria-live="polite">${excerpt()}</div>
    </section>`);
    if (data.longest_book && data.books_with_pages > 1) {
      blocks.push(spotlight(data.longest_book, "Tu lectura más larga", number(data.longest_book.pages) + " páginas"));
    }
    const genres = Object.entries(data.genres);
    if (genres.length) {
      blocks.push(`<section><h2>Lo que más leíste</h2>
        <ol class="annual-genres">${genres.slice(0, 4).map(([g, n]) => `<li><span>${esc(g)}</span><strong>${count(n, "libro", "libros")}</strong></li>`).join("")}</ol>
      </section>`);
    }
    if (data.most_highlighted && data.most_highlighted.id !== data.longest_book?.id) {
      blocks.push(spotlight(data.most_highlighted, "Tu libro más subrayado", count(data.most_highlighted.highlight_count, "anotación", "anotaciones")));
    }
    if (data.top_authors.length && blocks.length % 2 === 0) {
      const a = data.top_authors[0];
      const b = data.finished.find(item => item.author === a.name);
      if (b) blocks.push(spotlight(b, "Volviste a leer a " + esc(a.name), count(a.count, "libro", "libros") + " este año"));
    }
    return blocks.join("");
  }

  function render() {
    const { books, wrapped, goals } = ctx.getData();
    const years = wrapped?.years || [];
    const select = $("#annual-year");
    const content = $("#annual-content");
    $(".annual-actions").classList.toggle("hidden", !years.length);
    select.classList.toggle("hidden", !years.length);
    if (!years.length) {
      data = null;
      current = null;
      content.innerHTML = `<div class="annual-empty">
        <h2>Tu primer año de lecturas</h2>
        <p>${books.length ? "Añade la fecha de lectura a un libro terminado para ver tu resumen." :
          "Importa tu biblioteca de Goodreads para ver tus lecturas de cada año."}</p>
        <button type="button" class="btn-primary" id="annual-library">Ir a mi biblioteca</button>
      </div>${undatedList(books)}`;
      return;
    }
    if (!years.includes(current)) current = years[0];
    select.replaceChildren(...years.map(y => new Option(y, y)));
    select.value = current;
    const year = wrapped.by_year[current];
    const byId = new Map(books.map(b => [b.id, b]));
    const picks = (year.top_books.length ? year.top_books.map(b => b.id) : year.latest_ids)
      .map(id => byId.get(id)).filter(Boolean);
    const reviews = year.review_ids.map(id => byId.get(id)).filter(b => b?.my_review?.trim());
    const finished = year.finished_ids.map(id => byId.get(id)).filter(Boolean);
    reviewIndex = 0;
    data = { ...year, picks, reviews, review: reviews[0], finished, goal: Number(goals[current]) || 0 };
    content.innerHTML = `<div class="annual-lead">${totals()}${fan(picks)}</div>
      <div class="annual-columns">${calendar()}${details()}</div>
      ${undatedList(books)}`;
    chooseMonth(year.months.indexOf(Math.max(...year.months)));
  }

  return { init, render, select: y => { current = y; }, selection: () => current };
})();
