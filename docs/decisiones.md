# Decisiones

Registro corto de lo decidido y por qué. Añade una entrada nueva arriba cada vez que se descarte o se fije algo importante.

## 2026-12 — Nivola · controles del paso 0.2
- **El botón principal es petróleo y hay uno por vista.** El acento es el único color de marca y gana fuerza si se usa poco. El botón neutro de alto contraste (papel sobre tinta) se queda como `.btn-contrast` para casos fuera del flujo de lectura.
- **El slider de progreso usa un pulgar de cinta**, como el marcapáginas del símbolo Bruma con cinta. Se descartaron la barra y el círculo por genéricos.
- **El botón ghost va sin borde:** junto al secundario ya se distinguen, y el borde fino recargaba las barras de herramientas.
- **El destructivo va en velo por defecto** y en rojo sólido solo en confirmaciones, para que el rojo no compita con el petróleo. En Tinta, el texto sobre rojo sólido es oscuro porque el blanco no llega a 4,5:1.
- **Las notas se eligen con medias estrellas en vez de un campo numérico.** Es más rápido y táctil, y el dato guardado (`decimal_rating`) no cambia.

## 2026-12 — Importar antes que exportar
La prioridad es traer datos de otras apps con mínima fricción (Goodreads hecho, StoryGraph en #17). Exportar a otras apps y la API personal se mantienen como extras opcionales de prioridad mínima: no interesa facilitar la salida, y cuesta lo mismo hacerlo más tarde.

## 2026-12 — Descartado tras el estudio de competencia
Goodreads, StoryGraph, Hardcover, Babelio, Fable, Literal, Oku, Bookly/Bookmory/Basmo y Readwise.

- **Giveaways, Masse Critique y Choice Awards:** exigen acuerdos con editoriales o una masa crítica que no tenemos, y desvían del enfoque personal.
- **Reseñas públicas masivas y valoraciones abiertas:** traen moderación y *review bombing*, el gran problema de Goodreads.
- **Resúmenes con IA que juzgan al lector:** Fable tuvo que retirarlos en 2025 por textos ofensivos. Si algún día se usan LLM, con plantillas controladas y nunca para etiquetar a la persona.
- **Insignias y rachas diarias agresivas:** chocan con el tono editorial y tranquilo de Tinta / Papel (alternativa: rachas semanales amables, issue #21).

## 2026-12 — Enfoque del producto
- La app **no compite** (en principio) con Goodreads ni Hardcover: se centra en un Wrapped de verdad, importación con mínima fricción, estadísticas potentes y recomendador. Registrar lecturas aquí es un extra.
- Las instancias son de familia y amigos por invitación: apostar por lo íntimo, no por lo público.
- Descartado el nombre «Libros» por demasiado genérico.
