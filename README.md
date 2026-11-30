# DupClean

Creado por Arnaldo Ruiz — Powered by OpenCode.

AppImage para detectar duplicados **por contenido**, no por nombre. Analiza una carpeta y todas sus subcarpetas, elige entre audio, imagen, vídeo o todos, mueve los duplicados a `DUPLICADOS/` y genera `informe_duplicados.md` con la ruta de procedencia para revisión manual.

## Uso

1. Ejecuta `DupClean-x86_64.AppImage` (o `python3 -m dupclean` desde `src/`).
2. En el menú **Modo de comparación** elige `Audio`, `Imagen`, `Vídeo` o `Todos`.
3. Selecciona la carpeta raíz y pulsa **Analizar**.
4. Revisa la tabla: la columna **Conservar** decide qué archivo se queda (solo puede haber uno por grupo).
5. Pulsa **Mover duplicados**. Se mueven **todos** los archivos de cada grupo a `<carpeta>/DUPLICADOS/original/` (los elegidos como originales) y `<carpeta>/DUPLICADOS/copia/` (las copias), **sueltos** dentro de cada una, sin subcarpetas ni rutas relativas. Si dos archivos tienen el mismo nombre se añade `_1`, `_2`, etc. Se crean además:
   - `<carpeta>/informe_duplicados.md` con grupos, procedencia, clase (original/copia), destino, tamaño, hash y similitud;
   - `<carpeta>/acciones.json` para poder **Deshacer** el último movimiento.

La app nunca borra archivos: solo los mueve, y el movimiento es reversible.

## Modo terminal

```bash
python3 -m dupclean --cli --folder /ruta/a/analizar --mode video
python3 -m dupclean --cli --folder /ruta/a/analizar --mode todos --apply
python3 -m dupclean --cli --folder /ruta/a/analizar --undo
```

## Cómo detecta duplicados

- **Exactos:** tamaño + SHA-256 (con caché SQLite para repetir análisis rápido).
- **Imágenes:** pHash de 64 bits; distancia Hamming ≤ 5.
- **Audio:** perfil espectral de 32 bandas sobre PCM generado por `ffmpeg`; similitud ≥ 0,95.
- **Vídeo:** 10 fotogramas muestreados + pHash; similitud ≥ 0,90 y duración ±5 %.

Los duplicados similares son heurísticos: pueden aparecer falsos positivos. Por eso el movimiento siempre pasa por una vista previa y el informe Markdown.

## Dependencias (versión ligera)

El AppImage está preparado para **tu equipo/distro actual** y usa:

- Python 3 con `numpy` y `Pillow`
- PyGObject + GTK 3 (`python3-gi`, `gir1.2-gtk-3.0`)
- `ffmpeg` y `ffprobe` en el `PATH`

Si quieres una versión totalmente autocontenida, habría que empaquetar también el intérprete, GTK y un `ffmpeg` estático dentro de `AppDir` (el AppImage pasaría a tener ~150–250 MB).

## Construir el AppImage

```bash
cd build
chmod +x build.sh
./build.sh
```

El script descarga `appimagetool` a `build/tools/` y genera `DupClean-x86_64.AppImage` en la raíz del proyecto. Si tu sistema no permite montar FUSE, el script ya usa `APPIMAGE_EXTRACT_AND_RUN=1`.

## Estructura

```
src/dupclean/
  analyzer.py   # unión de grupos exactos y similares
  config.py     #_extensiones, umbrales, nombres de salida
  hasher.py     # SHA-256 + caché
  main.py       # CLI y arranque
  mover.py      # movimiento, diario y deshacer
  report.py     # informe Markdown
  scanner.py    # escaneo recursivo
  similarity.py # pHash / huellas de audio y vídeo
  ui.py         # interfaz GTK 3
build/build.sh  # empaquetado AppImage
```
