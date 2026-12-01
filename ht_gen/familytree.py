"""Family-tree dialog for the 3D map — classic pedigree-card layout.

Three views on a selected animal:
  * Ancestors   — the selected bird at the left, each generation a
                  column to the right (sire above, dam below), like a
                  PMx pedigree printout.
  * Descendants — the selected bird at the top, children fanning out
                  downward by generation.
  * Both        — an hourglass: ancestors above the selected bird,
                  descendants below it, in one view.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QPainter, QPen)
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout,
                               QPushButton, QScrollArea, QTabWidget,
                               QVBoxLayout, QWidget)

from ht_qc.charts import FEMALE, MALE, UNKNOWN
from ht_qc.models import (FEMALE_CODES, MALE_CODES, classify_parent,
                           is_pseudo_id)

BW, BH = 150.0, 36.0        # box size
GX, GY = 34.0, 10.0         # column / row gaps
MARGIN = 16.0
MAX_DEPTH = 6

SEL_EDGE = QColor(220, 60, 50)
LINK = QColor(150, 160, 175)
TEXT = QColor(40, 40, 40)


def _sex_color(a) -> QColor:
    code = a.sex[0]
    if code in MALE_CODES:
        return QColor(MALE)
    if code in FEMALE_CODES:
        return QColor(FEMALE)
    return QColor(UNKNOWN)


def _dim(c: QColor) -> QColor:
    g = 150
    return QColor(int(c.red() * .45 + g * .55),
                  int(c.green() * .45 + g * .55),
                  int(c.blue() * .45 + g * .55))


class _TreeCanvas(QWidget):
    def __init__(self, host, sel, mode):
        super().__init__()
        self.host = host      # Map3D-like: .animals .parents .children
        self.mode = mode      # "ancestors" | "descendants"
        self.sel = sel
        self.sel_rect = None
        self.boxes = []       # (idx, QRectF, truncated)
        self.edges = []       # (QPointF, QPointF)
        self._build(sel)
        w = max((b[1].right() for b in self.boxes), default=0)
        h = max((b[1].bottom() for b in self.boxes), default=0)
        self._cw = int(w + MARGIN)     # unscaled content size
        self._ch = int(h + MARGIN)
        self.zoom = 1.0
        self.setMinimumSize(self._cw, self._ch)

    def set_zoom(self, z):
        self.zoom = max(0.25, min(4.0, z))
        self.setMinimumSize(int(self._cw * self.zoom),
                            int(self._ch * self.zoom))
        self.resize(self.minimumSize())
        self.update()

    def _parent_nodes(self, i):
        """Parent identities of animal i: the animal's index where the
        parent is a record in the book, otherwise the raw parent ID —
        drawn as a dashed 'not in book' box."""
        if not isinstance(i, int):
            return []                     # ghost node: nothing above it
        a = self.host.animals[i]
        out = []
        for pid in (a.sire, a.dam):
            if classify_parent(pid) == "id" and not is_pseudo_id(pid):
                out.append(self.host.id_idx.get(pid, pid))
        return out

    # ---------------- ancestors ----------------
    def _build_ancestors(self, sel):
        n_cols = MAX_DEPTH + 1
        slots = [0] * (n_cols + 1)
        pos = {}              # node -> (col, slot); node = idx or ghost ID
        order = [[] for _ in range(n_cols + 1)]

        def place(i, d):
            if i in pos or d > MAX_DEPTH:
                return
            col = d
            # parents above (sire first, dam second)
            ps = self._parent_nodes(i)
            for p in ps:
                place(p, d + 1)
            if ps and all(p in pos for p in ps):
                slot = sum(pos[p][1] for p in ps) / len(ps)
            else:
                slot = slots[col]
            pos[i] = (col, slot)
            order[col].append(i)
            slots[col] = max(slots[col], slot + 1)

        place(sel, 0)
        # normalise: children may want slots taken — resolve per column
        rects = {}
        for col in range(n_cols + 1):
            seen = {}
            items = sorted(order[col], key=lambda i: pos[i][1])
            last = -1.0
            for i in items:
                s = max(pos[i][1], last + 1)
                seen[i] = s
                last = s
            for i, s in seen.items():
                x = MARGIN + col * (BW + GX)
                y = MARGIN + s * (BH + GY)
                rects[i] = QRectF(x, y, BW, BH)
        truncated = {i for i in pos
                     if pos[i][0] == MAX_DEPTH and self._parent_nodes(i)}
        self._emit(rects, pos, truncated)
        for i, (col, _s) in pos.items():
            for p in self._parent_nodes(i):
                if p in rects:
                    a = rects[i]
                    b = rects[p]
                    self.edges.append((
                        QPointF(a.right(), a.center().y()),
                        QPointF(b.left(), b.center().y())))

    # ---------------- descendants ----------------
    def _build_descendants(self, sel):
        order = [[] for _ in range(MAX_DEPTH + 1)]
        pos = {}
        leaf = [0.0]

        def place(i, d):
            if i in pos:
                return
            cs = [c for c in self.host.children[i]
                  if d < MAX_DEPTH]
            for c in cs:
                place(c, d + 1)
            cs = [c for c in cs if c in pos]
            x = (sum(pos[c][0] for c in cs) / len(cs)
                 if cs else leaf[0] * (BW + GX))
            if not cs:
                leaf[0] += 1
            else:
                leaf[0] = max(leaf[0], x / (BW + GX) + 1)
            pos[i] = (x, d)
            order[d].append(i)

        place(sel, 0)
        # separate same-row boxes — midpoint placement can collide
        rows = {}
        for i, (x, d) in pos.items():
            rows.setdefault(d, []).append((x, i))
        for items in rows.values():
            items.sort()
            last = None
            for x, i in items:
                if last is not None and x < last + BW + GX:
                    x = last + BW + GX
                pos[i] = (x, pos[i][1])
                last = x
        # anchor the tree: nothing may sit left of the canvas origin —
        # the scroll area cannot scroll to negative coordinates.
        min_x = min((x for x, _d in pos.values()), default=0.0)
        rects = {i: QRectF(MARGIN + x - min_x, MARGIN + d * (BH + GY),
                         BW, BH)
                 for i, (x, d) in pos.items()}
        truncated = {i for i in pos
                     if pos[i][1] == MAX_DEPTH and self.host.children[i]}
        col_map = {i: (0, d) for i, (x, d) in pos.items()}
        self._emit(rects, col_map, truncated)
        for i, (_x, d) in pos.items():
            if d == 0:
                continue
            for p in self.host.parents[i]:
                if p in rects:
                    a = rects[p]
                    b = rects[i]
                    self.edges.append((
                        QPointF(a.center().x(), a.bottom()),
                        QPointF(b.center().x(), b.top())))

    # ---------------- both directions (hourglass) ----------------
    def _build_both(self, sel):
        """Ancestors above the selected animal, descendants below —
        one view.  Each ancestor sits at the midpoint of its parents
        (founders get leaf slots); each descendant at the midpoint of
        its children; the descendant block is centred under the
        selected animal."""
        pos = {}                    # node -> (x, row); sel at row 0
        leaf = [0.0]

        def pa(i, d):
            if i in pos or d > MAX_DEPTH:
                return
            for p in self._parent_nodes(i):
                pa(p, d + 1)
            ps = [p for p in self._parent_nodes(i) if p in pos]
            if ps:
                x = sum(pos[p][0] for p in ps) / len(ps)
            else:
                x = leaf[0] * (BW + GX)
                leaf[0] += 1
            pos[i] = (x, -d)
        pa(sel, 0)
        sel_x = pos[sel][0]

        dleaf = [0.0]

        def pd(i, d):
            if i in pos or d > MAX_DEPTH:
                return
            for c in self.host.children[i]:
                pd(c, d + 1)
            cs = [c for c in self.host.children[i] if c in pos]
            if cs:
                x = sum(pos[c][0] for c in cs) / len(cs)
                dleaf[0] = max(dleaf[0], x / (BW + GX) + 1)
            else:
                x = dleaf[0] * (BW + GX)
                dleaf[0] += 1
            pos[i] = (x, d)

        for c in self.host.children[sel]:
            pd(c, 1)
        kids = [c for c in self.host.children[sel] if c in pos]
        if kids:
            shift = sel_x - sum(pos[c][0] for c in kids) / len(kids)
            for i, (x, y) in list(pos.items()):
                if y > 0:
                    pos[i] = (x + shift, y)

        # enforce box spacing within each row — midpoints can collide
        rows = {}
        for i, (x, y) in pos.items():
            rows.setdefault(y, []).append((x, i))
        for y, items in rows.items():
            items.sort()
            last = None
            for x, i in items:
                if last is not None and x < last + BW + GX:
                    x = last + BW + GX
                pos[i] = (x, y)
                last = x

        min_row = min(y for _x, y in pos.values())
        # descendants are shifted left to centre under the selected
        # animal — that can push them to negative x, where the scroll
        # area can never reach. Re-anchor the whole tree at MARGIN.
        min_x = min(x for x, _y in pos.values())
        rects = {
            i: QRectF(MARGIN + x - min_x,
                      MARGIN + (y - min_row) * (BH + GY), BW, BH)
            for i, (x, y) in pos.items()}
        truncated = set()
        for i, (_x, y) in pos.items():
            if not isinstance(i, int):
                continue
            if y == -MAX_DEPTH and self._parent_nodes(i):
                truncated.add(i)
            elif y == MAX_DEPTH and self.host.children[i]:
                truncated.add(i)
        self._emit(rects, pos, truncated)
        for i in pos:
            for p in self._parent_nodes(i):
                if p in rects:
                    a, b = rects[i], rects[p]
                    self.edges.append((
                        QPointF(a.center().x(), a.top()),
                        QPointF(b.center().x(), b.bottom())))

    def _emit(self, rects, pos_map, truncated):
        for i, r in rects.items():
            self.boxes.append((i, r, i in truncated))
            if i == self.sel:
                self.sel_rect = r

    def _build(self, sel):
        if self.mode == "ancestors":
            self._build_ancestors(sel)
        elif self.mode == "both":
            self._build_both(sel)
        else:
            self._build_descendants(sel)
        if not self.boxes:
            r = QRectF(MARGIN, MARGIN, BW, BH)
            self.boxes.append((sel, r, False))
            self.sel_rect = r

    # ---------------- paint ----------------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(250, 250, 252))
        p.scale(self.zoom, self.zoom)
        p.setPen(QPen(LINK, 1.3))
        for a, b in self.edges:
            if self.mode == "ancestors":
                mid = QPointF((a.x() + b.x()) / 2, a.y())
                corner = QPointF(mid.x(), b.y())
                p.drawLine(a, mid)
                p.drawLine(mid, corner)
                p.drawLine(corner, b)
            else:
                mid = QPointF(a.x(), (a.y() + b.y()) / 2)
                corner = QPointF(b.x(), mid.y())
                p.drawLine(a, mid)
                p.drawLine(mid, corner)
                p.drawLine(corner, b)
        bold = QFont(p.font())
        bold.setBold(True)
        for i, r, trunc in self.boxes:
            if isinstance(i, str):
                # recorded parent ID with no animal record in the book
                p.setBrush(QBrush(QColor(240, 240, 240)))
                pen = QPen(QColor(120, 120, 130), 1.5, Qt.DashLine)
                p.setPen(pen)
                p.drawRoundedRect(r, 5, 5)
                p.setPen(TEXT)
                p.setFont(bold)
                p.drawText(r.adjusted(6, 4, -4, -r.height() / 2),
                           Qt.AlignLeft | Qt.AlignVCenter, i)
                p.setFont(QFont(p.font()))
                p.drawText(r.adjusted(6, r.height() / 2, -4, -3),
                           Qt.AlignLeft | Qt.AlignVCenter, "not in book")
                continue
            a = self.host.animals[i]
            col = _sex_color(a)
            if a.dead or a.death:
                col = _dim(col)
            p.setBrush(QBrush(col.lighter(140)))
            p.setPen(QPen(SEL_EDGE if i == getattr(self.host,
                                                 "hl_sel", None)
                          else col.darker(140), 2))
            p.drawRoundedRect(r, 5, 5)
            p.setPen(TEXT)
            p.setFont(bold)
            name = a.id + ("…" if trunc else "")
            p.drawText(r.adjusted(6, 4, -4, -r.height() / 2),
                       Qt.AlignLeft | Qt.AlignVCenter, name)
            p.setFont(QFont(p.font()))
            sub = " ".join(x for x in [
                (a.birth_raw[:4] if a.birth_raw else ""),
                a.location or "",
                (a.gan or "")] if x)
            p.drawText(r.adjusted(6, r.height() / 2, -4, -3),
                       Qt.AlignLeft | Qt.AlignVCenter, sub or "—")
        p.end()


class _WheelZoom(QObject):
    """Ctrl+wheel zoom on the scroll-area viewport."""
    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas

    def eventFilter(self, obj, ev):
        if (ev.type() == QEvent.Wheel
                and ev.modifiers() & Qt.ControlModifier):
            step = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
            self.canvas.set_zoom(self.canvas.zoom * step)
            return True
        return False


def family_tree_dialog(host, sel, parent):
    from PySide6.QtWidgets import QLabel
    from PySide6.QtCore import QTimer
    dlg = QDialog(parent)
    a = host.animals[sel]
    dlg.setWindowTitle(f"Family tree — {a.id}")
    dlg.resize(900, 640)
    lay = QVBoxLayout(dlg)
    tabs = QTabWidget()
    canvases = []
    scrolls = []
    filters = []
    for mode, label in (("ancestors", "Ancestors (pedigree)"),
                        ("descendants", "Descendants"),
                        ("both", "Both")):
        canvas = _TreeCanvas(host, sel, mode)
        canvases.append(canvas)
        scroll = QScrollArea()
        scrolls.append(scroll)
        if len(canvas.boxes) > 1:
            scroll.setWidget(canvas)
            scroll.setWidgetResizable(False)
            tabs.addTab(scroll, f"{label} ({len(canvas.boxes)})")
        else:
            none_txt = (
                "no recorded parents in the studbook"
                if mode == "ancestors"
                else "no recorded descendants in the studbook"
                if mode == "descendants"
                else "no recorded parents or descendants in the "
                     "studbook")
            w = QWidget()
            vl = QVBoxLayout(w)
            vl.addWidget(canvas)
            vl.addWidget(QLabel(
                f"{a.id} — {none_txt}. The tree needs at least one "
                "linked parent or offspring record."))
            vl.addStretch(1)
            scroll.setWidget(w)
            scroll.setWidgetResizable(True)
            tabs.addTab(scroll, label)
        filt = _WheelZoom(canvas)
        scroll.viewport().installEventFilter(filt)
        filters.append(filt)

    # zoom controls apply to the visible tab's canvas
    zrow = QHBoxLayout()
    zout, zin, zfit = (QPushButton("− Zoom out"),
                       QPushButton("+ Zoom in"),
                       QPushButton("Fit to window"))
    def _cur():
        k = tabs.currentIndex()
        return canvases[k], scrolls[k]
    def _fit():
        c, s = _cur()
        vp = s.viewport()
        if c._cw and c._ch:
            c.set_zoom(min(vp.width() / c._cw,
                           vp.height() / c._ch, 4.0))
    zout.clicked.connect(lambda: _cur()[0].set_zoom(
        _cur()[0].zoom / 1.25))
    zin.clicked.connect(lambda: _cur()[0].set_zoom(
        _cur()[0].zoom * 1.25))
    zfit.clicked.connect(lambda: _fit())
    zrow.addWidget(zout)
    zrow.addWidget(zin)
    zrow.addWidget(zfit)
    from PySide6.QtWidgets import QLabel as _L
    zrow.addWidget(_L("  Ctrl + scroll wheel also zooms"))
    zrow.addStretch(1)
    lay.addLayout(zrow)
    lay.addWidget(tabs)
    bb = QDialogButtonBox(QDialogButtonBox.Close)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)

    # centre the scroll on the selected bird once the dialog is up
    def _focus():
        for k in range(tabs.count()):
            sv = tabs.widget(k).verticalScrollBar()
            sh = tabs.widget(k).horizontalScrollBar()
            r = canvases[k].sel_rect
            if r is not None:
                sv.setValue(int(r.center().y()
                            - tabs.widget(k).viewport().height() / 2))
                sh.setValue(int(r.center().x()
                            - tabs.widget(k).viewport().width() / 2))
    QTimer.singleShot(0, _focus)
    dlg.exec()
