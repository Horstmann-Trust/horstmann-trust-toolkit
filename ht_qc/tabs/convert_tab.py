"""Convert tab — between .zims, .ped, exchange.csv and Lineage export."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ..parsers import (detect_format, load_studbook, write_lineage,
                       write_ped, write_zims, ZIMS_COLUMNS)

TARGETS = [
    ("ZIMS studbook (.zims)", "zims"),
    ("PM2000/PopLink pedigree (.ped)", "ped"),
    ("Lineage export (.csv)", "lineage"),
]


class ConvertTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.sb = None

        bar = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("Input studbook file")
        b = QPushButton("…"); b.clicked.connect(self.pick)
        self.fmt_label = QLabel("—")
        self.target = QComboBox()
        self.target.addItems([t[0] for t in TARGETS])
        self.btn_go = QPushButton("Convert & save…")
        self.btn_go.clicked.connect(self.run)
        bar.addWidget(QLabel("Input:")); bar.addWidget(self.path)
        bar.addWidget(b); bar.addWidget(QLabel("Detected:"))
        bar.addWidget(self.fmt_label)
        bar.addWidget(QLabel("Output:")); bar.addWidget(self.target)
        bar.addWidget(self.btn_go)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("Preview of converted output")

        lay = QVBoxLayout(self)
        lay.addLayout(bar)
        lay.addWidget(self.preview)

    def pick(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "Choose studbook file", "",
            "Studbook files (*.zims *.ped *.csv);;All files (*)")
        if not p:
            return
        self.path.setText(p)
        try:
            self.fmt_label.setText(detect_format(p))
            self.sb = load_studbook(p)
        except Exception as ex:
            self.fmt_label.setText(f"error: {ex}")

    def run(self):
        if not self.sb:
            if self.path.text():
                self.pick()
            if not self.sb:
                return
        target = TARGETS[self.target.currentIndex()][1]
        ext = {"zims": ".zims", "ped": ".ped", "lineage": ".csv"}[target]
        out, _ = QFileDialog.getSaveFileName(
            self, "Save converted file", f"converted{ext}",
            "Studbook files (*.zims *.ped *.csv)")
        if not out:
            return
        try:
            if target == "zims":
                self.sb.columns = ZIMS_COLUMNS
                write_zims(self.sb, out)
            elif target == "ped":
                # no explicit date: preserves a recorded analysis
                # date from the source, else stamps today's
                write_ped(self.sb, out)
            else:
                write_lineage(self.sb, out)
        except Exception as ex:
            self.mw.statusBar().showMessage(f"Convert failed: {ex}")
            return
        with open(out, "r", encoding="utf-8", errors="replace") as fh:
            self.preview.setPlainText("".join(fh.readlines()[:60]))
        self.mw.statusBar().showMessage(f"Wrote {out}")
