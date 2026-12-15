# Progreso del rediseño — Nivola

> **Para el agente al empezar cada sesión:**
> 1. Lee `docs/rediseno-nivola/INSTRUCCIONES.md`.
> 2. Mira cuál es el **Próximo paso** indicado abajo y lee su ficha en `docs/rediseno-nivola/FASES.md`.
> 3. **Muestra primero la maqueta visual interactiva** de ese paso antes de tocar código real.
> 4. Cuando el usuario apruebe el paso, actualiza este archivo (`[x]`, decisiones aprobadas y nuevo próximo paso).

---

## Estado actual

- **Fase activa:** Fase 0 — Identidad, Sistema de Tokens y Componentes Base
- **Próximo paso:** `0.1 — Identidad Nivola, Paleta Niebla & Azul Petróleo y Escala Tipográfica`
- **Modo de ejecución:** Diseño visual guiado paso a paso (ejemplo interactivo obligatorio antes de implementar)

---

## Decisiones ya aprobadas

| Tema | Decisión vigente |
| --- | --- |
| **Nombre** | **Nivola** (inspirado en *Niebla* de Miguel de Unamuno). |
| **Temas** | **Tinta** (oscuro, por defecto) y **Papel / Niebla** (claro alabastro frío), con selector rápido. |
| **Acento principal** | **Azul petróleo (niebla atlántica)**: `#26A6B5` en Tinta (texto `#081416`) · `#117885` en Papel (texto `#FFFFFF`). |
| **Carácter visual** | Llamativo y dinámico sin colores chillones: portadas protagonistas con velo ambiental + composición asimétrica tipo revista cultural + interacción táctil fluida. Ilustración/avatar reservada a Perfil y Anuario. |
| **Tipografía** | Neo-grotesca con carácter para titulares y UI (`Bricolage Grotesque` o `Space Grotesk` + `Instrument Sans` o `Geist`), **serif solo en citas textuales**, y mono (`tabular-nums slashed-zero`) en cifras. *(Selección final exacta de familias en Paso 0.1)*. |
| **Navegación** | 4 destinos principales (`Inicio` · `Descubrir` · `Estadísticas` · `Mi perfil`). `Citas` dentro de `Mi perfil`. `Anuario Nivola` destacado en `Inicio`, `Estadísticas` y `Mi perfil`. Utilidades secundarias en menú Cuenta/Ajustes. |
| **Biblioteca / Mi perfil** | Cabecera minimalista + estanterías visuales horizontales por estado + botón `Ver todo` (filtros en popover/bottom sheet + conmutador Póster/Tabla). |
| **Botones y tablas** | Editorial-táctil nítido (`8px` radio en controles, sin píldoras infladas; tablas tipo índice de catálogo). Prohibido `border-left` en tarjetas. |
| **Compartir y Wrapped** | 4 plantillas editoriales de autor (`9:16`, `4:5`, `1:1`) + **Anuario Nivola** como revista anual scrolleable en una página con exportación por capítulo y arquetipo de lector. |
| **Copy e idioma** | Español directo, cercano e inteligente (guiño con chispa solo en bienvenida), preparado para futura traducción al inglés. |
| **Stack / enfoque** | Especificación agnóstica al framework (aplicable al repo actual o a una reescritura futura). |

---

## Checklist paso a paso

### Fase 0 — Identidad, Sistema de Tokens y Componentes Base
- [ ] **0.1** Identidad Nivola, Paleta Niebla & Azul Petróleo y Escala Tipográfica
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
