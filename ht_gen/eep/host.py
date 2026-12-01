"""Programme tab — hosts the EEP module screens nested by workflow.

Eleven screens, six tabs — grouped by where they sit in the
coordinator's year rather than by which module wrote them:

    Today        — the attention queue + "this year's loop" checklist
    Plan         — Recommendations | Managed list | Suitability
    Collections  — Institutions  | Packs & returns
    Record       — Outcomes      | Space
    Year         — Annual cycle  | Review pack
    Setup        — programme facts, actors, objectives, cycles

`go("Plan", "Managed list")` jumps across levels — the checklist on
Today uses it to take the user straight to the relevant screen.
"""
from __future__ import annotations

from PySide6.QtWidgets import QLabel, QTabWidget, QVBoxLayout, QWidget


def _nest(pairs):
    """Wrap (widget, name) pairs in an inner tab bar."""
    outer = QWidget()
    lay = QVBoxLayout(outer)
    lay.setContentsMargins(0, 0, 0, 0)
    inner = QTabWidget()
    for w, name in pairs:
        inner.addTab(w, name)
    lay.addWidget(inner)
    return outer, inner


class ProgrammeHost(QWidget):
    """`app` is the PedigreeGen main window: it supplies .sb, .res,
    .prog (ProgrammeStore) and .refresh_eep()."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        self.sub = QTabWidget()
        lay.addWidget(self.sub)
        self._built = False
        self.note = QLabel(
            "Load a studbook to activate the programme screens.")
        lay.addWidget(self.note)
        self._tops = {}      # top name -> outer widget
        self._inners = {}    # top name -> inner QTabWidget
        self._leaf = {}      # leaf name -> widget

    def _build(self):
        from .dashboard import AttentionTab
        from .setup import SetupTab
        from .suitability import SuitabilityTab
        from .managed import ManagedTab
        from .tracker import TrackerTab
        from .outcomes import OutcomesTab
        from .space import SpaceTab
        from .updates import UpdatesTab
        from .institutions import InstitutionsTab
        from .cycle import CycleTab
        from .review import ReviewTab
        app = self.app

        today = AttentionTab(app)
        setup = SetupTab(app)
        groups = [
            ("Plan", [("Recommendations", TrackerTab(app)),
                      ("Managed list", ManagedTab(app)),
                      ("Suitability", SuitabilityTab(app))]),
            ("Collections", [("Collections", InstitutionsTab(app)),
                             ("Packs & returns", UpdatesTab(app))]),
            ("Record", [("Outcomes", OutcomesTab(app)),
                        ("Space", SpaceTab(app))]),
            ("Year", [("Annual cycle", CycleTab(app)),
                      ("Review pack", ReviewTab(app))]),
        ]

        self.tabs_list = [(today, "Today")]
        self._leaf["Attention"] = today
        self._tops["Today"] = today
        self.sub.addTab(today, "Today")

        for top_name, leaves in groups:
            outer, inner = _nest([(w, name) for name, w in leaves])
            self._tops[top_name] = outer
            self._inners[top_name] = inner
            self.sub.addTab(outer, top_name)
            for name, w in leaves:
                self._leaf[name] = w
                self.tabs_list.append((w, name))

        self._tops["Setup"] = setup
        self._leaf["Setup"] = setup
        self.tabs_list.append((setup, "Setup"))
        self.sub.addTab(setup, "Setup")

        today.set_go(self.go)
        self._built = True

    def go(self, top: str, leaf: str = ""):
        """Jump to a screen: go("Plan", "Managed list")."""
        w = self._tops.get(top)
        if w is None:
            return
        self.sub.setCurrentWidget(w)
        inner = self._inners.get(top)
        if inner is not None and leaf:
            target = self._leaf.get(leaf)
            if target is not None:
                inner.setCurrentWidget(target)
        # make the Programme tab itself current in the main window
        tabs = getattr(self.app, "tabs", None)
        if tabs is not None:
            for i in range(tabs.count()):
                if tabs.widget(i) is self:
                    tabs.setCurrentIndex(i)
                    break

    def refresh(self):
        if self.app.sb is None:
            self.note.show()
            return
        if not self._built:
            self._build()
        self.note.hide()
        for w, _ in self.tabs_list:
            w.refresh()
