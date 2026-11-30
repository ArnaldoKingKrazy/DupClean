"""Hashing exacto y caché en SQLite."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from .config import CACHE_FILE
from .scanner import MediaFile

CHUNK = 1024 * 1024


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class HashCache:
    """Caché simple por ruta + tamaño + mtime."""

    def __init__(self, root: Path):
        self.db_path = Path(root) / CACHE_FILE
        self.connection = sqlite3.connect(self.db_path)
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS hashes "
            "(path TEXT PRIMARY KEY, size INTEGER, mtime REAL, digest TEXT)"
        )
        self.connection.commit()

    def get(self, file: MediaFile) -> str | None:
        row = self.connection.execute(
            "SELECT digest FROM hashes WHERE path = ? AND size = ? AND mtime = ?",
            (str(file.path), file.size, file.mtime),
        ).fetchone()
        return row[0] if row else None

    def put(self, file: MediaFile, digest: str) -> None:
        self.connection.execute(
            "INSERT OR REPLACE INTO hashes (path, size, mtime, digest) VALUES (?, ?, ?, ?)",
            (str(file.path), file.size, file.mtime, digest),
        )

    def commit(self) -> None:
        self.connection.commit()

    def close(self) -> None:
        self.connection.commit()
        self.connection.close()
