"""Reusable 'AI report' tab — generates a briefing pack and asks a local
Ollama server to interpret it. Used by both companion apps."""
from __future__ import annotations

import re
import threading
import time

from PySide6.QtCore import QObject, QSettings, Qt, QUrl, QUrlQuery, Signal
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView,
                               QCheckBox, QLabel, QLineEdit,
                               QPlainTextEdit, QProgressBar, QPushButton,
                               QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ht_qc.models import is_placeholder_location
from . import ollama
from .actions import attach_data, draft_email, parse_report
from .anonymize import Anonymizer


class ReportTab(QWidget):
    """Parent supplies `briefing_provider()` -> markdown str (or None),
    and optionally `entity_provider()` -> the loaded Studbook, used to
    anonymize identifiers in the copy-for-external-AI path."""

    def __init__(self, briefing_provider, settings_key: str,
                 entity_provider=None):
        super().__init__()
        self.briefing_provider = briefing_provider
        self.entity_provider = entity_provider
        self.anonymizer = Anonymizer.load()
        self.settings = QSettings("HorstmannTrust", settings_key)
        self._thread = None
        self._cancel = False
        self._started = 0.0
        self._chars = 0

        top = QHBoxLayout()
        top.addWidget(QLabel("Endpoint:"))
        self.host_edit = QLineEdit(
            self.settings.value("host", ollama.DEFAULT_HOST))
        self.host_edit.setMaximumWidth(220)
        top.addWidget(self.host_edit)
        top.addWidget(QLabel("Model:"))
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(220)
        saved = self.settings.value("model", "")
        if saved:
            self.model_combo.addItem(saved)
            self.model_combo.setCurrentText(saved)
        top.addWidget(self.model_combo)
        self.btn_models = QPushButton("Refresh models")
        self.btn_models.clicked.connect(self.refresh_models)
        top.addWidget(self.btn_models)
        top.addStretch(1)
        top_w = QWidget(); top_w.setLayout(top)

        act = QHBoxLayout()
        self.btn_gen = QPushButton("Generate report (local AI)")
        self.btn_gen.clicked.connect(self.generate)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_copy_brief = QPushButton("Copy briefing (anonymized)")
        self.btn_copy_brief.clicked.connect(self.copy_briefing)
        self.btn_import = QPushButton("Import AI report (paste)")
        self.btn_import.setToolTip(
            "Reads the AI's report from the clipboard — copy the "
            "reply in your AI tool, then click here. Falls back to a "
            "file picker if the clipboard is empty.")
        self.btn_import.clicked.connect(self.import_report)
        self.btn_copy = QPushButton("Copy report")
        self.btn_copy.clicked.connect(self.copy_report)
        self.btn_save = QPushButton("Save report…")
        self.btn_save.clicked.connect(self.save_report)
        self.chk_ped = QCheckBox("Include full pedigree")
        self.chk_ped.setToolTip(
            "Append every animal's pedigree row to the briefing — "
            "much larger, but lets the AI trace error propagation")
        for b in (self.btn_gen, self.btn_stop, self.btn_copy_brief,
                  self.btn_import, self.btn_copy, self.btn_save,
                  self.chk_ped):
            act.addWidget(b)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)          # indeterminate marquee
        self.busy.setFixedWidth(160)
        self.busy.setFixedHeight(12)
        self.busy.setTextVisible(False)
        self.busy.hide()
        act.addWidget(self.busy)
        self.status = QLabel("")
        act.addStretch(1); act.addWidget(self.status)
        act_w = QWidget(); act_w.setLayout(act)

        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setPlaceholderText(
            "The generated report will appear here.\n\n"
            "Requires a local Ollama server (https://ollama.com) with at "
            "least one model, e.g.:  ollama pull llama3.2\n"
            "Or use 'Copy briefing for any AI' and paste it into ChatGPT, "
            "Claude, LM Studio, etc.")

        self.actions_box = QGroupBox(
            "Action plan (extracted from the report)")
        ab = QVBoxLayout(self.actions_box)
        self.actions_tbl = QTableWidget(0, 7)
        self.actions_tbl.setHorizontalHeaderLabels(
            ["Check / action", "Detail", "Affected animals",
             "Recommended action", "Who fixes it", "Conf.", ""])
        self.actions_tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.actions_tbl.setWordWrap(True)
        self.actions_tbl.verticalHeader().setVisible(False)
        self.actions_tbl.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.Stretch)
        ab.addWidget(self.actions_tbl)
        self.actions_box.hide()

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.out)
        split.addWidget(self.actions_box)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)

        lay = QVBoxLayout(self)
        lay.addWidget(top_w)
        lay.addWidget(act_w)
        lay.addWidget(split, 1)

        self.refresh_models()

    # ------------------------------------------------------------------
    def refresh_models(self):
        host = self.host_edit.text().strip() or ollama.DEFAULT_HOST
        current = self.model_combo.currentText()
        self.model_combo.clear()
        models = ollama.list_models(host)
        if models:
            self.model_combo.addItems(models)
            if current in models:
                self.model_combo.setCurrentText(current)
            self.status.setText(f"{len(models)} local model(s) found")
        else:
            if current:
                self.model_combo.addItem(current)
            else:
                self.model_combo.addItem(ollama.DEFAULT_MODEL)
            self.status.setText(
                "No local models found — is Ollama running? "
                "Try: ollama pull llama3.2")

    def _briefing(self):
        if not self.briefing_provider:
            return None
        return self.briefing_provider(
            full_pedigree=self.chk_ped.isChecked())

    def copy_briefing(self):
        text = self._briefing()
        if not text:
            self.status.setText("Load a studbook first")
            return
        sb = self.entity_provider() if self.entity_provider else None
        if sb is not None:
            text, counts = self.anonymizer.anonymize(text, sb)
            detail = ", ".join(f"{n} {c.lower()}"
                               for c, n in sorted(counts.items()))
        else:
            detail = "no studbook loaded — nothing masked"
        from PySide6.QtWidgets import QApplication, QMessageBox
        QApplication.clipboard().setText(text)
        self.status.setText(
            f"Anonymized briefing copied ({detail}) — paste into any AI, "
            f"then 'Import AI report' to restore the real names")
        QMessageBox.information(
            self, "Briefing copied",
            f"The anonymized briefing is on the clipboard "
            f"({len(text):,} characters).\n\n"
            f"Identifiers replaced: {detail}.\n\n"
            "Paste it into your AI, copy its reply, then use 'Import "
            "AI report (paste)' here to restore the real names.")

    def import_report(self):
        from PySide6.QtWidgets import QApplication
        text = QApplication.clipboard().text()
        source = "clipboard"
        if not text.strip():
            path, _ = QFileDialog.getOpenFileName(
                self, "Import AI report", "",
                "Reports (*.md *.txt);;All files (*)")
            if not path:
                return
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            source = path
        # The briefing may have been copied from another window (or the
        # other app) after this tab loaded its map — always restore
        # against the persisted map, not the startup snapshot.
        self.anonymizer = Anonymizer.load()
        restored, n = self.anonymizer.restore(text)
        self.out.setPlainText(restored)
        self._populate_actions(restored)
        leftover = self.anonymizer.unresolved(restored)
        if n:
            msg = (f"Imported from {source} — restored {n} "
                   f"placeholder(s)")
            if leftover:
                msg += (f"; not in map: "
                        f"{', '.join(leftover[:8])}")
            self.status.setText(msg)
        elif leftover:
            self.status.setText(
                f"Imported from {source} — found placeholder(s) "
                f"{', '.join(leftover[:8])} but none are in the saved "
                "map. Copy an anonymized briefing first (map is built "
                "at copy time).")
        else:
            self.status.setText(
                f"Imported from {source} — no placeholders found "
                "(was this report anonymized?)")

    def copy_report(self):
        if self.out.toPlainText():
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(self.out.toPlainText())
            self.status.setText("Report copied")

    def save_report(self):
        if not self.out.toPlainText():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save AI report", "report.md",
            "Markdown (*.md);;Text (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.out.toPlainText())
            self.status.setText(f"Saved {path}")

    # ------------------------------------------------------------------
    def generate(self):
        if self._thread and self._thread.is_alive():
            return
        text = self._briefing()
        if not text:
            self.status.setText("Load a studbook first")
            return
        host = self.host_edit.text().strip() or ollama.DEFAULT_HOST
        model = self.model_combo.currentText().strip()
        if not model:
            self.status.setText("Pick a model first")
            return
        self.settings.setValue("host", host)
        self.settings.setValue("model", model)
        self.btn_gen.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.busy.show()
        self.out.clear()
        self._cancel = False
        self._chars = 0
        self._started = time.time()
        self.status.setText(
            "Waiting for first token — a large model can take ~1 min "
            "to load into memory…")
        self._sig = _Signal()
        self._sig.token.connect(self._append)
        self._sig.done.connect(self._finished)

        def work():
            try:
                ollama.generate(
                    host, model, text,
                    on_token=lambda c: self._on_token(c))
                self._sig.done.emit("")
            except _Cancelled:
                self._sig.done.emit("__cancelled__")
            except Exception as ex:
                self._sig.done.emit(str(ex))

        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def _stop(self):
        self._cancel = True
        self.status.setText("Stopping…")

    def _on_token(self, chunk):
        if self._cancel:
            raise _Cancelled()
        self._chars += len(chunk)
        self._sig.token.emit(chunk)

    def _append(self, chunk):
        cursor = self.out.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.out.setTextCursor(cursor)
        self.out.insertPlainText(chunk)
        elapsed = int(time.time() - self._started)
        self.status.setText(
            f"Generating… {self._chars:,} chars · {elapsed}s")

    def _finished(self, err):
        self.btn_gen.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.busy.hide()
        if err == "__cancelled__":
            self.status.setText("Stopped")
        elif err:
            self.status.setText(f"Generation failed: {err}")
        else:
            self.status.setText(f"Done — {self._chars:,} chars")
            self._populate_actions(self.out.toPlainText())

    # ------------------------------------------------------------------
    # Action plan table + email drafting
    # ------------------------------------------------------------------
    def _populate_actions(self, text):
        sb = self.entity_provider() if self.entity_provider else None
        locations = []
        if sb is not None:
            locations = sorted(
                {a.location for a in sb.animals
                 if a.location
                 and not is_placeholder_location(a.location)})
        actions = parse_report(text, locations)
        if sb is not None:
            from ht_qc.checks import run_checks
            attach_data(actions, sb, run_checks(sb))
        tbl = self.actions_tbl
        tbl.setSortingEnabled(False)
        tbl.clearSpans()
        tbl.setRowCount(len(actions) or 1)
        if not actions:
            it = QTableWidgetItem(
                "No '### check — count' action sections found in this "
                "report — ask the AI for a per-check action plan.")
            tbl.setItem(0, 0, it)
            tbl.setSpan(0, 0, 1, 7)
            self.actions_box.show()
            return
        for r, act in enumerate(actions):
            ids = ", ".join(act.affected[:8])
            if len(act.affected) > 8:
                ids += f" +{len(act.affected) - 8} more"
            vals = [act.title, act.detail, ids,
                    act.recommendation or act.contact_text,
                    act.owner, act.confidence]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v or "—")
                it.setToolTip(v or "")
                tbl.setItem(r, c, it)
            if act.needs_contact:
                btn = QPushButton("Draft email…")
                btn.clicked.connect(
                    lambda _=False, a=act: self._email_for(a))
                tbl.setCellWidget(r, 6, btn)
        tbl.resizeRowsToContents()
        self.actions_box.show()

    def _email_for(self, action):
        sb = self.entity_provider() if self.entity_provider else None
        dlg = _EmailDialog(
            action,
            lambda gan: draft_email(action, sb, include_gan=gan),
            self)
        dlg.exec()


class _Cancelled(Exception):
    pass


class _Signal(QObject):
    token = Signal(str)
    done = Signal(str)


class _EmailDialog(QDialog):
    """Editable preview of a records-verification email: To / Subject /
    Body, then open in the default mail app or copy to the clipboard."""

    def __init__(self, action, draft_fn, parent=None):
        super().__init__(parent)
        inst = ", ".join(action.institutions) or "institution"
        self.setWindowTitle(f"Draft email — {inst}")
        self.resize(580, 540)
        self._draft_fn = draft_fn
        subject, body = draft_fn(True)

        form = QFormLayout()
        self.to_edit = QLineEdit()
        self.to_edit.setPlaceholderText(
            f"records contact at {inst} — e.g. records@zoo.org")
        self.subj_edit = QLineEdit(subject)
        self.chk_gan = QCheckBox("Include GAN numbers with animal IDs")
        self.chk_gan.setChecked(True)
        self.chk_gan.toggled.connect(self._refresh_draft)
        self.body_edit = QPlainTextEdit(body)
        form.addRow("To:", self.to_edit)
        form.addRow("Subject:", self.subj_edit)
        form.addRow("", self.chk_gan)
        form.addRow("Body:", self.body_edit)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        btn_mail = bb.addButton("Open in mail app",
                                QDialogButtonBox.AcceptRole)
        btn_copy = bb.addButton("Copy to clipboard",
                                QDialogButtonBox.ActionRole)
        btn_mail.clicked.connect(self.open_mail)
        btn_copy.clicked.connect(self.copy_all)
        bb.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _refresh_draft(self, on):
        subj, body = self._draft_fn(on)
        self.subj_edit.setText(subj)
        self.body_edit.setPlainText(body)

    def open_mail(self):
        url = QUrl("mailto:" + self.to_edit.text().strip())
        q = QUrlQuery()
        q.addQueryItem("subject", self.subj_edit.text())
        q.addQueryItem("body", self.body_edit.toPlainText())
        url.setQuery(q)
        QDesktopServices.openUrl(url)
        self.accept()

    def copy_all(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(
            f"To: {self.to_edit.text().strip()}\n"
            f"Subject: {self.subj_edit.text()}\n\n"
            f"{self.body_edit.toPlainText()}")
