# Instrucciones del proyecto — Librotheca

## Reglas de diseño UI

- **Nunca añadir barras o bordes de acento en el lateral izquierdo de las tarjetas** (`border-left` grueso o de color, pseudo-elementos `::before` como franja vertical en tarjetas, etc.). Todas las tarjetas deben mantener un borde uniforme en los cuatro lados (`border: 1px solid var(--border)`).
- Respetar el sistema visual editorial **Tinta / Papel** existente en `app/static/styles.css` (tipografía `MuseoModerno` para marca y titulares + `Hanken Grotesk` para interfaz + `Newsreader` solo para citas + `IBM Plex Mono` para cifras, neutros fríos de una sola rampa, un único acento `--accent` en azul petróleo usado con moderación).
- En la ficha de cada libro, mantener separada claramente la información objetiva del libro (**Sobre el libro**: sinopsis, comunidad) del contenido personal (**Mi lectura**: resumen personal, **Reseña**, **Diario**, **Anotaciones**, **Notas privadas**).
- **Rediseño a Nivola (proceso guiado):** Cuando se trabaje en el rediseño visual o de UX hacia **Nivola**, leer primero `docs/rediseno-nivola/INSTRUCCIONES.md`, `docs/rediseno-nivola/PROGRESO.md` y el paso correspondiente en `docs/rediseno-nivola/FASES.md`, avanzando punto por punto y mostrando **siempre** un ejemplo visual interactivo antes de implementar.

## Seguimiento de tareas

- Los pendientes viven en **GitHub Issues** (`gh issue list`), no en un TODO. El orden está en `ROADMAP.md`, lo terminado en `CHANGELOG.md` y lo descartado o decidido en `docs/decisiones.md`.
- Al terminar una tarea: cerrar el issue (`Closes #N` en el commit) y añadir una línea a `CHANGELOG.md`. Las ideas nuevas se abren como issue con etiquetas de prioridad (`prio:*`) y de área.

## Git, worktrees y sincronización de ramas

- **Prohibido el cherry-pick entre `main` y `rediseno-nivola`.** Para llevar cambios de `main` al rediseño, hacer `git merge main` desde el worktree `/home/mario/Librotheca-nivola`. El cherry-pick duplica commits con hashes distintos, ensucia el historial y provoca conflictos artificiales en el merge final.
- **Dirección de sincronización:** mientras Nivola esté en desarrollo, `main` → `rediseno-nivola`, a menudo y en pequeño. `rediseno-nivola` → `main` solo al cerrar un hito aprobado (fin de fase, tests en verde y revisión), preferiblemente como PR.
- **Sin rebase** de `rediseno-nivola` una vez publicada: usar merge. Antes de sincronizar, ambos worktrees deben estar limpios (commit o stash de lo pendiente).

## Verificación en navegador

- **Playwright + Chromium** están instalados en el usuario para `python3` (sin necesidad de entorno virtual): puedes ejecutar `python3 tests/verify_ui.py` o scripts puntuales con `playwright.sync_api` para comprobar UI, consola, layout y capturas en headless.
- Si el usuario pide revisión interactiva en el navegador de T3 Code, están disponibles las herramientas `preview_*` (vía `tool_search`).
