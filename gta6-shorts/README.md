# GTA 6 Shorts: sistema automatizado de videos

Pipeline en Python que **investiga, escribe, narra, edita y exporta** YouTube Shorts sobre
Grand Theft Auto VI en español latino. Formato: 1080×1920 (9:16), 30 o 60 fps, MP4 (H.264 + AAC) y de 30 a 60 segundos.

```
 RSS + búsqueda web ──► Dossier verificado ──► Guion JSON ──► Voz IA ──► Render ffmpeg ──► MP4 + metadatos
 (Claude, fuentes        (OFICIAL / RUMOR /      (gancho ≤3 s,   (es-MX     (cámara, textos,      (título, descripción
  oficiales primero)      FILTRACIÓN / TEORÍA)    CTA final)      masculina)  subtítulos, SFX,      con fuentes, hashtags,
                                                                              música con ducking)   estado de revisión)
```

## Qué hace cada módulo

| Módulo | Función |
|---|---|
| `research.py` | Junta titulares RSS (Google News ES/EN) como pistas. Claude investiga con búsqueda web, prioriza Rockstar Games y Take-Two y luego medios reconocidos. Clasifica cada dato como **OFICIAL**, **RUMOR**, **FILTRACIÓN** o **TEORÍA**, siempre con su URL y fecha. |
| `scriptwriter.py` | Convierte el dossier en un guion con **salida estructurada** (esquema JSON): gancho de 3 s o menos, de 6 a 10 escenas, etiqueta de veracidad por escena, texto en pantalla, movimiento de cámara, SFX, fuentes, hashtags y descripción. Solo usa hechos del dossier. Valida que los rumores y las teorías se digan como tales. |
| `history.py` | Guarda los temas publicados (`data/history.json`) y rechaza los repetidos o casi idénticos. |
| `tts.py` | Narración con voz masculina neural latina (`es-MX-JorgeNeural` por defecto, gratis vía edge-tts) o ElevenLabs. Obtiene los **tiempos por palabra** para sincronizar los subtítulos. Si la narración pasa de 60 s, la acelera hasta un 15 % sin cambiar el tono. |
| `subtitles.py` | Subtítulos dinámicos ASS: bloques de 3 palabras, la palabra activa en amarillo con efecto "pop" y las palabras clave en rosa neón. |
| `assets.py` | Biblioteca de imágenes y clips **con licencia declarada** (manifiesto). Opcionalmente usa b-roll genérico de Pexels. Si no hay material, genera un **fondo original** estilo Vice City (atardecer, sol con franjas, cuadrícula y palmeras). También crea las tarjetas de texto animadas con la etiqueta de veracidad. |
| `audio.py` | **Música synthwave y SFX originales** (whoosh, impact, riser, glitch) generados por código, sin derechos de terceros. |
| `render.py` | ffmpeg: cada escena se divide en **2-3 tomas con cortes rápidos** ("punch-in" + destello), zoom y paneo con *easing*, temblor de cámara, **presentador animado** que entra con rebote y "respira", grano de película, glitch RGB, textos que entran deslizándose, transiciones (slide, fadewhite, pixelize, zoomin…), barra de progreso, ducking de la música bajo la voz y normalización a -14 LUFS. |
| `pipeline.py` | Orquesta todo y escribe `video.mp4`, `metadata.json`, `description.txt` y `script.json`. |

## Instalación

```bash
cd gta6-shorts
pip install -r requirements.txt        # también necesitas ffmpeg ≥ 5 (con libass)
ant auth login                         # o bien: export ANTHROPIC_API_KEY=...
# opcionales:
export PEXELS_API_KEY=...              # b-roll genérico con licencia Pexels
export ELEVENLABS_API_KEY=...          # si usas tts.provider: elevenlabs
```

## Uso

```bash
python -m gta6shorts auto                          # investiga, escribe el guion y renderiza
python -m gta6shorts auto --category teorias       # fuerza una categoría (ver config.yaml)
python -m gta6shorts research                      # solo dossier + guion en output/drafts/ para revisarlos
python -m gta6shorts render output/drafts/x.json   # renderiza un guion revisado o editado
python -m gta6shorts demo                          # video de ejemplo con voz IA, 17 imágenes y presentador
python -m gta6shorts --tts offline demo            # prueba el render sin red (sin voz)
```

Cada video queda en `output/<fecha>-<tema>/`:

- `video.mp4`
- `metadata.json`: título, descripción, hashtags, etiquetas de veracidad, notas para el revisor y `review_status`
- `description.txt`: lista para pegar en YouTube

**Flujo recomendado:** `research`, luego revisas el guion y el dossier (2 minutos), luego `render`.
Con `safety.require_human_review: true` (valor por defecto), cada video sale marcado como `pendiente_de_revision`.

### Automatizar (cron)

```cron
# Un guion diario a las 10:17. Lo revisas y luego lo renderizas.
17 10 * * * cd /ruta/gta6-shorts && python -m gta6shorts research >> data/cron.log 2>&1
```

## Presentador animado y tomas múltiples

- Cada escena del guion trae `visual_queries` (2 o 3 tomas) y `host` (`point`, `surprised`, `thinking` o `none`).
- El presentador es un PNG transparente declarado en el manifiesto con las etiquetas `[host, <pose>]`.
  El demo trae uno original: un gamer con camisa tropical rosa, en tres poses. Alterna entre los lados izquierdo y derecho y entra con un sonido "pop".
- Para referirte a un archivo concreto usa `file:ruta/relativa.jpg` en `visual_queries`.

## Narración ya generada (ElevenLabs, Magnific, grabación propia…)

```bash
python -m gta6shorts render guion.json --voice narracion.mp3 --words tiempos.json
```

`tiempos.json` es una lista de objetos `{text, start, end}` por palabra. Las etiquetas de dirección como `[excited]` se ignoran.
El sistema corta el audio por escena en los silencios y sincroniza los subtítulos palabra por palabra.
Si no pasas `--words`, los tiempos se estiman.

## Reglas de contenido incluidas

- **No se inventan noticias.** El guion solo puede usar datos del dossier y cada dato lleva su URL.
- Cada escena muestra su etiqueta en pantalla: **OFICIAL** (verde), **RUMOR** (naranja), **FILTRACIÓN** (rojo), **TEORÍA** (morado).
  La narración debe decirlo en voz alta ("esto NO está confirmado…"). El validador avisa si falta.
- La descripción incluye las fuentes, una leyenda de qué es oficial y qué no, y el aviso de canal de fans no afiliado.
- `contains_synthetic_media: true` en los metadatos te recuerda que, al subir el video, debes declarar en YouTube que la voz es IA.

## Material visual y derechos

- El sistema **solo usa archivos declarados** en `assets/licensed/manifest.yaml` con una licencia de
  `assets.allowed_licenses` (propio, CC0, CC-BY, Pexels, Pixabay, comprado o con permiso escrito). Cualquier otra cosa se ignora y se registra un aviso.
- Los créditos CC-BY y Pexels se agregan solos a la descripción.
- Los tráileres, capturas y arte de Rockstar están protegidos por derechos de autor. Si decides usar
  material oficial, revisa tú las condiciones de Rockstar y decláralo en el manifiesto con la licencia `written-permission`
  solo si tienes ese permiso. El sistema no descarga ese material por su cuenta.
- La música y los efectos se generan por código, así que no hay Content ID ni marcas de agua de terceros.

## Estilo visual

El mensaje original se cortó en "Estilo visual:", así que el estilo por defecto es **"Vice City neón"**:
rosa `#FF2E88`, cian `#22E4FF`, naranja atardecer `#FFB020` y fondo morado oscuro. Puedes cambiar la paleta, la fuente,
el tamaño y la posición de los subtítulos, y los colores de las etiquetas en `config.yaml → style`. Para una tipografía más de
Shorts, pon una fuente OFL (p. ej. *Anton* o *Bebas Neue*) en `assets/fonts/` y define `style.font_file` y `style.subtitle_font`.

## Pendiente o fuera de alcance

- **Subida a YouTube:** no está incluida (requiere OAuth de tu canal). `metadata.json` ya tiene todo lo necesario para hacerla con la YouTube Data API.
- **60 fps:** cambia `video.fps: 60` (el render tarda más).
