# Plan de diseño por fases y subpasos — Nivola

Cada subpaso está dimensionado para diseñar, **enseñar en maqueta visual interactiva**, ajustar con el usuario, aprobar e implementar manteniendo coherencia absoluta con `INSTRUCCIONES.md`.

---

## Fase 0 — Identidad, Sistema de Tokens y Componentes Base

### Paso 0.1 — Identidad Nivola, Paleta Niebla & Azul Petróleo y Escala Tipográfica
- **Objetivo:** Cerrar definitivamente el wordmark/isotipo de Nivola, los valores exactos de color (`Tinta` y `Papel / Niebla` + `Azul Petróleo` + semánticos + resaltadores de citas) y la pareja tipográfica exacta (`Bricolage Grotesque` vs `Space Grotesk` + `Instrument Sans` vs `Geist` + `Newsreader` en citas + `IBM Plex Mono`).
- **Ejemplo visual interactivo obligatorio:**
  - Conmutador en vivo `Tinta / Papel`.
  - Comparador de 2–3 propuestas de isotipo plano de Nivola + wordmark.
  - Muestrario de toda la rampa de superficies, bordes, textos y semánticos con sus contrastes reales.
  - Comparador interactivo de parejas tipográficas sobre un bloque real (titular de página, título de libro, cuerpo, cita con comillas colgadas, cifras tabulares).
- **Criterio de terminado:** Tokens exactos y fuentes aprobados y anotados en `PROGRESO.md`.

### Paso 0.2 — Controles, Botones, Sliders, Inputs y Popovers
- **Objetivo:** Definir toda la biblioteca de controles interactivos táctiles con radio contenido (`8px`), estados claros y foco de teclado visible.
- **Ejemplo visual interactivo obligatorio:**
  - Todos los tipos de botón (primario petróleo, primario contraste neutro, secundario, ghost, icono, destructivo) en estados normal, hover, pulsado (`0.98`), deshabilitado y foco.
  - Slider táctil de progreso de lectura (arrastrable en vivo), selector de puntuación (estrellas / medias estrellas interactivo), input de búsqueda, selector segmentado, checkboxes, keycap (`Ctrl K`) y ejemplo de popover de filtros y bottom sheet móvil.
- **Criterio de terminado:** Sistema de controles aprobado sin píldoras infladas ni saltos de alineación.

### Paso 0.3 — Tarjetas Uniformes, Cita Editorial y Tabla Índice
- **Objetivo:** Fijar las tres piezas estructurales que se repiten por toda la app: tarjetas de contenido, tarjetas de libro (modo Póster), bloques de cita en serif y la tabla editorial ("índice de catálogo").
- **Ejemplo visual interactivo obligatorio:**
  - Tarjeta de libro limpia (portada protagonista, título, autor, nota/progreso, cero badges ni `border-left`) junto a su versión hover.
  - Bloque de cita en serif con comillas colgadas y variante con marcador de color integrado sin `border-left`.
  - Tabla interactiva con ordenación simulada, selección de fila, foco de teclado, portada miniatura y cifras tabulares alineadas.
- **Criterio de terminado:** Componentes base cerrados y listos para reutilizar en todas las vistas.

---

## Fase 1 — Navegación (Shell), Búsqueda Global y Nuevo `Inicio`

### Paso 1.1 — Shell de Navegación (Desktop + Móvil), Menú de Cuenta y `Ctrl K`
- **Objetivo:** Sustituir la cabecera saturada por una navegación limpia con 4 destinos (`Inicio`, `Descubrir`, `Estadísticas`, `Mi perfil`), barra inferior móvil ergonómica, menú de Cuenta/Ajustes y paleta rápida `Ctrl K`.
- **Ejemplo visual interactivo obligatorio:**
  - Conmutador `Escritorio (1440px)` / `Móvil (375px)` dentro de la maqueta + `Tinta / Papel`.
  - Menú desplegable de Cuenta/Ajustes abierto/cerrable mostrando dónde viven Importar, Hardcover, Buscar portadas, Actualizar, Guía y Admin.
  - Modal de búsqueda rápida `Ctrl K` interactivo con resultados agrupados (Libros, Autores, Citas, Acciones).
- **Criterio de terminado:** Navegación limpia aprobada en escritorio y móvil sin desbordamiento horizontal.

### Paso 1.2 — Nuevo `Inicio`: Hero "Leyendo ahora" y "Pulso del año"
- **Objetivo:** Diseñar la parte superior de `Inicio` con composición asimétrica tipo revista cultural, color ambiental extraído de la portada del libro en curso y control táctil de progreso.
- **Ejemplo visual interactivo obligatorio:**
  - Hero *Leyendo ahora* con selector para cambiar entre 2–3 libros reales y ver el velo ambiental adaptarse suavemente; slider de progreso interactivo, botón `+10 págs` / `Actualizar página`, botón `Apuntar cita` y estado vacío cuando no hay lectura activa.
  - Columna *Pulso del año* con reto anual, comparación real con el año anterior y tarjeta de acceso al *Anuario Nivola*.
- **Criterio de terminado:** Primera pantalla de `Inicio` aprobada con ritmo visual potente y cero aspecto de plantilla.

### Paso 1.3 — `Inicio`: Feed de Actividad (futuro social), "Qué leer después" y Bienvenida
- **Objetivo:** Completar `Inicio` con el feed cronológico preparado para futura red social, el módulo vivo de próximos libros y la pantalla de bienvenida para usuarios nuevos.
- **Ejemplo visual interactivo obligatorio:**
  - Selector interactivo `Mi actividad` / `Siguiendo` mostrando entradas variadas (empezado, terminado con nota, reseña breve, cita en serif) y el estado futuro de círculo lector.
  - Carrusel/módulo compacto *Qué leer después*.
  - Vista de bienvenida con guiño ligero con chispa, los 3 pilares de Nivola y un único CTA claro de importación/inicio.
- **Criterio de terminado:** Vista `Inicio` completa y aprobada de arriba abajo.

---

## Fase 2 — `Mi perfil`, Estanterías, Catálogo y Ficha de Libro

### Paso 2.1 — Cabecera de `Mi perfil` y Estanterías Horizontales por Estado
- **Objetivo:** Reemplazar la antigua Biblioteca apilada por una cabecera minimalista de perfil y estanterías visuales horizontales (*Leyendo*, *Leídos*, *Pendientes*, *Pausados/Abandonados*) con acceso `"Ver todo"`.
- **Ejemplo visual interactivo obligatorio:**
  - Cabecera de perfil con avatar, bio breve, 4 cifras clave tabulares, botón de compartir perfil y subpestañas (`Libros`, `Citas`, `Listas y favoritos`, `Tu año`).
  - Estanterías horizontales con portadas reales de la biblioteca, conteos discretos y enlace `Ver todo`.
- **Criterio de terminado:** Sensación limpia, respirada y cinematográfica aprobada.

### Paso 2.2 — Catálogo `"Ver todo"` (Filtros en Popover/Sheet + Póster y Tabla) y Pestaña `Citas`
- **Objetivo:** Diseñar la vista de gestión completa sin saturar la pantalla con filtros permanentes, más la pestaña dedicada a `Citas`.
- **Ejemplo visual interactivo obligatorio:**
  - Barra compacta de catálogo + botón `Filtros` que abre realmente un popover (desktop) / bottom sheet (móvil) con chips y ordenación + conmutador en vivo `Póster / Tabla`.
  - Pestaña `Citas` con búsqueda, filtro por libro/color en popover, citas en serif con comillas colgadas y acceso directo a compartir.
- **Criterio de terminado:** Gestión potente y rápida sin ruido visual en pantalla.

### Paso 2.3 — Ficha de Libro (página propia con separación Sobre el libro / Mi lectura)
- **Objetivo:** Diseñar la ficha de cada libro manteniendo una frontera visual y conceptual inequívoca entre los datos objetivos del libro y la experiencia personal del lector.
- **Ejemplo visual interactivo obligatorio:**
  - Página propia (`#book/<id>`, sin panel lateral) con cabecera inmersiva (portada + velo ambiental + cambio rápido de estado y nota) e índice lateral.
  - Bloque **Sobre el libro** (sinopsis, ficha editorial, saga, comunidad) claramente separado del bloque **Mi lectura** (progreso y fechas/relecturas, resumen personal, Reseña, Diario, Anotaciones/Citas, Notas privadas y acción Compartir).
- **Criterio de terminado:** Separación estricta validada en escritorio y móvil.

---

## Fase 3 — `Descubrir` (Recomendaciones) y `Estadísticas`

### Paso 3.1 — Vista `Descubrir` (3 flujos claros en lenguaje natural)
- **Objetivo:** Eliminar submenús ocultos y jerga técnica de las recomendaciones actuales, agrupándolas en 3 caminos evidentes desde el primer segundo.
- **Ejemplo visual interactivo obligatorio:**
  - Selector claro entre los 3 flujos (*Qué leer de tus pendientes*, *Descubrir algo nuevo*, *Parecidos a…*).
  - Controles en lenguaje natural (extensión, ánimo, ritmo) interactivos + tarjetas de recomendación con portada protagonista y explicación honesta en 1–2 líneas.
- **Criterio de terminado:** Cualquier lector entiende cada control sin leer instrucciones.

### Paso 3.2 — Vista `Estadísticas` (Filtro Global/Anual y Jerarquía de Datos)
- **Objetivo:** Reorganizar las métricas actuales en una narrativa visual clara con selector `Todo el historial / Año`, KPIs sobrios y pares asimétricos de gráfico protagonista + lista/tabla.
- **Ejemplo visual interactivo obligatorio:**
  - Cabecera con selector de periodo (`Todo`, `2026`, `2025`) y entrada al *Anuario Nivola*.
  - Fila de 4 KPIs sin decoración innecesaria.
  - Al menos 2 bloques de ejemplo completos (ej. *Ritmo mensual* con gráfico de barras 2/3 donde solo el mes pico lleva Azul Petróleo + tabla lateral 1/3; y *Tu criterio frente a la comunidad* con comparativa limpia).
- **Criterio de terminado:** Datos legibles de un vistazo sin sobrecarga cromática ni gráficos duplicados.

---

## Fase 4 — Estudio de Imágenes para Compartir y `Anuario Nivola`

### Paso 4.1 — Estudio de Imágenes para Compartir (4 Plantillas de Autor)
- **Objetivo:** Crear un estudio de exportación de tarjetas visuales que la gente realmente quiera compartir, alejado de las capturas planas genéricas.
- **Ejemplo visual interactivo obligatorio:**
  - Estudio completo interactivo donde el usuario puede alternar en directo las **4 plantillas** (*Póster de portada*, *Página de cita*, *Ficha de reseña*, *Tarjeta de lectura*), los **3 formatos** (`9:16`, `4:5`, `1:1`), el tema (`Tinta`, `Papel`, `Color de portada`) y toggles de contenido, viendo la previsualización exacta con el sello discreto **Nivola**.
- **Criterio de terminado:** Las 4 plantillas tienen personalidad propia y proporción equilibrada en los 3 formatos.

### Paso 4.2 — `Anuario Nivola` (Revista Anual Scrolleable + Arquetipo de Lector)
- **Objetivo:** Diseñar la experiencia estrella del Wrapped como una revista anual scrolleable en una sola página con capítulos asimétricos, avatar/arquetipo de lector y exportación de capítulos.
- **Ejemplo visual interactivo obligatorio:**
  - Prototipo scrolleable de los capítulos clave del `Anuario Nivola 2026`: Portada editorial, Ritmo del año, Podio de favoritos, Criterio frente al mundo + cita del año, Revelación del **Arquetipo / Avatar ilustrado de lector** y Colofón descargable, cada uno con su botón `Guardar imagen`.
- **Criterio de terminado:** Ritmo narrativo memorable, coherente con Nivola y exportable capítulo a capítulo.

---

## Fase 5 — Auditoría Anti-Slop, 17 Checks de `ui-polish` y Pulido Mobile-First

### Paso 5.1 — Auditoría Visual, 17 Checks `ui-polish` y Revisión Mobile (`320–390px`)
- **Objetivo:** Pasar el peine fino a todas las vistas en ambos temas y en móvil pequeño (`320px` y `390px`) comprobando cada uno de los 17 checks de `ui-polish` y el checklist de `unslop`.
- **Ejemplo visual interactivo obligatorio:**
  - Comparativa antes/después de los ajustes críticos detectados y vista previa móvil (`375px`) de los flujos principales (`Inicio`, `Mi perfil`, `Ficha de libro`, `Estudio de compartir`).
- **Criterio de terminado:** 17/17 checks verificados, cero scroll horizontal, `100svh`, contraste AA y `:focus-visible` impecables.

### Paso 5.2 — Cierre de Documentación y Preparación de Siguientes Hitos
- **Objetivo:** Consolidar los tokens finales, actualizar `CHANGELOG.md` / issues relacionados en GitHub (`#3`, `#5`, `#6`, `#7`, `#8`, `#9`, `#2`) y dejar documentada la base para futura i18n al inglés y capa social.
- **Ejemplo visual interactivo obligatorio:** Resumen visual de la guía de estilo final de Nivola (1 lámina de referencia).
- **Criterio de terminado:** Rediseño cerrado y trazabilidad completa en el repositorio.
