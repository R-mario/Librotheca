# Librotheca

Biblioteca personal para explorar lecturas, elegir el próximo libro y recordar el año. Cada cuenta tiene su propia biblioteca. Los archivos originales de Goodreads y de los lectores electrónicos se mantienen intactos.

## Primer acceso

1. Ejecuta `python3 app/server.py` desde la raíz del proyecto. En Windows puedes usar `abrir_biblioteca.bat`. Usa Python 3.11 o posterior con SQLite y FTS5. Para leer copias de Kobo, SQLite debe permitir `deserialize`.
2. Abre [Librotheca en el servidor local](http://127.0.0.1:8765). Si aún no hay usuarios ni contraseñas configuradas, crea la cuenta principal. Elige un usuario de 3 a 32 caracteres y una contraseña de al menos 8. **Esta cuenta conserva la biblioteca que ya exista**. También puedes crearla desde la terminal con `python3 app/server.py --create-admin`.
3. En **⋯ → Usuarios e invitaciones**, crea una invitación. El enlace se puede usar una vez y caduca a los siete días. El destinatario elige su propia contraseña y empieza con una biblioteca vacía. Si has abierto la web desde localhost, sustituye ese origen por la dirección de tu servidor accesible al destinatario, o comparte el código para que lo introduzca en **Tengo una invitación**.
4. Cada lector puede modificar su nombre y contraseña en **⋯ → Mi cuenta**. Cambiar la contraseña invalida las sesiones anteriores. Cerrar sesión solo desconecta ese navegador.

El alta libre se activa con `"open_registration": true` en `config/secrets.json` o `BIBLIOTECA_OPEN_REGISTRATION=1`. Requiere que ya exista una cuenta administradora. Por defecto, las bibliotecas son privadas y las altas requieren invitación. El administrador puede crear o desactivar cuentas. La interfaz de administración no le da acceso al contenido de bibliotecas privadas. Quien tenga acceso a los archivos del servidor sí puede leer las bases de datos.

En caso de olvido, quien tenga acceso a la consola del servidor puede ejecutar `python3 app/server.py --reset-password USUARIO`. El comando pide la nueva contraseña dos veces y cierra las sesiones de esa cuenta. La administración web no permite cambiar contraseñas ni publicar la biblioteca de otra persona.

## Importar desde Goodreads

Descarga el CSV desde [Export Library en Goodreads](https://www.goodreads.com/review/import). En una biblioteca vacía pulsa **Importar de Goodreads**. Para actualizarla en otro momento usa **⋯ → Importar lecturas**.

- Revisa el recuento antes de confirmar. Las reseñas son opcionales y las notas privadas están desmarcadas inicialmente. La aplicación procesa el archivo en el servidor y no guarda el fichero original. El límite del formulario para el CSV es de 24 MB.
- Una nueva importación actualiza los libros que reconoce por identificador y conserva los campos editados manualmente. Desmarcar las reseñas o las notas impide importar esos campos y conserva el texto que ya estuviera guardado. Los libros ausentes en el nuevo CSV se mantienen.
- Si la cuenta principal también se actualiza desde una carpeta local, reconstruir la biblioteca con el mismo CSV conserva las novedades importadas en la web. Al cambiar el nombre del archivo local, la sincronización vuelve a tomar ese archivo como referencia de Goodreads.
- Las lecturas sin fecha de fin aparecen en tu biblioteca. En **Tu año** puedes abrirlas para completar la fecha. Hasta entonces se excluyen del resumen anual.

### Anotaciones y diario opcionales

Después de añadir algún libro, abre **⋯ → Importar lecturas → Importar anotaciones y diario**. Elige el origen y revisa la vista previa. El límite es de 48 MB por archivo. El selector de libro sirve para archivos de un solo título. Para varios, usa la detección automática. Las entradas ambiguas se omiten y se indican en la vista previa.

| Origen | Archivo |
| --- | --- |
| Google Play Libros | Documento de notas de Google Docs descargado como página web, HTML o ZIP |
| Kobo | Una copia cerrada de `KoboReader.sqlite` o un ZIP que la contenga. Se leen las anotaciones, sin importar la cuenta del dispositivo |
| Kindle | `My Clippings.txt` o `Mis recortes.txt` |
| Otros lectores | CSV con `título,autor,cita,nota,página,fecha`. Al elegir un libro basta una columna `cita` o `nota` |
| Diario de Goodreads | `notes.json`, `notes.zip` o el ZIP de datos personales que lo contiene |

Las citas, el diario, los controles de fuente y las estadísticas específicas se muestran según los datos disponibles. La ficha distingue la sinopsis y las valoraciones de la comunidad de tu reseña, diario, anotaciones y notas privadas.

### Sincronizar Kobo o Kindle por USB

Con el lector conectado y desbloqueado, abre el menú **⋯** de la barra superior y pulsa **Sincronizar Kobo o Kindle**. Librotheca busca el dispositivo en los puntos de montaje habituales, trabaja sobre una copia temporal y no modifica el lector.

- **Kobo:** importa los subrayados y notas de `KoboReader.sqlite` (incluidos los cambios pendientes en WAL) y sincroniza el porcentaje leído, el tiempo de lectura y las fechas. Si el libro figura como terminado, lo pasa a **Leídos** y completa la fecha de fin, salvo que hayas editado esos campos a mano o que la lectura sea anterior al último export de Goodreads. Cada avance queda en el diario y se conserva al reconstruir la biblioteca.
- **Kindle:** importa las citas y notas de `My Clippings.txt` o `Mis recortes.txt`. El archivo de recortes no guarda el porcentaje de lectura.
- La sincronización omite los libros que no reconozca y no duplica anotaciones ya importadas. Añade primero tus libros a la biblioteca para que las citas puedan asociarse.

En Linux se buscan `/media`, `/run/media`, `/mnt`, `/Volumes` y los montajes MTP de `gvfs`. En Windows se buscan las unidades extraíbles; los Kindle que solo exponen MTP pueden no aparecer como unidad. Si el lector se monta en otra ruta, define `BIBLIOTECA_DEVICE_ROOTS` con las rutas que quieras buscar (separadas por `:` en Linux/macOS o `;` en Windows).

## Descubrir con BookDive

**Mis pendientes** ordena los libros de tu lista por leer. **Catálogo general** busca fuera de tus estanterías. Sin pendientes se abre directamente el catálogo general. Puedes buscar por autor o título, acotar por idioma, extensión o temática, explorar libros parecidos y añadir una sugerencia a tus pendientes.

BookDive combina valoraciones, favoritos, autores, temas, continuaciones y afinidad entre lectores. Funciona sin citas, sin cuenta de Hardcover y sin modelos externos. El [catálogo incluido y sus fuentes](catalog/README.md) contiene 28.487 obras. Las portadas externas se solicitan al proveedor de la imagen al mostrarlas. Si una portada no responde, Librotheca muestra el título y el autor en una cubierta tipográfica.

Las instalaciones con un índice adicional en `data/bookdive_index.db` pueden seguir utilizándolo. Definir explícitamente `BIBLIOTECA_BOOKDIVE_DB` selecciona ese índice en lugar del catálogo incluido para las recomendaciones. Usa únicamente índices cuyos metadatos puedan compartirse con todas las cuentas.

## Tu año y Wrapped

Selecciona un año para consultar los libros terminados, las páginas conocidas, las puntuaciones, los autores y las lecturas por mes. Las portadas llevan a las fichas. Si hay varias reseñas, puedes elegir cuál aparece en Wrapped.

**Ver Wrapped** reproduce una secuencia de páginas que puedes pausar o recorrer con las flechas, el teclado o gestos en el móvil. **Compartir** permite exportar en el navegador una imagen vertical PNG de 1080 × 1920 o el vídeo completo animado de Wrapped (MP4 o WebM según el navegador). Desde el resumen se comparte la lámina general o el vídeo del año. Desde Wrapped se comparte la página visible o el vídeo completo, que puede incluir una reseña si la eliges. Las notas privadas se excluyen.

En dispositivos compatibles con [Web Share](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/share), usa HTTPS o localhost y selecciona Instagram o X en el menú del sistema. La disponibilidad de cada aplicación depende del dispositivo. Sin soporte para compartir archivos, Instagram descarga la imagen o el vídeo y X abre el borrador de texto para adjuntarlo. Librotheca no publica automáticamente.

## Servidor permanente en Ubuntu

Con el repositorio en `~/Librotheca`, ejecuta `./deploy/install.sh` como el usuario propietario. Necesitas systemd y permiso para activar `linger`. El instalador conserva la biblioteca, instala la unidad de usuario y la activa al arrancar la máquina incluso sin iniciar sesión. Si el proceso termina, systemd lo vuelve a iniciar tras cinco segundos. Una parada manual se respeta.

- Para acceder desde otro equipo autorizado puedes usar `ssh -N -L 8765:127.0.0.1:8765 usuario@servidor` y abrir [la dirección local](http://127.0.0.1:8765) mientras el túnel esté activo.
- Comprueba el servicio con `systemctl --user status librotheca` y los registros con `journalctl --user -u librotheca -n 50`. Tras actualizar el código, ejecuta `systemctl --user restart librotheca`.
- Para migrar la instalación, detén el servicio con `systemctl --user stop librotheca`. Con ambos servidores detenidos, guarda una copia de los datos actuales y restaura la carpeta `data/` completa. Recupera también `assets/covers/`, `vault/`, `cache/` y la configuración personal si los tenías. Arranca con `systemctl --user start librotheca`.

### Configuración y datos

- `config/` contiene la taxonomía y las plantillas. Copia [secrets.example.json](config/secrets.example.json) a `config/secrets.json` si necesitas configurar las integraciones opcionales. Mantén ese archivo fuera de Git.
- `data/users.db` guarda las cuentas, los hashes de contraseñas, las invitaciones y los datos de sesión. La biblioteca principal usa `data/library.db` y las secundarias usan `data/users/<id>/library.db`. Cada una tiene sus propios ajustes, favoritos y portadas locales.
- Para la biblioteca principal se conserva la sincronización con archivos locales, Kobo, Drive y Hardcover. Configura `lecturas_dir` con la ruta absoluta de la carpeta de origen y actualiza también el CSV de esa carpeta antes de reconstruir la biblioteca. El proceso de reconstrucción da prioridad al export de Goodreads de la carpeta cuando hay conflictos con una versión anterior.
- Si necesitas reconstruir los datos principales, haz una copia de seguridad, detén el servicio y ejecuta `python3 pipeline/run_all.py --skip-drive --skip-enrich --no-covers` o el flujo completo de `actualizar_biblioteca.bat`. Las ediciones web de la cuenta principal se reconcilian desde `data/manual_edits.json`. Las bibliotecas secundarias quedan fuera de ese proceso. Puedes abrir `vault/` en Obsidian.

### Acceso remoto

Configura primero la cuenta principal desde el servidor local o por SSH. Para el acceso remoto usa HTTPS, por ejemplo con Tailscale Serve en tu red privada. Detrás de un proxy inverso, conserva la cabecera `Host` del navegador y envía el protocolo HTTPS al servidor. El alta inicial sin contraseña previa se bloquea desde un host remoto o con cabeceras de reenvío.

Se mantienen los modos anteriores por compatibilidad. Con `--read-only` se bloquean escrituras y sincronizaciones y se ocultan las notas privadas. Una instalación sin cuentas en ese modo expone la biblioteca en lectura si no hay contraseña de visitante. Para generar hashes de las contraseñas compartidas usa `python3 app/server.py --hash-password`. En una instalación sin cuentas, `admin_password_hash` permite lectura a visitantes y habilita la edición al iniciar sesión. Con `viewer_password_hash` también se exige contraseña para leer. Una contraseña compartida configurada sigue dando acceso a la biblioteca principal cuando se crean cuentas. Retírala si deseas acceso exclusivo por cuenta.

### Verificación

Las pruebas HTTP escriben en carpetas temporales. La verificación de integración necesita una biblioteca principal con datos y consulta una copia de SQLite.

```bash
python3 -m unittest discover -s tests -v
python3 tests/verify_security.py
python3 tests/verify_app.py
```

Para comprobar la interfaz con Chromium, instala Playwright en un entorno de desarrollo y ejecuta el recorrido opcional. Usa dos cuentas temporales, bloquea las peticiones externas y simula el menú de compartir del móvil. Si ya tienes un Chromium compatible, puedes indicar su ruta en `TEST_CHROMIUM` y omitir la descarga del navegador.

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
python3 tests/verify_ui.py
```

## Descarga bajo demanda de EPUBs con Z-Library (Contexto de citas)

En la cuenta principal, cuando pulses **Contexto** en una cita de un libro que no tenga EPUB/KEPUB local, puedes buscar ediciones EPUB en Z-Library y descargar una **previa confirmación explícita** (mostrando tu cuota diaria restante). Los EPUBs descargados se guardan en `cache/ebooks/` por defecto (manteniendo `Lecturas/` en modo solo lectura) y el catálogo de contexto se refresca al instante.

Configura en `config/secrets.json` (ver plantilla en `config/secrets.example.json`):
- **Opción recomendada (cookies de sesión, evita bloqueos de login/captcha):**
  - `"zlibrary_domain"`: tu dominio activo/personal de Z-Library (ej. `"https://z-lib.gd"`).
  - `"zlibrary_remix_userid"` y `"zlibrary_remix_userkey"`: valores de esas dos cookies tras iniciar sesión en tu navegador (DevTools → Application → Cookies).
- **Opción alternativa (usuario y contraseña):** `"zlibrary_email"` y `"zlibrary_password"` (la sesión se cachea en `cache/zlibrary_session.json`).
- **Carpeta de descarga opcional:** `"zlibrary_download_dir"` (vacío = `cache/ebooks/`).
