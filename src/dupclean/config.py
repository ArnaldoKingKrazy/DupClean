"""Configuración central de DupClean."""

from pathlib import Path

APP_NAME = "DupClean"
APP_VERSION = "1.0.0"

MODES = {
    "audio": {
        "label": "Audio",
        "extensions": {
            ".aac", ".aif", ".aiff", ".ape", ".flac", ".m4a", ".mp3",
            ".oga", ".ogg", ".opus", ".wav", ".wma",
        },
    },
    "imagen": {
        "label": "Imagen",
        "extensions": {
            ".avif", ".bmp", ".gif", ".heic", ".jpeg", ".jpg", ".png",
            ".tif", ".tiff", ".webp",
        },
    },
    "video": {
        "label": "Vídeo",
        "extensions": {
            ".3gp", ".avi", ".flv", ".m4v", ".mkv", ".mov", ".mp4",
            ".mpeg", ".mpg", ".ogv", ".ts", ".webm", ".wmv",
        },
    },
}
MODE_ORDER = ("audio", "imagen", "video", "todos")

DUPLICATES_DIR = "DUPLICADOS"
ORIGINAL_DIR = "original"
COPIES_DIR = "copia"
REPORT_FILE = "informe_duplicados.md"
JOURNAL_FILE = "acciones.json"
CACHE_FILE = ".dupclean_cache.sqlite3"

# Imagen: distancia Hamming máxima sobre un hash perceptual de 64 bits.
IMAGE_HAMMING_MAX = 5
# Audio: similitud mínima (producto escalar de huellas normalizadas).
AUDIO_SIMILARITY_MIN = 0.95
# Vídeo: similitud mínima media entre fotogramas + tolerancia de duración.
VIDEO_SIMILARITY_MIN = 0.90
VIDEO_DURATION_TOLERANCE = 0.05

VIDEO_SAMPLE_FRAMES = 10
AUDIO_BANDS = 32
AUDIO_SAMPLE_RATE = 11025
FFMPEG_TIMEOUT = 600

SKIP_DIR_NAMES = {DUPLICATES_DIR, ".git", ".dupclean", "__pycache__"}


def extensions_for_mode(mode: str) -> set[str]:
    if mode == "todos":
        result: set[str] = set()
        for info in MODES.values():
            result |= info["extensions"]
        return result
    return set(MODES[mode]["extensions"])


def media_mode(path: Path) -> str | None:
    suffix = path.suffix.lower()
    for mode, info in MODES.items():
        if suffix in info["extensions"]:
            return mode
    return None


def human_size(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"
