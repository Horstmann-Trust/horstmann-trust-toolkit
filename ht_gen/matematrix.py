"""Mate-selection matrix — PMx MateRx-style pair-kinship heatmap.

Rows are living females, columns living males; each cell is coloured
by the pair's kinship (= expected offspring inbreeding F). Green =
unrelated/recommended, amber = moderate relatedness, red = avoid.
Click a cell for the pair's details; Ctrl+wheel zooms.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import QWidget, QToolTip

from . import planning

CELL = 16.0
LAB_W = 110.0     # row-label strip
LAB_H = 110.0     # column-label strip


class MateMatrix(QWidget):
    pair_picked = Signal(int, int)      # (male idx, female idx)

    def __init__(self, res, fertile_only=False, location=None,
                 include_ineligible=False, exclude=None,
                 highlight=None, parent=None):
        super().__init__(parent)
        self.res = res
        (self.males, self.females, self.Km,
         self.elig_m, self.elig_f) = planning.mate_matrix(
            res, fertile_only=fertile_only, location=location,
            include_ineligible=include_ineligible, exclude=exclude)
        self.hi = set(highlight or ())   # (m_idx, f_idx) suggested
        self.cb = False                  # colourblind-safe palette
        self.zoom = 1.0
        self.sel_m = None          # matrix column of selected pair
        self.sel_f = None          # matrix row of selected pair
        self.setMouseTracking(True)
        self._sync_size()

    # ----------------------------------------------------------
    def _sync_size(self):
        c = CELL * self.zoom
        self.setMinimumSize(int(LAB_W + c * len(self.males)),
                            int(LAB_H + c * len(self.females)))
        self.resize(self.minimumSize())

    def set_cb(self, on):
        """Switch to/from the Okabe-Ito colourblind-safe ramp."""
        self.cb = bool(on)
        self.update()

    def set_zoom(self, z):
        self.zoom = max(0.2, min(4.0, z))
        self._sync_size()
        self.update()

    def _cell_at(self, ev_pos):
        # device px -> painter coords (paintEvent scales everything,
        # label strips included, by self.zoom)
        lx, ly = ev_pos.x() / self.zoom, ev_pos.y() / self.zoom
        col = int((lx - LAB_W) / CELL)
        row = int((ly - LAB_H) / CELL)
        if 0 <= col < len(self.males) and 0 <= row < len(self.females):
            return col, row
        return None

    def select_pair(self, m_idx, f_idx):
        """Crosshair the cell for animal indices m_idx x f_idx when
        both are on the current axes. Returns True if highlighted —
        False when a filter (location, breeding-age, eligibility)
        keeps the pair off the visible grid."""
        if m_idx in self.males and f_idx in self.females:
            self.sel_m = self.males.index(m_idx)
            self.sel_f = self.females.index(f_idx)
            self.update()
            return True
        return False

    # ----------------------------------------------------------
    def mousePressEvent(self, ev):
        hit = self._cell_at(ev.position())
        if hit:
            self.sel_m, self.sel_f = hit
            self.update()
            self.pair_picked.emit(self.males[self.sel_m],
                                  self.females[self.sel_f])

    def mouseMoveEvent(self, ev):
        hit = self._cell_at(ev.position())
        if not hit:
            QToolTip.hideText()
            return
        m, f = self.males[hit[0]], self.females[hit[1]]
        k = float(self.res.K[m, f])
        a, b = self.res.animals[m], self.res.animals[f]
        eligible = self.elig_m[hit[0]] and self.elig_f[hit[1]]
        rating = (planning.pair_reading(k) if eligible
                  else "not eligible to breed (informational only)")
        tip = (f"{a.id} × {b.id}\n"
               f"pair kinship {k:.4f} (offspring F)\n"
               f"{a.location or '—'} → {b.location or '—'}\n"
               f"{rating}")
        if (m, f) in self.hi:
            tip += "\n● suggested by the draft engine (review, not decided)"
        QToolTip.showText(ev.globalPosition().toPoint(), tip, self)

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            step = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
            self.set_zoom(self.zoom * step)
        else:
            super().wheelEvent(ev)

    # ----------------------------------------------------------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(250, 250, 252))
        p.scale(self.zoom, self.zoom)
        c = CELL
        # axis titles in the empty corner box — columns are males,
        # rows are females
        fa = QFont(p.font()); fa.setPointSizeF(9); fa.setBold(True)
        p.setFont(fa); p.setPen(QColor(70, 70, 82))
        p.drawText(QPointF(8, 16), "Males →")
        p.drawText(QPointF(8, 32), "Females ↓")
        # cells — ineligible pairings render grey regardless of
        # kinship so a sterile/contracepted animal can never look
        # "recommended"
        grey = QColor(170, 174, 180)
        for r in range(len(self.females)):
            for m_ in range(len(self.males)):
                if self.elig_m[m_] and self.elig_f[r]:
                    k = float(self.Km[r, m_])
                    col = QColor(*(planning.k_color_cb(k) if self.cb
                                   else planning.k_color(k)))
                else:
                    col = grey
                p.fillRect(LAB_W + m_ * c, LAB_H + r * c, c, c, col)
        # engine-suggested pairs — a small navy dot top-right of the
        # cell; the tooltip explains it is a suggestion, not a decision
        if self.hi:
            pos = {mi: c_ for c_, mi in enumerate(self.males)}
            rows_ = {fi: r_ for r_, fi in enumerate(self.females)}
            p.setBrush(QColor(20, 30, 90))
            p.setPen(QPen(QColor(255, 255, 255), 0.8))
            for mi, fi in self.hi:
                if mi in pos and fi in rows_:
                    d = max(3.0, c * 0.24)
                    cx = LAB_W + pos[mi] * c + c - d - 1.5
                    cy = LAB_H + rows_[fi] * c + 1.5
                    p.drawEllipse(QPointF(cx + d / 2, cy + d / 2),
                                  d / 2, d / 2)
            # reset — a navy brush left set would fill the axes-frame
            # drawRect below and blank the whole grid on first paint
            p.setBrush(Qt.NoBrush)
        # gridlines — subtle at small zoom, clearer as cells grow
        nc, nr = len(self.males), len(self.females)
        gc = QColor(120, 125, 135)
        gc.setAlpha(90 if c < 10 else 140)
        p.setPen(QPen(gc, 0.5 if c < 10 else 1.0))
        x0, y0 = LAB_W, LAB_H
        w, h = c * nc, c * nr
        for m_ in range(nc + 1):
            x = x0 + m_ * c
            p.drawLine(QPointF(x, y0), QPointF(x, y0 + h))
        for r in range(nr + 1):
            y = y0 + r * c
            p.drawLine(QPointF(x0, y), QPointF(x0 + w, y))
        # heavier rule every 5th line for counting
        gc2 = QColor(90, 95, 105); gc2.setAlpha(170)
        p.setPen(QPen(gc2, 1.2))
        for m_ in range(0, nc + 1, 5):
            x = x0 + m_ * c
            p.drawLine(QPointF(x, y0), QPointF(x, y0 + h))
        for r in range(0, nr + 1, 5):
            y = y0 + r * c
            p.drawLine(QPointF(x0, y), QPointF(x0 + w, y))
        # crosshair on the selected pair: full column + row highlight,
        # then a bold outline on the cell itself
        if self.sel_m is not None and self.sel_f is not None:
            hi = QColor(60, 60, 200, 45)
            p.fillRect(LAB_W + self.sel_m * c, LAB_H,
                       c, h, hi)                              # column
            p.fillRect(LAB_W, LAB_H + self.sel_f * c,
                       w, c, hi)                              # row
            p.setPen(QPen(QColor(30, 30, 160), 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(LAB_W + self.sel_m * c,
                       LAB_H + self.sel_f * c, c, c)
        # labels — only if cells are wide enough to read them
        if c >= 9:
            f8 = QFont(p.font()); f8.setPointSizeF(
                min(8.0, c * 0.55))
            p.setFont(f8)
            p.setPen(QColor(40, 40, 40))
            step = max(1, int(70 / c))     # thin out dense axes
            for r in range(0, len(self.females), step):
                a = self.res.animals[self.females[r]]
                p.drawText(QPointF(2, LAB_H + r * c + c * 0.7),
                           a.id[:16])
            for m_ in range(0, len(self.males), step):
                a = self.res.animals[self.males[m_]]
                p.save()
                p.translate(LAB_W + m_ * c + c * 0.8, LAB_H - 4)
                p.rotate(-75)
                p.drawText(QPointF(0, 0), a.id[:16])
                p.restore()
        # selected highlight already in MK shading; draw axes frame
        p.setPen(QPen(QColor(120, 120, 130), 1))
        p.drawRect(QPointF(LAB_W, LAB_H).x(), LAB_H,
                   c * len(self.males), c * len(self.females))
        p.end()
