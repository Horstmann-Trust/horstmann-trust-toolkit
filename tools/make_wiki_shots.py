"""Render wiki screenshots of both apps on the demo studbook.

    python tools/make_wiki_shots.py <outdir>

Loads sample_exports/demo.zims, then grabs selected tabs from each
app's MainWindow as PNGs for the wiki. Runs the NATIVE Qt platform —
QT_QPA_PLATFORM=offscreen has no font engine on Windows and renders
text as boxes. Instead each window is shown positioned off-screen so
all real showEvent/first-paint logic runs.
"""
import os
import sys
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
DEMO = os.path.join(ROOT, "sample_exports", "demo.zims")

SIZE = (1360, 850)
OFFSCREEN_POS = (-32000, -32000)  # native window parked off the desktop


def shoot(app, mw, name, outdir, settle=6):
    mw.repaint()
    for _ in range(settle):
        app.processEvents()
        time.sleep(0.05)
    path = os.path.join(outdir, name)
    mw.grab().save(path)
    print("saved", path)


def _mute_message_boxes():
    """Offscreen runs can never click a modal QMessageBox — replace the
    statics with stdout prints so load-time notes don't hang the run."""
    from PySide6.QtWidgets import QMessageBox
    shown = lambda *a, **k: print("  [msgbox]",
                                  a[-2] if len(a) >= 2 else k)
    QMessageBox.information = staticmethod(shown)
    QMessageBox.warning = staticmethod(shown)
    QMessageBox.critical = staticmethod(shown)
    QMessageBox.about = staticmethod(shown)
    QMessageBox.question = staticmethod(
        lambda *a, **k: QMessageBox.Yes)


def main(outdir):
    os.makedirs(outdir, exist_ok=True)
    _mute_message_boxes()
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv)

    # --- StudbookQC -------------------------------------------------
    from ht_qc.app import STYLESHEET, MainWindow as QCMain
    app.setStyleSheet(STYLESHEET)
    mw = QCMain()
    mw.resize(*SIZE)
    mw.move(*OFFSCREEN_POS)
    mw.show()
    mw.load(DEMO)
    wanted = {"Get started": "studbookqc-getstarted.png",
              "Validate": "studbookqc-validate.png",
              "Clean": "studbookqc-clean.png",
              "Zoo queries": "studbookqc-queries.png",
              "Diff exports": "studbookqc-diff.png",
              "Convert": "studbookqc-convert.png"}
    for i in range(mw.tabs.count()):
        name = wanted.get(mw.tabs.tabText(i))
        if name:
            mw.tabs.setCurrentIndex(i)
            shoot(app, mw, name, outdir)
    mw.close()
    mw.deleteLater()
    app.processEvents()

    # --- PedigreeGen ------------------------------------------------
    from ht_gen.app import MainWindow as GenMain
    mw = GenMain()
    mw.resize(*SIZE)
    mw.move(*OFFSCREEN_POS)
    mw.show()
    mw.load(DEMO)
    wanted = {"Animals (F & MK)": "pedgen-animals.png",
              "Breeding suggestions": "pedgen-suggestions.png",
              "Mate matrix": "pedgen-matematrix.png",
              "Founders": "pedgen-founders.png",
              "GD projection": "pedgen-gdprojection.png",
              "Demographics": "pedgen-demographics.png",
              "3D map": "pedgen-3dmap.png",
              "Programme": "pedgen-programme.png",
              "AI report": "pedgen-ai.png"}
    for i in range(mw.tabs.count()):
        name = wanted.get(mw.tabs.tabText(i))
        if name:
            mw.tabs.setCurrentIndex(i)
            shoot(app, mw, name, outdir, settle=10)
    mw.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "wiki_shots")
