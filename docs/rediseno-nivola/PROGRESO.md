# Progreso del rediseño — Nivola

> **Para el agente al empezar cada sesión:**
> 1. Lee `docs/rediseno-nivola/INSTRUCCIONES.md`.
> 2. Mira cuál es el **Próximo paso** indicado abajo y lee su ficha en `docs/rediseno-nivola/FASES.md`.
> 3. **Muestra primero la maqueta visual interactiva** de ese paso antes de tocar código real.
> 4. Cuando el usuario apruebe el paso, actualiza este archivo (`[x]`, decisiones aprobadas y nuevo próximo paso).

---

## Estado actual

- **Fase activa:** Fase 0 — Identidad, Sistema de Tokens y Componentes Base
- **Paso 0.1:** Diseño aprobado. Pendiente de aplicar a la interfaz cuando el usuario indique implementar o avanzar al siguiente diseño.
- **Próximo paso:** `0.2 — Controles, botones, sliders, inputs y popovers`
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
- [ ] **0.2** Controles, Botones, Sliders, Inputs y Popovers
- [ ] **0.3** Tarjetas Uniformes, Cita Editorial y Tabla Índice

### Fase 1 — Navegación (Shell), Búsqueda Global y Nuevo `Inicio`
- [ ] **1.1** Shell de Navegación (Desktop + Móvil), Menú de Cuenta y `Ctrl K`
- [ ] **1.2** Nuevo `Inicio`: Hero "Leyendo ahora" y "Pulso del año"
- [ ] **1.3** `Inicio`: Feed de Actividad (futuro social), "Qué leer después" y Bienvenida

### Fase 2 — `Mi perfil`, Estanterías, Catálogo y Ficha de Libro
- [ ] **2.1** Cabecera de `Mi perfil` y Estanterías Horizontales por Estado
- [ ] **2.2** Catálogo `"Ver todo"` (Filtros en Popover/Sheet + Póster/Tabla) y Pestaña `Citas`
- [ ] **2.3** Ficha de Libro (Drawer / Sheet con separación Sobre el libro / Mi lectura)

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
