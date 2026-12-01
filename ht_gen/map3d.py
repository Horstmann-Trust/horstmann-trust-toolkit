"""Interactive 3D pedigree map — spider-web family view.

Software-projected 3D: numpy does the rotation/projection, QPainter
draws — no OpenGL/Qt3D dependency, works everywhere.

Layout: founders sit on the top ring; each generation drops a level and
moves outward radially, so the pedigree hangs like a cone/web.  Each
founder lineage occupies its own angular wedge — animals bred across
lineages are pulled between wedges, making crosses visually obvious.

Controls: left-drag rotates, wheel zooms, right/middle-drag pans.
Clicking a node selects the animal, shows its details and highlights
ancestors (amber) and descendants (cyan).
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QMouseEvent, QPainter,
                           QPen, QWheelEvent)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton,
                               QTextBrowser, QVBoxLayout, QWidget)

from ht_qc.charts import FEMALE, MALE, UNKNOWN
from ht_qc.models import (FEMALE_CODES, MALE_CODES, classify_parent,
                           is_pseudo_id)

RING = 4.0      # radial units per generation
YSTEP = 3.2     # vertical drop per generation

SEL = QColor(220, 60, 50)
ANC = QColor(240, 170, 60)
DESC = QColor(80, 190, 210)
EDGE_SIRE = QColor(150, 180, 220, 160)
EDGE_DAM = QColor(225, 170, 190, 160)
EDGE_SIRE_HI = QColor(60, 110, 220)
EDGE_DAM_HI = QColor(210, 90, 130)
RING_COL = QColor(210, 216, 228)
BG = QColor(246, 248, 251)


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


def _faint(c: QColor) -> QColor:
    """Ghosted colour for elements unrelated to the selection."""
    d = QColor(c)
    d.setAlpha(50)
    return d


class _Scene(QWidget):
    """The projected-3D canvas."""

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.setMinimumSize(300, 300)
        self.setMouseTracking(False)
        self.yaw = math.radians(35)
        self.pitch = math.radians(-18)
        self.dist = 1.0            # zoom multiplier
        self.pan = np.zeros(2)
        self._drag = None
        self.setFocusPolicy(Qt.StrongFocus)

    # -- projection --------------------------------------------------
    def _project(self, pts):
        """(n,3) world -> (n,3): screen x, y, depth (bigger = nearer)."""
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        x = pts[:, 0] * cy - pts[:, 2] * sy
        z = pts[:, 0] * sy + pts[:, 2] * cy
        y = pts[:, 1] * cp - z * sp
        z2 = pts[:, 1] * sp + z * cp          # depth after pitch
        s = self._scale()
        w, h = self.width(), self.height()
        out = np.empty((len(pts), 2))
        out[:, 0] = w / 2 + x * s + self.pan[0]
        out[:, 1] = h / 2 - (y - self.host.center_y) * s + self.pan[1]
        return out, z2

    def _scale(self):
        span = max(8.0, self.host.span)
        return min(self.width(), self.height()) / span * self.dist

    def _node_r(self, i, depth, dmax, dmin):
        """Screen-space radius: founders bigger, nearer slightly bigger."""
        base = 5.5 if self.host.gens[i] == 0 else 3.5
        rng = (dmax - dmin) or 1.0
        base *= 0.75 + 0.5 * (depth - dmin) / rng
        return base * self.dist ** 0.3

    # -- painting ----------------------------------------------------
    def paintEvent(self, ev):
        h = self.host
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), BG)
        scr, depth = self._project(h.pos)

        # generation rings
        p.setPen(QPen(RING_COL, 1))
        seg = 72
        for g in range(0, h.max_gen + 1):
            r = RING * (g + 0.35) * h.ring_scale[g]
            y = -YSTEP * g
            th = np.linspace(0, 2 * math.pi, seg + 1)
            ring = np.stack([r * np.cos(th),
                             np.full(seg + 1, y),
                             r * np.sin(th)], axis=1)
            rs, _ = self._project(ring)
            for s in range(seg):
                p.drawLine(QPointF(*rs[s]), QPointF(*rs[s + 1]))

        vis = h._vis_set()       # hidden (filters / Relatives only)
        faded = h._fade_set()    # dimmed (selection active)

        # parent edges — related ones light up saturated + thick
        es, _ = self._project(h.edge_pts)
        for k in range(len(h.edge_cols)):
            i0, i1 = h.edge_idx[k]
            if vis is not None and not (i0 in vis and i1 in vis):
                continue
            col, w = h.edge_cols[k], 1.1
            if faded is not None:
                if i0 in faded and i1 in faded:
                    col = (EDGE_SIRE_HI if h.edge_role[k] == "sire"
                           else EDGE_DAM_HI)
                    w = 2.4
                else:
                    col = _faint(col)
            p.setPen(QPen(col, w))
            p.drawLine(QPointF(*es[2 * k]), QPointF(*es[2 * k + 1]))

        # nodes, far -> near
        order = np.argsort(depth)
        dmin, dmax = float(depth.min()), float(depth.max())
        for i in order:
            if vis is not None and i not in vis:
                continue
            c = h.draw_color(i)
            if faded is not None and i not in faded:
                c = _faint(c)
            r = self._node_r(i, float(depth[i]), dmax, dmin)
            cx, cy = float(scr[i, 0]), float(scr[i, 1])
            # highlight rings, inner -> outer, so every applicable
            # state is visible at once
            rings = []
            if i in h.hl_anc:
                rings.append(ANC)
            if i in h.hl_desc:
                rings.append(DESC)
            if i == h.hl_sel:
                rings.append(SEL)
            p.setBrush(Qt.NoBrush)
            for k, rc in enumerate(rings):
                p.setPen(QPen(rc, 1.8))
                p.drawEllipse(QPointF(cx, cy), r + 2.0 * (k + 1),
                              r + 2.0 * (k + 1))
            p.setPen(QPen(c.darker(125), 0.7))
            p.setBrush(QBrush(c))
            p.drawEllipse(QPointF(cx, cy), r, r)
        self._draw_legend(p)
        p.end()

    def _draw_legend(self, p):
        rows = [
            ("dot", MALE, "male"),
            ("dot", FEMALE, "female"),
            ("dot", UNKNOWN, "unknown sex"),
            ("dot", _dim(MALE), "dead / removed"),
            ("dotbig", MALE, "founder"),
            ("line", EDGE_SIRE, "sire link"),
            ("line", EDGE_DAM, "dam link"),
            ("ring", SEL, "selected"),
            ("ring", ANC, "ancestors"),
            ("ring", DESC, "descendants"),
        ]
        pad, lh, w = 10, 16, 128
        x0 = 10
        y0 = self.height() - (pad * 2 + lh * len(rows)) - 8
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 215))
        p.drawRoundedRect(QRectF(x0, y0, w,
                                 pad * 2 + lh * len(rows)), 6, 6)
        for k, (kind, col, label) in enumerate(rows):
            yy = y0 + pad + k * lh
            if kind == "line":
                p.setPen(QPen(col, 2))
                p.drawLine(QPointF(x0 + 10, yy + lh / 2),
                           QPointF(x0 + 26, yy + lh / 2))
            elif kind == "ring":
                p.setPen(QPen(col, 1.8))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(x0 + 18, yy + lh / 2), 4.5, 4.5)
                p.setPen(QPen(QColor(120, 120, 120), 0.7))
                p.setBrush(QColor(230, 230, 230))
                p.drawEllipse(QPointF(x0 + 18, yy + lh / 2), 3.0, 3.0)
            else:
                r = 5.0 if kind == "dotbig" else 3.8
                p.setPen(QPen(col.darker(125), 0.7))
                p.setBrush(QBrush(col))
                p.drawEllipse(QPointF(x0 + 18, yy + lh / 2), r, r)
            p.setPen(QColor(60, 60, 60))
            p.drawText(QPointF(x0 + 34, yy + lh - 5), label)

    # -- interaction -------------------------------------------------
    def mousePressEvent(self, ev: QMouseEvent):
        self._drag = (ev.position().x(), ev.position().y(),
                      ev.button())
        if ev.button() == Qt.LeftButton:
            self._try_pick(ev.position())

    def mouseMoveEvent(self, ev: QMouseEvent):
        if not self._drag:
            return
        x0, y0, btn = self._drag
        dx, dy = ev.position().x() - x0, ev.position().y() - y0
        self._drag = (ev.position().x(), ev.position().y(), btn)
        if btn == Qt.LeftButton:
            self.yaw += dx * 0.008
            self.pitch = max(-1.45, min(1.45,
                                        self.pitch - dy * 0.008))
        else:
            self.pan += (dx, dy)
        self.update()

    def mouseReleaseEvent(self, ev):
        self._drag = None

    def wheelEvent(self, ev: QWheelEvent):
        self.dist *= 1.12 if ev.angleDelta().y() > 0 else 0.89
        self.dist = max(0.05, min(40.0, self.dist))
        self.update()

    def _try_pick(self, pos):
        h = self.host
        scr, depth = self._project(h.pos)
        dmin, dmax = float(depth.min()), float(depth.max())
        vis = h._vis_set()
        d2 = (scr[:, 0] - pos.x()) ** 2 + (scr[:, 1] - pos.y()) ** 2
        for i in np.argsort(d2):
            i = int(i)
            if vis is not None and i not in vis:
                continue
            rad = self._node_r(i, float(depth[i]), dmin, dmax) + 4
            if math.sqrt(d2[i]) <= rad:
                h.select(i, focus=False)
            break


class Map3D(QWidget):
    def __init__(self, res, sb=None, parent=None):
        super().__init__(parent)
        self.res = res
        self.animals = res.animals
        self.n = len(self.animals)
        self.id_idx = {}
        for i, a in enumerate(self.animals):
            self.id_idx.setdefault(a.id, i)
        self.parents = [self._concrete_parents(a)
                        for a in self.animals]
        self.children = [[] for _ in range(self.n)]
        for i, ps in enumerate(self.parents):
            for p in ps:
                self.children[p].append(i)

        self._layout()
        self._edges()
        self.hl_sel = None
        self.hl_anc = set()
        self.hl_desc = set()
        self.only_rel = False

        root_lay = QHBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(4, 4, 4, 4)

        row = QHBoxLayout()
        row.addWidget(QLabel(
            "drag = rotate · wheel = zoom · right-drag = pan · "
            "click node = select"))
        row.addStretch(1)
        row.addWidget(QLabel("Location:"))
        self.loc_combo = QComboBox()
        locs = sorted({a.location or "" for a in self.animals})
        self.loc_combo.addItem("All")
        for loc in locs:
            self.loc_combo.addItem(loc if loc else "(no location)")
        self.loc_combo.currentIndexChanged.connect(
            lambda _i: self.scene.update())
        row.addWidget(self.loc_combo)
        row.addWidget(QLabel("Sex:"))
        self.sex_combo = QComboBox()
        self.sex_combo.addItems(["All", "Male", "Female", "Unknown"])
        self.sex_combo.currentIndexChanged.connect(
            lambda _i: self.scene.update())
        row.addWidget(self.sex_combo)
        self.chk_living = QCheckBox("Living only")
        self.chk_living.toggled.connect(
            lambda _on: self.scene.update())
        row.addWidget(self.chk_living)
        row.addWidget(QLabel("Find ID:"))
        self.find_edit = QLineEdit()
        self.find_edit.setFixedWidth(110)
        self.find_edit.returnPressed.connect(self._find)
        row.addWidget(self.find_edit)
        btn_find = QPushButton("Find")
        btn_find.clicked.connect(self._find)
        row.addWidget(btn_find)
        btn_reset = QPushButton("Reset view")
        btn_reset.clicked.connect(self._reset_view)
        row.addWidget(btn_reset)
        self.chk_rel = QCheckBox("Relatives only")
        self.chk_rel.setEnabled(False)
        self.chk_rel.toggled.connect(self._toggle_rel)
        row.addWidget(self.chk_rel)
        self.btn_tree = QPushButton("Family tree")
        self.btn_tree.setEnabled(False)
        self.btn_tree.clicked.connect(self._show_tree)
        row.addWidget(self.btn_tree)
        lv.addLayout(row)

        self.scene = _Scene(self)
        lv.addWidget(self.scene, 1)

        self.info = QTextBrowser()
        self.info.setFixedWidth(250)
        root_lay.addWidget(left, 1)
        root_lay.addWidget(self.info)
        self._legend()

    # ---------------- layout ----------------
    def _concrete_parents(self, a):
        out = []
        for pid in (a.sire, a.dam):
            if (pid in self.id_idx and not is_pseudo_id(pid)
                    and classify_parent(pid) == "id"):
                out.append(self.id_idx[pid])
        return out

    def _layout(self):
        n = self.n
        memo = {}

        def gen(i):
            if i in memo:
                return memo[i]
            memo[i] = 0
            memo[i] = 1 + max((gen(p) for p in self.parents[i]),
                              default=-1)
            return memo[i]

        self.gens = [gen(i) for i in range(n)]
        self.max_gen = max(self.gens, default=0)
        founders = [i for i, g in enumerate(self.gens) if g == 0]
        theta = {i: 2 * math.pi * k / max(1, len(founders))
                 for k, i in enumerate(founders)}
        for i in sorted(range(n), key=lambda x: self.gens[x]):
            if self.gens[i] == 0:
                continue
            ps = self.parents[i]
            theta[i] = math.atan2(
                sum(math.sin(theta[p]) for p in ps) / len(ps),
                sum(math.cos(theta[p]) for p in ps) / len(ps))
        self.theta = theta
        self.ring_scale = np.ones(self.max_gen + 1)
        self.pos = np.zeros((n, 3), dtype=np.float64)
        self._apply_radii()
        self.center_y = -YSTEP * self.max_gen / 2
        self.span = RING * (self.max_gen + 1) * 2.4

    def _apply_radii(self):
        """Reposition every node from its generation's ring radius."""
        for i in range(self.n):
            g = self.gens[i]
            r = RING * (g + 0.35) * self.ring_scale[g]
            self.pos[i] = (r * math.cos(self.theta[i]),
                           -YSTEP * g,
                           r * math.sin(self.theta[i]))

    def _edges(self):
        pts, cols, idx, roles = [], [], [], []
        for i, a in enumerate(self.animals):
            for role, pid in (("sire", a.sire), ("dam", a.dam)):
                j = self.id_idx.get(pid)
                if j is None or j not in self.parents[i]:
                    continue
                pts += [self.pos[i], self.pos[j]]
                cols.append(EDGE_SIRE if role == "sire" else EDGE_DAM)
                idx.append((i, j))
                roles.append(role)
        self.edge_pts = (np.asarray(pts)
                         if pts else np.zeros((0, 3)))
        self.edge_cols = cols
        self.edge_idx = idx
        self.edge_role = roles

    # ---------------- appearance ----------------
    def draw_color(self, i):
        """Base fill colour — highlights are drawn as rings so every
        applicable state stays visible at once."""
        a = self.animals[i]
        c = _sex_color(a)
        return _dim(c) if (a.dead or a.death) else c

    # ---------------- interaction ----------------
    def _walk(self, start, adjacency):
        seen, stack = set(), list(start)
        while stack:
            i = stack.pop()
            if i in seen:
                continue
            seen.add(i)
            stack.extend(adjacency[i])
        return seen

    def _rel_set(self):
        """Visible-node set when 'Relatives only' is active, else None."""
        if not self.only_rel or self.hl_sel is None:
            return None
        return {self.hl_sel} | self.hl_anc | self.hl_desc

    def _filter_set(self):
        """Indices matching the toolbar filters, or None if all pass."""
        loc = self.loc_combo.currentText()
        sex = self.sex_combo.currentText()
        living = self.chk_living.isChecked()
        if loc == "All" and sex == "All" and not living:
            return None
        want = {
            "Male": MALE_CODES, "Female": FEMALE_CODES,
        }.get(sex)
        out = set()
        for i, a in enumerate(self.animals):
            if loc != "All":
                aloc = a.location or "(no location)"
                if aloc != loc:
                    continue
            if living and (a.dead or a.death):
                continue
            if want is not None:
                if a.sex[0] not in want:
                    continue
            elif sex == "Unknown":
                if a.sex[0] in MALE_CODES or a.sex[0] in FEMALE_CODES:
                    continue
            out.add(i)
        return out

    def _vis_set(self):
        """Intersection of 'Relatives only' and the toolbar filters."""
        rel, flt = self._rel_set(), self._filter_set()
        if rel is None:
            return flt
        if flt is None:
            return rel
        return rel & flt

    def _fade_set(self):
        """Full-strength set while a selection is active — everything
        else draws ghosted.  None when nothing is selected or when
        'Relatives only' already hides the rest."""
        if self.hl_sel is None or self.only_rel:
            return None
        return {self.hl_sel} | self.hl_anc | self.hl_desc

    def _toggle_rel(self, on):
        self.only_rel = bool(on)
        self.scene.update()

    def select(self, i, focus=True):
        self.hl_sel = i
        self.hl_anc = self._walk(self.parents[i], self.parents)
        self.hl_desc = self._walk(self.children[i], self.children)
        self.chk_rel.setEnabled(True)
        self.btn_tree.setEnabled(True)
        # expand the founder ring so its dots separate when a
        # founder is picked; any other selection contracts it back
        self.ring_scale[:] = 1.0
        if self.gens[i] == 0:
            self.ring_scale[0] = 3.0
        self._apply_radii()
        self._edges()
        self._show_info(i, len(self.hl_anc), len(self.hl_desc))
        if focus:
            self.scene.pan[:] = 0
        self.scene.update()

    def _show_tree(self):
        if self.hl_sel is None:
            return
        from .familytree import family_tree_dialog
        family_tree_dialog(self, self.hl_sel, self)

    def _show_info(self, i, n_anc, n_desc):
        a = self.animals[i]
        res = self.res
        gan = getattr(a, "gan", "") or "—"
        self.info.setHtml(
            f"<h3>{a.id}</h3>"
            f"<b>Sex:</b> {a.sex[1]}<br>"
            f"<b>GAN:</b> {gan}<br>"
            f"<b>Born:</b> {a.birth_raw or '—'}<br>"
            f"<b>Status:</b> "
            f"{'dead / removed' if (a.dead or a.death) else 'living'}"
            f"<br><b>Location:</b> {a.location or '—'}<br>"
            f"<b>Sire:</b> {a.sire or '—'}<br>"
            f"<b>Dam:</b> {a.dam or '—'}<br>"
            f"<b>Generation:</b> {self.gens[i]}<br>"
            f"<b>F:</b> {float(res.F[i]):.4f}<br>"
            f"<b>MK:</b> {float(res.MK[i]):.4f}<br>"
            f"<b>Ancestors in book:</b> {n_anc}<br>"
            f"<b>Descendants:</b> {n_desc}")

    def _find(self):
        key = self.find_edit.text().strip()
        if not key:
            return
        hit = self.id_idx.get(key)
        if hit is None:
            for i, a in enumerate(self.animals):
                if a.id.lower() == key.lower():
                    hit = i
                    break
        if hit is not None:
            self.select(hit)

    def _reset_view(self):
        self.hl_sel = None
        self.hl_anc = set()
        self.hl_desc = set()
        self.ring_scale[:] = 1.0
        self._apply_radii()
        self._edges()
        self.chk_rel.setChecked(False)
        self.chk_rel.setEnabled(False)
        self.btn_tree.setEnabled(False)
        self.scene.yaw = math.radians(35)
        self.scene.pitch = math.radians(-18)
        self.scene.dist = 1.0
        self.scene.pan[:] = 0
        self.scene.update()
        self._legend()

    def _legend(self):
        self.info.setHtml(
            "<h3>3D pedigree map</h3>"
            "<b>Shape:</b> founders on the top ring; each generation "
            "drops a level and spreads outward, so lineages fan out "
            "like a web. Crosses between lineages pull toward the "
            "centre.<br><br>"
            "<b>Colours:</b> blue = male · pink = female · grey = "
            "unknown sex · washed-out = dead/removed · large = "
            "founder.<br>"
            "Edge tints: blue = sire link · pink = dam link.<br><br>"
            "<b>Select a node</b> (click or Find) to highlight "
            "<font color='#d88'>the animal</font>, "
            "<font color='#d93'>ancestors</font> and "
            "<font color='#2aa'>descendants</font>.<br><br>"
            "Rotate: left-drag · Zoom: wheel · Pan: right-drag.")
