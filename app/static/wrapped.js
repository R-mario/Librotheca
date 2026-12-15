/* El mismo lienzo dibuja la historia interactiva y su copia para compartir en imagen o vídeo. */
window.BookWrapped = (() => {
  const $ = sel => document.querySelector(sel);
  const W = 1080, H = 1920;
  const VIDEO_FPS = 30;
  const VIDEO_FADE = 320;
  const VIDEO_END_HOLD = 180;
  const VIDEO_BITRATE = 5_000_000;
  const serif = '"Newsreader", Georgia, serif';
  const sans = '"Hanken Grotesk", Arial, sans-serif';
  const mono = '"IBM Plex Mono", monospace';
  const display = '"MuseoModerno", "Hanken Grotesk", sans-serif';
  const palettes = {
    ink: { bg: "#121418", text: "#eef0f4", sub: "#a7aebc", accent: "#26a6b5", rule: "#3a3f48" },
    paper: { bg: "#f4f5f7", text: "#121418", sub: "#4b5260", accent: "#117885", rule: "#c9cdd4" },
  };
  const VIDEO_FORMATS = [
    { mime: "video/mp4;codecs=avc1.42E01E", ext: "mp4", label: "MP4" },
    { mime: "video/mp4;codecs=avc1.4d4028", ext: "mp4", label: "MP4" },
    { mime: "video/mp4;codecs=avc1", ext: "mp4", label: "MP4" },
    { mime: "video/mp4;codecs=h264", ext: "mp4", label: "MP4" },
    { mime: "video/mp4", ext: "mp4", label: "MP4" },
    { mime: "video/webm;codecs=vp9", ext: "webm", label: "WebM" },
    { mime: "video/webm;codecs=vp8", ext: "webm", label: "WebM" },
    { mime: "video/webm", ext: "webm", label: "WebM" },
  ];
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const canvas = $("#wrapped-canvas");
  const videoEl = $("#wrapped-video");
  const modal = $("#wrapped");
  const g = canvas.getContext("2d", { alpha: false });
  const val = b => b.decimal_rating || b.my_rating;
  const clamp = n => Math.max(0, Math.min(1, n));
  const ease = n => 1 - Math.pow(1 - clamp(n), 3);
  const pad = n => String(n).padStart(2, "0");
  const scenes = [];
  let ctx, months, number, count, data, images, palette;
  let index, time, started, paused, frame, exporting, standalone, busy;
  let generation = 0, file = null, imageFile = null, videoFile = null, videoUrl = "", videoExt = "mp4";
  let shareMode = "image", recording = null;

  function font(size, face = serif, style = "400") {
    g.font = `${style} ${size}px ${face}`;
  }

  function text(value, x, y, size, { face, style, color = palette.text, align = "center", width = 920 } = {}) {
    g.textAlign = align;
    g.fillStyle = color;
    font(size, face, style);
    while (size > 26 && g.measureText(value).width > width) font(--size, face, style);
    g.fillText(value, x, y, width);
  }

  function paragraph(value, x, y, maxSize, width, maxLines, options = {}) {
    const words = value.trim().split(/\s+/);
    let lines = [], size;
    for (size = maxSize; size >= Math.min(38, maxSize); size -= 2) {
      font(size, options.face, options.style);
      lines = [""];
      for (const word of words) {
        const previous = lines[lines.length - 1];
        const candidate = previous ? previous + " " + word : word;
        if (previous && g.measureText(candidate).width > width) lines.push(word);
        else lines[lines.length - 1] = candidate;
      }
      if (lines.length <= maxLines) break;
    }
    if (lines.length > maxLines) {
      lines = lines.slice(0, maxLines);
      lines[maxLines - 1] = lines[maxLines - 1].replace(/[.…,;:\s]+$/, "") + "…";
    }
    const leading = size * 1.14;
    const start = y - leading * (lines.length - 1) / 2;
    lines.forEach((line, i) => text(line, x, start + leading * i, size, { ...options, width }));
  }

  function rule(y, x = 78, end = W - 78) {
    g.fillStyle = palette.rule;
    g.fillRect(x, y, end - x, 2);
  }

  function art(book, x, y, w, angle = 0) {
    const h = w * 1.5;
    const img = images.get(book.id);
    g.save();
    g.translate(x, y);
    g.rotate(angle);
    g.shadowColor = "rgba(0, 0, 0, .32)";
    g.shadowBlur = 30;
    g.shadowOffsetY = 15;
    g.fillStyle = palette.text;
    g.fillRect(-w / 2, -h / 2, w, h);
    g.shadowColor = "transparent";
    if (img) {
      const scale = Math.max(w / img.naturalWidth, h / img.naturalHeight);
      const sw = w / scale, sh = h / scale;
      g.drawImage(img, (img.naturalWidth - sw) / 2, (img.naturalHeight - sh) / 2, sw, sh, -w / 2, -h / 2, w, h);
    } else {
      g.scale(w / 440, w / 440);
      paragraph(book.title, 0, -85, 54, 374, 5, { color: palette.bg });
      g.fillStyle = palette.accent;
      g.fillRect(-45, 122, 90, 4);
      paragraph(book.author, 0, 230, 29, 370, 2, { color: palette.bg, face: sans });
    }
    g.restore();
  }

  function fan(picks, y, progress) {
    const first = picks.slice(0, 3);
    const offsets = [[0], [-0.62, 0.62], [0, -1, 1]][first.length - 1];
    const w = first.length === 3 ? 332 : 372;
    for (let i = first.length - 1; i >= 0; i--) {
      const offset = offsets[i];
      art(first[i], 540 + offset * 263 * progress, y + Math.abs(offset) * 55 + (1 - progress) * 110,
        w, offset * 0.20 * progress);
    }
  }

  function base(scene, slideIndex = index) {
    const paper = ["months", "review", "length"].includes(scene.type);
    palette = palettes[scene.type === "poster" ? data.theme : paper ? "paper" : "ink"];
    g.fillStyle = palette.bg;
    g.fillRect(0, 0, W, H);
    g.textBaseline = "middle";
    text("Nivola", 78, 162, 46, { align: "left", style: "500", face: display });
    if (scene.type !== "poster") text(data.year, W - 78, 162, 36, { align: "right", face: mono });
    rule(218);
    rule(1698);
    if (scene.type === "poster") {
      const row = data.top_genre ? [data.top_genre, bookCount(data.genres[data.top_genre])] :
        ["Meses con lecturas", number(data.active_months)];
      text(row[0], 78, 1760, 35, { face: sans, color: palette.sub, align: "left", width: 650 });
      text(row[1], W - 78, 1760, 32, { face: mono, color: palette.sub, align: "right", width: 245 });
    } else {
      text("Wrapped", 78, 1760, 34, { face: sans, color: palette.sub, align: "left" });
      text(`${pad(slideIndex + 1)} / ${pad(scenes.length)}`, W - 78, 1760, 32, { face: mono, color: palette.sub, align: "right" });
    }
  }

  function drawVideoProgress(activeIndex, activeRatio) {
    const total = Math.max(1, scenes.length);
    const gap = 10;
    const width = W - 156;
    const segW = (width - gap * (total - 1)) / total;
    for (let i = 0; i < total; i++) {
      const x = 78 + i * (segW + gap);
      g.fillStyle = palette.rule;
      g.fillRect(x, 88, segW, 5);
      const fill = i < activeIndex ? 1 : i > activeIndex ? 0 : clamp(activeRatio);
      if (fill > 0) {
        g.fillStyle = palette.text;
        g.fillRect(x, 88, segW * fill, 5);
      }
    }
  }

  function heading(value, y = 335) {
    text(value, 540, y, 52, { style: "italic", color: palette.sub });
  }

  function bookCount(n) {
    return count(n, "libro", "libros");
  }

  function poster(p) {
    text("Mi año en libros", 540, 368, 92);
    text(data.year, 540, 555, 230, { color: palette.accent });
    fan(data.picks, 970, p);
    text(bookCount(data.books_count), 540, 1430, 140);
    const facts = [];
    if (data.total_pages && data.books_with_pages === data.books_count) facts.push(count(data.total_pages, "página", "páginas"));
    if (data.authors_count) facts.push(count(data.authors_count, "autor", "autores"));
    if (data.avg_rating) facts.push(number(data.avg_rating) + " / 5");
    text(facts.join("   ·   "), 540, 1565, 42, { face: sans, color: palette.sub });
  }

  function draw(scene, p, slideIndex = index) {
    base(scene, slideIndex);
    const { type, book } = scene;
    const { accent, sub } = palette;
    if (type === "poster") return poster(p);
    if (type === "intro") {
      heading("Este año terminaste");
      const n = Math.round(p * data.books_count);
      text(number(n), 540, 675, 560, { color: accent });
      text(data.books_count === 1 ? "libro" : "libros", 540, 978, 124);
      // A printed stack with one subtly offset line per book.
      const spines = Math.min(24, data.books_count);
      const height = Math.min(62, 360 / spines);
      for (let i = 0; i < spines; i++) {
        const w = 470 + (i * 163 + 59) % 310;
        const x = 540 - w / 2 + (i * 193) % 91 - 45;
        g.fillStyle = i % 4 === 0 ? accent : i % 3 === 1 ? sub : palette.text;
        g.fillRect(x, 1450 - (i + 1) * height, w * ease(p * 1.8 - i / spines * .75), height * .77);
      }
      const goal = data.goal && data.books_count >= data.goal ? `Cumpliste tu reto de ${bookCount(data.goal)}` : "";
      const line = data.total_pages ? `${number(data.total_pages)} páginas${data.books_with_pages < data.books_count ? " registradas" : ""}` :
        count(data.active_months, "mes de lectura", "meses de lectura");
      text(goal || line, 540, 1570, 49, { face: sans });
    } else if (type === "months") {
      heading("Tu ritmo de lectura");
      text(months[scene.month], 540, 576, 167, { color: accent });
      text(`Terminaste ${bookCount(data.months[scene.month])}`, 540, 720, 59);
      const peak = Math.max(1, ...(data.months || []));
      data.months.forEach((n, i) => {
        const x = 111 + i * 78;
        const height = 485 * n / peak * ease(p * 1.65 - i * .058);
        g.fillStyle = i === scene.month ? accent : sub;
        g.fillRect(x - 24, 1400 - height, 48, height);
        if (n) text(n, x, 1361 - height, 34, { face: mono });
        text(months[i][0], x, 1455, 34, { face: mono, color: sub });
      });
      rule(1400);
      text(`${count(data.active_months, "mes con lecturas", "meses con lecturas")}`, 540, 1580, 43, { face: sans, color: sub });
    } else if (type === "favorite" || type === "length") {
      heading(type === "length" ? "Tu lectura más larga" : data.rated_count ? "Entre tus mejores lecturas" : "Tu última lectura");
      art(book, 540, 810 + 85 * (1 - p), 482, -.052 * p);
      paragraph(book.title, 540, 1364, 77, 902, 3);
      text(book.author, 540, 1520, 42, { face: sans, color: sub });
      const stat = type === "length" ? count(book.pages, "página", "páginas") :
        val(book) ? number(val(book)) + " / 5" : (book.date_read || "").slice(0, 10).split("-").filter(Boolean).reverse().join(" · ");
      text(stat, 540, 1615, 55, { face: mono, color: accent });
    } else if (type === "genres") {
      heading("Tus temas más leídos");
      const genres = Object.entries(data.genres).slice(0, 3);
      genres.forEach(([genre, n], i) => {
        const y = 595 + i * 401;
        const offset = (1 - ease(p * 1.6 - i * .26)) * 220;
        text(bookCount(n), 80 + offset, y - 100, 40, { face: mono, color: accent, align: "left" });
        paragraph(genre, 80 + offset, y + 42, 84, 910, 2, { align: "left" });
        if (i < genres.length - 1) rule(y + 202);
      });
    } else if (type === "review") {
      heading("En tus palabras");
      text("“", 540, 555, 255, { color: accent });
      paragraph(scene.quote, 540, 878 + (1 - p) * 80, 68, 895, 10, { style: "italic" });
      art(book, 205, 1436, 196, -.045);
      paragraph(book.title, 357, 1395, 57, 635, 3, { align: "left" });
      text(book.author, 357, 1532, 35, { face: sans, color: sub, align: "left", width: 632 });
    }
  }

  function buildScenes() {
    scenes.length = 0;
    scenes.push({ type: "intro", alt: `En ${data.year} terminaste ${bookCount(data.books_count)}.` });
    const month = data.months.indexOf(Math.max(...data.months));
    if (data.books_count > 1) scenes.push({
      type: "months", month, alt: `En ${months[month].toLowerCase()} terminaste ${bookCount(data.months[month])}.`,
    });
    const book = data.picks[0];
    scenes.push({ type: "favorite", book, alt: `${book.title}, de ${book.author}. ${val(book) ? number(val(book)) + " de 5." : ""}` });
    if (data.longest_book && data.books_with_pages > 1 && data.longest_book.id !== book.id) {
      scenes.push({
        type: "length", book: data.longest_book,
        alt: `Tu lectura más larga fue ${data.longest_book.title}, con ${number(data.longest_book.pages)} páginas.`,
      });
    }
    const genres = Object.entries(data.genres);
    if (genres.length >= 2) scenes.push({
      type: "genres", alt: genres.slice(0, 3).map(([g, n]) => `${g}, ${bookCount(n)}`).join(". "),
    });
    if (data.review) {
      const review = data.review.my_review.trim().replace(/\s+/g, " ");
      const quote = review.length > 230 ? review.slice(0, 229).replace(/\s+\S*$/, "") + "…" : review;
      scenes.push({ type: "review", book: data.review, quote, alt: `Reseña de ${data.review.title}. ${quote}` });
    }
    scenes.push({ type: "poster", alt: caption() });
  }

  function caption() {
    let line = `En ${data.year} leí ${bookCount(data.books_count)}`;
    if (data.total_pages && data.books_with_pages === data.books_count) line += ` y ${number(data.total_pages)} páginas`;
    const favorite = data.picks[0];
    if (data.rated_count && val(favorite) >= 4) {
      const title = favorite.title.length > 94 ? favorite.title.slice(0, 90) + "…" : favorite.title;
      line += `. Entre mis favoritos, «${title}»`;
    }
    return line + ". #Nivola";
  }

  function loadArt(book, target) {
    const src = ctx.buildCoverSrc(book.cover_path, book.id, book.cover_url);
    if (!src) return Promise.resolve();
    return new Promise(resolve => {
      const img = new Image();
      const finish = ok => {
        if (ok && img.naturalWidth > 1) target.set(book.id, img);
        img.onload = img.onerror = null;
        clearTimeout(timeout);
        resolve();
      };
      const timeout = setTimeout(() => finish(false), 3500);
      img.crossOrigin = "anonymous";
      img.referrerPolicy = "no-referrer";
      img.onload = () => finish(true);
      img.onerror = () => finish(false);
      img.src = src;
    });
  }

  async function open(year, shareOnly = false) {
    if (!year?.picks?.length) return;
    clearVideo();
    data = { ...year, theme: document.documentElement.dataset.theme === "paper" ? "paper" : "ink" };
    const myGeneration = ++generation;
    images = new Map();
    standalone = shareOnly;
    busy = true;
    paused = reduceMotion.matches;
    exporting = shareOnly;
    shareMode = "image";
    file = null;
    imageFile = null;
    buildScenes();
    index = shareOnly ? scenes.length - 1 : 0;
    $(".wrapped-progress").innerHTML = scenes.map(() => "<span><i></i></span>").join("");
    progressBars = Array.from($(".wrapped-progress").querySelectorAll("i"));
    modal.classList.add("is-busy");
    modal.classList.toggle("is-export", exporting);
    modal.classList.remove("is-recording", "is-video-ready");
    $("#wrapped-title").textContent = shareOnly ? `Compartir mi ${data.year}` : `Wrapped ${data.year}`;
    $("#wrapped-message").textContent = "";
    $("#wrapped-back").classList.toggle("hidden", standalone);
    $("#wrapped-alt").textContent = "";
    if (!modal.open) modal.showModal();
    const books = new Map([...data.picks.slice(0, 3), ...scenes.filter(s => s.book).map(s => s.book)].map(b => [b.id, b]));
    const fonts = [`500 46px ${display}`, `400 80px ${serif}`, `italic 400 64px ${serif}`, `400 40px ${sans}`, `400 34px ${mono}`];
    await Promise.all([
      Promise.race([Promise.allSettled(fonts.map(f => document.fonts.load(f))), new Promise(r => setTimeout(r, 2000))]),
      ...Array.from(books.values(), b => loadArt(b, images)),
    ]);
    if (generation !== myGeneration || !modal.open) return;
    modal.classList.remove("is-busy");
    busy = false;
    if (shareOnly) prepareShare();
    else showSlide(index);
  }

  function duration() {
    return scenes[index].type === "review" ? 11500 : 7200;
  }

  let progressBars = [];

  function progress() {
    for (let n = 0; n < progressBars.length; n++) {
      progressBars[n].style.transform = "scaleX(" + (n < index ? 1 : n > index ? 0 : clamp(time / duration())) + ")";
    }
  }

  function controls() {
    $("#wrapped-prev").disabled = index === 0;
    $("#wrapped-toggle").textContent = time >= duration() ? "Repetir" : paused ? "Continuar" : "Pausar";
    const end = index === scenes.length - 1;
    $("#wrapped-next").textContent = end ? "↻" : "→";
    $("#wrapped-next").setAttribute("aria-label", end ? "Volver al principio" : "Siguiente");
  }

  function tick(now) {
    if (paused || exporting || !modal.open) return;
    const previous = time;
    time = Math.max(0, now - started);
    if (previous < 950 && !reduceMotion.matches) draw(scenes[index], ease(time / 950));
    progress();
    if (time >= duration()) {
      if (index < scenes.length - 1) showSlide(index + 1);
      else {
        paused = true;
        controls();
      }
    } else frame = requestAnimationFrame(tick);
  }

  function describe() {
    const label = scenes[index].alt;
    canvas.setAttribute("aria-label", label);
    $("#wrapped-alt").textContent = label;
  }

  function showSlide(next) {
    if (busy || exporting || next < 0) return;
    cancelAnimationFrame(frame);
    if (next >= scenes.length) {
      next = 0;
      paused = reduceMotion.matches;
    }
    index = next;
    time = 0;
    started = performance.now();
    describe();
    controls();
    progress();
    draw(scenes[index], paused || reduceMotion.matches ? 1 : 0);
    if (!paused) frame = requestAnimationFrame(tick);
  }

  function toggle() {
    if (busy || exporting) return;
    if (time >= duration()) return showSlide(scenes.length);
    paused = !paused;
    cancelAnimationFrame(frame);
    if (paused) {
      draw(scenes[index], 1);
    } else {
      // Resume at the still frame if the entrance has already been completed.
      time = Math.max(time, 950);
      started = performance.now() - time;
      frame = requestAnimationFrame(tick);
    }
    controls();
  }

  function nativeFiles(extra = {}) {
    try {
      return !!(file && navigator.share && navigator.canShare?.({ files: [file], ...extra }));
    } catch (_) { return false; }
  }

  function videoDuration(scene) {
    if (scene.type === "review") return 3800;
    if (scene.type === "poster") return 3000;
    if (scene.type === "intro" || scene.type === "length") return 2400;
    return 2600;
  }

  function pickVideoFormat() {
    if (typeof MediaRecorder === "undefined" || typeof canvas.captureStream !== "function") return null;
    if (typeof MediaRecorder.isTypeSupported === "function") {
      for (const fmt of VIDEO_FORMATS) {
        try {
          if (MediaRecorder.isTypeSupported(fmt.mime)) return fmt;
        } catch (_) {}
      }
    }
    return { mime: "", ext: "webm", label: "vídeo" };
  }

  function stopRecording() {
    if (recording) {
      const current = recording;
      recording = null;
      current.cancel();
    }
    modal.classList.remove("is-recording");
    const fill = $("#wrapped-record-fill");
    if (fill) fill.style.transform = "scaleX(0)";
  }

  function clearVideo() {
    stopRecording();
    if (videoEl) {
      videoEl.pause();
      videoEl.removeAttribute("src");
      videoEl.load();
    }
    if (videoUrl) {
      URL.revokeObjectURL(videoUrl);
      videoUrl = "";
    }
    videoFile = null;
    videoExt = "mp4";
    modal.classList.remove("is-video-ready");
  }

  function syncFormatButtons() {
    $("#wrapped-format-image").setAttribute("aria-pressed", String(shareMode === "image"));
    $("#wrapped-format-video").setAttribute("aria-pressed", String(shareMode === "video"));
  }

  function readyMessage() {
    if (shareMode === "video") {
      const fmt = videoExt.toUpperCase();
      return nativeFiles() ?
        (nativeFiles({ text: caption() }) ? `Vídeo ${fmt} listo. Elige Instagram o X en el menú de compartir de tu dispositivo.` :
          `Vídeo ${fmt} listo. Elige Instagram en el menú de compartir. X abre un borrador de texto.`) :
        `Vídeo ${fmt} listo. Instagram descarga el vídeo para tu historia o reel; X abre un borrador de texto.`;
    }
    return nativeFiles() ?
      (nativeFiles({ text: caption() }) ? "Elige Instagram o X en el menú de compartir de tu dispositivo." :
        "Elige Instagram en el menú de compartir. X abre un borrador de texto.") :
      "Instagram descarga la imagen para tu historia. X abre un borrador de texto.";
  }

  function encodePoster(id, ready) {
    // Some mobile browsers schedule toBlob on idle frames, which can be
    // delayed for several seconds after an animation. Encode synchronously
    // only if needed, and never deliver an older slide after navigation.
    let done = false;
    const active = () => !done && id === generation && modal.open && exporting && shareMode === "image";
    function finish(blob) {
      if (!active()) return;
      done = true;
      clearTimeout(timer);
      ready(blob);
    }
    function fallback() {
      if (!active()) return;
      let blob = null;
      try {
        const encoded = canvas.toDataURL("image/png").split(",")[1];
        if (encoded) {
          const bytes = atob(encoded);
          const buffer = new Uint8Array(bytes.length);
          for (let i = 0; i < bytes.length; i++) buffer[i] = bytes.charCodeAt(i);
          blob = new Blob([buffer], { type: "image/png" });
        }
      } catch (_) { /* A text draft remains available when export fails. */ }
      finish(blob);
    }
    const timer = setTimeout(fallback, 1200);
    try { canvas.toBlob(blob => blob ? finish(blob) : fallback(), "image/png"); }
    catch (_) { fallback(); }
  }

  function prepareImage() {
    stopRecording();
    if (videoEl) videoEl.pause();
    modal.classList.remove("is-video-ready");
    shareMode = "image";
    syncFormatButtons();
    $("#wrapped-title").textContent = standalone ? `Compartir mi ${data.year}` : "Compartir esta página";
    $("#wrapped-download").textContent = "Guardar PNG";
    $("#wrapped-twitter").removeAttribute("data-draft");
    describe();
    draw(scenes[index], 1);
    if (imageFile) {
      file = imageFile;
      $("#wrapped-download").disabled = $("#wrapped-instagram").disabled = $("#wrapped-twitter").disabled = false;
      $("#wrapped-message").textContent = readyMessage();
      return;
    }
    const myGeneration = ++generation;
    file = null;
    $("#wrapped-download").disabled = $("#wrapped-instagram").disabled = $("#wrapped-twitter").disabled = true;
    const notice = $("#wrapped-message");
    notice.textContent = "Preparando imagen…";
    encodePoster(myGeneration, blob => {
      $("#wrapped-twitter").disabled = false;
      if (!blob) {
        notice.textContent = "No se pudo generar la imagen. Puedes compartir el texto en X.";
        return;
      }
      imageFile = new File([blob], `Nivola-${data.year}-${index + 1}.png`, { type: "image/png" });
      file = imageFile;
      $("#wrapped-download").disabled = $("#wrapped-instagram").disabled = false;
      notice.textContent = readyMessage();
    });
  }

  function showReadyVideo() {
    file = videoFile;
    modal.classList.remove("is-recording");
    modal.classList.add("is-video-ready");
    $("#wrapped-download").textContent = videoExt === "mp4" ? "Guardar MP4" : "Guardar WebM";
    $("#wrapped-download").disabled = $("#wrapped-instagram").disabled = $("#wrapped-twitter").disabled = false;
    $("#wrapped-message").textContent = readyMessage();
    if (videoEl) videoEl.play().catch(() => {});
  }

  function recordVideo() {
    stopRecording();
    const notice = $("#wrapped-message");
    const format = pickVideoFormat();
    $("#wrapped-download").textContent = "Guardar vídeo";
    $("#wrapped-twitter").removeAttribute("data-draft");
    if (!format) {
      file = null;
      $("#wrapped-download").disabled = $("#wrapped-instagram").disabled = true;
      $("#wrapped-twitter").disabled = false;
      notice.textContent = "Tu navegador no permite grabar vídeo desde el lienzo. Puedes compartirlo como imagen PNG.";
      return;
    }
    const myGeneration = ++generation;
    file = null;
    modal.classList.remove("is-video-ready");
    modal.classList.add("is-recording");
    $("#wrapped-download").disabled = $("#wrapped-instagram").disabled = $("#wrapped-twitter").disabled = true;

    const segments = [];
    let cursor = 0;
    scenes.forEach((scene, i) => {
      const dur = videoDuration(scene);
      segments.push({ i, scene, start: cursor, end: cursor + dur, dur });
      cursor += dur;
    });
    const totalDuration = cursor;
    const prevCanvas = document.createElement("canvas");
    prevCanvas.width = W;
    prevCanvas.height = H;
    const prevCtx = prevCanvas.getContext("2d", { alpha: false });
    const recordFill = $("#wrapped-record-fill");

    // Draw frame 0 before starting capture so the opening frame is populated.
    draw(scenes[0], reduceMotion.matches ? 1 : 0, 0);
    drawVideoProgress(0, 0);

    let stream, recorder;
    try {
      stream = canvas.captureStream(VIDEO_FPS);
      const opts = format.mime
        ? { mimeType: format.mime, videoBitsPerSecond: VIDEO_BITRATE }
        : { videoBitsPerSecond: VIDEO_BITRATE };
      try {
        recorder = new MediaRecorder(stream, opts);
      } catch (_) {
        recorder = format.mime ? new MediaRecorder(stream, { mimeType: format.mime }) : new MediaRecorder(stream);
      }
    } catch (_) {
      if (stream) stream.getTracks().forEach(t => t.stop());
      modal.classList.remove("is-recording");
      $("#wrapped-twitter").disabled = false;
      notice.textContent = "No se pudo iniciar la grabación de vídeo. Puedes compartirlo como imagen PNG.";
      return;
    }

    const chunks = [];
    let cancelled = false, recFrame = 0, endTimer = 0, lastSlide = 0, lastAnnounced = -1;
    const cleanupStream = () => stream.getTracks().forEach(t => t.stop());
    const active = () => !cancelled && myGeneration === generation && modal.open && exporting && shareMode === "video";

    const controller = {
      cancel() {
        cancelled = true;
        cancelAnimationFrame(recFrame);
        clearTimeout(endTimer);
        if (recorder.state !== "inactive") {
          try { recorder.stop(); } catch (_) {}
        }
        cleanupStream();
      },
    };
    recording = controller;

    recorder.ondataavailable = e => {
      if (e.data && e.data.size > 0) chunks.push(e.data);
    };
    recorder.onerror = () => {
      if (!active()) return;
      stopRecording();
      $("#wrapped-twitter").disabled = false;
      notice.textContent = "No se pudo generar el vídeo. Pulsa Vídeo para reintentar o compártelo como PNG.";
    };
    recorder.onstop = () => {
      cleanupStream();
      if (recording === controller) recording = null;
      if (!active()) return;
      modal.classList.remove("is-recording");
      if (recordFill) recordFill.style.transform = "scaleX(0)";
      const rawType = (recorder.mimeType || chunks[0]?.type || format.mime || "video/webm").split(";")[0].trim().toLowerCase();
      const isMp4 = rawType.includes("mp4");
      const cleanMime = isMp4 ? "video/mp4" : rawType.includes("webm") ? "video/webm" : rawType || "video/webm";
      const ext = isMp4 ? "mp4" : "webm";
      const blob = new Blob(chunks, { type: cleanMime });
      if (!blob.size) {
        $("#wrapped-twitter").disabled = false;
        notice.textContent = "No se pudo generar el vídeo. Pulsa Vídeo para reintentar o compártelo como PNG.";
        return;
      }
      if (videoUrl) URL.revokeObjectURL(videoUrl);
      videoExt = ext;
      videoFile = new File([blob], `Nivola-${data.year}-wrapped.${ext}`, { type: cleanMime });
      videoUrl = URL.createObjectURL(videoFile);
      if (videoEl) {
        videoEl.src = videoUrl;
        videoEl.load();
      }
      showReadyVideo();
    };

    try {
      recorder.start(250);
    } catch (_) {
      stopRecording();
      $("#wrapped-twitter").disabled = false;
      notice.textContent = "No se pudo iniciar la grabación de vídeo. Puedes compartirlo como imagen PNG.";
      return;
    }

    const startTime = performance.now();
    function step(now) {
      if (!active()) return;
      const elapsed = Math.min(totalDuration, Math.max(0, now - startTime));
      let seg = segments[segments.length - 1];
      for (const candidate of segments) {
        if (elapsed < candidate.end) { seg = candidate; break; }
      }
      if (seg.i !== lastSlide) {
        draw(scenes[lastSlide], 1, lastSlide);
        prevCtx.drawImage(canvas, 0, 0);
        lastSlide = seg.i;
      }
      const local = elapsed - seg.start;
      const p = reduceMotion.matches ? 1 : ease(local / 900);
      draw(seg.scene, p, seg.i);
      if (seg.i > 0 && local < VIDEO_FADE) {
        g.save();
        g.globalAlpha = 1 - ease(local / VIDEO_FADE);
        g.drawImage(prevCanvas, 0, 0);
        g.restore();
      }
      drawVideoProgress(seg.i, clamp(local / seg.dur));
      if (recordFill) recordFill.style.transform = `scaleX(${clamp(elapsed / totalDuration)})`;
      if (seg.i !== lastAnnounced) {
        lastAnnounced = seg.i;
        notice.textContent = `Grabando vídeo… página ${seg.i + 1} de ${scenes.length}`;
      }
      if (elapsed >= totalDuration) {
        draw(seg.scene, 1, seg.i);
        drawVideoProgress(seg.i, 1);
        endTimer = setTimeout(() => {
          if (!active()) return;
          if (recorder.state !== "inactive") {
            try { recorder.stop(); } catch (_) {}
          }
        }, VIDEO_END_HOLD);
      } else {
        recFrame = requestAnimationFrame(step);
      }
    }
    recFrame = requestAnimationFrame(step);
  }

  function prepareVideo() {
    shareMode = "video";
    syncFormatButtons();
    $("#wrapped-title").textContent = standalone ? `Compartir mi ${data.year}` : `Vídeo de Wrapped ${data.year}`;
    $("#wrapped-twitter").removeAttribute("data-draft");
    if (videoFile) return showReadyVideo();
    recordVideo();
  }

  function setShareMode(mode) {
    if (busy || !exporting) return;
    if (mode === "video") {
      if (shareMode === "video" && recording) return;
      prepareVideo();
    } else {
      prepareImage();
    }
  }

  function prepareShare() {
    if (busy) return;
    cancelAnimationFrame(frame);
    exporting = true;
    paused = true;
    imageFile = null;
    modal.classList.add("is-export");
    prepareImage();
  }

  function download(instagram = false) {
    if (!file) return;
    const link = document.createElement("a");
    const url = URL.createObjectURL(file);
    link.href = url;
    link.download = file.name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    if (shareMode === "video") {
      $("#wrapped-message").textContent = instagram ?
        "Añade el vídeo descargado a tu historia o reel de Instagram." :
        `Vídeo ${videoExt.toUpperCase()} de 1080 × 1920 listo para compartir.`;
    } else {
      $("#wrapped-message").textContent = instagram ?
        "Añade la imagen descargada a tu historia de Instagram." : "PNG de 1080 × 1920 listo para compartir.";
    }
  }

  async function instagram() {
    if (!nativeFiles()) return download(true);
    try {
      await navigator.share({ files: [file] });
    } catch (error) {
      if (error.name !== "AbortError" && modal.open) download(true);
    }
  }

  async function twitter() {
    const text = caption();
    const button = $("#wrapped-twitter");
    if (!button.dataset.draft && nativeFiles({ text })) {
      try {
        await navigator.share({ files: [file], text });
      } catch (error) {
        if (error.name !== "AbortError" && modal.open) {
          button.dataset.draft = "true";
          $("#wrapped-message").textContent = shareMode === "video" ?
            "Pulsa X de nuevo para abrir un borrador de texto y adjuntar el vídeo." :
            "Pulsa X de nuevo para abrir un borrador de texto y adjuntar el PNG.";
        }
      }
      return;
    }
    const url = new URL("https://twitter.com/intent/tweet");
    url.searchParams.set("text", text);
    window.open(url.toString(), "_blank", "noopener,noreferrer");
    $("#wrapped-message").textContent = shareMode === "video" ?
      "Para añadir este vídeo al borrador de X, guárdalo y adjúntalo." :
      "Para añadir esta imagen al borrador de X, guárdala en PNG y adjúntala.";
  }

  function close() {
    if (modal.open) modal.close();
  }

  function init(config) {
    ({ months, number, count } = config);
    ctx = config;
    $("#wrapped-close").onclick = close;
    $("#wrapped-prev").onclick = () => showSlide(index - 1);
    $("#wrapped-next").onclick = () => showSlide(index + 1);
    $("#wrapped-toggle").onclick = toggle;
    $("#wrapped-share").onclick = prepareShare;
    $("#wrapped-format-image").onclick = () => setShareMode("image");
    $("#wrapped-format-video").onclick = () => setShareMode("video");
    $("#wrapped-download").onclick = () => download();
    $("#wrapped-instagram").onclick = instagram;
    $("#wrapped-twitter").onclick = twitter;
    $("#wrapped-back").onclick = () => {
      stopRecording();
      if (videoEl) videoEl.pause();
      exporting = false;
      file = null;
      imageFile = null;
      modal.classList.remove("is-export", "is-video-ready");
      $("#wrapped-title").textContent = `Wrapped ${data.year}`;
      draw(scenes[index], 1);
      controls();
      $("#wrapped-toggle").focus();
    };
    modal.onclose = () => {
      if (modal.open) return;
      ++generation;
      cancelAnimationFrame(frame);
      clearVideo();
      busy = false;
      exporting = false;
      file = null;
      imageFile = null;
      images = null;
      modal.classList.remove("is-export", "is-busy");
      g.clearRect(0, 0, W, H);
      canvas.removeAttribute("aria-label");
      $("#wrapped-alt").textContent = "";
    };
    modal.onkeydown = e => {
      if (busy || exporting || e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "ArrowRight") showSlide(index + 1);
      else if (e.key === "ArrowLeft") showSlide(index - 1);
      else if (e.key === " ") toggle();
      else return;
      e.preventDefault();
    };
    let start;
    canvas.onpointerdown = e => { start = e.clientX; canvas.setPointerCapture(e.pointerId); };
    canvas.onpointerup = e => {
      if (busy || exporting || start == null) return;
      const dx = e.clientX - start;
      start = null;
      if (Math.abs(dx) > 40) return showSlide(index + (dx < 0 ? 1 : -1));
      const ratio = (e.clientX - canvas.getBoundingClientRect().left) / canvas.clientWidth;
      if (ratio < 0.3) showSlide(index - 1);
      else if (ratio > 0.7) showSlide(index + 1);
      else toggle();
    };
    canvas.onpointercancel = () => { start = null; };
    modal.onclick = e => { if (e.target === modal) close(); };
    document.addEventListener("visibilitychange", () => {
      if (!modal.open || !document.hidden) return;
      if (recording) {
        stopRecording();
        $("#wrapped-twitter").disabled = false;
        $("#wrapped-message").textContent = "La grabación se detuvo al salir de la pestaña. Pulsa Vídeo de nuevo para reintentar.";
      } else if (!paused) {
        toggle();
      }
    });
  }

  return { init, open, close };
})();
