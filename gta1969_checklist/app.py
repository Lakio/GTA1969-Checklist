"""Démarrage : lecture des fichiers du jeu (missions, cartes), puis fenêtre."""

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QSplashScreen

from . import APP_NAME, gamefiles
from .ui_main import MainWindow


def resource(rel: str) -> Path:
    """Fichier fourni avec l'appli (dans l'exe PyInstaller ou à côté des sources)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


def apply_theme(app: QApplication) -> None:
    """Thème sombre sobre, indépendant du thème Windows."""
    app.setStyle("Fusion")
    p = QPalette()
    colors = {
        QPalette.Window: "#1f2329", QPalette.WindowText: "#e6e6e6",
        QPalette.Base: "#16191d", QPalette.AlternateBase: "#1c2025",
        QPalette.Text: "#e6e6e6", QPalette.Button: "#2a2f36", QPalette.ButtonText: "#e6e6e6",
        QPalette.ToolTipBase: "#2a2f36", QPalette.ToolTipText: "#f0f0f0",
        QPalette.Highlight: "#3d6b4f", QPalette.HighlightedText: "#ffffff",
        QPalette.PlaceholderText: "#7d8590", QPalette.Link: "#6fcf97",
    }
    for role, color in colors.items():
        p.setColor(role, QColor(color))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7280"))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7280"))
    app.setPalette(p)
    app.setStyleSheet("""
        QToolTip { border: 1px solid #3a4049; padding: 4px; }
        QTreeWidget { border: 1px solid #2c3138; }
        QTreeWidget::item { padding: 2px 0; }
        QHeaderView::section { background: #2a2f36; border: 0; border-right: 1px solid #1f2329;
                               padding: 4px 6px; }
        QProgressBar { border: 1px solid #3a4049; border-radius: 4px; background: #16191d;
                       text-align: center; height: 18px; }
        QProgressBar::chunk { background: #3f8f5f; border-radius: 3px; }
        QLineEdit, QComboBox { border: 1px solid #3a4049; border-radius: 4px; padding: 4px 6px;
                               background: #16191d; }
        QPushButton { border: 1px solid #3a4049; border-radius: 4px; padding: 4px 10px;
                      background: #2a2f36; }
        QPushButton:hover { background: #343a42; }
        QGraphicsView { border: 1px solid #2c3138; }
    """)


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(resource("assets/icon.ico"))))
    apply_theme(app)

    data_dir = gamefiles.find_data_dir()
    if not data_dir:
        QMessageBox.information(None, APP_NAME, (
            "Dossier de GTA London 1969 introuvable.\n\n"
            "Indique le dossier du jeu (celui qui contient GTADATA\\UK, ou pour la version DOSBox "
            "le dossier qui contient C\\GTA\\GTADATA\\UK). Il sert à lire les missions, les kill "
            "frenzies, les cartes et la sauvegarde. Tu peux annuler : la lecture du jeu en "
            "cours fonctionnera quand même, mais sans liste ni carte."))
        chosen = QFileDialog.getExistingDirectory(None, "Dossier de GTA London 1969")
        data_dir = gamefiles.locate_data_dir(chosen)
        if data_dir:
            settings = gamefiles.load_json("settings.json", {})
            settings["data_dir"] = data_dir
            gamefiles.save_json("settings.json", settings)

    pix = QPixmap(460, 140)
    pix.fill(QColor("#1e272e"))
    splash = QSplashScreen(pix)
    splash.setFont(QFont(app.font().family(), 11))
    splash.show()

    def say(text):
        splash.showMessage(text, Qt.AlignBottom | Qt.AlignHCenter, QColor("white"))
        QApplication.processEvents()

    game_data = gamefiles.load_game_data(data_dir, say)
    win = MainWindow(data_dir, game_data)
    win.show()
    splash.finish(win)
    return app.exec()
