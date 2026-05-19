import sys
from pathlib import Path

# Ensure src is on sys.path when running from project root
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

try:
    from ui.app import MainWindow
    from ui.theme import apply_theme
    from PySide6 import QtWidgets
except Exception:
    MainWindow = None
    QtWidgets = None
    apply_theme = None


def main():
    if QtWidgets and MainWindow:
        app = QtWidgets.QApplication(sys.argv)
        # Apply the app-wide theme (loads QPalette + styles.qss)
        try:
            if apply_theme:
                apply_theme(app)
        except Exception:
            pass
        win = MainWindow()
        win.show()
        sys.exit(app.exec())
    else:
        print("GUI dependencies not available. Run `pip install -r requirements.txt` and ensure PySide6 is installed.")


if __name__ == '__main__':
    main()
