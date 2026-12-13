# TODO & Roadmap — Librotheca

Lista viva de mejoras y nuevas funcionalidades pendientes. Se actualizará a medida que avancemos.

---

## 1. Guía ultra-sencilla para importar desde Goodreads
- [ ] Diseñar una explicación paso a paso (lo más clara y visual posible, con enlaces directos a `goodreads.com/review/import` y captura/esquema si ayuda) de cómo exportar el CSV de Goodreads y subirlo aquí.
- [ ] Mostrarla **automáticamente al crear la cuenta / cuando la biblioteca está vacía** (en el estado de bienvenida `#welcome-import`).
- [ ] Dejarla **siempre accesible** en cualquier momento (dentro del diálogo `#import-dialog` y/o enlace rápido desde el menú/ayuda, para volver a importar cuando el usuario quiera actualizar sus datos).

## 2. Miniexplicación con tono divertido ("¿Qué es esto?")
- [ ] Redactar una introducción breve y con humor explicando el propósito real de la app:
  - **No viene a competir** (en principio) con Goodreads ni Hardcover.
  - Sirve sobre todo para tener un **Wrapped de verdad** (no el de Goodreads), subir tus libros desde Goodreads cuando te apetezca con la **mínima fricción**, ver **estadísticas potentes** y usar un **recomendador** basado en tus gustos o en lo que te apetezca leer ahora mismo.
  - Y como extra, **también permite registrar lecturas directamente** aquí si alguien quiere usarla como su app principal (ahí sí compite de tú a tú con las otras).
- [ ] Integrarla tanto en el onboarding (biblioteca vacía / pantalla de acceso) como en un acceso visible ("Sobre la app" / ayuda).

## 3. Apartado de Tier List (leídos y TBR)
- [ ] Crear una nueva sección/herramienta de **Tier List** con niveles configurables (ej. `S / A / B / C / D` o etiquetas personalizables).
- [ ] Permitir crear tier lists de:
  - **Libros leídos** (por año, por género o de toda la biblioteca).
  - **Libros por leer (TBR)** (para priorizar qué leer a continuación).
- [ ] Interacción fluida (arrastrar y soltar en escritorio + toque/mover cómodo en móvil).
- [ ] Persistencia por usuario (guardar varias tier lists en SQLite) y opción de **exportar/compartir como imagen**.

## 4. Rediseño a fondo del Wrapped + Avatares de lector
- [ ] Rehacer la dirección visual y el ritmo del **Wrapped** (`app/static/wrapped.js`) para que tenga personalidad editorial/cinematográfica y **no parezca vibecodeado**.
- [ ] Añadir **música / audio** (pistas ambientales/rítmicas sincronizadas o seleccionables, con control de mute y soporte en la exportación de vídeo si es viable).
- [ ] Añadir **nuevas diapositivas / apartados** (más variedad de métricas, momentos destacados, descubrimientos, etc.).
- [ ] Sistema de **perfil lector + avatares** basado en tus lecturas:
  - Estructura en **grupo → subgrupo** (ej.: *Fantasía* → *Fantasía épica*, *Fantasía urbana*, *Romantasy*; *Thriller / Misterio* → *Detective*, *Psicológico*, etc.).
  - Cada grupo/subgrupo tiene su propia **criatura o avatar ilustrado** (ej.: dragón para fantasía épica, detective para thrillers, y variaciones por subgrupo).
  - Mostrar este **avatar junto al perfil del usuario** en la interfaz (y revelarlo como momento estrella en el Wrapped).

## 5. Naming / nuevo nombre para la app
- [ ] Explorar alternativas a **Librotheca** (descartado *"Libros"* por demasiado genérico).
- [ ] Definir criterios (que funcione bien en español e inglés, fácil de recordar, buen dominio/handle, disponible en App Store y Play Store).
- [ ] *Estado:* pendiente de lluvia de ideas y decisión final.

## 6. Internacionalización (interfaz en inglés)
- [ ] Añadir arquitectura i18n ligera (selector `ES / EN`, detección de idioma del navegador y preferencia guardada por usuario).
- [ ] Traducir toda la interfaz web (`index.html`, JS de todas las vistas, Wrapped, mensajes del servidor/errores visibles y la guía de Goodreads).
- [ ] Asegurar que nombres de géneros/etiquetas y fechas/números se formateen según el idioma activo.

## 7. Rediseño del apartado de Recomendaciones
- [ ] Simplificar la arquitectura actual de `#view-discover` (`app/static/bookdive.js` y `index.html`): actualmente hay opciones muy escondidas entre selectores y submenús.
- [ ] Reducir subpestañas y **agrupar mejor los flujos** para que nada más entrar quede clarísimo qué hace cada sección (ej.: *Qué leer de mis pendientes*, *Descubrir algo nuevo por estado de ánimo / afinidad*, *Libros parecidos a…*).
- [ ] Explicar en lenguaje natural cada control/filtro sin jerga técnica ni menús ocultos.

## 8. Renovación visual de la interfaz
- [ ] Revisar la identidad visual en `app/static/styles.css` (actualmente basada en `--accent: #d47b5a` naranja/terracota sobre Tinta/Papel) para quitarle cualquier aire genérico/"vibecodeado".
- [ ] Probar paletas alternativas más limpias, con personalidad propia y sin esos tonos naranjas.
- [ ] Mantener la coherencia con las reglas de `AGENTS.md` (tarjetas con borde uniforme, separación clara entre información objetiva del libro y contenido personal).

## 9. Enfoque Mobile First y camino a App Store / Play Store
- [ ] Auditar y rediseñar las vistas clave con mentalidad **mobile first** (navegación inferior ergonómica, tarjetas táctiles, diálogos tipo *bottom sheet*, menos densidad en pantallas pequeñas).
- [ ] Pulir la experiencia PWA existente (`manifest.json`, `sw.js`, iconos, splash, gestos).
- [ ] Evaluar el empaquetado nativo para **Google Play Store y Apple App Store** (ej.: Capacitor / TWA / cliente nativo ligero conectado a la API) y definir arquitectura de backend multiusuario/auth pensada para móvil.

---

## Notas de priorización sugerida

| Prioridad | Puntos | Motivo |
| :--- | :--- | :--- |
| **Quick wins de alto impacto** | **1** (Guía Goodreads) + **2** (Intro divertida) | Reducen fricción desde el minuto cero para usuarios nuevos. |
| **Base visual y UX** | **8** (Cambio visual) + **7** (Recomendaciones) + **9** (Mobile first) | Conviene definir la nueva paleta y el diseño mobile first antes de construir pantallas grandes nuevas. |
| **Identidad y escala** | **5** (Nombre) + **6** (Inglés) | El nombre impacta branding/tiendas; preparar i18n pronto evita retrabajo en features nuevas. |
| **Features estrella** | **4** (Wrapped + Avatares) + **3** (Tier List) | Los grandes diferenciadores de la app y el mayor potencial viral/compartible. |
