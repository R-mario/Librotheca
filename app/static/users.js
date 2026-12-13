/* Sesión, invitaciones e importaciones de la biblioteca activa. */
window.LibraryAccounts = (() => {
  const $ = sel => document.querySelector(sel);
  const show = (el, visible) => el.classList.toggle("hidden", !visible);
  let auth = null;
  let ctx;
  let switching = false;
  const inviteCode = () => /^#invite\/([\w-]+)$/.exec(location.hash)?.[1] || "";
  const invitation = inviteCode();
  const sessionKey = "librotheca-session-changed";

  function changeSession(announce = true, keepInvite = false) {
    if (switching) return;
    switching = true;
    document.body.classList.add("access-pending");
    document.querySelectorAll("dialog[open]").forEach(el => el.close());
    if (announce) {
      try { localStorage.setItem(sessionKey, String(Date.now())); } catch (_) {}
    }
    if (!keepInvite) history.replaceState(null, "", location.pathname);
    location.reload();
  }

  async function request(url, options = {}) {
    if (!String(url).startsWith("/api/")) return window.fetch(url, options);
    const headers = new Headers(options.headers);
    if (auth?.can_read && (!url.startsWith("/api/auth/") || url === "/api/auth/logout")) {
      headers.set("X-Library-Account", auth.user?.id || auth.role);
    }
    const response = await window.fetch(url, { ...options, headers, cache: "no-store" });
    if (response.status === 409 && (await response.clone().json().catch(() => ({}))).session_changed) {
      changeSession(false);
    }
    return response;
  }

  async function api(url, data, method = "POST") {
    const binary = data instanceof File;
    const res = await request(url, data === undefined ? {} : {
      method,
      headers: { "Content-Type": binary ? "application/octet-stream" : "application/json" },
      body: binary ? data : JSON.stringify(data),
    });
    const result = await res.json().catch(() => null);
    if (!res.ok || !result) throw new Error(result?.error || "No se pudo completar la operación.");
    return result;
  }

  function showGate(mode) {
    const form = $("#form-auth-gate");
    const { username, confirm, password, code } = form.elements;
    const setup = mode === "setup";
    const register = mode === "register";
    const creating = setup || register;
    const legacy = mode === "legacy";
    const blocked = setup && auth.setup_local === false;
    const signedInInvite = mode === "invite";
    document.body.classList.add("access-pending");
    show($("#auth-gate"), true);
    form.reset();
    togglePassword(false);
    $("#auth-gate-error").textContent = "";
    $("#access-heading").textContent = signedInInvite ? "Invitación recibida" : setup ? "Crea tu cuenta principal" :
      register ? "Crea tu biblioteca" : "Entra en tu biblioteca";
    $("#access-copy").textContent = blocked ? "Completa la configuración desde localhost en el servidor o usa python3 app/server.py --create-admin." :
      signedInInvite ? "Cierra tu sesión para usar esta invitación." :
      setup ? "Esta cuenta conservará la biblioteca del servidor y podrá invitar a otros lectores." :
      register ? "Cada cuenta tiene su propia biblioteca privada." : "";
    show(form, !(blocked || signedInInvite));
    show($("#access-code"), register && (!auth.registration_open || !!invitation));
    code.required = register && !auth.registration_open;
    code.value = register ? invitation : "";
    show($("#access-name"), !legacy);
    username.required = !legacy;
    username.minLength = creating ? 3 : 1;
    show($("#access-display"), creating);
    show($("#access-confirm"), creating);
    confirm.required = creating;
    password.autocomplete = creating ? "new-password" : "current-password";
    password.minLength = creating ? 10 : 1;
    password.placeholder = creating ? "Mínimo 10 caracteres" : "";
    $("#btn-auth-gate-submit").textContent = setup ? "Crear cuenta principal" : register ? "Crear cuenta" : "Entrar";
    const toggle = $("#access-switch");
    show(toggle, auth.accounts_enabled && !setup && !auth.strict_read_only && !signedInInvite);
    toggle.textContent = register ? "Ya tengo cuenta" : auth.registration_open ? "Crear cuenta" : "Tengo una invitación";
    toggle.onclick = () => showGate(register ? "login" : "register");
    const other = $("#access-legacy");
    show(other, auth.legacy_login && auth.accounts_enabled && !creating && !signedInInvite);
    other.textContent = legacy ? "Usar mi cuenta" : "Entrar solo con contraseña";
    other.onclick = () => showGate(legacy ? "login" : "legacy");
    const back = $("#access-back");
    show(back, auth.can_read);
    back.textContent = "Volver a la biblioteca";
    back.onclick = () => {
      if (invitation) changeSession(false);
      else hideGate();
    };
    show($("#access-retry"), signedInInvite);
    if (signedInInvite) {
      $("#access-retry").textContent = "Cerrar sesión y continuar";
      $("#access-retry").onclick = async e => {
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
          await api("/api/auth/logout", {});
          changeSession(true, true);
        } catch (error) {
          $("#auth-gate-error").textContent = error.message;
          btn.disabled = false;
        }
      };
    }
    form.onsubmit = async e => {
      e.preventDefault();
      const btn = $("#btn-auth-gate-submit");
      btn.disabled = true;
      $("#auth-gate-error").textContent = "";
      try {
        if (creating && password.value !== confirm.value) throw new Error("Las contraseñas no coinciden.");
        const payload = { username: legacy ? "" : username.value.trim(), password: password.value };
        if (creating) payload.display_name = form.elements.display_name.value.trim();
        if (register) payload.code = code.value.trim();
        await api("/api/auth/" + (setup ? "setup-admin" : register ? "register" : "login"), payload);
        changeSession();
      } catch (error) {
        $("#auth-gate-error").textContent = error.message;
      } finally {
        btn.disabled = false;
      }
    };
    if (!blocked && !signedInInvite) (legacy ? password : username).focus();
  }

  function togglePassword(visible) {
    const fields = $("#form-auth-gate").elements;
    fields.password.type = fields.confirm.type = visible ? "text" : "password";
    const button = $("#access-show-password");
    button.setAttribute("aria-pressed", String(visible));
    button.title = visible ? "Ocultar contraseña" : "Mostrar contraseña";
    button.onclick = () => togglePassword(!visible);
  }

  function hideGate() {
    show($("#auth-gate"), false);
    document.body.classList.remove("access-pending");
  }

  function showConnectionError() {
    $("#access-heading").textContent = "No se pudo abrir la biblioteca";
    $("#access-copy").textContent = "Comprueba la conexión e inténtalo de nuevo.";
    show($("#access-retry"), true);
    $("#access-retry").onclick = () => location.reload();
  }

  function configureUI() {
    document.body.classList.toggle("is-readonly", !auth.can_write);
    document.body.classList.toggle("can-sync", !!auth.can_sync);
    show($("#btn-pipeline-open"), !!auth.pipeline);
    show($("#btn-hc-pull"), !!auth.hardcover);
    show($("#manage-users"), !!auth.can_manage_users);
    $("#manage-users").textContent = auth.needs_admin_setup ? "Crear cuenta principal" : "Usuarios e invitaciones";
    show($("#btn-account"), !!auth.user && auth.can_write);
    show($("#btn-auth-action"), auth.authenticated || auth.login_available);
    show($("#readonly-badge"), !auth.can_write);
    $("#btn-auth-label").textContent = auth.authenticated ? "Cerrar sesión" : "Entrar";
    $("#btn-auth-action").title = $("#btn-auth-label").textContent;
    $("#btn-mobile-more").title = auth.user ? auth.user.display_name + " · Mi cuenta" : "Más opciones";
    $("#btn-mobile-more").setAttribute("aria-label", $("#btn-mobile-more").title);
    $("#btn-account").textContent = auth.user ? "Mi cuenta · @" + auth.user.username : "Mi cuenta";
    $("#btn-auth-action").onclick = async () => {
      if (!auth.authenticated) return showGate(auth.accounts_enabled ? "login" : "legacy");
      try {
        await api("/api/auth/logout", {});
        changeSession();
      } catch (_) { ctx.showToast("No se pudo cerrar la sesión. Inténtalo de nuevo."); }
    };
  }

  async function init(config) {
    ctx = config;
    window.addEventListener("storage", e => { if (e.key === sessionKey) changeSession(false); });
    window.addEventListener("pageshow", e => { if (e.persisted) changeSession(false); });
    document.querySelectorAll("dialog [data-close]").forEach(btn => btn.onclick = () => btn.closest("dialog").close());
    try {
      auth = await api("/api/auth/status");
    } catch (_) {
      return showConnectionError();
    }
    configureUI();
    if (auth.can_write) {
      bindAccount();
      bindImports();
      if (auth.can_manage_users) bindUsers();
    }
    if (auth.role === "setup") showGate("setup");
    else if (invitation && !auth.strict_read_only) showGate(auth.authenticated ? "invite" : "register");
    else if (auth.requires_login) showGate(auth.accounts_enabled ? "login" : "legacy");
    else if (auth.can_read) {
      try {
        await ctx.loadLibrary(auth);
        if (!switching) hideGate();
      } catch (_) {
        showConnectionError();
      }
    }
  }

  function bindAccount() {
    const dialog = $("#account-dialog");
    const form = $("#account-form");
    $("#btn-account").onclick = () => {
      form.reset();
      form.querySelector("details").open = false;
      form.elements.display_name.value = auth.user.display_name;
      $("#account-identity").textContent = "@" + auth.user.username + (auth.user.library_public ? " · Biblioteca pública" : " · Biblioteca privada");
      $("#account-error").textContent = "";
      dialog.showModal();
    };
    dialog.onclose = () => form.reset();
    form.onsubmit = async e => {
      e.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      btn.disabled = true;
      try {
        const { confirm, ...data } = Object.fromEntries(new FormData(form));
        if (data.new_password !== confirm) {
          form.querySelector("details").open = true;
          form.elements.confirm.focus();
          throw new Error("Las contraseñas no coinciden.");
        }
        const { auth: next } = await api("/api/account", data, "PATCH");
        Object.assign(auth, next);
        configureUI();
        dialog.close();
        ctx.showToast("Cuenta actualizada");
      } catch (error) { $("#account-error").textContent = error.message; }
      finally { btn.disabled = false; }
    };
  }

  function bindUsers() {
    const dialog = $("#users-dialog");
    const errorEl = $("#users-error");
    const action = (label, fn) => {
      const btn = document.createElement("button");
      btn.className = "text-btn";
      btn.textContent = label;
      btn.onclick = () => run(btn, fn);
      return btn;
    };
    async function run(btn, fn) {
      btn.disabled = true;
      errorEl.textContent = "";
      try { await fn(); }
      catch (error) { errorEl.textContent = error.message; }
      finally { btn.disabled = false; }
    }
    async function refresh() {
      const [users, invites] = await Promise.all([api("/api/admin/users"), api("/api/admin/invitations")]);
      $("#users-list").replaceChildren(...users.items.map(user => {
        const row = document.createElement("li");
        row.textContent = "@" + user.username + (user.role === "admin" ? " · Admin" : "") + (!user.is_active ? " · Inactivo" : "");
        if (!user.is_primary && user.id !== auth.user?.id) {
          row.append(action(user.is_active ? "Desactivar" : "Activar", async () => {
            await api("/api/admin/users/" + encodeURIComponent(user.id), { is_active: !user.is_active }, "PATCH");
            await refresh();
          }));
        }
        return row;
      }));
      $("#invite-list").replaceChildren(...invites.items.filter(inv => inv.status === "active").map(inv => {
        const row = document.createElement("li");
        const link = document.createElement("input");
        link.type = "text";
        link.readOnly = true;
        link.value = location.origin + location.pathname + "#invite/" + inv.code;
        link.setAttribute("aria-label", "Enlace de invitación");
        link.onclick = () => link.select();
        row.append(link, action("Copiar", async () => {
          try {
            await navigator.clipboard.writeText(link.value);
            $("#invite-status").textContent = "Enlace copiado";
          } catch (_) {
            link.select();
            $("#invite-status").textContent = "Copia el enlace seleccionado.";
          }
        }), action("Revocar", async () => {
          await api("/api/admin/invitations/" + encodeURIComponent(inv.code) + "/revoke", {});
          $("#invite-status").textContent = "Invitación revocada";
          await refresh();
        }));
        return row;
      }));
    }
    $("#manage-users").onclick = () => {
      if (auth.needs_admin_setup) return showGate("setup");
      $("#invite-status").textContent = "";
      dialog.showModal();
      run($("#manage-users"), refresh);
    };
    dialog.onclose = () => $("#user-create").reset();
    $("#user-create").onsubmit = e => {
      e.preventDefault();
      run($("#user-submit"), async () => {
        await api("/api/admin/users", Object.fromEntries(new FormData(e.target)));
        e.target.reset();
        await refresh();
      });
    };
    $("#btn-invite").onclick = () => run($("#btn-invite"), async () => {
      await api("/api/admin/invitations", { max_uses: 1, expires_in_days: 7 });
      $("#invite-status").textContent = "";
      await refresh();
    });
  }

  function bindImports() {
    const dialog = $("#import-dialog");
    const quantity = (n, singular, plural) => n + " " + (n === 1 ? singular : plural);
    const source = $("#annotation-source");
    const book = $("#annotation-book");
    const formats = {
      gpb: [".html,.htm,.zip", "Exporta tus notas de Google Docs como página web (HTML o ZIP)."],
      kobo: [".sqlite,.zip", "Elige KoboReader.sqlite o su copia ZIP. Solo se importan las anotaciones."],
      kindle: [".txt", "Elige My Clippings.txt o Mis recortes.txt de tu Kindle."],
      ebook: [".csv", "Usa las columnas título, autor, cita, nota, página y fecha. Basta una cita o nota si eliges el libro."],
      goodreads: [".json,.zip", "Elige notes.json, notes.zip o tu archivo de datos personales de Goodreads."],
    };
    const resetSource = () => {
      const [accept, hint] = formats[source.value];
      $("#annotation-file").accept = accept;
      $("#annotation-hint").textContent = hint;
      $("#annotation-file").value = "";
    };
    source.onchange = resetSource;
    $("#btn-import").onclick = $("#welcome-import").onclick = () => {
      const books = ctx.getBooks();
      book.replaceChildren(new Option("Detectar por título", ""), ...[...books].sort((a,b) => a.title.localeCompare(b.title, "es"))
        .map(b => new Option(b.title + " · " + b.author, b.id)));
      $("#more-imports").open = false;
      show($("#more-imports"), books.length > 0);
      resetSource();
      dialog.showModal();
    };
    $("#welcome-add").onclick = () => $("#btn-add-book-open").click();
    for (const isCsv of [true, false]) {
      const form = $(isCsv ? "#goodreads-form" : "#annotations-form");
      const input = $(isCsv ? "#goodreads-file" : "#annotation-file");
      const report = form.querySelector(".import-report");
      const submit = form.querySelector("button");
      let revision = 0;
      const label = submit.textContent;
      const run = async preview => {
        const version = ++revision;
        const file = input.files[0];
        report.textContent = "";
        report.classList.remove("auth-error");
        submit.disabled = true;
        if (!file) {
          submit.textContent = label;
          return;
        }
        try {
          if (file.size > (isCsv ? 24 : 48) * 1024 * 1024) throw new Error("El archivo supera el límite de " + (isCsv ? 24 : 48) + " MB.");
          submit.textContent = preview ? "Revisando…" : "Importando…";
          const params = new URLSearchParams({ source: source.value, book_id: book.value, preview: preview ? "1" : "0" });
          const result = isCsv ? await api("/api/account/import-goodreads", {
            csv_text: await file.text(), preview, include_reviews: $("#import-reviews").checked,
            include_private_notes: $("#import-notes").checked,
          }) : await api("/api/account/import-annotations?" + params, file);
          if (!preview) {
            dialog.close();
            try {
              await ctx.onImported(isCsv, result.diary);
              ctx.showToast(isCsv ? "Biblioteca actualizada" : quantity(result.imported, "entrada importada", "entradas importadas"));
            } catch (reloadErr) {
              ctx.showToast(reloadErr.message || "Importado, pero error al recargar la biblioteca");
            }
            return;
          }
          if (version !== revision) return;
          const counts = [];
          if (result.imported) counts.push(isCsv ? quantity(result.imported, "libro nuevo", "libros nuevos")
            : quantity(result.imported, "entrada nueva", "entradas nuevas"));
          if (result.updated) counts.push(result.updated + " para actualizar");
          if (result.books) counts.push(quantity(result.books, "libro", "libros"));
          if (result.reviews) counts.push(quantity(result.reviews, "reseña", "reseñas"));
          if (result.private_notes) counts.push(quantity(result.private_notes, "nota privada", "notas privadas"));
          if (result.duplicates) counts.push(quantity(result.duplicates, "repetida", "repetidas"));
          if (result.skipped) counts.push(result.skipped + " sin importar");
          report.textContent = counts.join(" · ");
          if (result.undated) report.textContent += "\n" + quantity(result.undated, "libro sin fecha de lectura", "libros sin fecha de lectura") + " fuera del resumen anual.";
          if (result.unmatched?.length) report.textContent += "\nSin coincidencia para " + result.unmatched.join(", ") + ".";
          submit.disabled = !(result.imported || result.updated);
        } catch (error) {
          if (version !== revision) return;
          report.classList.add("auth-error");
          report.textContent = error.message;
          if (!preview) submit.disabled = false;
        } finally {
          if (version === revision) submit.textContent = label;
        }
      };
      form.onchange = () => run(true);
      form.onsubmit = e => { e.preventDefault(); if (!submit.disabled) run(false); };
      dialog.addEventListener("close", () => {
        revision++;
        form.reset();
        report.textContent = "";
        submit.disabled = true;
        submit.textContent = label;
      });
    }
  }

  return { init, fetch: request, invitationChanged: () => inviteCode() !== invitation };
})();
