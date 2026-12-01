"""Studbook QC — Horstmann Trust Toolkit: studbook data-quality tool."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QApplication, QFileDialog, QMainWindow,
                               QMessageBox, QTabWidget)

from .parsers import load_studbook
from .tabs import (ValidateTab, CleanTab, QueriesTab, DiffTab,
                   ConvertTab, GuideTab)
from ht_ai.briefing import qc_briefing
from ht_ai.report_tab import ReportTab

STYLESHEET = """
QPushButton {
    border: 1px solid #555;
    border-radius: 4px;
    padding: 5px 14px;
    background-color: #f2f2f2;
}
QPushButton:hover  { background-color: #e6e6e6; border-color: #333; }
QPushButton:pressed { background-color: #d5d5d5; }
QPushButton:disabled { color: #888; border-color: #aaa; background: #f7f7f7; }

QLineEdit, QComboBox, QSpinBox {
    border: 1px solid #555;
    border-radius: 3px;
    padding: 3px 6px;
    background: #ffffff;
    selection-background-color: #2a6fb0;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: #2a6fb0; }
QComboBox::drop-down { border-left: 1px solid #555; width: 20px; }
QComboBox::down-arrow {
    width: 0; height: 0;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 6px solid #444;
}
QComboBox::down-arrow:disabled { border-top-color: #aaa; }
QSpinBox::up-button, QSpinBox::down-button {
    border-left: 1px solid #555; width: 16px;
}
QComboBox:disabled, QLineEdit:disabled {
    color: #888; border-color: #aaa; background: #f7f7f7;
}

QTableWidget, QTableView, QListWidget, QPlainTextEdit {
    border: 1px solid #555;
    gridline-color: #c5c5c5;
}
QHeaderView::section {
    border: 1px solid #555;
    background: #e4e4e4;
    padding: 4px 6px;
}

QGroupBox {
    border: 1px solid #777;
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 6px;
}
QFrame#StepBox {
    border: 1px solid #777;
    border-radius: 4px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
}

QTabWidget::pane { border: 1px solid #555; top: -1px; }
QTabBar::tab {
    border: 1px solid #555;
    border-bottom: none;
    padding: 6px 16px;
    margin-right: 2px;
    background: #e4e4e4;
}
QTabBar::tab:selected { background: #ffffff; }
QTabBar::tab:hover { background: #efefef; }

QScrollArea { border: none; }
QCheckBox { spacing: 6px; }
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Studbook QC — Horstmann Trust Toolkit")
        self.resize(1280, 820)
        self.sb = None
        self._proj_path = None
        self._proj_dirty = False

        open_act = QAction("&Open studbook…", self)
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self.open_file)
        proj_open = QAction("Open proj&ect…", self)
        proj_open.setShortcut("Ctrl+Shift+O")
        proj_open.triggered.connect(self.open_project)
        save_act = QAction("&Save project", self)
        save_act.setShortcut("Ctrl+S")
        save_act.triggered.connect(self.save_project)
        save_as_act = QAction("Save project &as…", self)
        save_as_act.triggered.connect(self.save_project_as)
        quit_act = QAction("&Quit", self)
        quit_act.triggered.connect(self.close)
        m = self.menuBar().addMenu("&File")
        m.addAction(open_act)
        m.addSeparator()
        m.addAction(proj_open)
        m.addAction(save_act)
        m.addAction(save_as_act)
        m.addSeparator()
        m.addAction(quit_act)

        guide_act = QAction("&Walkthrough / guide", self)
        guide_act.triggered.connect(lambda: self.tabs.setCurrentIndex(0))
        help_act = QAction("&Help, FAQ && support…", self)
        help_act.setShortcut("F1")
        help_act.triggered.connect(self.show_help)
        about_act = QAction("&About…", self)
        about_act.triggered.connect(self.about)
        hm = self.menuBar().addMenu("&Help")
        hm.addAction(help_act)
        hm.addAction(guide_act)
        hm.addAction(about_act)

        self.tabs = QTabWidget()
        self.tab_widgets = [GuideTab(self), ValidateTab(self), CleanTab(self),
                            QueriesTab(self), DiffTab(self), ConvertTab(self)]
        for w, name in zip(self.tab_widgets,
                           ["Get started", "Validate", "Clean",
                            "Zoo queries", "Diff exports", "Convert"]):
            self.tabs.addTab(w, name)
        self.ai_tab = ReportTab(self._qc_briefing, "StudbookQC-AI",
                                entity_provider=lambda: self.sb)
        self.tabs.addTab(self.ai_tab, "AI report")
        self.setCentralWidget(self.tabs)
        self.statusBar().showMessage("Open a .zims or .ped file to begin")

    def showEvent(self, event):
        super().showEvent(event)
        s = QSettings("HorstmannTrust", "StudbookQC")
        if s.value("welcomed") != "1":
            s.setValue("welcomed", "1")
            QMessageBox.information(
                self, "Welcome to Studbook QC",
                "This tool prepares studbook exports for analysis in PMx.\n\n"
                "The 'Get started' tab walks you through the whole process "
                "step by step: open a file → check it → apply safe fixes → "
                "save a clean file for PMx.\n\n"
                "Press F1 any time to return to the guide.")

    def show_help(self):
        from .helpbrowser import show_help
        show_help("StudbookQC", self)

    def about(self):
        from .build_info import VERSION, ENGINE_BUILD, BUILD_DATE
        QMessageBox.about(
            self, "About Studbook QC",
            "Studbook QC — Horstmann Trust Toolkit.\n\n"
            "Reads .zims (ZIMS for Studbooks), .ped (PM2000/PopLink) and "
            "SPARKS exchange files; checks them against PMx's own data "
            "rules; and helps you fix problems before import.\n\n"
            "PMx itself is © Species Conservation Toolkit Initiative. "
            "This is an independent companion tool.\n\n"
            f"Version {VERSION}\n"
            f"Build {ENGINE_BUILD} · {BUILD_DATE}")

    def open_file(self):
        from .openwizard import choose_files
        for path in choose_files(self):
            if path.lower().endswith(".sqcproj"):
                self._open_project_path(path)
            else:
                self.load(path)

    def load(self, path):
        from .parsers import (detect_format, load_zip, merge_events,
                              parse_census)
        try:
            if path.lower().endswith(".zip"):
                self.sb, notes = load_zip(path)
                self._prog_blob = None
                self.statusBar().showMessage(
                    f"Loaded {path} — " + "; ".join(notes))
                self.refresh_all()
                return
            fmt = detect_format(path)
            if fmt == "moves":
                if not self.sb:
                    self.statusBar().showMessage(
                        "Load a studbook first, then merge the moves "
                        "export")
                    return
                n, unmatched = merge_events(self.sb, path)
                self.statusBar().showMessage(
                    f"Merged event-window data for {n} animals from "
                    f"{path}" +
                    (f" ({len(unmatched)} IDs not in studbook)"
                     if unmatched else ""))
                self.refresh_all()
                return
            if fmt == "census":
                if not self.sb:
                    self.statusBar().showMessage(
                        "Load a studbook first, then add the census "
                        "file")
                    return
                self.sb.census = parse_census(path)
                self.sb.aux_files.append(path)
                self.statusBar().showMessage(
                    f"Loaded census: {len(self.sb.census)} years from "
                    f"{path}")
                self.refresh_all()
                return
            self.sb = load_studbook(path)
            self._prog_blob = None    # dataset replaced — programme
                                      # state no longer applies
        except Exception as ex:
            self.statusBar().showMessage(f"Failed to load {path}: {ex}")
            return
        self.statusBar().showMessage(
            f"Loaded {path} — {len(self.sb.animals)} animals "
            f"({self.sb.source_format})")
        self.refresh_all()

    def refresh_all(self):
        self._proj_dirty = True
        for w in self.tab_widgets:
            if hasattr(w, "on_studbook_loaded"):
                w.on_studbook_loaded()

    # ------------------------------------------------------------------
    # Projects — optional .sqcproj save/load
    # ------------------------------------------------------------------
    def open_project(self):
        from . import project as proj
        path, _ = QFileDialog.getOpenFileName(
            self, "Open project", "", proj.FILTER)
        if path:
            self._open_project_path(path)

    def _open_project_path(self, path):
        from . import project as proj
        try:
            stud, aux, manifest, contacts, prog_path = \
                proj.extract_project(path)
        except Exception as ex:
            QMessageBox.critical(self, "Open project failed", str(ex))
            return
        # programme (EEP) state belongs to PedigreeGen — keep the
        # opaque payload so a QC-side save doesn't silently drop it
        self._prog_blob = None
        if prog_path:
            try:
                self._prog_blob = open(prog_path,
                                       encoding="utf-8").read()
            except OSError:
                pass
        sb = proj.load_state(stud)          # working-state member?
        if sb is not None:
            self.sb = sb
            self.refresh_all()
        else:
            self.load(stud)                 # old-format source file
            if not self.sb or getattr(self.sb, "path", "") != stud:
                return                      # member failed to load
        for p in aux:
            self.load(p)
        n = proj.restore_contacts(contacts)
        self._proj_path = path
        self._proj_dirty = False
        self.statusBar().showMessage(
            f"Opened project {os.path.basename(path)}"
            + (f" — {n} zoo contacts imported" if n else ""))

    def save_project(self):
        if not self.sb:
            self.statusBar().showMessage(
                "Nothing to save — open a studbook first")
            return
        if not self._proj_path:
            self.save_project_as()
            return
        self._write_project(self._proj_path)

    def save_project_as(self):
        if not self.sb:
            self.statusBar().showMessage(
                "Nothing to save — open a studbook first")
            return
        from . import project as proj
        path, _ = QFileDialog.getSaveFileName(
            self, "Save project", "", proj.FILTER)
        if not path:
            return
        if not path.lower().endswith(proj.EXT):
            path += proj.EXT
        self._write_project(path)

    def _write_project(self, path):
        from . import project as proj
        try:
            proj.save_project(path, self.sb,
                              contacts=proj.dump_contacts(),
                              app_name="StudbookQC",
                              prog=getattr(self, "_prog_blob", None))
        except Exception as ex:
            QMessageBox.critical(self, "Save failed", str(ex))
            return
        self._proj_path = path
        self._proj_dirty = False
        self.statusBar().showMessage(f"Saved project to {path}")

    def closeEvent(self, event):
        if self.sb and self._proj_dirty:
            btn = QMessageBox.question(
                self, "Save as project?",
                "You haven't saved this session as a project.\n\n"
                "A project (.sqcproj) keeps the studbook, merged "
                "files and zoo contacts together so you can reopen "
                "the same state later — it's optional.",
                QMessageBox.Save | QMessageBox.Discard
                | QMessageBox.Cancel, QMessageBox.Save)
            if btn == QMessageBox.Cancel:
                event.ignore()
                return
            if btn == QMessageBox.Save:
                self.save_project()
                if self._proj_dirty:      # save cancelled or failed
                    event.ignore()
                    return
        event.accept()

    def _qc_briefing(self, full_pedigree=False):
        if not self.sb:
            return None
        issues = self.tab_widgets[1].issues
        if not issues:
            from .checks import run_checks
            issues = run_checks(self.sb)
        return qc_briefing(self.sb, issues,
                           full_pedigree=full_pedigree)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Studbook QC")
    app.setStyleSheet(STYLESHEET)
    mw = MainWindow()
    mw.show()
    if len(sys.argv) > 1:
        mw.load(sys.argv[1])
    sys.exit(app.exec())
