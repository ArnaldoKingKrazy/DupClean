"""Punto de entrada de DupClean (GUI por defecto, CLI con --cli)."""

from __future__ import annotations

import argparse
from pathlib import Path

from .analyzer import Analyzer
from .config import APP_NAME, APP_VERSION, MODE_ORDER
from .mover import execute_moves, undo_last_run
from .report import write_report


def _cli_progress(done: int, total: int, text: str) -> None:
    if total and done % max(1, total // 20) == 0:
        print(f"[{done}/{total}] {text}", flush=True)


def run_cli(args: argparse.Namespace) -> int:
    root = Path(args.folder).expanduser().resolve()
    if args.undo:
        count = undo_last_run(root)
        print(f"Restaurados {count} archivos.")
        return 0
    if not root.is_dir():
        print(f"Error: no es una carpeta: {root}")
        return 2

    analyzer = Analyzer(root, args.mode, progress=_cli_progress)
    groups = analyzer.run()
    print(f"\n{len(groups)} grupos de duplicados encontrados.")
    for group in groups:
        print(f"\n{group.label} — {group.reason} ({group.similarity:.1%})")
        for file in group.members:
            flag = "ORIGINAL" if file.path == group.keep else "COPIA"
            print(f"  [{flag}] {file.relative}")

    if not args.apply or not groups:
        return 0

    actions = execute_moves(root, groups)
    report = write_report(root, groups, actions, args.mode)
    print(f"\nMovidos {len(actions)} archivos. Informe: {report}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Detector de duplicados por contenido")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    parser.add_argument("--cli", action="store_true", help="usar modo terminal")
    parser.add_argument("--folder", help="carpeta a analizar (modo terminal)")
    parser.add_argument("--mode", choices=MODE_ORDER, default="todos")
    parser.add_argument("--apply", action="store_true", help="mover duplicados (modo terminal)")
    parser.add_argument("--undo", action="store_true", help="deshacer el último movimiento")
    args = parser.parse_args(argv)

    if args.cli or args.folder or args.apply or args.undo:
        if not args.folder:
            parser.error("--cli necesita --folder")
        return run_cli(args)

    try:
        from .ui import run_gui
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudo iniciar la interfaz gráfica: {exc}")
        print("Prueba el modo terminal: dupclean --cli --folder /ruta --mode video")
        return 1
    run_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
