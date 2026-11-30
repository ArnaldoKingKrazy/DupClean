"""Huellas perceptuales para imagen, audio y vídeo.

No depende de OpenCV: usa Pillow, numpy y los binarios ffmpeg/ffprobe.
"""

from __future__ import annotations

import json
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageFile

from .config import (
    AUDIO_BANDS,
    AUDIO_SAMPLE_RATE,
    FFMPEG_TIMEOUT,
    VIDEO_SAMPLE_FRAMES,
)

ImageFile.LOAD_TRUNCATED_IMAGES = True
Image.MAX_IMAGE_PIXELS = 300_000_000

HASH_SIZE = 8
DOWNSCALE = 32


@lru_cache(maxsize=1)
def _dct_matrix(n: int) -> np.ndarray:
    rows = np.arange(n, dtype=np.float64)[:, None]
    cols = np.arange(n, dtype=np.float64)[None, :]
    return np.cos(np.pi * rows * (2.0 * cols + 1.0) / (2.0 * n))


def _pHash_from_array(pixels: np.ndarray) -> int:
    """pHash de 64 bits a partir de una imagen en escala de grises."""
    matrix = _dct_matrix(DOWNSCALE)
    dct = matrix @ pixels.astype(np.float64) @ matrix.T
    low = dct[:HASH_SIZE, :HASH_SIZE]
    cutoff = np.median(low[1:, :])
    bits = (low > cutoff).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def image_hash(path: Path | str) -> int:
    with Image.open(path) as image:
        image.draft("L", (DOWNSCALE, DOWNSCALE))
        gray = image.convert("L").resize(
            (DOWNSCALE, DOWNSCALE), Image.Resampling.LANCZOS
        )
        return _pHash_from_array(np.asarray(gray, dtype=np.float64))


def hamming_distance(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def _run_ffmpeg(args: list[str]) -> bytes:
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=FFMPEG_TIMEOUT,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip()[:300])
    return result.stdout


def probe_duration(path: Path | str) -> float | None:
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "json", str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=False,
        )
        data = json.loads(result.stdout.decode("utf-8", "replace") or "{}")
        return float(data.get("format", {}).get("duration", 0)) or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def audio_fingerprint(path: Path | str) -> np.ndarray:
    """Vector normalizado con el perfil espectral medio del audio."""
    raw = _run_ffmpeg(
        [
            "-i", str(path), "-ac", "1", "-ar", str(AUDIO_SAMPLE_RATE),
            "-f", "f32le", "-",
        ]
    )
    samples = np.frombuffer(raw, dtype="<f4").astype(np.float32)
    window = 2048
    hop = 1024
    if samples.size < window:
        samples = np.pad(samples, (0, window - samples.size))
    frames = np.lib.stride_tricks.sliding_window_view(samples, window)[::hop]
    spectrum = np.abs(
        np.fft.rfft(frames * np.hanning(window), axis=1)
    ).astype(np.float32)

    bins = spectrum.shape[1]
    edges = np.unique(
        np.round(np.geomspace(1, max(2, bins - 1), AUDIO_BANDS + 1)).astype(int)
    )
    bands = []
    for index in range(min(AUDIO_BANDS, len(edges) - 1)):
        start = edges[index]
        end = max(start + 1, edges[index + 1])
        bands.append(spectrum[:, start:end].mean(axis=1))
    if not bands:
        return np.zeros(AUDIO_BANDS, dtype=np.float32)
    gram = np.stack(bands, axis=1)
    profile = np.log1p(10.0 * gram).mean(axis=0)
    centered = profile - profile.mean()
    norm = float(np.linalg.norm(centered))
    return (centered / norm).astype(np.float32) if norm else np.zeros_like(centered)


def cosine_similarity(left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape:
        return 0.0
    return float(np.dot(left, right))


def video_frame_hashes(path: Path | str, duration: float | None) -> list[int]:
    """Muestra N fotogramas repartidos por el vídeo y devuelve su pHash."""
    frames = VIDEO_SAMPLE_FRAMES
    if duration and duration > 0:
        interval = max(duration / frames, 0.05)
        vf = f"fps=1/{interval:.6f},scale={DOWNSCALE}:{DOWNSCALE},format=gray"
    else:
        vf = f"select='not(mod(n\\,{max(1, frames)}))',scale={DOWNSCALE}:{DOWNSCALE},format=gray"
    raw = _run_ffmpeg(["-i", str(path), "-vf", vf, "-f", "rawvideo", "-"])
    frame_bytes = DOWNSCALE * DOWNSCALE
    total = len(raw) // frame_bytes
    if total == 0:
        raise RuntimeError("ffmpeg no devolvió fotogramas")
    selected = np.linspace(0, total - 1, frames).astype(int)
    hashes = []
    for index in selected:
        chunk = raw[index * frame_bytes : (index + 1) * frame_bytes]
        pixels = np.frombuffer(chunk, dtype=np.uint8).reshape(
            DOWNSCALE, DOWNSCALE
        )
        hashes.append(_pHash_from_array(pixels))
    return hashes


def video_similarity(left: list[int], right: list[int]) -> float:
    """Similitud media tolerando desplazamientos de un fotograma."""
    if not left or not right:
        return 0.0
    best = 0.0
    count = min(len(left), len(right))
    for offset in (-1, 0, 1):
        scores = []
        for index in range(count):
            other = index + offset
            if 0 <= other < len(right):
                scores.append(1.0 - hamming_distance(left[index], right[other]) / 64.0)
        if scores:
            best = max(best, sum(scores) / len(scores))
    return best
