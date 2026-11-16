# Canal GTA 6 — 19 videos listos para subir

- **`salida/`** → los 19 videos terminados (MP4 + miniatura + subtítulos + texto para YouTube).
- **`PLAN_DE_SUBIDA.md`** → orden, horarios y pasos para subirlos el jueves 19/11.
- **`GUIONES.md`** → todos los guiones (lo que se dice y lo que se ve).
- **`FUENTES.md`** → de dónde sale cada dato.
- **`engine/`** → el generador (voz, música, animación, montaje).

## Regenerar

```bash
pip install kokoro-onnx soundfile scipy pillow numpy   # + ffmpeg
# modelo de voz (una vez):
mkdir -p /opt/tts && cd /opt/tts
curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
cd -
python3 engine/render.py            # los 19
python3 engine/render.py 03 06      # solo algunos
CHANNEL="MI CANAL" VOICE=em_santa python3 engine/render.py   # otro nombre / otra voz
python3 engine/guiones.py           # actualiza GUIONES.md
```
