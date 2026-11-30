"""Interfaz GTK3 de DupClean."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gdk, Gtk  # noqa: E402

from .analyzer import Cancelled, Analyzer, DuplicateGroup
from .config import APP_NAME, APP_VERSION, MODES, MODE_ORDER, human_size
from .mover import execute_moves, undo_last_run
from .report import write_report

COL_GROUP, COL_KEEP, COL_NAME, COL_ORIGIN = range(4)
COL_SIZE, COL_SIM, COL_REASON, COL_FULL = range(4, 8)


class DupCleanWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title=f"{APP_NAME} {APP_VERSION}")
        self.set_default_size(1120, 720)
        self.set_border_width(8)
        self.groups: list[DuplicateGroup] = []
        self.analyzed = 0
        self.mode = "todos"
        self.root: Path | None = None
        self._cancel_flag = False
        self._busy = False
        self._mode_handler = None

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(main_box)
        main_box.pack_start(self._build_menu(), False, False, 0)
        main_box.pack_start(self._build_toolbar(), False, False, 0)
        self.results_label = Gtk.Label(
            label="Resultados: solo archivos que forman parte de un grupo de duplicados"
        )
        self.results_label.set_xalign(0)
        main_box.pack_start(self.results_label, False, False, 0)
        main_box.pack_start(self._build_tree(), True, True, 0)
        main_box.pack_start(self._build_bottom(), False, False, 0)

        self.status = Gtk.Label(label="Selecciona una carpeta y pulsa «Analizar».")
        self.status.set_xalign(0)
        self.status.set_line_wrap(True)
        main_box.pack_start(self.status, False, False, 0)
        self.mode_radios["todos"].set_active(True)
        self.show_all()
        self._set_busy(False)

    def _build_menu(self) -> Gtk.Widget:
        menubar = Gtk.MenuBar()

        file_menu = Gtk.Menu()
        file_item = Gtk.MenuItem(label="Archivo")
        file_item.set_submenu(file_menu)
        select_item = Gtk.MenuItem(label="Seleccionar carpeta…")
        select_item.connect("activate", self._choose_folder_dialog)
        quit_item = Gtk.MenuItem(label="Salir")
        quit_item.connect("activate", lambda *_: self.destroy())
        file_menu.append(select_item)
        file_menu.append(Gtk.SeparatorMenuItem())
        file_menu.append(quit_item)
        menubar.append(file_item)

        mode_menu = Gtk.Menu()
        mode_item = Gtk.MenuItem(label="Modo de comparación")
        mode_item.set_submenu(mode_menu)
        self.mode_radios = {}
        radio_group = None
        for mode in MODE_ORDER:
            label = "Todos" if mode == "todos" else MODES[mode]["label"]
            item = Gtk.RadioMenuItem(group=radio_group, label=label)
            if radio_group is None:
                radio_group = item
            item.connect("toggled", self._on_radio_toggled, mode)
            self.mode_radios[mode] = item
            mode_menu.append(item)
        menubar.append(mode_item)

        actions_menu = Gtk.Menu()
        actions_item = Gtk.MenuItem(label="Acciones")
        actions_item.set_submenu(actions_menu)
        for label, handler in (
            ("Analizar", self.on_analyze),
            ("Mover duplicados", self.on_move),
            ("Deshacer último movimiento", self.on_undo),
            ("Ver informe MD", self.on_open_report),
        ):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", handler)
            actions_menu.append(item)
        menubar.append(actions_item)

        help_menu = Gtk.Menu()
        help_item = Gtk.MenuItem(label="Ayuda")
        help_item.set_submenu(help_menu)
        about_item = Gtk.MenuItem(label="Acerca de")
        about_item.connect("activate", self._on_about)
        help_menu.append(about_item)
        menubar.append(help_item)
        return menubar

    def _build_toolbar(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.pack_start(Gtk.Label(label="Carpeta:"), False, False, 0)
        self.folder_button = Gtk.FileChooserButton(
            title="Selecciona la carpeta a analizar"
        )
        self.folder_button.set_action(Gtk.FileChooserAction.SELECT_FOLDER)
        self.folder_button.connect("file-set", self._on_folder_set)
        box.pack_start(self.folder_button, True, True, 0)

        box.pack_start(Gtk.Label(label="Modo:"), False, False, 0)
        self.mode_combo = Gtk.ComboBoxText()
        for mode in MODE_ORDER:
            label = "Todos" if mode == "todos" else MODES[mode]["label"]
            self.mode_combo.append(mode, label)
        self.mode_combo.set_active(MODE_ORDER.index(self.mode))
        self._mode_handler = self.mode_combo.connect(
            "changed", self._on_combo_changed
        )
        box.pack_start(self.mode_combo, False, False, 0)

        self.analyze_button = Gtk.Button(label="Analizar")
        self.analyze_button.connect("clicked", self.on_analyze)
        self.move_button = Gtk.Button(label="Mover duplicados")
        self.move_button.connect("clicked", self.on_move)
        self.undo_button = Gtk.Button(label="Deshacer")
        self.undo_button.connect("clicked", self.on_undo)
        self.report_button = Gtk.Button(label="Ver informe")
        self.report_button.connect("clicked", self.on_open_report)
        self.cancel_button = Gtk.Button(label="Cancelar")
        self.cancel_button.connect("clicked", self._on_cancel)
        for button in (
            self.analyze_button, self.move_button, self.undo_button,
            self.report_button, self.cancel_button,
        ):
            box.pack_start(button, False, False, 0)
        return box

    def _build_tree(self) -> Gtk.Widget:
        self.store = Gtk.ListStore(str, bool, str, str, str, str, str, str)
        self.tree = Gtk.TreeView(model=self.store)

        toggle = Gtk.CellRendererToggle()
        toggle.set_property("activatable", True)
        toggle.connect("toggled", self._on_keep_toggled)
        self.tree.append_column(Gtk.TreeViewColumn("Conservar", toggle, active=COL_KEEP))

        columns = (
            ("Grupo", COL_GROUP),
            ("Archivo", COL_NAME),
            ("Ruta original", COL_ORIGIN),
            ("Tamaño", COL_SIZE),
            ("Similitud", COL_SIM),
            ("Motivo", COL_REASON),
        )
        for title, column_id in columns:
            renderer = Gtk.CellRendererText()
            if title == "Ruta original":
                renderer.set_property("ellipsize", 3)
            self.tree.append_column(
                Gtk.TreeViewColumn(title, renderer, text=column_id)
            )
        self.tree.get_column(2).set_expand(True)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        scroll.add(self.tree)
        return scroll

    def _build_bottom(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.progress = Gtk.ProgressBar()
        self.progress.set_hexpand(True)
        box.pack_start(self.progress, True, True, 0)
        self.progress_label = Gtk.Label(label="")
        box.pack_start(self.progress_label, False, False, 0)
        return box

    # ---------- eventos ----------

    def _on_folder_set(self, widget) -> None:
        self.root = Path(widget.get_filename())
        self._set_status(f"Carpeta seleccionada: {self.root}")

    def _choose_folder_dialog(self, *_args) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Selecciona una carpeta",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
            buttons=(
                Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                Gtk.STOCK_OPEN, Gtk.ResponseType.OK,
            ),
        )
        if self.root:
            dialog.set_current_folder(str(self.root))
        response = dialog.run()
        selected = dialog.get_filename()
        dialog.destroy()
        if response == Gtk.ResponseType.OK and selected:
            self.folder_button.set_filename(selected)

    def _on_combo_changed(self, combo) -> None:
        mode = combo.get_active_id()
        if mode:
            self._set_mode(mode)

    def _on_radio_toggled(self, item, mode) -> None:
        if item.get_active():
            self._set_mode(mode)

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        self.mode_combo.handler_block(self._mode_handler)
        self.mode_combo.set_active_id(mode)
        self.mode_combo.handler_unblock(self._mode_handler)
        for key, item in self.mode_radios.items():
            if key != mode:
                item.set_active(False)
        self._set_status(f"Modo seleccionado: {'Todos' if mode == 'todos' else MODES[mode]['label']}")

    def _on_keep_toggled(self, renderer, path) -> None:
        iterator = self.store.get_iter(path)
        wanted = self.store.get_value(iterator, COL_FULL)
        group = self.store.get_value(iterator, COL_GROUP)
        current = self.store.get_iter_first()
        while current is not None:
            same = (
                self.store.get_value(current, COL_GROUP) == group
                and self.store.get_value(current, COL_FULL) == wanted
            )
            self.store.set_value(current, COL_KEEP, same)
            current = self.store.iter_next(current)

    def _on_cancel(self, *_args) -> None:
        self._cancel_flag = True
        self._set_status("Cancelando…")

    def _on_about(self, *_args) -> None:
        dialog = Gtk.MessageDialog(
            parent=self,
            flags=Gtk.DialogFlags.MODAL,
            type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            message_format=(
                f"{APP_NAME} {APP_VERSION}\n\n"
                "Compara archivos por contenido (no por nombre), incluso en "
                "subcarpetas. Mueve los duplicados a DUPLICADOS/ y genera "
                "informe_duplicados.md para revisión manual.\n\n"
                "Creado por Arnaldo Ruiz\n"
                "Powered by OpenCode"
            ),
        )
        dialog.run()
        dialog.destroy()

    # ---------- análisis ----------

    def on_analyze(self, *_args) -> None:
        if self._busy:
            return
        root = self.folder_button.get_filename()
        if not root or not Path(root).is_dir():
            self._error("Selecciona primero una carpeta válida.")
            return
        self.root = Path(root)
        self._cancel_flag = False
        self._set_busy(True)
        self.store.clear()
        self.groups = []
        self.progress.set_fraction(0.0)
        threading.Thread(target=self._analyze_worker, args=(self.root, self.mode), daemon=True).start()

    def _analyze_worker(self, root: Path, mode: str) -> None:
        try:
            analyzer = Analyzer(
                root,
                mode,
                progress=self._thread_progress,
                cancelled=lambda: self._cancel_flag,
            )
            groups = analyzer.run()
            analyzed = len(analyzer.files)
        except Cancelled:
            GLib.idle_add(self._cancelled)
        except Exception as exc:  # noqa: BLE001 - se muestra al usuario
            GLib.idle_add(self._error, f"Error en el análisis: {exc}")
        else:
            GLib.idle_add(self._show_groups, groups, root, mode, analyzed)

    def _thread_progress(self, done: int, total: int, text: str) -> None:
        GLib.idle_add(self._set_progress, done / max(total, 1), text)

    def _show_groups(
        self, groups: list[DuplicateGroup], root: Path, mode: str, analyzed: int
    ) -> None:
        self.groups = groups
        self.root = root
        self.analyzed = analyzed
        self.store.clear()
        for group in groups:
            for file in group.members:
                self.store.append(
                    [
                        group.label,
                        file.path == group.keep,
                        file.path.name,
                        file.relative,
                        human_size(file.size),
                        f"{group.similarity:.1%}",
                        group.reason,
                        str(file.path),
                    ]
                )
        self._set_busy(False)
        self.progress.set_fraction(1.0)
        count = sum(len(group.members) - 1 for group in groups)
        self.progress_label.set_label(
            f"Analizados: {analyzed} · En lista: {sum(len(g.members) for g in groups)}"
        )
        if groups:
            self._set_status(
                f"Analizados {analyzed} archivos. Mostrando solo {sum(len(g.members) for g in groups)} "
                f"archivos de {len(groups)} grupos de duplicados ({count} candidatos a mover). "
                "Revisa la columna «Conservar» antes de mover."
            )
        else:
            self._set_status(
                f"Analizados {analyzed} archivos. No se encontraron duplicados."
            )

    # ---------- movimiento ----------

    def on_move(self, *_args) -> None:
        if self._busy or not self.groups:
            return
        for group in self.groups:
            iterator = self.store.get_iter_first()
            while iterator is not None:
                if self.store.get_value(iterator, COL_GROUP) == group.label:
                    if self.store.get_value(iterator, COL_KEEP):
                        group.keep = Path(self.store.get_value(iterator, COL_FULL))
                        break
                iterator = self.store.iter_next(iterator)

        total = sum(len(group.members) for group in self.groups)
        dialog = Gtk.MessageDialog(
            parent=self,
            flags=Gtk.DialogFlags.MODAL,
            type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            message_format=(
                f"Se moverán {total} archivos:\n"
                "• originales → DUPLICADOS/original/\n"
                "• copias → DUPLICADOS/copia/\n\n"
                "Los archivos quedarán sueltos dentro de cada carpeta. Si coincide "
                "el nombre, se añadirá un sufijo. No se borrará nada y podrás "
                "deshacerlo.\n\n¿Continuar?"
            ),
        )
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return
        self._set_busy(True)
        self.progress.set_fraction(0.0)
        threading.Thread(
            target=self._move_worker, args=(self.root, self.groups, self.mode), daemon=True
        ).start()

    def _move_worker(self, root, groups, mode) -> None:
        try:
            actions = execute_moves(root, groups)
            report = write_report(root, groups, actions, mode)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._error, f"Error al mover: {exc}")
        else:
            GLib.idle_add(self._moved, len(actions), report)

    def _moved(self, count: int, report: Path) -> None:
        self._set_busy(False)
        self.store.clear()
        self.groups = []
        self.progress.set_fraction(1.0)
        self._set_status(
            f"{count} archivos movidos a DUPLICADOS/original y DUPLICADOS/copia "
            "(sueltos en cada una). "
            f"Informe: {report}. Usa «Deshacer» si quieres restaurarlos."
        )

    def on_undo(self, *_args) -> None:
        if self._busy:
            return
        root = self.folder_button.get_filename()
        if not root:
            self._error("Selecciona la carpeta donde se hizo el movimiento.")
            return
        dialog = Gtk.MessageDialog(
            parent=self,
            flags=Gtk.DialogFlags.MODAL,
            type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            message_format="¿Restaurar el último movimiento de duplicados?",
        )
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return
        self._set_busy(True)
        threading.Thread(target=self._undo_worker, args=(Path(root),), daemon=True).start()

    def _undo_worker(self, root: Path) -> None:
        try:
            count = undo_last_run(root)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._error, f"Error al deshacer: {exc}")
        else:
            GLib.idle_add(self._undone, count)

    def _undone(self, count: int) -> None:
        self._set_busy(False)
        self._set_status(f"Se restauraron {count} archivos.")

    def on_open_report(self, *_args) -> None:
        root = self.root or (
            Path(self.folder_button.get_filename())
            if self.folder_button.get_filename()
            else None
        )
        if root is None:
            self._error("Aún no hay un informe. Analiza y mueve duplicados primero.")
            return
        report = Path(root) / "informe_duplicados.md"
        if not report.exists():
            self._error(f"No existe el informe: {report}")
            return
        try:
            Gtk.show_uri_on_window(
                self, GLib.filename_to_uri(str(report), None), Gdk.CURRENT_TIME
            )
        except Exception:  # noqa: BLE001
            subprocess.Popen(["xdg-open", str(report)])

    # ---------- utilidades ----------

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in (self.analyze_button, self.move_button,
                       self.undo_button, self.report_button):
            button.set_sensitive(not busy)
        self.cancel_button.set_sensitive(busy)

    def _set_progress(self, fraction: float, text: str) -> bool:
        self.progress.set_fraction(min(max(fraction, 0.0), 1.0))
        self.progress_label.set_label(text)
        return False

    def _set_status(self, text: str) -> None:
        self.status.set_label(text)

    def _error(self, text: str) -> bool:
        self._set_busy(False)
        self._set_status(text)
        dialog = Gtk.MessageDialog(
            parent=self,
            flags=Gtk.DialogFlags.MODAL,
            type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            message_format=text,
        )
        dialog.run()
        dialog.destroy()
        return False

    def _cancelled(self) -> bool:
        self._set_busy(False)
        self._set_status("Análisis cancelado.")
        return False


def run_gui() -> None:
    window = DupCleanWindow()
    window.connect("destroy", Gtk.main_quit)
    Gtk.main()
