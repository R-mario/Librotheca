# Progreso del rediseño — Nivola

> **Para el agente al empezar cada sesión:**
> 1. Lee `docs/rediseno-nivola/INSTRUCCIONES.md`.
> 2. Mira cuál es el **Próximo paso** indicado abajo y lee su ficha en `docs/rediseno-nivola/FASES.md`.
> 3. **Muestra primero la maqueta visual interactiva** de ese paso antes de tocar código real.
> 4. Cuando el usuario apruebe el paso, actualiza este archivo (`[x]`, decisiones aprobadas y nuevo próximo paso).

---

## Estado actual

- **Fase activa:** Fase 1 — Navegación, Búsqueda Global y Nuevo `Inicio`
- **Paso 0.1:** Aprobado y aplicado a la interfaz el 2026-12-15 (marca, fuentes, tokens de color y escala tipográfica).
- **Paso 0.2:** Aprobado y aplicado el 2026-12-15 (botones, campos, casillas, chips, segmentados, slider de progreso, nota con medias estrellas y sombras de popover).
- **Paso 0.3:** Aprobado y aplicado el 2026-12-15 (tarjetas, cita editorial e índice de catálogo con una sola densidad amplia). Fase 0 completa.
- **Paso 1.1:** Aprobado y aplicado el 2026-12-15 (barra con cuatro destinos e indicador subrayado, menú de cuenta con el tema y paleta Ctrl K).
- **Paso 1.2:** Aprobado (variante A · Revista) y aplicado el 2026-12-16 («Leyendo ahora» con velo de la portada y «Pulso del año»).
- **Paso 2.3:** Adelantado a petición del usuario. Aprobado (variante B · Índice lateral) y aplicado el 2026-12-16: la ficha deja de ser un panel lateral y pasa a ser una página propia.
- **Próximo paso:** `1.3 — Inicio: Feed de Actividad (futuro social), "Qué leer después" y Bienvenida`
- **Modo de ejecución:** Diseño visual guiado paso a paso (ejemplo interactivo obligatorio antes de implementar)

---

## Decisiones ya aprobadas

| Tema | Decisión vigente |
| --- | --- |
| **Nombre** | **Nivola** (inspirado en *Niebla* de Miguel de Unamuno). |
| **Temas** | **Tinta** (oscuro, por defecto) y **Papel / Niebla** (claro alabastro frío), con selector rápido. |
| **Acento principal** | **Azul petróleo (niebla atlántica)**: `#26A6B5` en Tinta (texto `#081416`) · `#117885` en Papel (texto `#FFFFFF`). |
| **Carácter visual** | Llamativo y dinámico sin colores chillones: portadas protagonistas con velo ambiental + composición asimétrica tipo revista cultural + interacción táctil fluida. Ilustración/avatar reservada a Perfil y Anuario. |
| **Marca** | **Bruma con cinta**. Tres libros ondulados, con un marcapáginas en el inferior, junto al nombre Nivola. |
| **Tipografía** | **MuseoModerno** para marca y titulares, **Hanken Grotesk** para interfaz y cuerpo, **Newsreader** para citas e **IBM Plex Mono** para cifras y metadatos. |
| **Navegación** | 4 destinos principales (`Inicio` · `Descubrir` · `Estadísticas` · `Mi perfil`). `Citas` dentro de `Mi perfil`. `Anuario Nivola` destacado en `Inicio`, `Estadísticas` y `Mi perfil`. Utilidades secundarias en menú Cuenta/Ajustes. |
| **Biblioteca / Mi perfil** | Cabecera minimalista + estanterías visuales horizontales por estado + botón `Ver todo` (filtros en popover/bottom sheet + conmutador Póster/Tabla). |
| **Botones y tablas** | Editorial-táctil nítido (`8px` radio en controles, sin píldoras infladas; tablas tipo índice de catálogo). Prohibido `border-left` en tarjetas. |
| **Compartir y Wrapped** | 4 plantillas editoriales de autor (`9:16`, `4:5`, `1:1`) + **Anuario Nivola** como revista anual scrolleable en una página con exportación por capítulo y arquetipo de lector. |
| **Copy e idioma** | Español directo, cercano e inteligente (guiño con chispa solo en bienvenida), preparado para futura traducción al inglés. |
| **Stack / enfoque** | Especificación agnóstica al framework (aplicable al repo actual o a una reescritura futura). |

---

## Checklist paso a paso

### Fase 0 — Identidad, Sistema de Tokens y Componentes Base
- [x] **0.1** Identidad Nivola, Paleta Niebla & Azul Petróleo y Escala Tipográfica
- [x] **0.2** Controles, Botones, Sliders, Inputs y Popovers
- [x] **0.3** Tarjetas Uniformes, Cita Editorial y Tabla Índice

### Fase 1 — Navegación (Shell), Búsqueda Global y Nuevo `Inicio`
- [x] **1.1** Shell de Navegación (Desktop + Móvil), Menú de Cuenta y `Ctrl K`
- [x] **1.2** Nuevo `Inicio`: Hero "Leyendo ahora" y "Pulso del año"
- [ ] **1.3** `Inicio`: Feed de Actividad (futuro social), "Qué leer después" y Bienvenida

### Fase 2 — `Mi perfil`, Estanterías, Catálogo y Ficha de Libro
- [ ] **2.1** Cabecera de `Mi perfil` y Estanterías Horizontales por Estado
- [ ] **2.2** Catálogo `"Ver todo"` (Filtros en Popover/Sheet + Póster/Tabla) y Pestaña `Citas`
- [x] **2.3** Ficha de Libro como página propia con índice lateral (separación Sobre el libro / Mi lectura)

### Fase 3 — `Descubrir` (Recomendaciones) y `Estadísticas`
- [ ] **3.1** Vista `Descubrir` (3 flujos claros en lenguaje natural)
- [ ] **3.2** Vista `Estadísticas` (Filtro Global/Anual y Jerarquía de Datos)

### Fase 4 — Estudio de Imágenes para Compartir y `Anuario Nivola`
- [ ] **4.1** Estudio de Imágenes para Compartir (4 Plantillas de Autor)
- [ ] **4.2** `Anuario Nivola` (Revista Anual Scrolleable + Arquetipo de Lector)

### Fase 5 — Auditoría Anti-Slop, 17 Checks de `ui-polish` y Pulido Mobile-First
- [ ] **5.1** Auditoría Visual, 17 Checks `ui-polish` y Revisión Mobile (`320–390px`)
- [ ] **5.2** Cierre de Documentación y Preparación de Siguientes Hitos

---

## Registro de decisiones y ajustes por paso

- **2026-12-15 (Setup inicial):** Aprobado el acento **Azul petróleo** (`#26A6B5` en Tinta / `#117885` en Papel) descartando el carmín/rojo. Establecido el flujo obligatorio de maqueta visual interactiva previa a cualquier implementación.

### 2026-12-15 · Paso 0.1 · Identidad aprobada

Se eligió [**Bruma con cinta**](bruma-con-cinta.svg) en la segunda maqueta. Cada onda representa un libro. El símbolo usa el azul petróleo del tema y el nombre va en el color de texto principal.

| Uso | Familia y peso | Tamaño e interlineado |
| --- | --- | --- |
| Marca y titular de página | MuseoModerno 500 | Marca de cabecera de 28 px. Titular de 44/48 px en escritorio y de 24 a 36 px con interlineado 1,15 en móvil. |
| Título de libro y sección | MuseoModerno 500 | Libro de 32/36 px o 26/32 px en móvil. Sección de 20/24 px. |
| Cuerpo e interfaz | Hanken Grotesk 400 y 500 | Cuerpo de 16/24 px e interfaz de 14/20 px. |
| Citas | Newsreader 400 | 23 px o 20 px en móvil, interlineado 1,62 y comillas colgadas. |
| Cifras y metadatos | IBM Plex Mono 400 | 13/20 px con `tabular-nums slashed-zero`. |

| Paleta aprobada | Tinta (por defecto) | Papel |
| --- | --- | --- |
| Fondo profundo, página, tarjeta y elevado | `#0D0F12` · `#121418` · `#181B20` · `#21252C` | `#EAECF0` · `#F4F5F7` · `#FFFFFF` · `#ECEEF2` |
| Texto principal, secundario y silenciado | `#EEF0F4` · `#A7AEBC` · `#788090` | `#121418` · `#4B5260` · `#656D7D` |
| Bordes fino y fuerte | `#EEF0F4` al 8,5 % y al 17 % | `#121418` al 9 % y al 18 % |
| Petróleo, hover, velo y texto sobre petróleo | `#26A6B5` · `#37BBC9` · 15 % · `#081416` | `#117885` · `#0D606B` · 10 % · `#FFFFFF` |
| Positivo, alerta y negativo | `#3EB87F` · `#D99B38` · `#E05252` | `#1C7D52` · `#A86F12` · `#B82E2E` |
| Resaltadores petróleo, ámbar, malva y rosa | `#21525A` · `#554326` · `#3F3659` · `#56343E` | `#BFE7E8` · `#F8E3A9` · `#E2D6F6` · `#F7D3DB` |

En texto pequeño, usar el tono secundario cuando el silenciado baje de 4,5:1. En los estados, acompañar el icono de color con texto principal.

### 2026-12-15 · Paso 0.1 · Aplicado a la app

- **Marca:** el símbolo vive una sola vez como `<symbol id="nivola-mark">` en `index.html` y se usa en la cabecera (28 px, 24 px en móvil) y en la pantalla de acceso (44 px), siempre en `--accent`. El nombre visible pasa a Nivola en el título, la cabecera, el acceso, el manifiesto, el icono de la app y la firma de las imágenes para compartir y de Wrapped (en MuseoModerno y en *sentence case*, ya no `LIBROTHECA` en mono). Los identificadores internos (`MiLibrotecaFeatures`, caché del service worker) no cambian.
- **Fuentes:** MuseoModerno y Hanken Grotesk autoalojadas en `app/static/vendor/fonts/` (fontsource 5.3.1, OFL). Inter se retira.
- **Tokens en `styles.css`:** nuevos `--bg-deep`, `--surface`, `--surface-raised`, `--on-accent`, `--warning`, `--btn-primary-relief`, `--font-display` y la escala `--type-page`, `--type-book`, `--type-section`, `--type-body`, `--type-ui`, `--type-quote` y `--type-meta` (con su versión móvil por debajo de 720 px). Los nombres antiguos quedan como alias (`--bg-card` → `--surface`, `--bg-elev` → `--surface-raised`) hasta que 0.2 y 0.3 migren los componentes.
- **Valores derivados** (no estaban en la maqueta y siguen la misma rampa fría): hover un escalón por encima del elevado (`#2A2F37` Tinta · `#E3E6EB` Papel); series de gráficos `#7D8696`, `#5F8D96`, `#565E6C` (Tinta) y `#6B7383`, `#4F7F88`, `#8A919E` (Papel); mapa de calor de la superficie elevada al petróleo.
- **Resaltadores:** los datos guardados no cambian. `blue` se ve como petróleo, `yellow` como ámbar, `green` como malva y `red` y `pink` como rosa, y la interfaz los llama Petróleo, Ámbar, Malva y Rosa. Cada color tiene el velo aprobado (`--hl-*-mark`, usado en subrayados y en el estudio de compartir) y un tono sólido derivado para puntos y gráficos: `#6CC3CC` · `#E0B25E` · `#A897D6` · `#DB8FA2` en Tinta y `#1F7F8A` · `#A86F12` · `#6E5BA6` · `#B04D68` en Papel.
- **Tipografía aplicada:** todos los titulares que usaban Newsreader pasan a MuseoModerno (tracking negativo solo en titulares de página ≥ 40 px). Newsreader queda solo para citas, con interlineado 1,62 y `hanging-punctuation: first`; la cita del Anuario deja la cursiva. Las cifras en IBM Plex Mono llevan `tabular-nums slashed-zero`.

### 2026-12-15 · Paso 0.2 · Controles aprobados y aplicados

Se aprobó la maqueta con las cuatro recomendaciones:

| Detalle abierto | Variante elegida |
| --- | --- |
| Botón principal de cada vista | **Petróleo**, uno por vista (`.btn-primary`). El neutro de alto contraste pasa a `.btn-contrast`. |
| Tirador del slider de progreso | **Cinta**: marcapáginas petróleo de 14 × 30 px con borde del color de la superficie. |
| Botón ghost | **Sin borde**. En hover toma la superficie elevada. |
| Destructivo | **Velo** (`.btn-danger`) en general y **sólido** (`.btn-danger-solid`) solo en diálogos de confirmación. |

| Pieza | Especificación |
| --- | --- |
| Botones | Alturas de 32 (`.btn-sm`, 13 px), 36 (14 px) y 44 px (`.btn-lg`, 15 px), radio de 8 px. Pulsado a `scale(0.98)`, deshabilitado al 42 % de opacidad, foco con anillo petróleo de 2 px separado 2 px. Icono solo: cuadrado a la altura del tamaño. En móvil (≤ 768 px), los botones no compactos fuera de la cabecera miden 44 px. |
| Relieves | Petróleo y rojo sólido: `inset 0 1px 0` blanco al 18 % (Tinta) o al 16 % (Papel). |
| Rojo sólido | Texto `#160808` en Tinta (el blanco no llega a 4,5:1) y `#FFFFFF` en Papel. Velo: rojo al 12 % en Tinta y al 8 % en Papel, hover al 20 % y al 14 %, borde al 34 % y al 30 %. Hover sólido `#E86A6A` y `#9C2424`. |
| Campos | Fondo elevado y hairline, hover con borde fuerte, foco con borde petróleo y velo de 3 px (`--focus-ring`). Error con `aria-invalid`, borde rojo, icono y texto. Etiquetas de 13/20 px en 500 y tono secundario. Altura de 44 px en las barras de herramientas móviles. |
| Casillas y radios | Propios, de 16 px y radio de 4 px, borde de 1,5 px. Marcados en petróleo con la marca en el color de texto sobre petróleo; estado parcial con guion. Interruptor `.switch` de 34 × 20 px con radio de 6 px, sin píldora, usado en «Hacer mi perfil público». |
| Chips de filtro | 32 px, radio de 8 px. La casilla queda siempre visible para que el ancho no cambie. Marcado: velo y borde petróleo. |
| Segmentados | Segmentos de igual ancho y un resaltado que solo se desliza (`transform`, 200 ms). Activo: `#2A2F37` en Tinta y `#FFFFFF` con sombra mínima en Papel. Aplicado al cambio Tinta / Papel, a Póster / Tabla y a los selectores del estudio de compartir. |
| Keycaps | Mono de 12/16 px, 20 px de alto, radio de 4 px, fondo de superficie y borde inferior de relieve. |
| Slider de progreso | `.progress-range`: pista de 6 px, relleno petróleo (`--range-p`, que fija `syncRangeFill`), pulgar cinta y 44 px de zona táctil. Está en el diálogo de abandonar o pausar y en «Añadir avance» del diario cuando el libro tiene páginas; arranca en la última página registrada y rellena página y porcentaje. |
| Nota | `mountRatingInput`: cinco estrellas de 24 px con medias estrellas, previsualización al pasar el ratón, flechas ±0,5, Supr para quitarla y botón «Quitar nota». Muestra la cifra en mono y una palabra (Muy flojo, Flojo, Irregular, Correcto, Bueno, Muy bueno, Imprescindible, De cabecera). Sustituye al campo numérico en «Editar ficha» y en «Añadir libro»; el valor sigue viajando como `decimal_rating`. |
| Popovers | Sombra `--pop-shadow` en el menú de acciones, el desplegable de BookDive y el tooltip de la línea de tiempo. |

- **Alias retirados:** `--bg-card` y `--bg-elev` ya no existen; todo el CSS y el JS usan `--surface` y `--surface-raised`. `--bg-hover` se mantiene como escalón de hover.
- **Pendiente para sus pasos:** el popover de filtros y el bottom sheet móvil de la maqueta se montan al rehacer el catálogo (2.2). El estado de carga con spinner en botones se añadirá cuando una vista lo necesite.

### 2026-12-15 · Paso 0.3 · Tarjetas, cita e índice aprobados y aplicados

Se mantiene **solo la tabla amplia**. En la maqueta, la compacta únicamente reducía el espacio y el tamaño de las portadas. El usuario pidió conservar una segunda densidad solo si ofrecía una diferencia mayor.

| Pieza | Decisión |
| --- | --- |
| Tarjetas | Superficie del tema, borde uniforme de 1 px y radio de 12 px. El diario usa Hanken Grotesk 16/24 px y metadatos en IBM Plex Mono 13/20 px. |
| Póster | Portada 2:3 con radio de 4 px, título y autor, nota personal con estrellas y cifra o avance con pista de 4 px y porcentaje. Relleno de 12 px en escritorio y 8 px en móvil. Al pasar el cursor o enfocar con teclado se eleva la superficie, se refuerza el borde y la portada sube 2 px. |
| Cita | Newsreader 400 a 23 px (20 px hasta 720 px), interlineado 1,62 y comilla de apertura colgada. Marcador integrado en el texto en petróleo, ámbar, malva o rosa, con opción «Sin marcador». La referencia reúne portada, título y autor y abre la ficha. |
| Índice | Miniatura de 32 × 48 px, 12 px de aire arriba y abajo. Libro, estado con icono, páginas y nota personal. Las dos cifras van a la derecha. Hasta 570 px el estado pasa bajo el autor y hasta 430 px la miniatura mide 24 × 36 px. |

- La ordenación de las cabeceras y el selector de la biblioteca se sincronizan. Las casillas conservan la selección al ordenar. La casilla general afecta a los resultados visibles. Flechas para recorrer filas, Espacio para marcar e Intro para abrir la ficha. También se abre al pulsar la portada, el título o el autor.
- El avance de los libros en curso toma el último dato numérico del diario visible para el lector y, si falta, el porcentaje de Kobo. El índice de la biblioteca recibe solo el porcentaje del diario. El texto se consulta en la ficha o en el diario.
- El marcador se aplica a la cita completa, que es la unidad de subrayado guardada. Se conservan los colores de los registros existentes.

### 2026-12-15 · Paso 1.1 · Navegación, menú de cuenta y Ctrl K aprobados y aplicados

El usuario eligió la **variante A**, con subrayado bajo la pestaña activa, y pidió que el cambio **Tinta / Papel** vaya dentro del menú de cuenta.

| Pieza | Decisión |
| --- | --- |
| Barra superior | 64 px en escritorio y 56 px hasta 768 px. Marca a la izquierda y cuatro destinos: `Inicio`, `Descubrir`, `Estadísticas` y `Mi perfil`. El activo se marca con texto principal y un subrayado petróleo de 2 px que se desliza entre pestañas. |
| Buscador | Botón de 240 × 36 px con `Ctrl K` visible. Desde 960 px se reduce a icono. |
| Menú de cuenta | Popover de 304 px con avatar, nombre, usuario y la etiqueta «Solo lectura» cuando corresponde. Incluye el tema, las utilidades de biblioteca según el rol, los ajustes y la entrada o salida. Elementos de 36 px, 44 px en móvil. Se maneja con flechas, Inicio, Fin, Esc y Tab. |
| Móvil | Barra inferior fija de 64 px con icono y texto. El indicador pasa al borde superior. El menú de cuenta se abre como hoja inferior con fondo y `Ctrl K` ocupa la pantalla con «Cancelar». |
| Ctrl K | Sin texto muestra «Leyendo ahora», «Terminados hace poco» y acciones sugeridas. Al escribir agrupa libros, autores, citas y acciones, sin distinguir acentos y con la coincidencia subrayada. Elegir un autor filtra la biblioteca. Solo aparecen las acciones disponibles para quien mira. |

- Equivalencias: Biblioteca pasa a `Mi perfil › Libros`, Citas a `Mi perfil › Citas`, Tu año a `Mi perfil › Tu año` y Recomendaciones a `Descubrir`. `Mi perfil` recuerda la última subpestaña.
- `Inicio` es provisional hasta los pasos 1.2 y 1.3: muestra lo que se está leyendo y los últimos libros terminados, con acceso a toda la biblioteca. (El 1.2 sustituye la parte superior.)
- La subpestaña `Listas y favoritos` queda oculta hasta el paso 2.1. Las subpestañas se ocultan si solo queda una visible.
- Importar, buscar portadas, actualizar fuentes, Hardcover, usuarios, perfiles públicos y la guía salen de la barra y pasan al menú de cuenta.

### 2026-12-16 · Paso 1.2 · Leyendo ahora y Pulso del año aprobados y aplicados

El usuario eligió la **variante A · Revista**: el libro que se lee ocupa dos tercios y «Pulso del año» va en una columna a la derecha. La variante B (libro a todo ancho y Pulso en franja inferior) se descartó porque dejaba Pulso fuera de la primera pantalla. La última cita se muestra **solo si el libro tiene alguna**: sin citas el bloque desaparece para no dejar un hueco vacío.

| Pieza | Decisión |
| --- | --- |
| Composición | Rejilla `2fr / minmax(320px, 1fr)` con 24 px de separación. Hasta 1080 px Pulso baja bajo el libro en tarjetas de 280 px mínimo; hasta 768 px todo en una columna. Sin estadísticas visibles (perfil ajeno con estadísticas ocultas o sin leídos) el libro ocupa todo el ancho. |
| Tarjeta del libro | Radio de 16 px, borde uniforme, 40 px de relleno, portada de 232 px con sombra teñida del tono de la portada. Antetítulo «Leyendo ahora · desde el …» (fecha de inicio o, si falta, primer avance o cita). Título en MuseoModerno 44/48 (26/32 en móvil): el subtítulo tras «: » y la saga entre paréntesis pasan a la línea del autor. |
| Velo ambiental | Se extrae en el navegador con un canvas de 40 × 60: tono dominante ponderado por saturación en 24 cubos de 15°. Si la portada apenas tiene color o no se puede leer, niebla petróleo (`hsl(188 22%)`). Tinta: luminosidad 30 % y pico al 78 %; Papel: 76 % y pico al 88 %. Gradiente radial de 8 paradas desde la esquina de la portada; al cambiar de libro el velo se funde en 450 ms. |
| Avance | Cifra de página en IBM Plex Mono 48/52, total y porcentaje. Slider `.progress-range` por páginas (o por porcentaje si el libro no tiene páginas), `+10 págs` y «Actualizar página» en popover de 272 px (Intro guarda, Esc cierra). Cada cambio crea una entrada del diario; los toques seguidos de `+10` se agrupan en una sola (700 ms). El aviso ofrece «Deshacer», que borra esa entrada con `DELETE /api/progress/<id>`. Al llegar a la última página aparece «Marcar como leído», que pone la fecha de hoy. |
| Dato de avance | `reading_page` / `reading_percent` en `/api/library`: lo más reciente entre el último avance del diario y la cita más avanzada. El índice de la biblioteca usa el mismo dato antes de Kobo. Los visitantes solo ven lo que permite su perfil (diario oculto por defecto). |
| Apuntar cita | Botón petróleo de la vista. Diálogo de 560 px con portada, texto en Newsreader 20 px, página precargada y marcador (petróleo, ámbar por defecto, malva, rosa o sin marcador). Guarda en `/api/books/<id>/highlights` y ofrece «Deshacer». |
| Última cita | Newsreader 20/1,62 con comilla colgada, hasta 5 líneas, marcador de su color y «p. N · X en este libro». |
| Varios en curso | Fila inferior «En curso» con miniatura de 24 × 36, título y porcentaje; flechas para moverse. Se ordenan por el avance más reciente. |
| Sin lectura activa | «No tienes ningún libro entre manos», los 3 pendientes añadidos más recientemente (abren la ficha), «Ver los N pendientes» (filtra la biblioteca) y «Que me recomiende uno» (Descubrir). |
| Pulso · reto | Cifra de 40 px, una marca de 16 px por libro en dos filas (barra continua si el reto pasa de 60) y línea de ritmo: «a tu ritmo llegas» en positivo o «uno cada X días» en alerta, según la proyección al ritmo del año. Sin reto: lo leído y lo del año anterior, con «Ponerme un reto». El reto se cambia en línea con − y + y se guarda en `/api/goals`. |
| Pulso · comparación | Solo si el año anterior tiene leídos. Frase con la diferencia a la misma fecha, último cambio de líder («Ibas por delante hasta julio») y páginas a la misma fecha. Gráfico acumulado de 320 × 148: año actual en petróleo hasta hoy, anterior en `--series-2`, etiquetas directas y detalle por mes al pasar el cursor. |
| Pulso · Anuario | Abanico con las 3 mejor valoradas del año, recuento de libros, de cinco estrellas y de citas. Abre «Tu año» en ese año. Si el año actual aún no tiene leídos, enseña el anterior. |

### 2026-12-16 · Paso 2.3 · Ficha de libro como página propia (adelantado)

El usuario pidió que cada libro tuviera **su propia página en lugar del panel lateral**. En la maqueta se compararon dos composiciones y se eligió la **variante B · Índice lateral**. La variante A (Sobre el libro y Mi lectura en dos columnas, con pestañas en móvil) se descartó porque estrechaba la reseña y las anotaciones.

| Pieza | Decisión |
| --- | --- |
| Navegación | La ruta sigue siendo `#book/<id>`, ahora como página dentro de `main` (`#view-book`) con la barra de navegación visible; el destino activo sigue siendo el de origen. «Volver» (con el nombre de la vista de origen) o Atrás del navegador regresan a esa vista en la misma posición de scroll. Pasar de un libro a otro reemplaza la entrada del historial, así Atrás vuelve siempre al origen. Esc ya no cierra la ficha. |
| Anterior / siguiente | Flechas con «N / total» que recorren los libros visibles en la vista de origen, en su orden. Atajos `J` (siguiente) y `K` (anterior) fuera de los campos de texto. |
| Cabecera | Velo de la portada a todo el ancho con el mismo algoritmo que «Leyendo ahora» (Tinta 30 % y pico 72 %, Papel 76 % y pico 80 %), gradiente radial de 8 paradas desde la esquina superior izquierda y fundido a `--bg` en 120 px. Portada de 220 px (160 px hasta 900 px, 148 px centrada en móvil). Antetítulo con saga o temática, título en MuseoModerno 44/48 (32/36 en móvil), autor subrayado que filtra la biblioteca y datos en IBM Plex Mono. |
| Acciones rápidas | Estado en un menú (punto de color + texto; pausar y abandonar piden dónde lo dejaste, retomar pregunta por dónde seguir) y nota con medias estrellas que se guarda al momento. «Compartir» es el botón petróleo de la vista. El menú «Más acciones» reúne Actualizar portada, Sincronizar con Hardcover y Eliminar libro (solo los manuales). Quien solo mira ve el estado y la nota sin controles. |
| Índice | Columna de 180 px, fija a 88 px del borde, con los grupos «Sobre el libro» y «Mi lectura» (o «Lectura de …»). Marca la sección en pantalla con fondo elevado y una raya petróleo de 2 px dentro del resaltado. Hasta 900 px pasa a una fila de chips desplazable y fija bajo la barra. |
| Sobre el libro | Sinopsis (columna ancha) junto a «Ficha editorial» (autor, país, año, editorial, páginas, temática, tipo, saga, idioma, ISBN y ánimos de Hardcover) y «Comunidad» (notas con barra y votos, media, enlaces a Goodreads y Hardcover, reseñas de Goodreads y Libros parecidos). Las reseñas de Goodreads se despliegan a todo el ancho bajo las tarjetas. |
| Separación | Línea rotulada «Lo de arriba es del libro · lo de abajo es tuyo» entre las dos zonas, con 48 px por encima (32 px en móvil). |
| Mi lectura | Lectura (estado, fechas, formato, diferencia con la media y tiempo en Kobo en celdas de una sola rejilla, más «Editar ficha»), Reseña, Diario, Anotaciones y Notas privadas, con estados vacíos que explican qué poner. |

