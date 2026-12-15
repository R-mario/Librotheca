# Instrucciones maestras de rediseño — Nivola

Este documento es el **contrato de diseño y flujo de trabajo** para el rediseño integral de Librotheca → **Nivola** (inspirado conceptualmente en *Niebla* de Miguel de Unamuno). **Todo agente debe leer este archivo y `PROGRESO.md` antes de proponer o editar cualquier parte del diseño.**

---

## 1. Protocolo obligatorio de ejecución guiada (sin excepciones)

El rediseño se ejecuta **punto por punto** siguiendo `PROGRESO.md` y `FASES.md`. El usuario no quiere copiar ni pegar prompts ni recibir cambios sorpresa en código. En cada sesión:

1. **Leer estado actual:** Lee `INSTRUCCIONES.md` (este archivo), `PROGRESO.md` (decisiones aprobadas y siguiente paso pendiente) y la sección exacta del paso en `FASES.md`.
2. **Anunciar el paso actual:** Indica brevemente qué paso toca (por ejemplo, `Paso 0.1 — Identidad, paleta y tipografía`) y qué piezas concretas cubre.
3. **Mostrar SIEMPRE un ejemplo visual interactivo ANTES de implementar:**
   - Antes de modificar código real de la aplicación para ese paso, construye y muestra una **maqueta visual interactiva real** que enseñe **todo** lo que se va a implementar en ese paso: tipografía, pesos y escalas reales, paleta en ambos temas (`Tinta` y `Papel`), botones, sliders, inputs, popovers, tablas, tarjetas, estados vacíos o composiciones exactas.
   - **Cómo mostrarlo:**
     - En T3 Code: renderiza la maqueta directamente en la conversación usando `html_render` (HTML autocontenido con estilos y scripts inline; si usa portadas del proyecto en `assets/covers/`, embeberlas en base64 para que carguen siempre). Si el entorno no tiene `html_render`, guarda el prototipo en una ruta temporal o de vista previa y confirma cómo verlo.
     - Incluye siempre un **conmutador en vivo `Tinta / Papel`** dentro de la propia maqueta y haz interactivos los controles que correspondan al paso (sliders, tabs, cambio de libro/color ambiental, filtros, vista estantería/tabla, etc.).
     - Cuando existan 2–3 variantes razonables sobre un detalle aún abierto (por ejemplo, una fuente display o un estilo de botón/plantilla), incluye un selector dentro de la maqueta para compararlas visualmente en directo.
4. **Esperar aprobación o ajustes del usuario:**
   - **Prohibido tocar código de producción hasta que el usuario apruebe la maqueta visual.**
   - Si el usuario pide cambios (ej. cambiar un color, ajustar espaciado, cambiar tipografía o densidad), actualiza la maqueta visual y muéstrala de nuevo hasta obtener luz verde.
5. **Implementar y registrar el avance:**
   - Una vez aprobado el paso (y cuando el usuario indique aplicar al código o pasar al siguiente diseño), implementa respetando fielmente la maqueta aprobada.
   - Actualiza `PROGRESO.md`: marca el paso como `[x]`, apunta el **siguiente paso**, y registra en **Decisiones y ajustes aprobados** cualquier detalle concreto elegido (hex exactos, fuentes, medidas, variantes ganadoras) para que las sesiones siguientes mantengan coherencia total.
6. **Proponer el siguiente paso:** Cierra diciendo cuál es el siguiente punto en `PROGRESO.md` y preguntando si seguimos con él.

---

## 2. Dirección creativa de Nivola (Los 5 pilares)

- **Producto:** Un hogar cultural y personal para registrar lecturas, guardar citas, descubrir próximos libros y entender tu vida lectora con profundidad, preparado para abrirse a una futura red social de lectores.
- **Carácter:** Cinematográfico, vivo, editorial contemporáneo, táctil y con garra. **Nunca sobrio ni aburrido, pero jamás estridente ni con pinta de web generada por IA.** Referencias de sensibilidad: MUBI, Letterboxd elevado, editorial europea independiente y herramientas de precisión como Linear.
- **Mundo:** *Niebla atlántica y tinta de imprenta* — superficies minerales oscuras (**Tinta**, por defecto) y papel alabastro frío (**Papel / Niebla**) iluminadas por un **acento azul petróleo vibrante** y por el color vivo de las propias portadas de los libros.
- **Momentos de impacto visual (los 3 ingredientes activos en el día a día):**
  1. **Portadas protagonistas + color ambiental:** En *Leyendo ahora*, la cabecera de la ficha de libro, el estudio de compartir y el Anuario, se extrae el tono dominante de la portada para generar un velo ambiental suave (gradiente *eased* multi-stop, nunca halo neón), manteniendo el chrome tranquilo y legible.
  2. **Composición asimétrica tipo revista cultural:** Bloques de distinto peso y proporción, titulares neo-grotescos de escala valiente y ritmo visual claro; prohibidas las cuadrículas eternas de tarjetas idénticas.
  3. **Dinamismo táctil:** Progreso de lectura actualizable con un gesto o slider, *drawers / bottom sheets* suaves, filtros bajo demanda en popover y micro-feedback inmediato.
- **Firma reservada (ingrediente 4):** El **avatar/arquetipo ilustrado de lector** y los sellos gráficos/ex-libris se reservan exclusivamente para **Mi perfil** y el **Anuario Nivola**, sin recargar la interfaz diaria.

---

## 3. Sistema Visual y Tokens (Agnóstico al framework)

> Todas las vistas se especifican de forma agnóstica al framework (tokens CSS, layout, tipografía, estados y flujos), aplicables tanto al stack actual del repositorio como a cualquier reescritura futura.

### 3.1 Paleta — Niebla Atlántica & Azul Petróleo
Usa **una única rampa de neutros del mismo matiz frío-mineral** por tema (nunca mezcles grises cálidos y fríos).

**Tema `Tinta` (oscuro — por defecto):**
- Superficie más profunda (`--bg-deep`, barra/drawer): `#0D0F12`
- Fondo de página (`--bg`): `#121418`
- Superficie de tarjeta (`--surface`): `#181B20`
- Superficie elevada / hover / input (`--surface-raised`): `#21252C`
- Hairline (`--border`): `rgba(238, 240, 244, 0.085)` · fuerte (`--border-strong`): `rgba(238, 240, 244, 0.17)`
- Texto: Primario `#EEF0F4` · Secundario `#A7AEBC` · Silenciado `#788090` (siempre contraste `>= 4.5:1` sobre su superficie)
- **Acento Azul Petróleo:** `#26A6B5` · hover `#37BBC9` · soft `rgba(38, 166, 181, 0.15)` · texto sobre acento `#081416` (contraste AA/AAA garantizado)
- CTA neutro alternativo en oscuro: `#EEF0F4` con texto `#121418` y micro-relieve `inset 0 1px 0 rgba(255, 255, 255, 0.14)`

**Tema `Papel / Niebla` (claro):**
- Superficie más profunda (`--bg-deep`): `#EAECF0`
- Fondo de página (`--bg`): `#F4F5F7` (alabastro niebla frío; prohibido crema/beige cliché)
- Superficie de tarjeta (`--surface`): `#FFFFFF`
- Superficie elevada / hover / input (`--surface-raised`): `#ECEEF2`
- Hairline (`--border`): `rgba(18, 20, 24, 0.09)` · fuerte (`--border-strong`): `rgba(18, 20, 24, 0.18)`
- Texto: Primario `#121418` · Secundario `#4B5260` · Silenciado `#656D7D`
- **Acento Azul Petróleo:** `#117885` · hover `#0D606B` · soft `rgba(17, 120, 133, 0.10)` · texto sobre acento `#FFFFFF`
- Sombras en claro: suaves, pequeñas y neutras (o teñidas con un tono más oscuro de la superficie si la superficie tiene color).

**Colores semánticos armonizados (nunca urgencia solo por color; siempre color + texto + icono):**
- Positivo (completado / racha): `#3EB87F` (Tinta) · `#1C7D52` (Papel)
- Alerta (pausado / aviso): `#D99B38` (Tinta) · `#A86F12` (Papel)
- Negativo (error / abandonado): `#E05252` (Tinta) · `#B82E2E` (Papel)

### 3.2 Tipografía — Neo-grotesca con carácter
- **Display / Titulares y marca:** `MuseoModerno` en peso `500`, según la maqueta aprobada en el paso 0.1. Tracking negativo (`-0.02em` a `-0.03em`) solo desde `>= 40px`.
- **Interfaz y cuerpo:** `Hanken Grotesk`. Pesos `400` y `500` (prohibidos trazos finos `< 400` en texto pequeño). Ancho máximo de lectura `< 75–80ch`.
- **Citas textuales (uso exclusivo):** `Newsreader`, con comillas colgadas (`hanging-punctuation: first` o sangría negativa controlada) e interlineado `1.6–1.7`. Prohibido usar serif en botones, pestañas o etiquetas de UI.
- **Cifras, códigos y metadatos:** `IBM Plex Mono` con `font-variant-numeric: tabular-nums slashed-zero`.
- **Prohibiciones tipográficas:**
  - Prohibido `ALL CAPS` con tracking ancho en etiquetas o eyebrows (*sentence case* en toda la app).
  - Prohibido resaltar una palabra suelta en cursiva o color dentro de un titular.
  - Prohibido usar cursiva para énfasis en la interfaz.
  - Prohibido puntos finales en titulares, botones, pestañas y etiquetas cortas.

### 3.3 Geometría, Tarjetas, Botones, Tablas y Movimiento
- **Escala de espaciado de `4px`:** Todos los márgenes, paddings y gaps son múltiplos de `4px` (`4, 8, 12, 16, 20, 24, 32, 40, 48, 64`).
- **Radios anidados:** Keycaps/tags `4–6px`, controles/botones/inputs `8px`, tarjetas `12–16px`, paneles/modales `16–20px`. Siempre `radio interior = radio exterior - padding` (mínimo `4px`). No convertir todo en píldoras.
- **Regla innegociable de tarjetas (`AGENTS.md`):** **Nunca añadir `border-left` grueso o de color ni pseudo-elementos `::before` como franja vertical en el lateral izquierdo de una tarjeta.** Todas las tarjetas mantienen borde uniforme en los cuatro lados (`1px solid var(--border)`).
- **Separación innegociable en Ficha de libro (`AGENTS.md`):** Mantener separada con total claridad la información objetiva (**Sobre el libro**: sinopsis, metadatos editoriales, comunidad) del contenido personal (**Mi lectura**: progreso, resumen personal, **Reseña**, **Diario**, **Anotaciones/Citas**, **Notas privadas**).
- **Botones:** Estilo editorial-táctil nítido (`8px` de radio, altura `32px` compacto / `36px` UI / `44px` principal y móvil), `white-space: nowrap`, verbos activos y vocabulario consistente en todo el flujo. Jerarquía aprobada en el paso 0.2: `.btn-primary` en petróleo y **uno solo por vista** (en listas que repiten la acción por fila, usar `.btn-secondary`), `.btn-contrast` neutro de alto contraste, `.btn-secondary`, `.btn-ghost` sin borde, `.btn-danger` en velo y `.btn-danger-solid` solo en diálogos de confirmación.
- **Controles (paso 0.2):** Campos con foco de borde petróleo y velo de `3px`; casillas, radios y chips propios (los chips no cambian de ancho al marcarse); interruptor `.switch` cuadrado con `6px` de radio, nunca píldora; segmentados de segmentos iguales con resaltado que solo se desliza; slider de progreso `.progress-range` con pulgar de cinta y `44px` de zona táctil; nota con medias estrellas mediante `mountRatingInput`. Medidas exactas en `PROGRESO.md`.
- **Tarjetas y citas (paso 0.3):** Póster con portada 2:3, título, autor y nota personal o avance. Al pasar el cursor o enfocar con teclado, la portada sube 2 px. La cita admite marcador sobre el texto o «Sin marcador». Los apuntes y el diario usan Hanken Grotesk.
- **Tablas ("índice de catálogo"):** Una sola densidad amplia. Filas aireadas, portada miniatura, columnas alineadas con cifras tabulares a la derecha, hover sutil, cero bordes de celda pesados, estados diferenciables (cabecera, valor, selección, foco de teclado). Medidas y comportamiento móvil en el paso 0.3 de `PROGRESO.md`.
- **Iconografía:** Un único set de iconos de línea (ej. Lucide), tamaño `16–18px`, trazo `1.5px`, color heredado del rol de texto. **Cero emojis** como iconos o decoración.
- **Movimiento:** Una única curva `cubic-bezier(0.22, 1, 0.36, 1)`. Duraciones: `120–180ms` feedback, `180–220ms` menús/popovers, `300–450ms` sheets/entradas. Transicionar solo `transform`, `opacity`, `color`, `background-color` y `border-color` (prohibido `transition-all`, animaciones de layout, `animate-pulse`, glows respirando o `hover:scale` genérico en tarjetas). Respetar `prefers-reduced-motion`. Canvas/animaciones de frames a `>= 30–60fps`.

---

## 4. Arquitectura de Información acordada

- **4 destinos principales** en barra superior limpia (escritorio) y barra inferior fija (móvil). La pestaña activa se marca con un subrayado petróleo de 2 px (aplicado en el paso 1.1):
  1. **`Inicio`**: Hero asimétrico *Leyendo ahora* + *Pulso del año* (reto anual + entrada al Anuario) + *Feed cronológico de actividad* con selector preparado para futura red social (`Mi actividad` · `Siguiendo / Perfiles`) + módulo vivo *Qué leer después*.
  2. **`Descubrir`**: Flujos agrupados en lenguaje natural (*Qué leer de tus pendientes*, *Descubrir algo nuevo*, *Libros parecidos a…*), sin jerga ni submenús escondidos.
  3. **`Estadísticas`**: Filtro global / por año visible + 3–4 KPIs limpios (sin sparklines decorativos) + bloques asimétricos con 1 gran gráfico protagonista y 1 lista/tabla complementaria + acceso al *Anuario Nivola*.
  4. **`Mi perfil`**: Cabecera minimalista (avatar, bio, cifras clave, enlace compartible) + subpestañas (`Libros` · `Citas` · `Listas y favoritos` · `Tu año`). En `Libros`: **estanterías horizontales por estado** + botón **"Ver todo"** al catálogo completo (búsqueda + línea rápida de estado + botón **Filtros** en popover/bottom sheet + conmutador **Póster / Tabla**).
- **Utilidades secundarias** (Importar, Hardcover, Buscar portadas, Actualizar, Guía, Admin, Usuarios): agrupadas limpiamente en menú de **Cuenta / Ajustes** junto al buscador global `Ctrl K`. El cambio `Tinta / Papel` va dentro de ese menú.
- **Estudio de imágenes para compartir:** 4 plantillas editoriales de autor (*Póster de portada*, *Página de cita*, *Ficha de reseña*, *Tarjeta de lectura*) en `9:16`, `4:5` y `1:1` con sello discreto **Nivola**.
- **Anuario Nivola (Wrapped):** Revista anual scrolleable en una sola página con capítulos asimétricos, gráficos interactivos, podio, revelación del **Arquetipo / Avatar ilustrado de lector** y botón para exportar cada capítulo como imagen.

---

## 5. Copy, Idioma y Reglas Anti-Slop (`frontend-design`, `unslop` y `ui-polish`)

Basado en `frontend-design`, `unslop` (Damir Sokolovsky, CC BY 4.0) y los 17 checks de `ui-polish`:

- **Tono e idioma:** Español natural, directo, inteligente y cercano, diseñado con holgura para futura traducción al inglés. Sin exclamaciones en la UI, sin saludos genéricos (`¡Hola de nuevo!`), sin palabras hype y sin badges falsos (`PRO`, `Nuevo ✨`). Guiño ligero con personalidad permitido únicamente en la pantalla de bienvenida.
- **Checklist permanente de calidad (los 17 checks de `ui-polish`):**
  1. Mínimas líneas de alineación vertical por bloque.
  2. Meta tags reales (`title`, `description`, `og:*`, `twitter:card`) con marca Nivola.
  3. Cero scroll horizontal en `320–390px` (`overflow-wrap: anywhere` en textos largos).
  4. Pantallas completas con `100svh` (nunca `100vh` ni `100dvh`).
  5. Botones siempre en una sola línea (`white-space: nowrap`).
  6. Todos los neutros del mismo matiz frío-mineral.
  7. Gradientes suavizados con múltiples paradas (*eased multi-stop*).
  8. Grupos solapados desvanecidos como grupo, no por ítem individual.
  9. Sombras sobre superficies con color teñidas con un tono más oscuro de esa superficie.
  10. Colores semánticos tomados estrictamente del sistema de tokens.
  11. `tabular-nums slashed-zero` en cifras, códigos e índices.
  12. Sin pesos finos (`< 400`) en texto pequeño.
  13. Comillas colgadas (`hanging-punctuation`) en citas textuales.
  14. Urgencia/estado siempre con texto + icono, nunca solo color.
  15. `:focus-visible` visible, desplazado y de alto contraste en todo elemento interactivo.
  16. Animaciones de frames/canvas a `>= 24–60fps`.
  17. Resaltados activos expandidos hacia fuera para que las etiquetas nunca salten al cambiar de estado.
- **Test de plantilla:** Antes de dar por bueno cualquier paso, verificar: *si cambias "Nivola" por el nombre de otra app genérica, ¿encajaría igual?* Si es que sí, reforzar el diseño antes de enseñarlo.
