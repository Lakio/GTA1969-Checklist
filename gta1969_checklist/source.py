"""Lecture du jeu (DOSBox ou version Windows) et de la sauvegarde dans un thread à part."""

import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot

from . import gamefiles, gtadata, memory
from .model import Snapshot

POLL_MS = 1000


class SourceWorker(QObject):
    snapshot = Signal(object)          # Snapshot de la partie (mémoire)
    save = Signal(object)              # Snapshot de la sauvegarde
    status = Signal(str, str)          # niveau ("ok", "warn", "off"), message

    def __init__(self):
        super().__init__()
        self.save_path: Path | None = None
        self._mem: memory.GameMemory | None = None
        self._save_key = None
        self._timer: QTimer | None = None
        self._last_error = ""

    @Slot()
    def start(self):
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(POLL_MS)
        self.tick()

    @Slot(str)
    def set_save_path(self, path: str):
        self.save_path = Path(path) if path else None
        self._save_key = None
        self.tick()

    @Slot()
    def rescan(self):
        if self._mem:
            self._mem.ram = None
            self._mem.resolve(force=True)
        self.tick()

    @Slot()
    def tick(self):
        try:
            self._tick_save()
            self._tick_memory()
        except Exception as exc:                       # ne jamais tuer le thread
            msg = f"Erreur : {exc}"
            if msg != self._last_error:
                traceback.print_exc()
                self._last_error = msg
            self.status.emit("warn", msg)

    def _tick_memory(self):
        if self._mem and not self._mem.alive():
            self._mem.close()
            self._mem = None
        if not self._mem:
            found = memory.find_game_process()
            if not found:
                self.status.emit("off", "Jeu non lancé — progression lue dans la sauvegarde")
                self.snapshot.emit(None)
                return
            try:
                self._mem = memory.GameMemory(*found)
            except PermissionError as exc:
                self.status.emit("warn", str(exc))
                return
        try:
            snap = self._mem.snapshot()
        except memory.GameNotRunning:
            self.snapshot.emit(None)
            return
        if not snap.in_game:
            self.status.emit("warn", f"{self._mem.version} lancé — en attente d'une partie…")
            self.snapshot.emit(snap)
            return
        missing = "" if snap.counter_key else " (compteurs du chapitre non trouvés)"
        self.status.emit("ok" if not missing else "warn", snap.label + missing)
        self.snapshot.emit(snap)

    def _tick_save(self):
        path = self.save_path
        if not path or not path.exists():
            if self._save_key is not None:
                self.save.emit(None)
            self._save_key = None
            return
        st = path.stat()
        key = (str(path), st.st_mtime, st.st_size)
        if key == self._save_key:
            return
        self._save_key = key
        try:
            players, current = gtadata.read_players(path, chapters=len(gamefiles.GAME["chapters"]))
        except (ValueError, OSError) as exc:
            self.status.emit("warn", f"Sauvegarde illisible : {exc}")
            return
        snap = Snapshot(source="save", label=f"Sauvegarde {path.name}")
        snap.players = players
        snap.current_player = current
        self.save.emit(snap)


class SourceController(QObject):
    set_save_path = Signal(str)
    rescan = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thread = QThread()
        self.worker = SourceWorker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.start)
        self.set_save_path.connect(self.worker.set_save_path)
        self.rescan.connect(self.worker.rescan)

    def start(self):
        self.thread.start()

    def stop(self):
        self.thread.quit()
        self.thread.wait(3000)
