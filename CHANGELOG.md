# Changelog — Librotheca

Registro de lo que ya está hecho, de lo más reciente a lo más antiguo. Lo pendiente vive en los [issues de GitHub](https://github.com/R-mario/Librotheca/issues) y el orden en [ROADMAP.md](ROADMAP.md).

## Sin publicar
- **Sincronizar Kobo o Kindle por USB:** botón en el menú de cuenta que detecta el lector conectado y, en un clic, importa sus anotaciones y (en Kobo) el progreso de lectura sin duplicados. Lee una instantánea segura incluso con WAL pendiente, respeta las ediciones manuales y las fechas de Goodreads, guarda los avances en el diario y admite rutas propias con `BIBLIOTECA_DEVICE_ROOTS`.
- **Nivola · ficha de libro como página propia (paso 2.3, #6):** cada libro se abre en su propia página (`#book/<id>`) en vez del panel lateral, con la barra de navegación visible. «Volver» o Atrás regresan a la vista de origen en la misma posición, y las flechas (o `J`/`K`) pasan al libro anterior o siguiente de esa lista. La cabecera lleva el velo de color de la portada, cambio de estado y nota al momento y «Compartir»; un índice lateral (chips en móvil) recorre «Sobre el libro» (sinopsis, ficha editorial, comunidad) y «Mi lectura» (lectura, reseña, diario, anotaciones, notas privadas), separadas por una línea rotulada.
- **Sesión de Nivola con cookie propia:** el nombre de la cookie se puede fijar con `BIBLIOTECA_SESSION_COOKIE`; Nivola usa `nivola_session`, así el `ml_session` seguro de la app principal en HTTPS (`:8765`) ya no impide guardar la sesión al entrar por `http://…:8766` (el login respondía y la vista volvía a «externo»).
- **Nivola · paso 1.2 aplicado (#6):** Inicio estrena «Leyendo ahora» con velo de color sacado de la portada, avance por página con slider, `+10 págs` y «Deshacer», «Apuntar cita» y la última cita del libro, cambio entre libros en curso y estado vacío con pendientes; al lado, «Pulso del año» con el reto editable en línea, la comparación con el año anterior a la misma fecha y acceso al Anuario. Nuevo `DELETE /api/progress/<id>` para avances manuales.
- **BookDive avisa en vez de quedarse mudo (#30):** ante un 401/403 (sesión caducada o biblioteca privada para invitados) «Libros parecidos», semillas, características y búsqueda muestran un aviso con **Crear cuenta** / **Entrar** que abre directamente el acceso (`LibraryAccounts.openAccess`).
- **Seguridad HTTP:** cabecera `Content-Security-Policy` (scripts locales, OCR desde jsDelivr con worker `blob:` y WebAssembly, `img-src https:`, `frame-ancestors 'none'`); el selector de idioma del OCR deja de usar un `onclick` en línea. `Accept-Encoding` respeta los q-values (`gzip;q=0` ya no recibe gzip).
- **Nivola · paso 1.1 aplicado (#6):** barra con cuatro destinos (Inicio, Descubrir, Estadísticas y Mi perfil) e indicador subrayado, barra inferior en móvil, Inicio provisional con lecturas en curso y últimos terminados, menú de cuenta con tema y utilidades según el rol, y paleta `Ctrl K` con libros, autores, citas y acciones.
- **Nivola · paso 0.3 aplicado (#6):** tarjetas uniformes, póster con nota o avance, citas con marcador opcional y tabla amplia con miniaturas, ordenación, selección y navegación por teclado.
- **Nivola · paso 0.2 aplicado (#6):** botones con jerarquía clara (petróleo uno por vista, neutro, secundario, ghost sin borde y destructivo en velo o sólido) a 32, 36 y 44 px; campos con foco petróleo; casillas, radios y chips propios; segmentados con resaltado que se desliza; slider de progreso con pulgar de cinta en el diario y al abandonar; nota con medias estrellas en lugar del campo numérico.
- **Importar desde StoryGraph (#17):** el mismo diálogo de importación reconoce solo el CSV de StoryGraph, con vista previa y sin pisar tus ediciones. Lleva estados (incluidos abandonados y pausados), cuartos de estrella, fechas de inicio y fin de la última lectura, número de lecturas, reseña, formato, etiquetas, ánimos (a `hc_moods` si el libro no tenía) y ritmo (como etiqueta `ritmo-lento/medio/rapido`). Se fusiona con libros que ya tenías por ISBN o título y autor. Exportación y API siguen pendientes en el issue.
- **Nivola · paso 0.1 aplicado (#6):** la app ya se llama Nivola y lleva el símbolo Bruma con cinta, MuseoModerno en marca y titulares, Hanken Grotesk en la interfaz, Newsreader solo en citas y la paleta Tinta y Papel en azul petróleo. Los colores de subrayado pasan a petróleo, ámbar, malva y rosa sin tocar los datos.
- **Nivola · diseño 0.1 (#6)** — Identidad visual aprobada con el símbolo Bruma con cinta, MuseoModerno, Hanken Grotesk y la paleta Tinta y Papel en azul petróleo.
- **Abandonar y pausar (#15):** abandonar (dejar el libro, con motivo opcional) y pausar (sin connotación negativa, indefinido) piden dónde lo dejaste con un slider (porcentaje, página o aproximado). Al retomar, se elige seguir donde lo dejaste, retroceder un poco o volver al principio. Columnas `dnf_reason`, `dnf_page`, `dnf_percent`, `dnf_at`, `paused_at`, `paused_page`, `paused_percent`; tarjeta «Abandonos y pausas» en Estadísticas.
- **Guía de importación desde Goodreads:** paso a paso con enlaces directos, mostrada en la biblioteca vacía y siempre accesible desde el botón **Guía** (`#guide-dialog`); resumen también en `#import-dialog`, con arrastrar y soltar el CSV.
- **Miniexplicación "¿Qué es esto?"** con tono divertido, en el onboarding (`#library-welcome`, `#auth-gate`) y en la guía.

## 2026-12-13
- BookDive, multiusuario, Wrapped, correcciones de bugs y optimizaciones.

## 2026-12-07
- Autenticación, recomendador, PWA y mejoras del pipeline.

## 2026-12-06
- Commit inicial: Mi Libroteca (sin datos personales).
