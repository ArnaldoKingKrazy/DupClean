"""Generación del informe Markdown para revisión manual."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .analyzer import DuplicateGroup
from .config import APP_NAME, REPORT_FILE, human_size
from .hasher import sha256_file
from .mover import MoveAction
from .scanner import MediaFile


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def write_report(
    root: Path,
    groups: list[DuplicateGroup],
    actions: list[MoveAction],
    mode: str,
) -> Path:
    root = Path(root).expanduser().resolve()
    report_path = root / REPORT_FILE
    by_group: dict[str, list[MoveAction]] = {}
    for action in actions:
        by_group.setdefault(action.group, []).append(action)

    lines = [
        f"# Informe de duplicados — {APP_NAME}",
        "",
        f"- **Fecha:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Carpeta analizada:** `{root}`",
        f"- **Modo:** {mode}",
        f"- **Grupos detectados:** {len(groups)}",
        f"- **Archivos movidos:** {len(actions)}",
        "",
        "> Se han movido **todos** los archivos de cada grupo: los elegidos como "
        "originales a `DUPLICADOS/original/` y las copias a `DUPLICADOS/copia/`, "
        "**sueltos** dentro de cada carpeta (sin subcarpetas ni rutas relativas). "
        "Si dos archivos tenían el mismo nombre, se añadió un sufijo `_1`, `_2`, "
        "etc. Revisa manualmente; DupClean nunca borra nada y `Deshacer` restaura "
        "el último movimiento.",
        "",
    ]

    if not groups:
        lines += ["No se encontraron duplicados.", ""]

    for group in groups:
        keep = group.keep
        lines += [
            f"## {group.label} — {group.reason}",
            "",
            f"- **Elegido como original:** `{keep}`",
            f"- **Similitud:** {group.similarity:.1%}",
            f"- **Archivos en el grupo:** {len(group.members)}",
            "",
        ]
        rows: list[tuple[MediaFile, MoveAction | None]] = []
        for file in group.members:
            action = next(
                (
                    item
                    for item in by_group.get(group.label, [])
                    if Path(item.source) == file.path
                ),
                None,
            )
            rows.append((file, action))

        lines += [
            "| Archivo | Procedencia original | Clase | Destino en DUPLICADOS | Tamaño | SHA-256 |",
            "|---|---|---|---|---:|---|",
        ]
        for file, action in rows:
            status = "—" if action is None else (
                "Original" if action.kind == "original" else "Copia"
            )
            destination = f"`{_cell(action.destination)}`" if action else "—"
            if file.digest:
                digest = file.digest
            else:
                try:
                    digest = sha256_file(
                        action.destination if action else file.path
                    )
                except OSError:
                    digest = "—"
            lines.append(
                "| {name} | `{origin}` | {status} | {dest} | {size} | `{digest}` |".format(
                    name=_cell(file.path.name),
                    origin=_cell(file.relative),
                    status=status,
                    dest=destination,
                    size=human_size(file.size),
                    digest=digest,
                )
            )
        lines.append("")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
