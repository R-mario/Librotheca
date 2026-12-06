# Mi Libroteca (`Biblioteca_App`)

Sistema local de organización, enriquecimiento y análisis visual de tus lecturas, construido en modo **estrictamente solo lectura** sobre tus archivos originales en `Lecturas\`.

## Inicio Rápido

- **Abrir la Web App interactiva:** haz doble clic en `abrir_biblioteca.bat` (o ejecuta `python app/server.py`). Se abrirá `http://127.0.0.1:8765` en tu navegador.
- **Actualizar datos tras nuevas lecturas:** añade tu nuevo `goodreads_library_export_MMYY.csv` a `Lecturas\` o tu nuevo backup `.zip` en `kobo_bbdd\` y ejecuta `actualizar_biblioteca.bat` (o `python pipeline/run_all.py`).
  - Todas las notas y subrayados manuales añadidos desde la Web App (para libros físicos) se conservan en `data/manual_edits.json` y se re-aplican automáticamente.
- **Obsidian / Markdown:** abre la carpeta `vault/` como un Vault de Obsidian (o consulta cualquier libro en `vault/Libros/`).

## Estructura

- `config/`: taxonomía (`taxonomy.json`) y plantillas (`secrets.example.json`, `manual_matches.example.json`). Copia `secrets.example.json` a `config/secrets.json` si quieres usar tu token de Hardcover, sincronizar Google Play Libros desde Drive o configurar contraseñas de acceso.
- `pipeline/`: scripts Python (solo librería estándar, sin dependencias externas) para ingesta, matching, enriquecimiento cacheado y generación de salidas.
- `data/`: `library.db` (SQLite + búsqueda FTS5), `library.json` y `manual_edits.json`.
- `vault/`: fichas Markdown individuales con frontmatter YAML y `Índice_Biblioteca.md`.
- `assets/covers/`: portadas locales (Calibre, Google Play Libros y APIs públicas).
- `app/`: servidor local y aplicación web interactiva (Biblioteca, Ficha de Libro, Commonplace Book y Laboratorio de Análisis Visual).

## Acceso remoto y seguridad (Tailscale / compartir)

- **Solo uso personal con Tailscale Serve:** deja el servidor en `127.0.0.1:8765` (`python app/server.py --no-browser`) y publícalo solo para tu red privada con `tailscale serve --bg 8765`.
- **Modo solo lectura estricto (compartir sin riesgo):**
  ```bash
  python app/server.py --no-browser --read-only
  ```
  Bloquea toda edición, borrado, sincronización con Hardcover, ejecución del pipeline y oculta `private_notes`.
- **Visitantes en solo lectura + tú como administrador:** genera un hash seguro y pégalo en `config/secrets.json` como `"admin_password_hash"`:
  ```bash
  python app/server.py --hash-password
  ```
  También puedes configurarlo con `--admin-password` o la variable de entorno `BIBLIOTECA_ADMIN_PASSWORD`. Quien abra el enlace verá la biblioteca en solo lectura y tú podrás pulsar **Admin** en la barra superior para desbloquear la edición.
- **Acceso privado para invitados (`viewer_password_hash`):** si además añades `"viewer_password_hash"` en `config/secrets.json` (o `--viewer-password` / `BIBLIOTECA_VIEWER_PASSWORD`), toda la web pedirá contraseña al entrar (la de visitante da solo lectura; la de admin da acceso completo).
- **Otros hosts (ej. Termux / LAN / servidor):** añade `--host 0.0.0.0` (siempre combinado con `--read-only` o contraseñas si no estás dentro de una VPN privada).
