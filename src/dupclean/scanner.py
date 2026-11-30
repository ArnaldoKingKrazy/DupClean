"""Escaneo recursivo de carpetas."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import SKIP_DIR_NAMES, extensions_for_mode, human_size, media_mode


@dataclass
class MediaFile:
    path: Path
    size: int
    mtime: float
    mode: str
    root: Path
    digest: str | None = None

    @property
    def relative(self) -> str:
        try:
            return str(self.path.relative_to(self.root))
        except ValueError:
            return str(self.path)

    @property
    def size_text(self) -> str:
        return human_size(self.size)


def scan_folder(root: Path, mode: str) -> list[MediaFile]:
    """Devuelve todos los archivos del tipo indicado bajo *root*, de forma recursiva."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"No es una carpeta: {root}")

    allowed = extensions_for_mode(mode)
    found: list[MediaFile] = []

    def walk(directory: Path) -> None:
        try:
            entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
        except (OSError, PermissionError):
            return
        for entry in entries:
            if entry.name in SKIP_DIR_NAMES:
                continue
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    walk(entry)
                elif entry.is_file() and entry.suffix.lower() in allowed:
                    detected = media_mode(entry)
                    if detected is None:
                        continue
                    stat = entry.stat()
                    found.append(
                        MediaFile(
                            path=entry,
                            size=stat.st_size,
                            mtime=stat.st_mtime,
                            mode=detected,
                            root=root,
                        )
                    )
            except (OSError, PermissionError):
                continue

    walk(root)
    return found
