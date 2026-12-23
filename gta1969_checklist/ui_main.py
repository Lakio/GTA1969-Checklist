"""Fenêtre principale : checklist par chapitre à gauche, carte de la ville à droite."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import APP_NAME, __version__, gamefiles
from .catalog import Item, all_items, build_catalog, evaluate, fmt
from .model import Snapshot
from .source import SourceController
from .ui_map import LAYERS, MapView

STATUS_COLORS = {"ok": "#2ecc71", "warn": "#f39c12", "off": "#7f8c8d"}
ROLE_ITEM = Qt.UserRole + 1


class MainWindow(QMainWindow):
    def __init__(self, data_dir: str | None, game_data: dict):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1500, 900)
        self.settings = gamefiles.load_json("settings.json", {})
        self.manual: dict[str, bool] = gamefiles.load_json("progress.json", {})
        self.live_store: dict = gamefiles.load_json("live.json", {})
        self.data_dir = data_dir
        self.game_data = game_data
        self.cats = build_catalog(game_data)
        self.items = all_items(self.cats)
        self.by_id = {it.id: it for it in self.items}
        self.chapters = {c.chapter["id"]: c.chapter for c in self.cats}
        self.key_to_chapters: dict[tuple, list[int]] = {}
        for cid, c in self.chapters.items():
            self.key_to_chapters.setdefault(tuple(c["key"]), []).append(cid)
        self.snap: Snapshot | None = None
        self.save_snap: Snapshot | None = None
        self.live_chapter: int | None = None
        self.auto: dict[str, bool | None] = {}

        self._build_ui()
        self._build_menu()
        self.refresh()

        self.source = SourceController(self)
        self.source.worker.snapshot.connect(self.on_snapshot)
        self.source.worker.save.connect(self.on_save)
        self.source.worker.status.connect(self.on_status)
        save = self.settings.get("save_path") or gamefiles.player_file(data_dir)
        self.source.worker.save_path = Path(save) if save else None
        self.source.start()

    # ================================================================ UI
    def _build_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 4)

        head = QHBoxLayout()
        self.lbl_total = QLabel()
        self.lbl_total.setFont(QFont(self.font().family(), 13, QFont.Bold))
        self.bar_total = QProgressBar()
        self.bar_total.setMaximumWidth(320)
        head.addWidget(self.lbl_total)
        head.addWidget(self.bar_total)
        head.addSpacing(16)
        head.addWidget(QLabel("Joueur :"))
        self.cmb_player = QComboBox()
        self.cmb_player.setMinimumWidth(140)
        self.cmb_player.setToolTip("Joueur de la sauvegarde PLAYER_A.DAT dont on suit les chapitres")
        self.cmb_player.currentIndexChanged.connect(self.on_player_changed)
        head.addWidget(self.cmb_player)
        head.addStretch(1)
        self.lbl_source = QLabel()
        self.lbl_source.setTextFormat(Qt.RichText)
        head.addWidget(self.lbl_source)
        root.addLayout(head)

        self.lbl_live = QLabel()
        self.lbl_live.setTextFormat(Qt.RichText)
        self.lbl_live.setStyleSheet("QLabel { background: #16191d; border: 1px solid #2c3138; "
                                    "border-radius: 4px; padding: 5px 8px; }")
        root.addWidget(self.lbl_live)

        split = QSplitter(Qt.Horizontal)
        root.addWidget(split, 1)

        # -- Checklist ------------------------------------------------------
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        self.chk_hide_done = QCheckBox("Masquer les terminés")
        self.chk_hide_done.setChecked(self.settings.get("hide_done", False))
        self.chk_hide_done.toggled.connect(self.apply_filter)
        self.chk_hide_done.toggled.connect(self._save_settings)
        tools.addWidget(self.search, 1)
        tools.addWidget(self.chk_hide_done)
        lv.addLayout(tools)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Élément", "État", "Détecté par"])
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(self.on_item_changed)
        self.tree.itemClicked.connect(self.on_item_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.on_context_menu)
        lv.addWidget(self.tree, 1)
        split.addWidget(left)

        # -- Carte ----------------------------------------------------------
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Carte :"))
        self.cmb_chapter = QComboBox()
        for cat in self.cats:
            self.cmb_chapter.addItem(cat.name, cat.chapter["id"])
        start = self.settings.get("map_chapter")
        idx = self.cmb_chapter.findData(start) if start is not None else 0
        self.cmb_chapter.setCurrentIndex(max(0, idx))
        self.cmb_chapter.currentIndexChanged.connect(self.on_map_chapter_changed)
        bar.addWidget(self.cmb_chapter, 1)
        self.chk_auto_chapter = QCheckBox("Suivre le chapitre en cours")
        self.chk_auto_chapter.setChecked(self.settings.get("auto_chapter", True))
        self.chk_auto_chapter.toggled.connect(self._save_settings)
        bar.addWidget(self.chk_auto_chapter)
        rv.addLayout(bar)

        layer_bar = QHBoxLayout()
        self.layer_checks: dict[str, QCheckBox] = {}
        hidden = set(self.settings.get("hidden_layers", []))
        for key, (label, color, _r) in LAYERS.items():
            cb = QCheckBox(label.replace("&", "&&"))
            cb.setChecked(key not in hidden)
            cb.setStyleSheet(f"QCheckBox::indicator:checked {{ background: {color}; "
                             f"border: 1px solid #222; border-radius: 3px; }}")
            cb.toggled.connect(lambda on, k=key: self.on_layer_toggled(k, on))
            self.layer_checks[key] = cb
            layer_bar.addWidget(cb)
        self.chk_map_done = QCheckBox("Montrer les terminés (gris)")
        self.chk_map_done.setChecked(self.settings.get("map_show_done", True))
        layer_bar.addWidget(self.chk_map_done)
        layer_bar.addStretch(1)
        rv.addLayout(layer_bar)

        map_bar = QHBoxLayout()
        self.chk_follow = QCheckBox("Suivre le joueur")
        btn_me = QPushButton("Centrer sur le joueur")
        btn_fit = QPushButton("Carte entière")
        self.lbl_coords = QLabel()
        self.lbl_coords.setMinimumWidth(150)
        map_bar.addWidget(self.chk_follow)
        map_bar.addWidget(btn_me)
        map_bar.addWidget(btn_fit)
        map_bar.addStretch(1)
        map_bar.addWidget(self.lbl_coords)
        rv.addLayout(map_bar)

        self.map = MapView()
        for key in LAYERS:
            self.map.set_layer_visible(key, self.layer_checks[key].isChecked())
        self.map.set_show_done(self.chk_map_done.isChecked())
        self.chk_map_done.toggled.connect(self.on_map_done_toggled)
        self.chk_follow.toggled.connect(lambda on: setattr(self.map, "follow_player", on))
        btn_me.clicked.connect(self.map.center_on_player)
        btn_fit.clicked.connect(self.map.fit)
        self.map.coordsHovered.connect(
            lambda x, y: self.lbl_coords.setText(f"case {x:5.1f}, {y:5.1f}"))
        rv.addWidget(self.map, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([560, 940])

        self.setCentralWidget(central)
        self._populate_tree()
        self._apply_map_chapter()

    def _build_menu(self):
        m = self.menuBar().addMenu("&Fichier")
        act = QAction("Ouvrir un PLAYER_A.DAT…", self)
        act.setShortcut(QKeySequence.Open)
        act.triggered.connect(self.choose_save)
        m.addAction(act)
        act = QAction("Dossier du jeu…", self)
        act.triggered.connect(self.choose_data_dir)
        m.addAction(act)
        m.addSeparator()
        act = QAction("Quitter", self)
        act.setShortcut(QKeySequence.Quit)
        act.triggered.connect(self.close)
        m.addAction(act)

        m = self.menuBar().addMenu("&Outils")
        act = QAction("Diagnostic de lecture…", self)
        act.triggered.connect(self.show_diagnostics)
        m.addAction(act)
        act = QAction("Relancer la recherche en mémoire", self)
        act.triggered.connect(lambda: self.source.rescan.emit())
        m.addAction(act)
        act = QAction("Oublier les résultats vus en jeu pour ce joueur…", self)
        act.triggered.connect(self.clear_live)
        m.addAction(act)
        act = QAction("Effacer toutes les coches manuelles…", self)
        act.triggered.connect(self.clear_manual)
        m.addAction(act)

        m = self.menuBar().addMenu("&Aide")
        act = QAction("À propos", self)
        act.triggered.connect(self.show_about)
        m.addAction(act)

    def _populate_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        self.cat_nodes: dict[str, QTreeWidgetItem] = {}
        self.item_nodes: dict[str, QTreeWidgetItem] = {}
        bold = QFont(self.tree.font())
        bold.setBold(True)
        for cat in self.cats:
            cnode = QTreeWidgetItem([cat.name, "", ""])
            cnode.setFont(0, bold)
            cnode.setToolTip(0, f"Patron : {cat.chapter['boss']}")
            self.tree.addTopLevelItem(cnode)
            self.cat_nodes[cat.id] = cnode
            groups: dict[str, QTreeWidgetItem] = {}
            for it in cat.items:
                parent = cnode
                if it.group:
                    if it.group not in groups:
                        g = QTreeWidgetItem([it.group, "", ""])
                        g.setData(0, ROLE_ITEM, f"group:{it.group}")
                        g.setForeground(0, QBrush(QColor("#8e9aaf")))
                        cnode.addChild(g)
                        groups[it.group] = g
                    parent = groups[it.group]
                node = QTreeWidgetItem([it.name, "", ""])
                node.setData(0, ROLE_ITEM, it.id)
                node.setFlags(node.flags() | Qt.ItemIsUserCheckable)
                node.setCheckState(0, Qt.Unchecked)
                tip = [it.note] if it.note else []
                if it.rule is None:
                    tip.append("Pas de détection automatique : coche à la main.")
                if it.pos:
                    tip.append("Clic : voir sur la carte")
                node.setToolTip(0, "\n".join(tip))
                parent.addChild(node)
                self.item_nodes[it.id] = node
            cnode.setExpanded(cat is self.cats[0])
        self.tree.blockSignals(False)

    # ======================================================= Données
    def on_snapshot(self, snap: Snapshot | None):
        self.snap = snap if snap and snap.in_game else None
        chapter = None
        if self.snap and self.snap.counter_key:
            chapter = self._identify(self.snap)
        self.live_chapter = chapter
        if self.snap and chapter is not None:
            self._record_live(self.snap, chapter)
        if chapter is not None and self.chk_auto_chapter.isChecked():
            idx = self.cmb_chapter.findData(chapter)
            if idx >= 0 and idx != self.cmb_chapter.currentIndex():
                self.cmb_chapter.setCurrentIndex(idx)
        self.refresh()

    def _identify(self, snap: Snapshot) -> int | None:
        """Chapitre en cours : par ses compteurs, puis par la position de ses objets."""
        cands = self.key_to_chapters.get(tuple(snap.counter_key), [])
        if len(cands) <= 1:
            return cands[0] if cands else None
        seen = {tuple(p) for p in snap.counter_tail}
        scores = [(len(seen & {tuple(p) for p in self.chapters[c].get("tail", [])}), c)
                  for c in cands]
        best = max(scores)
        return best[1] if best[0] > 0 else None

    def _record_live(self, snap: Snapshot, chapter: int):
        """Garde le meilleur résultat vu pour ce chapitre (par nom de joueur)."""
        name = snap.player_name or "?"
        store = self.live_store.setdefault(name, {}).setdefault(str(chapter), {})
        changed = False
        for key, value in (("missions", snap.missions_done), ("frenzies", snap.frenzies_done),
                           ("score", snap.score)):
            if value is not None and value > store.get(key, -1):
                store[key] = value
                changed = True
        if changed:
            gamefiles.save_json("live.json", self.live_store)

    def on_save(self, snap: Snapshot | None):
        self.save_snap = snap
        self.cmb_player.blockSignals(True)
        self.cmb_player.clear()
        if snap and snap.players:
            for i, p in enumerate(snap.players):
                if p.name:
                    self.cmb_player.addItem(p.name, i)
            wanted = self.settings.get("player")
            idx = self.cmb_player.findText(wanted) if wanted else -1
            if idx < 0:
                idx = self.cmb_player.findData(snap.current_player)
            self.cmb_player.setCurrentIndex(max(0, idx))
        self.cmb_player.blockSignals(False)
        self.refresh()

    def on_player_changed(self, _idx: int):
        self.settings["player"] = self.cmb_player.currentText()
        self._save_settings()
        self.refresh()

    def on_status(self, level: str, text: str):
        color = STATUS_COLORS.get(level, "#7f8c8d")
        self.lbl_source.setText(f'<span style="color:{color}; font-size:16px">●</span> {text}')

    def current_player_name(self) -> str:
        if self.cmb_player.count():
            return self.cmb_player.currentText()
        if self.snap and self.snap.player_name:
            return self.snap.player_name
        return ""

    def _context(self) -> dict:
        name = self.current_player_name()
        record = None
        if self.save_snap and self.save_snap.players and self.cmb_player.count():
            i = self.cmb_player.currentData()
            if i is not None and 0 <= i < len(self.save_snap.players):
                record = self.save_snap.players[i]
        return {"player": record, "live": self.live_store.get(name, {})}

    def effective(self, it: Item) -> bool:
        if it.id in self.manual:
            return self.manual[it.id]
        return self.auto.get(it.id) is True

    def refresh(self):
        ctx = self._context()
        self.auto = {it.id: evaluate(it.rule, ctx) for it in self.items}
        self.ctx = ctx
        self._refresh_tree()
        self._refresh_header()
        self._refresh_map()

    def _suffix(self, it: Item) -> str:
        if not it.rule or it.rule[0] not in ("missions", "frenzies"):
            return ""
        value = self.ctx["live"].get(str(it.rule[1]), {}).get(it.rule[0])
        return f"  ({value}/{it.rule[2]})" if value is not None else ""

    def _refresh_tree(self):
        self.tree.blockSignals(True)
        green, grey, orange = QColor("#27ae60"), QColor("#95a5a6"), QColor("#e67e22")
        for cat in self.cats:
            done = total = 0
            for it in cat.items:
                node = self.item_nodes[it.id]
                eff = self.effective(it)
                auto = self.auto.get(it.id)
                node.setCheckState(0, Qt.Checked if eff else Qt.Unchecked)
                node.setText(0, it.name + self._suffix(it))
                node.setText(1, "Fait" if eff else "À faire")
                node.setForeground(1, QBrush(green if eff else orange))
                if it.id in self.manual:
                    node.setText(2, "manuel")
                    node.setForeground(2, QBrush(QColor("#9b59b6")))
                elif auto is None:
                    node.setText(2, "—" if it.rule is None else "inconnu")
                    node.setForeground(2, QBrush(grey))
                else:
                    node.setText(2, "jeu")
                    node.setForeground(2, QBrush(green))
                total += 1
                done += eff
            cnode = self.cat_nodes[cat.id]
            live = cat.chapter["id"] == self.live_chapter
            cnode.setText(0, cat.name + ("   ◀ en cours" if live else ""))
            cnode.setText(1, f"{done}/{total}")
            cnode.setForeground(1, QBrush(green if total and done == total else grey))
        self.tree.blockSignals(False)
        self.apply_filter()

    def _refresh_header(self):
        total = len(self.items)
        done = sum(self.effective(it) for it in self.items)
        pct = 100.0 * done / total if total else 0
        self.lbl_total.setText(f"Checklist : {done}/{total}")
        self.bar_total.setRange(0, total)
        self.bar_total.setValue(done)
        self.bar_total.setFormat(f"{pct:.1f} %")

        s = self.snap
        if not s:
            self.lbl_live.setText('<span style="color:#7d8590">Pas de partie en cours. Lance GTA '
                                  '(version Windows ou DOSBox) pour suivre le score, les missions et les kill frenzies '
                                  'en direct.</span>')
            return
        ch = self.chapters.get(self.live_chapter) if self.live_chapter is not None else None
        parts = [f"<b>{s.player_name or 'Joueur'}</b>"]
        if ch:
            parts.append(f"{ch['city']} — {ch['name']}")
            pct_score = min(100, 100 * (s.score or 0) // max(1, ch["target"]))
            parts.append(f"Score <b>{fmt(s.score or 0)}</b> / {fmt(ch['target'])} ({pct_score} %)")
            parts.append(f"Missions <b>{s.missions_done}</b> / {ch['missions']}")
            if ch["frenzies"]:
                parts.append(f"Kill frenzies <b>{s.frenzies_done or 0}</b> / {ch['frenzies']}")
        else:
            parts.append("chapitre non reconnu")
            parts.append(f"Score <b>{fmt(s.score or 0)}</b>")
        parts.append(f"Multiplicateur ×{s.multiplier}")
        parts.append(f"Vies {s.lives}")
        self.lbl_live.setText("   ·   ".join(parts))

    def _map_chapter(self) -> dict | None:
        cid = self.cmb_chapter.currentData()
        return self.chapters.get(cid)

    def _apply_map_chapter(self):
        ch = self._map_chapter()
        if not ch:
            return
        self.map.set_background(self.game_data.get("maps", {}).get(ch["cmp"]))

    def _refresh_map(self):
        ch = self._map_chapter()
        cid = ch["id"] if ch else None
        for layer in LAYERS:
            entries = []
            for it in self.items:
                if it.layer != layer or not it.pos or it.category != f"c{cid}":
                    continue
                done = self.effective(it)
                tip = f"{it.name}\n{'fait' if done else 'à faire'}"
                if it.note:
                    tip += "\n" + it.note
                entries.append((it.pos[0], it.pos[1], tip, done))
            self.map.set_markers(layer, entries)
        same_city = (self.snap and self.live_chapter is not None and ch
                     and self.chapters[self.live_chapter]["cmp"] == ch["cmp"])
        self.map.set_player(self.snap.player if same_city else None)

    # ======================================================= Actions
    def apply_filter(self):
        text = self.search.text().strip().lower()
        hide_done = self.chk_hide_done.isChecked()
        for cat in self.cats:
            cnode = self.cat_nodes[cat.id]
            any_visible = False
            for gi in range(cnode.childCount()):
                child = cnode.child(gi)
                nodes = [child.child(k) for k in range(child.childCount())] if child.childCount() else [child]
                group_visible = False
                for node in nodes:
                    it = self.by_id.get(node.data(0, ROLE_ITEM))
                    if not it:
                        continue
                    visible = (not (hide_done and self.effective(it))
                               and (not text or text in it.name.lower() or text in it.note.lower()
                                    or text in cat.name.lower()))
                    node.setHidden(not visible)
                    group_visible |= visible
                child.setHidden(not group_visible)
                any_visible |= group_visible
            cnode.setHidden(not any_visible)
            if text and any_visible:
                cnode.setExpanded(True)

    def on_item_changed(self, node: QTreeWidgetItem, column: int):
        it = self.by_id.get(node.data(0, ROLE_ITEM))
        if not it or column != 0:
            return
        checked = node.checkState(0) == Qt.Checked
        if checked == bool(self.auto.get(it.id)):
            self.manual.pop(it.id, None)
        else:
            self.manual[it.id] = checked
        gamefiles.save_json("progress.json", self.manual)
        QTimer.singleShot(0, self.refresh)

    def on_item_clicked(self, node: QTreeWidgetItem, _col: int):
        it = self.by_id.get(node.data(0, ROLE_ITEM))
        if not it or not it.pos:
            return
        cid = int(it.category[1:])
        idx = self.cmb_chapter.findData(cid)
        if idx >= 0 and idx != self.cmb_chapter.currentIndex():
            self.chk_auto_chapter.setChecked(False)
            self.cmb_chapter.setCurrentIndex(idx)
        self.layer_checks[it.layer].setChecked(True)
        self.map.focus_world(it.pos[0], it.pos[1])

    def on_map_chapter_changed(self, _idx: int):
        self._apply_map_chapter()
        self._save_settings()
        self.refresh()

    def on_context_menu(self, point):
        node = self.tree.itemAt(point)
        item_id = node.data(0, ROLE_ITEM) if node else None
        if not item_id or item_id not in self.manual:
            return
        menu = QMenu(self)
        act = menu.addAction("Revenir à la détection automatique")
        if menu.exec(self.tree.viewport().mapToGlobal(point)) == act:
            self.manual.pop(item_id, None)
            gamefiles.save_json("progress.json", self.manual)
            self.refresh()

    def on_layer_toggled(self, key: str, on: bool):
        self.map.set_layer_visible(key, on)
        self._save_settings()

    def on_map_done_toggled(self, on: bool):
        self.map.set_show_done(on)
        self._save_settings()

    def choose_save(self):
        start = self.data_dir or ""
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir une sauvegarde de GTA", start,
                                              "Sauvegarde GTA (PLAYER_A.DAT);;Tous (*)")
        if path:
            self.settings["save_path"] = path
            self._save_settings()
            self.source.set_save_path.emit(path)

    def choose_data_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Dossier de GTA London 1969 (ou son dossier GTADATA\\UK)",
                                                self.data_dir or "")
        if not path:
            return
        found = gamefiles.locate_data_dir(path)
        if not found:
            QMessageBox.warning(self, APP_NAME, "Je ne trouve pas MISSUK.INI et UK.CMP dans ce "
                                                "dossier ni dans son sous-dossier GTADATA\\UK.")
            return
        self.settings["data_dir"] = found
        self.settings.pop("save_path", None)
        self._save_settings()
        QMessageBox.information(self, APP_NAME, "Dossier enregistré. Relance l'application pour "
                                                "relire les missions et les cartes.")

    def clear_live(self):
        name = self.current_player_name()
        if not name or name not in self.live_store:
            QMessageBox.information(self, APP_NAME, "Aucun résultat enregistré pour ce joueur.")
            return
        if QMessageBox.question(self, APP_NAME, f"Oublier les missions, kill frenzies et scores vus "
                                                f"en jeu pour {name} ?") == QMessageBox.Yes:
            self.live_store.pop(name, None)
            gamefiles.save_json("live.json", self.live_store)
            self.refresh()

    def clear_manual(self):
        if QMessageBox.question(self, APP_NAME, "Effacer toutes les coches manuelles ?") \
                == QMessageBox.Yes:
            self.manual.clear()
            gamefiles.save_json("progress.json", self.manual)
            self.refresh()

    def show_diagnostics(self):
        lines = []
        s = self.snap
        if not s:
            lines.append("Pas de partie en cours lue (version Windows ou DOSBox).")
        else:
            lines.append(f"Source : {s.label}")
            for k, v in s.diagnostics.items():
                lines.append(f"  {k} : {v}")
            lines.append(f"Joueur : {s.player_name}   position (cases) : {s.player}")
            lines.append(f"Score : {s.score}   multiplicateur : {s.multiplier}   vies : {s.lives}")
            lines.append(f"Compteurs du chapitre : {s.counter_key}  → chapitre {self.live_chapter}")
            lines.append(f"Missions réussies : {s.missions_done}   kill frenzies : {s.frenzies_done}")
        lines.append("")
        sv = self.save_snap
        if sv and sv.players:
            lines.append(f"Sauvegarde : {self.source.worker.save_path}  (joueur courant n°{sv.current_player})")
            for p in sv.players:
                if p.name:
                    lines.append(f"  {p.name:<16} scores {p.scores}  terminés {p.done}")
        else:
            lines.append("Sauvegarde : non lue")
        lines.append("")
        lines.append("Résultats vus en jeu (live.json) :")
        for name, chapters in self.live_store.items():
            lines.append(f"  {name} : {chapters}")
        lines.append("")
        lines.append(f"Dossier du jeu : {self.data_dir}")
        lines.append(f"Dossier des données : {gamefiles.app_dir()}")
        for ch in self.chapters.values():
            lines.append(f"  [{ch['id']}] {ch['city']} {ch['name']} : {ch['missions']} missions, "
                         f"{ch['frenzies']} kill frenzies, objectif {ch['target']}, "
                         f"{len(ch['starts'])} départs, {len(ch['frenzy_spots'])} kill frenzies placées")

        dlg = QDialog(self)
        dlg.setWindowTitle("Diagnostic")
        dlg.resize(760, 640)
        lay = QVBoxLayout(dlg)
        txt = QPlainTextEdit("\n".join(lines))
        txt.setReadOnly(True)
        txt.setFont(QFont("Consolas", 9))
        lay.addWidget(txt)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dlg.reject)
        btn_copy = buttons.addButton("Copier", QDialogButtonBox.ActionRole)
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(txt.toPlainText()))
        lay.addWidget(buttons)
        dlg.exec()

    def show_about(self):
        QMessageBox.about(self, APP_NAME, (
            f"<b>{APP_NAME} {__version__}</b><br><br>"
            "Checklist de GTA London 1969, chapitre par chapitre.<br>"
            "Lit la partie en cours, version Windows ou DOSBox (lecture seule), et la sauvegarde PLAYER_A.DAT.<br><br>"
            "Les missions, les kill frenzies et les cartes sont tirées de tes fichiers de jeu."))

    def _save_settings(self):
        self.settings["hide_done"] = self.chk_hide_done.isChecked()
        self.settings["map_show_done"] = self.chk_map_done.isChecked()
        self.settings["auto_chapter"] = self.chk_auto_chapter.isChecked()
        self.settings["map_chapter"] = self.cmb_chapter.currentData()
        self.settings["hidden_layers"] = [k for k, cb in self.layer_checks.items() if not cb.isChecked()]
        stored = gamefiles.load_json("settings.json", {})
        stored.update(self.settings)
        gamefiles.save_json("settings.json", stored)

    def closeEvent(self, event):
        self._save_settings()
        self.source.stop()
        super().closeEvent(event)
