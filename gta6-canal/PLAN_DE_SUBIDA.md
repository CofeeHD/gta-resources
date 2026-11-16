# Plan de subida — jueves 19 de noviembre de 2026 (día de lanzamiento de GTA 6)

Cada carpeta de `salida/` trae todo lo necesario para un video:

| Archivo | Para qué |
|---|---|
| `NN-slug.mp4` | Video final 1920×1080, 30 fps, audio normalizado a -14 LUFS (estándar de YouTube) |
| `miniatura.png` | Miniatura 1280×720 |
| `SUBIR.txt` | Título, descripción (con capítulos) y etiquetas listos para copiar y pegar |
| `subtitulos.srt` | Subtítulos en español (súbelos en "Subtítulos" → mejoran el SEO) |
| `metadata.json` | Lo mismo que `SUBIR.txt`, en formato máquina |

## Orden y horario recomendado

Sube **los 19 el jueves** como *programados*, pero no los publiques todos a la vez: YouTube reparte peor
las impresiones si un canal nuevo publica 19 videos en una hora. Propuesta (hora local de tu audiencia):

| Cuándo | Videos | Por qué |
|---|---|---|
| **Jueves 19, al lanzamiento** | 01 Ya disponible · 02 Cuánto pesa · 03 ¿Tiene online? · 04 ¿Está en PC? · 14 Checklist | Lo que la gente busca en las primeras horas |
| **Jueves 19, tarde** | 05 Standard vs Ultimate · 06 Bono de reserva · 16 Estafas · 19 15 dudas | El bono caduca el 19-20 nov: el 06 **tiene que salir el jueves** |
| **Viernes 20** | 07 Jason y Lucía · 09 Mapa · 12 10 consejos · 15 Spoilers | Gente ya jugando |
| **Sábado 21** | 08 Personajes · 10 Leonida = Florida · 13 Ajustes | |
| **Domingo 22** | 11 Vice City 2002 vs 2026 · 17 Historia de la saga · 18 Cronología | Contenido "evergreen" para el fin de semana |

> Si el video 06 (bono de reserva) se publica después del 20 de noviembre, quítalo o márcalo como oculto: su información caduca.

## Al subir cada video (5 minutos por video)

1. Arrastra el `.mp4`. Copia **título**, **descripción** y **etiquetas** de `SUBIR.txt`.
2. Miniatura: `miniatura.png`.
3. Público: "No, no es contenido para niños".
4. **Contenido alterado o sintético**: la voz es sintética, pero no representa a personas reales ni hechos falsos, así que normalmente basta con "No". Si prefieres ir sobre seguro, márcalo como "Sí".
5. Subtítulos → Subir archivo → `subtitulos.srt` (con tiempos).
6. Pantalla final: añade "Suscribirse" + "Video sugerido" en los últimos 10 segundos (el video ya deja ese hueco con el bloque de cierre).
7. Lista de reproducción: crea **"GTA 6 — Guía de lanzamiento"** y mete los 19.
8. Comentario fijado: "¿Qué video quieres mañana? 👇" (los comentarios empujan el algoritmo).

## Antes de publicar: revisa 2 cosas (el juego aún no ha salido cuando se hicieron)

Los guiones se escribieron el 16/11/2026 con datos oficiales. Si Rockstar anuncia algo de última hora, revisa:

- **Online** (videos 01, 03, 16, 19): si Rockstar anuncia fecha del online, cambia la frase en `engine/episodes.py` y vuelve a generar ese video.
- **Precio en tu país**: los videos dan el precio en dólares y avisan de que varía por país.

Regenerar un video tras editar su guion tarda ~1,5 minutos:

```bash
python3 engine/render.py 03
```

## Avisos honestos sobre el canal

- **Son videos de gráficos animados, no de gameplay.** No incluyen imágenes del juego (derechos de Rockstar y no existían cuando se hicieron). Cuando juegues, grabar tu propio gameplay y usarlo de fondo multiplicará la retención.
- **Monetización**: YouTube puede considerar "contenido repetitivo" un canal solo con videos generados con la misma plantilla y voz sintética. Para entrar en el Programa de Partners, mezcla estos videos con contenido propio (gameplay comentado con tu voz, reacciones, directos).
- El nombre del canal en los videos es **ZONA SEIS** (provisional). Para cambiarlo en los 19: `CHANNEL="TU NOMBRE" python3 engine/render.py`.
