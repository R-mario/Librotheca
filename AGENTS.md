# Instrucciones del proyecto — Librotheca

## Reglas de diseño UI

- **Nunca añadir barras o bordes de acento en el lateral izquierdo de las tarjetas** (`border-left` grueso o de color, pseudo-elementos `::before` como franja vertical en tarjetas, etc.). Todas las tarjetas deben mantener un borde uniforme en los cuatro lados (`border: 1px solid var(--border)`).
- Respetar el sistema visual editorial **Tinta / Papel** existente en `app/static/styles.css` (tipografía `Newsreader` + `Inter` + `IBM Plex Mono`, neutros tranquilos, un único acento `--accent` usado con moderación).
- En la ficha de cada libro, mantener separada claramente la información objetiva del libro (**Sobre el libro**: sinopsis, comunidad) del contenido personal (**Mi lectura**: resumen personal, **Reseña**, **Diario**, **Anotaciones**, **Notas privadas**).
