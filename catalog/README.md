# Catálogo de BookDive

El archivo [books.json.gz](books.json.gz) incluye **28.487 obras**. De ellas, 17.794 tienen una edición identificada en castellano. La búsqueda y las recomendaciones funcionan sin claves de API. Solo la visualización de portadas remotas requiere conexión. Si falta una imagen se muestra una cubierta tipográfica.

## Procedencia y licencia

La base de datos derivada se distribuye bajo [Creative Commons Atribución-CompartirIgual 4.0 Internacional](https://creativecommons.org/licenses/by-sa/4.0/deed.es). Se conserva el [aviso de licencia de Goodbooks](LICENSE). Las imágenes enlazadas pertenecen a sus titulares y no forman parte del archivo.

| Fuente | Atribución y términos | Uso en Librotheca |
| --- | --- | --- |
| [Goodbooks-10k](https://github.com/zygmuntz/goodbooks-10k) | Zygmunt Zając, [CC BY-SA 4.0](https://github.com/zygmuntz/goodbooks-10k/blob/master/LICENSE) | Metadatos de Goodreads, etiquetas, medias de valoración y afinidades agregadas a partir de unos seis millones de puntuaciones. |
| [Wikidata](https://www.wikidata.org/wiki/Property:P8383) | Colaboradores de Wikidata, [CC0](https://www.wikidata.org/wiki/Wikidata:Licensing) | Títulos en español, variantes de título y obras publicadas desde 2015. |
| [Catálogo bibliográfico de la Red de Lectura Pública de Euskadi](https://datos.gob.es/es/catalogo/a16003011-catalogo-bibliografico-de-la-red-de-lectura-publica-de-euskadi) | Gobierno Vasco, Open Data Euskadi, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.es), corte del 11 de diciembre de 2026 | ISBN, título, autor, materias, series, idioma, páginas y año de la edición. |
| [Títulos prestados en servicios de lectura pública de la Comunidad de Madrid](https://datos.gob.es/es/catalogo/a13002908-titulos-prestados-en-servicios-de-lectura-publica-de-la-comunidad-de-madrid) | Comunidad de Madrid, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.es), corte del 5 de octubre de 2026 | Suma de préstamos de libros por ISBN, sin datos de lectores ni de sucursales. |

Los recuentos y medias corresponden a los archivos descargados. El catálogo no se actualiza en tiempo real. La selección refleja tanto el sesgo hacia los éxitos anglófonos de Goodbooks como las existencias y la demanda de las bibliotecas participantes.

## Cómo se prepara

1. El constructor normaliza identificadores, agrupa reediciones y conserva los títulos alternativos para reconocer traducciones. Los registros con ISBN de otra edición permiten buscar la misma obra. Se distinguen la fecha de publicación original y la fecha de una edición.
2. La matriz de Goodreads utiliza puntuaciones de cuatro o cinco estrellas. Se pondera la actividad de cada lector y se calcula la similitud del coseno con regularización. Se guardan hasta 28 obras afines por título y se limita la repetición de autores. Se descartan los identificadores de usuarios, las valoraciones individuales y el texto libre.
3. Los préstamos se agregan por ISBN válido, con un mínimo de diez. El cruce con los registros MARC selecciona monografías en castellano. La clasificación usa encabezamientos de materia y la Clasificación Decimal Universal. Los préstamos indican interés y se mantienen separados de las valoraciones.
4. Las etiquetas se traducen a la taxonomía del proyecto y se calcula un perfil heurístico por obra. El perfil personal de cada cuenta se calcula por separado al pedir recomendaciones. Este catálogo no incluye la biblioteca, las notas ni las reseñas de las cuentas de Librotheca.

## Regeneración opcional

Para servir el catálogo incluido basta con la biblioteca estándar de Python. Para reconstruirlo se necesitan NumPy y SciPy. Desde la raíz del proyecto, en un entorno virtual, descarga los datos públicos a una carpeta de trabajo fuera del repositorio.

```bash
python3 -m pip install numpy scipy
raw="$(mktemp -d)"
for file in books.csv book_tags.csv tags.csv ratings.csv books_xml.zip; do
  curl -fLsS "https://raw.githubusercontent.com/zygmuntz/goodbooks-10k/master/$file" -o "$raw/$file"
done
for query in translation recent works; do
  curl --compressed -fLsSG -A 'Librotheca/1.0 (book catalog metadata import)' \
    --data-urlencode "query@catalog/$query.rq" --data 'format=json' \
    https://query.wikidata.org/sparql -o "$raw/$query.json"
done
curl -fLsS 'https://opendata.euskadi.eus/contenidos/ds_recursos_linguisticos/catalogo_bibliotecas_activo/opendata/absysnet_Aq.gz' -o "$raw/absysnet_Aq.gz"
curl -fLsS 'https://datos.comunidad.madrid/dataset/179051be-6b4f-4bf0-a0ed-7a9fdbcc39b5/resource/04d33a85-ef28-4d7c-b4ed-90d8e585111e/download/titulos_prestados_servicios_lectura_publica.zip' -o "$raw/madrid.zip"
python3 pipeline/build_seed_catalog.py "$raw" --out "$raw/books.json.gz"
```

El resultado se escribe en la carpeta temporal para poder revisarlo antes de sustituir el archivo distribuido. Las fuentes pueden variar entre ejecuciones. Conserva una copia de las entradas si necesitas repetir el mismo corte. Las consultas de Wikidata se guardan en [translation.rq](translation.rq), [recent.rq](recent.rq) y [works.rq](works.rq). La entrada de Wikidata se limita al año de corte del catálogo. Revisa ese límite en [build_seed_catalog.py](../pipeline/build_seed_catalog.py) y las clasificaciones en [spanish_catalog.py](../pipeline/spanish_catalog.py) al actualizarlo.
