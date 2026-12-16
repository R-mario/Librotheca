# Changelog — Librotheca

Registro de lo que ya está hecho, de lo más reciente a lo más antiguo. Lo pendiente vive en los [issues de GitHub](https://github.com/R-mario/Librotheca/issues) y el orden en [ROADMAP.md](ROADMAP.md).

## Sin publicar
- **Sincronizar Kobo o Kindle por USB:** botón en el menú superior que detecta el lector conectado y, en un clic, importa sus anotaciones y (en Kobo) el progreso de lectura sin duplicados. Lee una instantánea segura incluso con WAL pendiente, respeta las ediciones manuales y las fechas de Goodreads, guarda los avances en el diario y admite rutas propias con `BIBLIOTECA_DEVICE_ROOTS`.
- **BookDive avisa en vez de quedarse mudo (#30):** ante un 401/403 (sesión caducada o biblioteca privada para invitados) «Libros parecidos», semillas, características y búsqueda muestran un aviso con **Crear cuenta** / **Entrar** que abre directamente el acceso (`LibraryAccounts.openAccess`).
- **Seguridad HTTP:** cabecera `Content-Security-Policy` (scripts locales, OCR desde jsDelivr con worker `blob:` y WebAssembly, `img-src https:`, `frame-ancestors 'none'`); el selector de idioma del OCR deja de usar un `onclick` en línea. `Accept-Encoding` respeta los q-values (`gzip;q=0` ya no recibe gzip).
- **Importar desde StoryGraph (#17):** el mismo diálogo de importación reconoce solo el CSV de StoryGraph, con vista previa y sin pisar tus ediciones. Lleva estados (incluidos abandonados y pausados), cuartos de estrella, fechas de inicio y fin de la última lectura, número de lecturas, reseña, formato, etiquetas, ánimos (a `hc_moods` si el libro no tenía) y ritmo (como etiqueta `ritmo-lento/medio/rapido`). Se fusiona con libros que ya tenías por ISBN o título y autor. Exportación y API siguen pendientes en el issue.
- **Abandonar y pausar (#15):** abandonar (dejar el libro, con motivo opcional) y pausar (sin connotación negativa, indefinido) piden dónde lo dejaste con un slider (porcentaje, página o aproximado). Al retomar, se elige seguir donde lo dejaste, retroceder un poco o volver al principio. Columnas `dnf_reason`, `dnf_page`, `dnf_percent`, `dnf_at`, `paused_at`, `paused_page`, `paused_percent`; tarjeta «Abandonos y pausas» en Estadísticas.
- **Guía de importación desde Goodreads:** paso a paso con enlaces directos, mostrada en la biblioteca vacía y siempre accesible desde el botón **Guía** (`#guide-dialog`); resumen también en `#import-dialog`, con arrastrar y soltar el CSV.
- **Miniexplicación "¿Qué es esto?"** con tono divertido, en el onboarding (`#library-welcome`, `#auth-gate`) y en la guía.

## 2026-12-13
- BookDive, multiusuario, Wrapped, correcciones de bugs y optimizaciones.

## 2026-12-07
- Autenticación, recomendador, PWA y mejoras del pipeline.

## 2026-12-06
- Commit inicial: Mi Libroteca (sin datos personales).
