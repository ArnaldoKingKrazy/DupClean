#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APPDIR="$ROOT/build/AppDir"
TOOLS="$ROOT/build/tools"
OUT="$ROOT/DupClean-x86_64.AppImage"
TOOL_URL="https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage"

echo "==> Preparando AppDir"
rm -rf "$APPDIR"
mkdir -p \
  "$APPDIR/usr/share/dupclean" \
  "$APPDIR/usr/bin" \
  "$APPDIR/usr/share/applications" \
  "$APPDIR/usr/share/icons/hicolor/256x256/apps"

cp -r "$ROOT/src/dupclean" "$APPDIR/usr/share/dupclean/"

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
export PYTHONPATH="$APPDIR/usr/share/dupclean${PYTHONPATH:+:$PYTHONPATH}"
exec "${PYTHON:-python3}" -m dupclean.main "$@"
EOF
chmod +x "$APPDIR/AppRun"

cat > "$APPDIR/usr/bin/dupclean" <<'EOF'
#!/bin/sh
exec "$APPDIR/AppRun" "$@"
EOF
chmod +x "$APPDIR/usr/bin/dupclean"

cat > "$APPDIR/usr/share/applications/dupclean.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=DupClean
GenericName=Detector de duplicados
Comment=Compara audio, imágenes y vídeos por contenido
Exec=dupclean
Icon=dupclean
Terminal=false
Categories=Utility;FileTools;GTK;
StartupNotify=true
EOF

python3 - "$APPDIR/usr/share/icons/hicolor/256x256/apps/dupclean.png" <<'PY'
import sys
from PIL import Image, ImageDraw

size = 256
image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((18, 18, 238, 238), radius=42, fill=(32, 116, 196, 255))
draw.rounded_rectangle((48, 48, 196, 196), radius=24, fill=(245, 249, 255, 255), outline=(18, 74, 130, 255), width=5)
draw.rounded_rectangle((74, 34, 222, 182), radius=24, fill=(245, 249, 255, 220), outline=(18, 74, 130, 255), width=5)
draw.line((104, 116, 126, 140, 170, 90), fill=(32, 160, 90, 255), width=14, joint="curve")
image.save(sys.argv[1])
PY

ln -sf usr/share/icons/hicolor/256x256/apps/dupclean.png "$APPDIR/dupclean.png"
ln -sf usr/share/applications/dupclean.desktop "$APPDIR/dupclean.desktop"

echo "==> Obteniendo appimagetool"
mkdir -p "$TOOLS"
if [[ ! -x "$TOOLS/appimagetool" ]]; then
  curl -fL --retry 3 -o "$TOOLS/appimagetool" "$TOOL_URL"
  chmod +x "$TOOLS/appimagetool"
fi

echo "==> Generando AppImage"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOLS/appimagetool" "$APPDIR" "$OUT"
chmod +x "$OUT"
echo "Listo: $OUT"
