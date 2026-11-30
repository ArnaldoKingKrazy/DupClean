"""Orquestación del análisis: duplicados exactos y similares."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .config import (
    AUDIO_SIMILARITY_MIN,
    IMAGE_HAMMING_MAX,
    VIDEO_DURATION_TOLERANCE,
    VIDEO_SIMILARITY_MIN,
)
from .hasher import HashCache, sha256_file
from .scanner import MediaFile, scan_folder
from .similarity import (
    audio_fingerprint,
    cosine_similarity,
    hamming_distance,
    image_hash,
    probe_duration,
    video_frame_hashes,
    video_similarity,
)


class Cancelled(Exception):
    """El usuario canceló el análisis."""


@dataclass
class DuplicateGroup:
    id: int
    reason: str
    similarity: float
    members: list[MediaFile]
    keep: Path = field(default_factory=Path)

    @property
    def label(self) -> str:
        return f"Grupo {self.id:02d}"


class _UnionFind:
    def __init__(self, count: int):
        self.parent = list(range(count))

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        a, b = self.find(left), self.find(right)
        if a != b:
            self.parent[b] = a


class Analyzer:
    def __init__(
        self,
        root: Path | str,
        mode: str,
        progress=None,
        cancelled=None,
    ):
        self.root = Path(root).expanduser().resolve()
        self.mode = mode
        self.progress = progress or (lambda done, total, text: None)
        self.cancelled = cancelled or (lambda: False)
        self.files: list[MediaFile] = []
        self.exact_pairs: set[frozenset[int]] = set()
        self.similar_pairs: set[frozenset[int]] = set()
        self.pair_scores: dict[frozenset[int], float] = {}

    def _check(self) -> None:
        if self.cancelled():
            raise Cancelled()

    def _union(self, uf: _UnionFind, left: int, right: int, score: float,
               exact: bool = False) -> None:
        uf.union(left, right)
        pair = frozenset((left, right))
        self.pair_scores[pair] = max(self.pair_scores.get(pair, 0.0), score)
        if exact:
            self.exact_pairs.add(pair)
        else:
            self.similar_pairs.add(pair)

    def run(self) -> list[DuplicateGroup]:
        self.files = scan_folder(self.root, self.mode)
        total = len(self.files)
        if total < 2:
            self.progress(1, 1, "No hay suficientes archivos para comparar")
            return []

        uf = _UnionFind(total)
        cache = HashCache(self.root)
        try:
            self._find_exact(uf, cache)
            self._find_similar(uf)
        finally:
            cache.close()

        self.progress(total, total, "Agrupando resultados…")
        return self._build_groups(uf)

    def _find_exact(self, uf: _UnionFind, cache: HashCache) -> None:
        by_size: dict[int, list[int]] = defaultdict(list)
        for index, file in enumerate(self.files):
            by_size[file.size].append(index)

        candidates = [indexes for indexes in by_size.values() if len(indexes) > 1]
        todo = sum(len(indexes) for indexes in candidates)
        done = 0
        for indexes in candidates:
            by_hash: dict[str, int] = {}
            for index in indexes:
                self._check()
                file = self.files[index]
                digest = cache.get(file)
                if digest is None:
                    digest = sha256_file(file.path)
                    cache.put(file, digest)
                    cache.commit()
                file.digest = digest
                if digest in by_hash:
                    self._union(uf, by_hash[digest], index, 1.0, exact=True)
                else:
                    by_hash[digest] = index
                done += 1
                self.progress(
                    done, max(todo, 1), f"Hash exacto: {file.path.name}"
                )

    def _find_similar(self, uf: _UnionFind) -> None:
        for mode in ("imagen", "audio", "video"):
            indexes = [i for i, f in enumerate(self.files) if f.mode == mode]
            if len(indexes) < 2:
                continue
            if mode == "imagen":
                self._similar_images(uf, indexes)
            elif mode == "audio":
                self._similar_audio(uf, indexes)
            else:
                self._similar_video(uf, indexes)

    def _similar_images(self, uf: _UnionFind, indexes: list[int]) -> None:
        hashes: dict[int, int] = {}
        buckets: dict[int, list[int]] = defaultdict(list)
        checked: set[frozenset[int]] = set()
        for step, index in enumerate(indexes):
            self._check()
            file = self.files[index]
            try:
                value = image_hash(file.path)
            except Exception:
                continue
            hashes[index] = value
            chunks = [(value >> shift) & 0xFFFF for shift in (0, 16, 32, 48)]
            candidates = set()
            for position, chunk in enumerate(chunks):
                candidates.update(buckets.get((position, chunk), ()))
            for other in candidates:
                pair = frozenset((index, other))
                if pair in checked:
                    continue
                checked.add(pair)
                distance = hamming_distance(value, hashes[other])
                if distance <= IMAGE_HAMMING_MAX:
                    score = 1.0 - distance / 64.0
                    self._union(uf, index, other, score)
            for position, chunk in enumerate(chunks):
                buckets[(position, chunk)].append(index)
            self.progress(
                step + 1, len(indexes), f"Huella de imagen: {file.path.name}"
            )

    def _similar_audio(self, uf: _UnionFind, indexes: list[int]) -> None:
        by_duration: dict[int, list[int]] = defaultdict(list)
        fingerprints: dict[int, object] = {}
        durations: dict[int, float] = {}
        checked: set[frozenset[int]] = set()

        for index in indexes:
            self._check()
            file = self.files[index]
            duration = probe_duration(file.path)
            if duration is None:
                continue
            durations[index] = duration
            by_duration[round(duration / 2.0)].append(index)

        for step, index in enumerate(indexes):
            self._check()
            if index not in durations:
                continue
            file = self.files[index]
            try:
                fingerprints[index] = audio_fingerprint(file.path)
            except Exception:
                continue
            key = round(durations[index] / 2.0)
            candidates = set()
            for neighbor in (key - 1, key, key + 1):
                candidates.update(by_duration.get(neighbor, ()))
            for other in candidates:
                pair = frozenset((index, other))
                if other == index or pair in checked or other not in fingerprints:
                    continue
                checked.add(pair)
                if abs(durations[index] - durations[other]) > max(
                    2.0, durations[index] * 0.05
                ):
                    continue
                score = cosine_similarity(fingerprints[index], fingerprints[other])
                if score >= AUDIO_SIMILARITY_MIN:
                    self._union(uf, index, other, score)
            self.progress(
                step + 1, len(indexes), f"Huella de audio: {file.path.name}"
            )

    def _similar_video(self, uf: _UnionFind, indexes: list[int]) -> None:
        by_duration: dict[int, list[int]] = defaultdict(list)
        durations: dict[int, float] = {}
        hashes: dict[int, list[int]] = {}
        checked: set[frozenset[int]] = set()

        for index in indexes:
            self._check()
            duration = probe_duration(self.files[index].path)
            if duration is None:
                continue
            durations[index] = duration
            by_duration[round(duration / 5.0)].append(index)

        for step, index in enumerate(indexes):
            self._check()
            if index not in durations:
                continue
            file = self.files[index]
            try:
                hashes[index] = video_frame_hashes(file.path, durations[index])
            except Exception:
                continue
            key = round(durations[index] / 5.0)
            candidates = set()
            for neighbor in (key - 1, key, key + 1):
                candidates.update(by_duration.get(neighbor, ()))
            for other in candidates:
                pair = frozenset((index, other))
                if other == index or pair in checked or other not in hashes:
                    continue
                checked.add(pair)
                shortest = min(durations[index], durations[other])
                if shortest and abs(durations[index] - durations[other]) / shortest > VIDEO_DURATION_TOLERANCE:
                    continue
                score = video_similarity(hashes[index], hashes[other])
                if score >= VIDEO_SIMILARITY_MIN:
                    self._union(uf, index, other, score)
            self.progress(
                step + 1, len(indexes), f"Huella de vídeo: {file.path.name}"
            )

    def _build_groups(self, uf: _UnionFind) -> list[DuplicateGroup]:
        components: dict[int, list[int]] = defaultdict(list)
        for index in range(len(self.files)):
            components[uf.find(index)].append(index)

        groups: list[DuplicateGroup] = []
        member_sets = {root: set(indexes) for root, indexes in components.items()}
        for root, indexes in components.items():
            if len(indexes) < 2:
                continue
            members_set = member_sets[root]
            exact = any(pair <= members_set for pair in self.exact_pairs)
            similar = any(pair <= members_set for pair in self.similar_pairs)
            if exact and similar:
                reason = "Exacto + similar"
            elif exact:
                reason = "Exacto"
            else:
                reason = "Similar"
            similarity = 1.0 if exact else max(
                (
                    score
                    for pair, score in self.pair_scores.items()
                    if pair <= members_set
                ),
                default=0.0,
            )
            files = sorted(
                (self.files[i] for i in indexes), key=lambda f: str(f.path).lower()
            )
            groups.append(
                DuplicateGroup(
                    id=len(groups) + 1,
                    reason=reason,
                    similarity=similarity,
                    members=files,
                    keep=files[0].path,
                )
            )
        return sorted(groups, key=lambda group: group.id)
