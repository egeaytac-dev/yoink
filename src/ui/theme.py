"""
Theme loader for the PySide6 application.

Loads a dark QPalette and a QSS stylesheet located next to this file
(`styles.qss`). Call `apply_theme(app)` after creating `QApplication`.
"""
from pathlib import Path
from PySide6.QtGui import QPalette, QColor, QFont
from PySide6.QtCore import Qt


def apply_theme(app):
    """Apply a dark palette and load the bundled QSS stylesheet."""
    try:
        # Prefer system font (Segoe UI on Windows) for compact, readable UI
        font = QFont("Segoe UI", 9)
        app.setFont(font)
    except Exception:
        pass

    p = QPalette()
    # Base colors
    p.setColor(QPalette.Window, QColor("#0B0F14"))
    p.setColor(QPalette.WindowText, QColor("#E6EEF3"))
    p.setColor(QPalette.Base, QColor("#071018"))
    p.setColor(QPalette.AlternateBase, QColor("#0F1720"))
    p.setColor(QPalette.ToolTipBase, QColor("#E6EEF3"))
    p.setColor(QPalette.ToolTipText, QColor("#E6EEF3"))
    p.setColor(QPalette.Text, QColor("#E6EEF3"))
    p.setColor(QPalette.Button, QColor("#0F1720"))
    p.setColor(QPalette.ButtonText, QColor("#E6EEF3"))
    p.setColor(QPalette.BrightText, QColor("#EF4444"))
    p.setColor(QPalette.Highlight, QColor("#EF4444"))
    p.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))

    # Apply palette
    try:
        app.setPalette(p)
    except Exception:
        pass

    # Load QSS stylesheet if present
    try:
        base = Path(__file__).resolve().parent
        qss_path = base / "styles.qss"
        if qss_path.exists():
            qss = qss_path.read_text(encoding='utf-8')
            app.setStyleSheet(qss)
    except Exception:
        pass
