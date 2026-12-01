"""Guided tour overlay — dims the whole window except a hole over the
widget a step is about, with a step panel narrating what to do.

Triggered from a walkthrough's "Guided tour" link (help centre) or the
toolbar. The hole is cut with a QRegion mask, so the spotlighted
control stays clickable while the rest of the app is dimmed.

Step data comes from ht_qc.guides. `spot`
keys resolve to real widgets through SPOT below; a key the desktop
can't reach spotlights the whole current tab page instead.
"""
from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import (QColor, QKeySequence, QPainter, QPainterPath,
                           QPen, QRegion, QShortcut)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)


# spot key -> attribute name on MainWindow (or callable taking it).
# None = no widget target — the tour falls back to the whole pane.
SPOT = {
    "open": None,            # File menu action — no widget
    "gen-run": None,         # analysis runs automatically on load
    "plan": "btn_plan",
    "plan-mark": None,       # lives inside the plan dialog
    "mx-grid": "mx_scroll",
    "mx-toolbar": "mx_loc",
    "mx-cb": "chk_mx_cb",
    "mx-export": "btn_mx_png",
    "mx-any": "mx_any",
    "mx-inspect": "btn_mx_pair",
    "mx-pairs": "btn_mx_pairs",
    "mx-survey": "btn_mx_survey",
    "mx-record": None,       # lives inside the pair report dialog
    "mx-email": None,
    "mx-ai": None,
    "mx-restore": None,
    "mgmt-form": None,       # nested inside the Programme tab
    "prog-nav": lambda app: app.eep.sub if app.eep._built else None,
    "ai-tab": "ai_tab",
    "saveproj": None,
}

_DIM = QColor(0, 0, 0, 150)
_ACC = QColor(45, 106, 79)
_PAD = 5


class TourOverlay(QWidget):
    """Child of the main window, sized to cover it entirely."""

    def __init__(self, app, guide_id):
        super().__init__(app)
        self.app = app
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.setFocusPolicy(Qt.StrongFocus)
        app.installEventFilter(self)

        from ht_qc.guides import GUIDES
        self.title, self.steps = next(
            (t, s) for g, t, s in GUIDES if g == guide_id)
        self.i = 0
        self.hole = None

        self.panel = QFrame(self)
        self.panel.setStyleSheet(
            "QFrame { background: #fffdf6; border: 1px solid #c9b45a;"
            " border-radius: 8px; }"
            "QLabel { border: none; background: transparent; }"
            "QPushButton { padding: 4px 14px; }")
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(14, 10, 14, 10)
        self.head = QLabel()
        self.head.setStyleSheet("font-weight: 600; color: #6b5d1f;")
        self.body = QLabel()
        self.body.setTextFormat(Qt.RichText)
        self.body.setWordWrap(True)
        self.body.setMaximumWidth(520)
        pl.addWidget(self.head)
        pl.addWidget(self.body)
        row = QHBoxLayout()
        self.count = QLabel()
        self.count.setStyleSheet("color: #888;")
        row.addWidget(self.count)
        row.addStretch(1)
        self.btn_back = QPushButton("← Back")
        self.btn_next = QPushButton("Next →")
        self.btn_end = QPushButton("End tour")
        self.btn_back.clicked.connect(lambda: self._step(self.i - 1))
        self.btn_next.clicked.connect(lambda: self._step(self.i + 1))
        self.btn_end.clicked.connect(self.close)
        for b in (self.btn_back, self.btn_next, self.btn_end):
            row.addWidget(b)
        pl.addLayout(row)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self.close)

        self.setGeometry(app.rect())
        QTimer.singleShot(0, lambda: self._step(0))

    # -- geometry ----------------------------------------------------
    def eventFilter(self, obj, ev):
        if obj is self.app and ev.type() == ev.Type.Resize:
            self.setGeometry(self.app.rect())
            self._relayout()
        return False

    def _spot_widget(self, key):
        """spot key -> a live widget, or None."""
        if not key:
            return None
        spec = SPOT.get(key)
        if spec is None:
            return None
        w = spec(self.app) if callable(spec) else getattr(
            self.app, spec, None)
        return w if w is not None and w.isVisible() else None

    def _hole_for(self, target, spot):
        w = self._spot_widget(spot)
        if w is None:
            # keep the current page visible — narration steps still
            # describe what's on screen
            w = self.app.tabs.currentWidget()
        if w is None:
            return None
        tl = w.mapTo(self, QPoint(0, 0))
        return QRect(tl, w.size()).adjusted(-_PAD, -_PAD, _PAD, _PAD)

    def _relayout(self):
        reg = QRegion(self.rect())
        if self.hole is not None:
            hole = self.hole.intersected(self.rect())
            if not hole.isEmpty():
                reg = reg.subtracted(QRegion(hole))
        self.setMask(reg)
        # panel placement — below the hole if it fits, else above,
        # else centered on the dim area. The panel must actually be
        # resized (not just moved) or the step text is clipped.
        pw = min(self.panel.sizeHint().width() + 20,
                 self.width() - 40)
        self.panel.setFixedWidth(pw)
        self.panel.adjustSize()
        ph = self.panel.height()
        if self.hole is None:
            pos = QPoint((self.width() - pw) // 2,
                         (self.height() - ph) // 2)
        else:
            pos = QPoint(self.hole.center().x() - pw // 2,
                         self.hole.bottom() + 10)
            if pos.y() + ph > self.height() - 8:
                pos.setY(self.hole.top() - ph - 10)
            if pos.y() < 8:
                pos.setY(max(8, self.height() - ph - 16))
        pos.setX(max(12, min(pos.x(), self.width() - pw - 12)))
        self.panel.move(pos)
        self.update()

    # -- steps -------------------------------------------------------
    def _step(self, i):
        i = max(0, min(i, len(self.steps) - 1))
        self.i = i
        s = self.steps[i]
        text, target = s[0], s[1]
        spot = s[2] if len(s) > 2 else None
        if target:
            self.app._goto(target)
        self.head.setText(self.title)
        self.body.setText(text)
        self.count.setText(f"Step {i + 1} of {len(self.steps)}")
        self.btn_back.setEnabled(i > 0)
        self.btn_next.setText(
            "Finish" if i == len(self.steps) - 1 else "Next →")
        # let the tab jump settle before measuring the target
        QTimer.singleShot(60, self._layout_step)

    def _layout_step(self):
        s = self.steps[self.i]
        self.hole = self._hole_for(s[1], s[2] if len(s) > 2 else None)
        self._relayout()

    # -- painting ----------------------------------------------------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), _DIM)
        if self.hole is not None:
            p.setRenderHint(QPainter.Antialiasing)
            path = QPainterPath()
            path.addRoundedRect(self.hole, 6, 6)
            p.setPen(QPen(_ACC, 3))
            p.drawPath(path)

    def closeEvent(self, ev):
        self.app.removeEventFilter(self)
        self.app._tour = None
        super().closeEvent(ev)


def start(app, guide_id):
    """(Re)start a guided tour on the main window."""
    old = getattr(app, "_tour", None)
    if old is not None:
        old.close()
    ov = TourOverlay(app, guide_id)
    app._tour = ov
    ov.show()
    ov.raise_()
    ov.setFocus()
    return ov
