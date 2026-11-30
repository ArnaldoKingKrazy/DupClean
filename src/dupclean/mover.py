"""Movimiento de duplicados, diario y deshacer."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from .analyzer import DuplicateGroup
from .config import COPIES_DIR, DUPLICATES_DIR, JOURNAL_FILE, ORIGINAL_DIR


@dataclass
class MoveAction:
    source: str
    destination: str
    group: str
    mode: str
    reason: str
    kind: str  # "original" o "copia" (define la carpeta dentro de DUPLICADOS)


def _unique_destination(destination: Path, used: set[Path]) -> Path:
    candidate = destination
    counter = 1
    while candidate.exists() or candidate in used:
        candidate = destination.with_name(
            f"{destination.stem}_{counter}{destination.suffix}"
        )
        counter += 1
    used.add(candidate)
    return candidate


def execute_moves(root: Path, groups: list[DuplicateGroup]) -> list[MoveAction]:
    """Mueve originales y copias sueltos a DUPLICADOS/{original,copia}."""
    root = Path(root).expanduser().resolve()
    duplicates_root = root / DUPLICATES_DIR
    for folder in (ORIGINAL_DIR, COPIES_DIR):
        (duplicates_root / folder).mkdir(parents=True, exist_ok=True)
    used: set[Path] = set()
    actions: list[MoveAction] = []

    for group in groups:
        keep = group.keep.resolve()
        for file in group.members:
            source = file.path.resolve()
            kind = ORIGINAL_DIR if source == keep else COPIES_DIR
            destination = _unique_destination(
                duplicates_root / kind / source.name, used
            )
            source.replace(destination)
            actions.append(
                MoveAction(
                    source=str(source),
                    destination=str(destination),
                    group=group.label,
                    mode=file.mode,
                    reason=group.reason,
                    kind=kind,
                )
            )

    journal_path = root / JOURNAL_FILE
    runs: list[dict] = []
    if journal_path.exists():
        try:
            data = json.loads(journal_path.read_text(encoding="utf-8"))
            runs = data.get("runs", [])
        except (OSError, ValueError):
            runs = []
    runs.append(
        {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "root": str(root),
            "actions": [asdict(action) for action in actions],
            "undone": False,
        }
    )
    journal_path.write_text(
        json.dumps({"runs": runs}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return actions


def undo_last_run(root: Path) -> int:
    """Restaura el último movimiento registrado. Devuelve cuántos archivos volvieron."""
    root = Path(root).expanduser().resolve()
    journal_path = root / JOURNAL_FILE
    if not journal_path.exists():
        return 0
    data = json.loads(journal_path.read_text(encoding="utf-8"))
    runs = data.get("runs", [])
    for run in reversed(runs):
        if run.get("undone"):
            continue
        restored = 0
        for action in run.get("actions", []):
            destination = Path(action["destination"])
            source = Path(action["source"])
            if not destination.exists():
                continue
            source.parent.mkdir(parents=True, exist_ok=True)
            if source.exists():
                source = source.with_name(
                    f"{source.stem}_restaurado{source.suffix}"
                )
            destination.replace(source)
            restored += 1
        run["undone"] = True
        journal_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return restored
    return 0
