"""Reusable QtCharts builders shared by the companion apps."""
from __future__ import annotations

import math

from PySide6.QtCharts import (QBarCategoryAxis, QBarSeries, QBarSet,
                              QCategoryAxis, QChart, QChartView,
                              QHorizontalBarSeries, QLineSeries,
                              QValueAxis)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QScrollArea,
                               QVBoxLayout)

WILD = QColor(70, 130, 200)
PSEUDO = QColor(230, 150, 60)
MALE = QColor(90, 140, 220)
FEMALE = QColor(220, 120, 150)
UNKNOWN = QColor(160, 160, 160)
ERR = QColor(200, 60, 60)
WARN = QColor(230, 170, 50)
INFO = QColor(90, 150, 220)


def chart_view() -> QChartView:
    v = QChartView()
    v.setRenderHint(QPainter.Antialiasing)
    return v


def chart_modal(parent, chart, title: str,
                min_chart_height: int = 0) -> None:
    """Show *chart* in a modal dialog owned by *parent*.  When
    min_chart_height is set, the view scrolls vertically instead of
    squeezing many categories into the window height."""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(720, 520)
    lay = QVBoxLayout(dlg)
    view = chart_view()
    view.setChart(chart)
    if min_chart_height:
        view.setMinimumHeight(min_chart_height)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(view)
        lay.addWidget(sa)
    else:
        lay.addWidget(view)
    bb = QDialogButtonBox(QDialogButtonBox.Close)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    dlg.exec()


def line_chart(title, series, x_title="", y_title="") -> QChart:
    """series: [(name, [(x, y), ...])] -> line chart."""
    chart = QChart()
    chart.setTitle(title)
    ax, ay = QValueAxis(), QValueAxis()
    ax.setTitleText(x_title)
    ay.setTitleText(y_title)
    chart.addAxis(ax, Qt.AlignBottom)
    chart.addAxis(ay, Qt.AlignLeft)
    xmin = None
    xmax = ymax = 0.0
    for name, pts in series:
        s = QLineSeries()
        s.setName(name)
        for x, y in pts:
            s.append(float(x), float(y))
            xmin = x if xmin is None else min(xmin, x)
            xmax, ymax = max(xmax, x), max(ymax, y)
        chart.addSeries(s)
        s.attachAxis(ax)
        s.attachAxis(ay)
    xmin = xmin or 0.0
    ax.setRange(xmin, xmax if xmax > xmin else xmin + 1)
    ay.setRange(0, ymax or 1)
    # integer x data (years, projections): tick on integer spacing so
    # labels don't come out fractional
    if all(float(x).is_integer()
           for _n, pts in series for x, _y in pts):
        ax.setTickType(QValueAxis.TicksDynamic)
        ax.setTickAnchor(float(xmin))
        ax.setTickInterval(max(1.0, math.ceil((xmax - xmin) / 8)))
        ax.setLabelFormat("%d")
    chart.legend().setAlignment(Qt.AlignBottom)
    return chart


def bar_chart(title, categories, sets, value_title="",
              horizontal=True, abs_values=False) -> QChart:
    """sets: [(name, [value per category], QColor|None)].  When
    abs_values is true the value axis labels show absolute counts — for
    mirrored charts like the pyramid, so the left side isn't read as
    negative animals."""
    chart = QChart()
    chart.setTitle(title)
    ser = QHorizontalBarSeries() if horizontal else QBarSeries()
    ser.setBarWidth(0.9)
    lo = hi = 0.0
    for name, vals, *col in sets:
        st = QBarSet(name)
        st.append([float(v) for v in vals])
        if col and col[0] is not None:
            st.setColor(col[0])
        if vals:
            lo = min(lo, min(vals))
            hi = max(hi, max(vals))
        ser.append(st)
    chart.addSeries(ser)
    cats = QBarCategoryAxis()
    cats.append(categories)
    vals = QValueAxis() if not abs_values else QCategoryAxis()
    if abs_values:
        vals.setLabelsPosition(QCategoryAxis.AxisLabelsPositionOnValue)
    vals.setTitleText(value_title)
    if horizontal:
        chart.addAxis(cats, Qt.AlignLeft)
        chart.addAxis(vals, Qt.AlignBottom)
    else:
        chart.addAxis(cats, Qt.AlignBottom)
        chart.addAxis(vals, Qt.AlignLeft)
    ser.attachAxis(cats)
    ser.attachAxis(vals)
    if len(categories) > 20:
        cats.setTruncateLabels(False)
        f = cats.labelsFont()
        f.setPointSizeF(max(6.0, f.pointSizeF() * 0.8))
        cats.setLabelsFont(f)
    vals.setRange(lo, hi or 1)
    if abs_values:
        span = max(abs(lo), abs(hi), 1)
        step = next((s for s in (1, 2, 5, 10, 20, 50, 100, 200)
                     if span / s <= 6), 500)
        for v in range(int(math.floor(lo / step)) * step,
                       int(math.ceil(hi / step)) * step + 1, step):
            vals.append(str(abs(v)), float(v))
    if len(sets) > 1:
        chart.legend().setAlignment(Qt.AlignBottom)
    else:
        chart.legend().setVisible(False)
    return chart


def histogram(title, values, x_title, bins=12) -> QChart:
    """Evenly binned vertical histogram of numeric values."""
    values = list(values)
    hi = max(values) if values else 0.0
    hi = hi if hi > 0 else 1.0
    counts = [0] * bins
    for v in values:
        counts[min(bins - 1, int(v / hi * bins))] += 1
    cats = [f"{hi * i / bins:.3f}" for i in range(bins)]
    return bar_chart(title, cats, [("animals", counts, None)],
                     value_title="animals", horizontal=False)


def age_pyramid(title, ages_m, ages_f, ages_u=(),
                bin_years=0, on_pick=None) -> QChart:
    """Horizontal population pyramid: males left, females right.
    on_pick(category_index, set_name) is called when a bar is
    clicked."""
    all_a = list(ages_m) + list(ages_f) + list(ages_u)
    top = max(all_a) if all_a else 1
    bin_years = bin_years or 1
    nb = max(1, math.ceil((top + 1) / bin_years))

    def counts(ages):
        c = [0] * nb
        for a in ages:
            c[min(nb - 1, int(a // bin_years))] += 1
        return c

    if bin_years == 1:
        cats = [f"{i}y" for i in range(nb)]
    else:
        cats = [f"{i * bin_years}-{i * bin_years + bin_years - 1}y"
                for i in range(nb)]
    ch = bar_chart(
        title, cats,
        [("Males", [-c for c in counts(ages_m)], MALE),
         ("Females", counts(ages_f), FEMALE),
         ("Unknown sex", counts(ages_u), UNKNOWN)],
        value_title="living animals", horizontal=True,
        abs_values=True)
    if on_pick:
        ser = ch.series()[0]
        ser.clicked.connect(
            lambda idx, bs: on_pick(idx, bs.label()))
    return ch
