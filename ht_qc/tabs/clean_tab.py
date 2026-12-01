"""Clean tab — editable grid + safe auto-fixes + change log."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QListWidget, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget, QMessageBox)

from ..fixes import FIXES, location_clusters
from ..models import (fmt_date, parse_date, pretty_date, sex_label,
                      sex_to_code)

EDITED = QBrush(QColor(210, 255, 210))


class LocationDialog(QDialog):
    """Review/edit location-variant mappings before applying."""

    def __init__(self, clusters, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Standardise location spellings")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "Each group lists spellings that look like the same place.\n"
            "Edit the 'Map to' column if the suggested canonical name is "
            "wrong."))
        self.tbl = QTableWidget(0, 2)
        self.tbl.setHorizontalHeaderLabels(["Variant", "Map to"])
        self.tbl.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch)
        for canon, variants in clusters:
            for v in variants:
                if v == canon:
                    continue
                r = self.tbl.rowCount()
                self.tbl.insertRow(r)
                it = QTableWidgetItem(v)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.tbl.setItem(r, 0, it)
                self.tbl.setItem(r, 1, QTableWidgetItem(canon))
        lay.addWidget(self.tbl)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def mapping(self):
        out = {}
        for r in range(self.tbl.rowCount()):
            v = self.tbl.item(r, 0).text()
            t = self.tbl.item(r, 1).text().strip()
            if t:
                out[v] = t
        return out


class CleanTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self._loading = False
        self._order = []            # view order: row -> animal index
        self._sort_col = -1
        self._sort_asc = True

        bar = QHBoxLayout()
        self.btn_open = QPushButton("Open studbook…")
        self.btn_open.clicked.connect(mw.open_file)
        self.fix_combo = QComboBox()
        self.fix_combo.addItems([name for name, _ in FIXES])
        self.btn_fix = QPushButton("Apply fix")
        self.btn_fix.clicked.connect(self.apply_fix)
        self.btn_loc = QPushButton("Location variants…")
        self.btn_loc.clicked.connect(self.location_dialog)
        self.btn_save = QPushButton("Save cleaned file…")
        self.btn_save.clicked.connect(self.save_as)
        bar.addWidget(self.btn_open)
        bar.addWidget(QLabel("Fix:"))
        bar.addWidget(self.fix_combo)
        bar.addWidget(self.btn_fix)
        bar.addWidget(self.btn_loc)
        bar.addStretch(1)
        bar.addWidget(self.btn_save)

        self.grid = QTableWidget(0, 0)
        self.grid.itemChanged.connect(self.cell_edited)
        hdr = self.grid.horizontalHeader()
        hdr.setSortIndicatorShown(True)
        hdr.sectionClicked.connect(self.sort_by_column)

        self.log = QListWidget()

        split = QSplitter(Qt.Vertical)
        gw = QWidget(); gl = QVBoxLayout(gw)
        gl.addWidget(QLabel("Records — edit cells directly "
                            "(green = changed this session)"))
        gl.addWidget(self.grid)
        lw = QWidget(); ll = QVBoxLayout(lw)
        ll.addWidget(QLabel("Change log"))
        ll.addWidget(self.log)
        split.addWidget(gw); split.addWidget(lw)
        split.setSizes([600, 160])

        lay = QVBoxLayout(self)
        lay.addLayout(bar)
        lay.addWidget(split)

    # ------------------------------------------------------------------
    def on_studbook_loaded(self):
        self.log.clear()
        self._order = []
        self._sort_col = -1
        self.fill_grid()

    @staticmethod
    def _sort_key(a, col):
        """(empty, number, text) so numbers sort numerically, dates by
        value, everything else alphabetically; blanks always last."""
        v = a.display(col)
        if col.lower().endswith("date"):
            d = parse_date(v)
            return (1 if not v else 0,
                    float(d.toordinal()) if d else 0.0, "")
        if not v:
            return (1, 0.0, "")
        try:
            return (0, float(v), "")
        except ValueError:
            return (0, 0.0, v.lower())

    def sort_by_column(self, c):
        sb = self.mw.sb
        if not sb or not self._order:
            return
        col = self.grid.horizontalHeaderItem(c).text()
        if self._sort_col == c:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_col, self._sort_asc = c, True
        keys = [self._sort_key(a, col) for a in sb.animals]
        self._order.sort(key=lambda i: keys[i],
                         reverse=not self._sort_asc)
        self.grid.horizontalHeader().setSortIndicator(
            c, Qt.AscendingOrder if self._sort_asc
            else Qt.DescendingOrder)
        self.fill_grid()

    def fill_grid(self):
        sb = self.mw.sb
        self.grid.setRowCount(0)
        self.grid.setColumnCount(0)
        if not sb:
            return
        if len(self._order) != len(sb.animals):
            self._order = list(range(len(sb.animals)))
        self._loading = True
        cols = sb.columns or ["StudbookID"]
        self.grid.setColumnCount(len(cols))
        self.grid.setHorizontalHeaderLabels(cols)
        self.grid.setRowCount(len(sb.animals))
        for r, i in enumerate(self._order):
            a = sb.animals[i]
            for c, col in enumerate(cols):
                v = a.display(col)
                it = QTableWidgetItem(v)
                if col == "Sex":
                    it.setText(sex_label(a.sex_raw))
                elif col.lower().endswith("date"):
                    it.setText(pretty_date(v))
                    # readable display, canonical stored value on hover —
                    # a normalised yyyymmdd date still reads '15 Jan 1990',
                    # the tooltip proves what is actually in the record
                    it.setToolTip(f"stored: {v or '—'}")
                self.grid.setItem(r, c, it)
        self._loading = False

    def cell_edited(self, item):
        if self._loading or not self.mw.sb:
            return
        r, c = item.row(), item.column()
        col = self.grid.horizontalHeaderItem(c).text()
        a = self.mw.sb.animals[self._order[r]]
        old = sex_label(a.sex_raw) if col == "Sex" else a.display(col)
        if col == "Sex":
            code = sex_to_code(item.text())
            if code is not None:
                a.set(col, code)
                self._loading = True          # show canonical label
                item.setText(sex_label(code))
                self._loading = False
            else:                             # unrecognised: keep raw
                a.set(col, item.text())       # so QC can flag it
        elif col.lower().endswith("date"):
            d = parse_date(item.text())
            canon = fmt_date(d) if d else item.text()
            a.set(col, canon)                 # canonical YYYYMMDD stored
            shown = pretty_date(canon)
            if shown != item.text():
                self._loading = True          # show canonical label
                item.setText(shown)
                self._loading = False
        else:
            a.set(col, item.text())
        if old != item.text():
            item.setBackground(EDITED)
            self.log.addItem(f"Edit: {a.id} {col}: '{old}' → '{item.text()}'")

    # fix() field names -> grid column headers, so auto-fixed cells get
    # the same green mark as manual edits
    _FIELD_COL = {
        "id": "StudbookID", "sire": "SireID", "dam": "DamID",
        "sex_raw": "Sex", "Sex": "Sex", "location": "Location",
        "Location": "Location", "local_id": "LocalID",
        "house_name": "HouseName", "gan": "GAN", "other_id": "OtherID",
        "dead": "Dead", "Dead": "Dead", "BirthDate": "BirthDate",
        "DeathDate": "DeathDate", "birth_raw": "BirthDate",
        "death_raw": "DeathDate",
    }

    def _mark_changed(self, changes):
        """Highlight cells an auto-fix touched — without this the log is
        the only evidence a fix did anything."""
        sb = self.mw.sb
        cols = {self.grid.horizontalHeaderItem(c).text(): c
                for c in range(self.grid.columnCount())}
        row_of = {sb.animals[i].id: r for r, i in enumerate(self._order)}
        for aid, field, _old, _new in changes:
            r = row_of.get(aid)
            c = cols.get(self._FIELD_COL.get(field, field))
            if r is None or c is None:
                continue
            it = self.grid.item(r, c)
            if it:
                it.setBackground(EDITED)

    def apply_fix(self):
        sb = self.mw.sb
        if not sb:
            return
        name, fn = FIXES[self.fix_combo.currentIndex()]
        if fn.__name__ == "fix_location_codes":
            return self.location_dialog()
        changes = fn(sb)
        for aid, field, old, new in changes:
            self.log.addItem(f"{name}: {aid} {field}: '{old}' → '{new}'")
        self.log.addItem(f"--- {name}: {len(changes)} changes ---")
        self.fill_grid()
        self._mark_changed(changes)
        self.mw.statusBar().showMessage(
            f"{name}: {len(changes)} records changed")

    def location_dialog(self):
        from ..fixes import fix_location_codes
        sb = self.mw.sb
        if not sb:
            return
        clusters = location_clusters(sb)
        if not clusters:
            QMessageBox.information(self, "Locations",
                                    "No variant spellings detected.")
            return
        dlg = LocationDialog(clusters, self)
        if dlg.exec() != QDialog.Accepted:
            return
        changes = fix_location_codes(sb, mapping=dlg.mapping())
        for aid, field, old, new in changes:
            self.log.addItem(f"Location: {aid}: '{old}' → '{new}'")
        self.fill_grid()
        self._mark_changed(changes)
        self.mw.statusBar().showMessage(
            f"Locations: {len(changes)} records changed")

    def save_as(self):
        sb = self.mw.sb
        if not sb:
            return
        from ..parsers import write_zims, write_ped
        path, flt = QFileDialog.getSaveFileName(
            self, "Save cleaned studbook", "cleaned.zims",
            "ZIMS studbook (*.zims);;PED pedigree (*.ped)")
        if not path:
            return
        if path.lower().endswith(".ped") or "PED" in flt:
            write_ped(sb, path)
        else:
            if not path.lower().endswith(".zims"):
                path += ".zims"
            write_zims(sb, path)
        note = (" — merged census/events context is preserved only "
                "in projects" if getattr(sb, "aux_files", None)
                or getattr(sb, "census", None) else "")
        self.mw.statusBar().showMessage(f"Saved {path}{note}")
