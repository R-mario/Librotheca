/* Sesión, invitaciones e importaciones de la biblioteca activa. */
window.LibraryAccounts = (() => {
  const $ = sel => document.querySelector(sel);
  const show = (el, visible) => el.classList.toggle("hidden", !visible);
  let auth = null;
  let ctx;
  let switching = false;
  const initParams = new URLSearchParams(location.search);
  let viewingUser = (initParams.get("u") || "").trim().toLowerCase() || null;
  let previewMode = initParams.get("preview") === "1" || initParams.get("preview") === "true";
  const DEFAULT_PREFS = {
    show_reviews: true,
    show_highlights: true,
    show_notes: false,
    show_diary: false,
    show_stats: true,
  };
  const inviteCode = () => /^#invite\/([\w-]+)$/.exec(location.hash)?.[1] || "";
  const invitation = inviteCode();
  const sessionKey = "librotheca-session-changed";

  function normalizePrefs(raw) {
    return {
      show_reviews: raw?.show_reviews !== false,
      show_highlights: raw?.show_highlights !== false,
      show_notes: raw?.show_notes === true,
      show_diary: raw?.show_diary === true,
      show_stats: raw?.show_stats !== false,
    };
  }

  function isViewingOther() {
    if (viewingUser) return true;
    return Boolean(auth && !auth.authenticated && auth.can_read && auth.accounts_enabled);
  }

  function profileUrlFor(username) {
    return `${location.origin}${location.pathname}?u=${encodeURIComponent(username)}`;
  }

  function copyProfileLink(username) {
    const url = profileUrlFor(username);
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(url)
        .then(() => ctx?.showToast("Enlace de perfil copiado"))
        .catch(() => ctx?.showToast(url));
    } else {
      ctx?.showToast(url);
    }
  }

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
    if (
      viewingUser
      && !url.startsWith("/api/auth/")
      && !url.startsWith("/api/account")
      && !url.startsWith("/api/admin/")
    ) {
      headers.set("X-Library-User", viewingUser);
      if (previewMode) headers.set("X-Library-Preview", "1");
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
    password.minLength = creating ? 8 : 1;
    password.placeholder = creating ? "Mínimo 8 caracteres" : "";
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

  const GUEST_ICON = `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="10" cy="7" r="3.25"/><path d="M3.75 17c.6-3 3.1-4.75 6.25-4.75s5.65 1.75 6.25 4.75"/></svg>`;

  // Cabecera del menú de cuenta y avatar de la barra (paso 1.1).
  function renderAccountIdentity(viewing) {
    const user = auth.user;
    const name = user ? (user.display_name || user.username) : "Visitante";
    const initial = user ? Array.from(name.trim())[0]?.toLocaleUpperCase("es") || "?" : "";
    ["#account-avatar", "#account-avatar-lg"].forEach(sel => {
      const el = $(sel);
      el.classList.toggle("is-guest", !user);
      if (user) el.textContent = initial;
      else el.innerHTML = GUEST_ICON;
    });
    $("#account-name").textContent = name;
    $("#account-user").textContent = user ? "@" + user.username + (auth.can_manage_users ? " · admin" : "") : "";
    show($("#account-user"), !!user);
    const label = user ? `Cuenta y ajustes de ${name}` : "Ajustes y acceso";
    $("#btn-account-menu").setAttribute("aria-label", label);
    $("#btn-account-menu").title = label;
    document.body.classList.toggle("is-guest", !user && !viewing);
  }

  function configureUI() {
    const viewing = isViewingOther();
    const effectiveWrite = !!auth.can_write && !viewing;
    const pubs = auth.public_libraries || [];
    const hasOtherProfiles = pubs.some(p => p.username !== auth.user?.username);
    document.body.classList.toggle("is-readonly", !effectiveWrite);
    document.body.classList.toggle("viewing-other", viewing);
    document.body.classList.toggle("can-sync", !!auth.can_sync && !viewing);
    show($("#btn-pipeline-open"), !!auth.pipeline && !viewing);
    show($("#btn-hc-pull"), !!auth.hardcover && !viewing);
    show($("#manage-users"), !!auth.can_manage_users);
    $("#manage-users-label").textContent = auth.needs_admin_setup ? "Crear cuenta principal" : "Usuarios e invitaciones";
    show($("#btn-account"), !!auth.user && auth.can_write);
    show($("#btn-profiles"), hasOtherProfiles || viewing || (auth.user?.library_public && pubs.length > 0));
    show($("#btn-auth-action"), auth.authenticated || auth.login_available);
    show($("#readonly-badge"), !auth.user || (!effectiveWrite && !viewing));
    $("#btn-auth-label").textContent = auth.authenticated ? "Cerrar sesión" : "Entrar";
    $("#btn-auth-action").classList.toggle("is-login", !auth.authenticated);
    renderAccountIdentity(viewing);
    $("#btn-auth-action").onclick = async () => {
      if (!auth.authenticated) return showGate(auth.accounts_enabled ? "login" : "legacy");
      try {
        await api("/api/auth/logout", {});
        changeSession();
      } catch (_) { ctx.showToast("No se pudo cerrar la sesión. Inténtalo de nuevo."); }
    };
  }

  async function openProfile(username, { preview = false } = {}) {
    const target = username ? String(username).trim().toLowerCase() : null;
    const isSelf = Boolean(target && auth?.user?.username === target);
    if (isSelf && !preview) {
      viewingUser = null;
      previewMode = false;
    } else {
      viewingUser = target;
      previewMode = Boolean(preview && isSelf);
    }
    const nextUrl = viewingUser
      ? `${location.pathname}?u=${encodeURIComponent(viewingUser)}${previewMode ? "&preview=1" : ""}`
      : location.pathname;
    history.replaceState(null, "", nextUrl);
    document.querySelectorAll("dialog[open]").forEach(el => el.close());
    configureUI();
    try {
      await ctx.loadLibrary(auth);
      if (!switching) hideGate();
    } catch (error) {
      viewingUser = null;
      previewMode = false;
      history.replaceState(null, "", location.pathname);
      configureUI();
      ctx?.showToast(error?.message || "No se pudo abrir ese perfil");
      if (auth?.can_read) await ctx.loadLibrary(auth);
    }
  }

  function updateProfileBanner(data) {
    const banner = $("#profile-banner");
    if (!banner) return;
    const owner = data?.library_owner;
    const viewing = Boolean(data?.is_viewing_other) || isViewingOther();
    if (!viewing || !owner) {
      show(banner, false);
      return;
    }
    const isPreview = Boolean(data?.is_preview) || previewMode;
    const titleEl = $("#profile-banner-title");
    const metaEl = $("#profile-banner-meta");
    const copyBtn = $("#btn-profile-copy");
    const exitBtn = $("#btn-profile-exit");
    const prefs = normalizePrefs(data?.profile_prefs || owner.public_prefs);
    const hiddenParts = ["notas privadas"];
    if (!prefs.show_diary) hiddenParts.push("diario");
    if (!prefs.show_notes && prefs.show_highlights) hiddenParts.push("apuntes personales");
    if (!prefs.show_reviews) hiddenParts.push("reseñas");
    if (!prefs.show_highlights) hiddenParts.push("citas");
    if (!prefs.show_stats) hiddenParts.push("estadísticas");

    titleEl.textContent = isPreview
      ? `Vista previa de tu perfil público (@${owner.username})`
      : `Perfil público de ${owner.display_name || owner.username} (@${owner.username})`;
    metaEl.textContent = `Solo lectura · Oculto: ${hiddenParts.join(", ")}`;
    show(copyBtn, isPreview && !!owner.library_public);
    copyBtn.onclick = () => copyProfileLink(owner.username);

    if (auth?.authenticated) {
      exitBtn.textContent = isPreview ? "Salir de vista previa" : "Volver a mi biblioteca";
      exitBtn.onclick = () => openProfile(null);
    } else {
      exitBtn.textContent = "Entrar";
      exitBtn.onclick = () => showGate(auth?.accounts_enabled ? "login" : "legacy");
    }
    show(banner, true);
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
    let deniedNotice = "";
    const pubs = auth.public_libraries || [];
    if (viewingUser) {
      const isSelf = Boolean(auth.user && auth.user.username === viewingUser);
      const isPublic = pubs.some(p => p.username === viewingUser);
      if (isSelf && !previewMode) {
        viewingUser = null;
        history.replaceState(null, "", location.pathname + location.hash);
      } else if (!isSelf && (!isPublic || (!auth.authenticated && auth.viewer_login_required))) {
        viewingUser = null;
        previewMode = false;
        history.replaceState(null, "", location.pathname + location.hash);
        if (auth.authenticated) deniedNotice = "Ese perfil es privado o no existe";
      } else if (isSelf && previewMode && !auth.can_write) {
        previewMode = false;
        viewingUser = null;
      }
    }
    const canReadPublicTarget = Boolean(
      viewingUser
      && !auth.viewer_login_required
      && pubs.some(p => p.username === viewingUser)
    );
    configureUI();
    bindGuide();
    bindProfiles();
    if (auth.can_write) {
      bindAccount();
      bindImports();
      if (auth.can_manage_users) bindUsers();
    }
    if (auth.role === "setup") showGate("setup");
    else if (invitation && !auth.strict_read_only) showGate(auth.authenticated ? "invite" : "register");
    else if (auth.requires_login && !canReadPublicTarget) showGate(auth.accounts_enabled ? "login" : "legacy");
    else if (auth.can_read || canReadPublicTarget) {
      try {
        await ctx.loadLibrary(auth);
        if (!switching) hideGate();
        if (deniedNotice) ctx.showToast(deniedNotice);
      } catch (_) {
        showConnectionError();
      }
    }
  }

  function bindGuide() {
    const dialog = $("#guide-dialog");
    const openBtn = $("#btn-guide-open");
    if (!dialog || !openBtn) return;
    openBtn.onclick = () => dialog.showModal();
    dialog.addEventListener("click", e => {
      if (e.target === dialog) dialog.close();
    });
    const importBtn = $("#guide-open-import");
    if (importBtn) {
      importBtn.onclick = () => {
        dialog.close();
        $("#btn-import")?.click();
      };
    }
  }

  function bindProfiles() {
    const dialog = $("#profiles-dialog");
    const openBtn = $("#btn-profiles");
    const list = $("#profiles-list");
    const mineRow = $("#profiles-mine-row");
    const backBtn = $("#btn-profiles-back-mine");
    if (!dialog || !openBtn || !list) return;
    dialog.addEventListener("click", e => {
      if (e.target === dialog) dialog.close();
    });
    if (backBtn) {
      backBtn.onclick = () => openProfile(null);
    }
    openBtn.onclick = () => {
      const pubs = auth?.public_libraries || [];
      list.replaceChildren(...pubs.map(p => {
        const li = document.createElement("li");
        li.className = "profiles-list-item";
        const info = document.createElement("div");
        info.className = "profiles-item-info";
        const name = document.createElement("span");
        name.className = "profiles-item-name";
        name.textContent = p.display_name || p.username;
        const handle = document.createElement("span");
        handle.className = "profiles-item-handle";
        handle.textContent = "@" + p.username + (p.username === auth.user?.username ? " · Tú" : "");
        const prefs = normalizePrefs(p.public_prefs);
        const visible = ["Biblioteca"];
        if (prefs.show_reviews) visible.push("Reseñas");
        if (prefs.show_highlights) visible.push("Citas");
        if (prefs.show_diary) visible.push("Diario");
        if (prefs.show_stats) visible.push("Estadísticas");
        const tags = document.createElement("span");
        tags.className = "profiles-item-tags";
        tags.textContent = visible.join(" · ");
        info.append(name, handle, tags);

        const isSelf = p.username === auth.user?.username;
        const isCurrent = viewingUser === p.username || (!auth.authenticated && !viewingUser && p.is_primary);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = isCurrent ? "btn-ghost btn-sm" : "btn-secondary btn-sm";
        btn.textContent = isCurrent ? "Viendo" : isSelf ? "Vista previa" : "Ver perfil";
        btn.disabled = isCurrent;
        btn.onclick = () => openProfile(p.username, { preview: isSelf });
        li.append(info, btn);
        return li;
      }));
      if (!pubs.length) {
        const empty = document.createElement("li");
        empty.className = "muted text-sm";
        empty.textContent = "Todavía no hay perfiles públicos disponibles.";
        list.replaceChildren(empty);
      }
      show(mineRow, Boolean(auth?.authenticated && viewingUser));
      dialog.showModal();
    };
  }

  function bindAccount() {
    const dialog = $("#account-dialog");
    const form = $("#account-form");
    const pubToggle = $("#account-library-public");
    const pubOptions = $("#account-public-options");
    const urlInput = $("#account-profile-url");
    const copyBtn = $("#btn-copy-profile-url");
    const previewBtn = $("#btn-preview-profile");
    const notesRow = $("#pref-notes-row");

    function readFormPrefs() {
      const showHighlights = Boolean(form.elements.pref_show_highlights?.checked);
      return {
        show_reviews: Boolean(form.elements.pref_show_reviews?.checked),
        show_highlights: showHighlights,
        show_notes: showHighlights && Boolean(form.elements.pref_show_notes?.checked),
        show_diary: Boolean(form.elements.pref_show_diary?.checked),
        show_stats: Boolean(form.elements.pref_show_stats?.checked),
      };
    }

    function syncPublicUI() {
      const isPub = Boolean(pubToggle?.checked);
      show(pubOptions, isPub);
      const hlOn = Boolean(form.elements.pref_show_highlights?.checked);
      if (form.elements.pref_show_notes) {
        form.elements.pref_show_notes.disabled = !hlOn;
        if (!hlOn) form.elements.pref_show_notes.checked = false;
      }
      notesRow?.classList.toggle("is-disabled", !hlOn);
    }

    pubToggle?.addEventListener("change", syncPublicUI);
    form.elements.pref_show_highlights?.addEventListener("change", syncPublicUI);

    if (copyBtn) {
      copyBtn.onclick = () => copyProfileLink(auth.user.username);
    }

    if (previewBtn) {
      previewBtn.onclick = async () => {
        previewBtn.disabled = true;
        $("#account-error").textContent = "";
        try {
          const payload = {
            display_name: form.elements.display_name.value.trim(),
            library_public: Boolean(pubToggle.checked),
            public_prefs: readFormPrefs(),
          };
          const { auth: next } = await api("/api/account", payload, "PATCH");
          Object.assign(auth, next);
          dialog.close();
          await openProfile(auth.user.username, { preview: true });
        } catch (error) {
          $("#account-error").textContent = error.message;
        } finally {
          previewBtn.disabled = false;
        }
      };
    }

    $("#btn-account").onclick = () => {
      form.reset();
      form.querySelector("details").open = false;
      form.elements.display_name.value = auth.user.display_name;
      const prefs = normalizePrefs(auth.user.public_prefs);
      if (pubToggle) pubToggle.checked = !!auth.user.library_public;
      if (urlInput) urlInput.value = profileUrlFor(auth.user.username);
      if (form.elements.pref_show_reviews) form.elements.pref_show_reviews.checked = prefs.show_reviews;
      if (form.elements.pref_show_highlights) form.elements.pref_show_highlights.checked = prefs.show_highlights;
      if (form.elements.pref_show_notes) form.elements.pref_show_notes.checked = prefs.show_notes;
      if (form.elements.pref_show_diary) form.elements.pref_show_diary.checked = prefs.show_diary;
      if (form.elements.pref_show_stats) form.elements.pref_show_stats.checked = prefs.show_stats;
      syncPublicUI();
      $("#account-identity").textContent = "@" + auth.user.username + (auth.user.library_public ? " · Perfil público" : " · Perfil privado");
      $("#account-error").textContent = "";
      dialog.showModal();
    };
    dialog.onclose = () => form.reset();
    form.onsubmit = async e => {
      e.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      btn.disabled = true;
      $("#account-error").textContent = "";
      try {
        const newPassword = form.elements.new_password.value;
        const confirm = form.elements.confirm.value;
        if (newPassword !== confirm) {
          form.querySelector("details").open = true;
          form.elements.confirm.focus();
          throw new Error("Las contraseñas no coinciden.");
        }
        const payload = {
          display_name: form.elements.display_name.value.trim(),
          library_public: Boolean(pubToggle?.checked),
          public_prefs: readFormPrefs(),
        };
        if (newPassword) {
          payload.current_password = form.elements.current_password.value;
          payload.new_password = newPassword;
        }
        const { auth: next } = await api("/api/account", payload, "PATCH");
        Object.assign(auth, next);
        configureUI();
        dialog.close();
        if (previewMode) {
          await ctx.loadLibrary(auth);
        }
        ctx.showToast(payload.library_public ? "Perfil público actualizado" : "Cuenta actualizada");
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
    const syncBtn = $("#btn-device-sync");
    if (syncBtn) {
      const syncText = syncBtn.querySelector(".menu-item-label") || syncBtn;
      const syncLabelText = syncText.textContent;
      syncBtn.onclick = async () => {
        if (syncBtn.disabled) return;
        syncBtn.disabled = true;
        syncText.textContent = "Buscando lector…";
        try {
          const result = await api("/api/account/sync-devices", {});
          const devices = result.devices || [];
          if (!devices.length) {
            ctx.showToast(result.message || "No se encontró ningún lector conectado por USB.");
            return;
          }
          const parts = devices.map(device => {
            if (device.error) return `${device.label}: ${device.error}`;
            const bits = [];
            if (device.imported) bits.push(quantity(device.imported, "anotación", "anotaciones"));
            if (device.progress) bits.push(quantity(device.progress, "avance", "avances"));
            if (device.unmatched?.length) bits.push("sin coincidencia: " + device.unmatched.join(", "));
            if (!bits.length && device.books) bits.push(quantity(device.books, "libro actualizado", "libros actualizados"));
            return `${device.label}: ${bits.length ? bits.join(", ") : "sin novedades"}`;
          });
          if (result.imported || result.progress || result.books) {
            try {
              if (ctx.reloadLibrary) await ctx.reloadLibrary();
              else await ctx.onImported(false, false);
            } catch (_) {
              ctx.showToast("Sincronizado, pero no se pudo recargar la biblioteca");
              return;
            }
          }
          ctx.showToast(parts.join(" · "));
        } catch (error) {
          ctx.showToast(error.message || "No se pudo sincronizar el lector");
        } finally {
          syncBtn.disabled = false;
          syncText.textContent = syncLabelText;
        }
      };
    }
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
    dialog.addEventListener("click", e => {
      if (e.target === dialog) dialog.close();
    });
    const grForm = $("#goodreads-form");
    const grInput = $("#goodreads-file");
    if (grForm && grInput) {
      const setDropState = active => grForm.classList.toggle("is-drop-hover", active);
      grForm.addEventListener("dragover", e => { e.preventDefault(); setDropState(true); });
      grForm.addEventListener("dragleave", e => {
        if (!grForm.contains(e.relatedTarget)) setDropState(false);
      });
      grForm.addEventListener("drop", e => {
        e.preventDefault();
        setDropState(false);
        const file = e.dataTransfer?.files?.[0];
        if (!file) return;
        try {
          const dt = new DataTransfer();
          dt.items.add(file);
          grInput.files = dt.files;
          grForm.dispatchEvent(new Event("change", { bubbles: true }));
        } catch (_) {}
      });
    }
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
          report.textContent = (isCsv && result.source ? (result.source === "storygraph" ? "StoryGraph" : "Goodreads") + ": " : "") + counts.join(" · ");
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

  return {
    init,
    fetch: request,
    invitationChanged: () => inviteCode() !== invitation,
    getViewingUser: () => ({ username: viewingUser, preview: previewMode, isViewingOther: isViewingOther() }),
    openProfile,
    updateProfileBanner,
    isAuthenticated: () => Boolean(auth?.authenticated),
    canRegister: () => Boolean(auth?.accounts_enabled && !auth?.strict_read_only),
    openAccess: mode => {
      if (!auth) return;
      if (!auth.accounts_enabled) return showGate("legacy");
      showGate(mode === "register" && !auth.strict_read_only ? "register" : "login");
    },
  };
})();
