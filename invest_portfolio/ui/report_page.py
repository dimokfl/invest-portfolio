"""Вкладка 'Отчёт' — таблица + интерактивная диаграмма (PyQt6-Charts)."""
from collections import defaultdict

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter,
    QAbstractItemView, QMessageBox, QFrame, QGraphicsSimpleTextItem,
    QGraphicsPathItem, QCheckBox, QDateEdit
)
from PyQt6.QtCore import Qt, QMargins, QTimer, QDate
from PyQt6.QtGui import (QColor, QPainter, QBrush, QFont, QPen,
                         QPainterPath)

from PyQt6.QtCharts import (
    QChart, QChartView, QPieSeries, QPieSlice,
    QBarSeries, QStackedBarSeries, QBarSet, QLineSeries,
    QBarCategoryAxis, QValueAxis, QAbstractBarSeries
)

from database import db
from settings import settings
from ui.styles import get_theme


def _t():
    return get_theme(settings.get('theme', 'classic'))


COLOR_POS = '#10B981'
COLOR_NEG = '#EF4444'

PIE_COLORS = [
    '#2563EB', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6',
    '#EC4899', '#14B8A6', '#F97316', '#06B6D4', '#84CC16',
    '#6366F1', '#D946EF', '#0891B2', '#65A30D', '#EAB308',
]


def _fmt(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:,.{decimals}f}".replace(',', ' ')


def _fmt_signed(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:+,.{decimals}f}".replace(',', ' ')


def _center_all_cells_report(table, skip_columns=None):
    skip = set(skip_columns or [])
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            if c in skip:
                continue
            it = table.item(r, c)
            if it:
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)


# ══════════════════ КОНФИГУРАЦИЯ РАЗДЕЛОВ ══════════════════
SECTIONS_CONFIG = {
    'Распределение по активам': {
        'chart': 'pie', 'calc': True,
        'detail': ['Подробно', 'Укрупненно', 'Общее'],
        'detail_default': 'Подробно',
    },
    'Распределение по валюте': {'chart': 'pie', 'calc': True, 'detail': None},
    'Распределение по счетам': {'chart': 'pie', 'calc': True, 'detail': None},
    'Облигации — амортизация': {'chart': 'pie', 'calc': True, 'detail': None},
    'Облигации — оферты': {'chart': 'pie', 'calc': True, 'detail': None},
    'Облигации — тип купона': {'chart': 'pie', 'calc': True, 'detail': None},
    'Облигации — тип облигации': {'chart': 'pie', 'calc': True, 'detail': None},
    'Акции — дивиденды': {'chart': 'pie', 'calc': True, 'detail': None},
    'Финансовый результат по инструментам': {
        'chart': 'bar', 'calc': False, 'detail': None,
    },
    'Лучшие результаты': {
        'chart': 'bar', 'calc': False,
        'detail': ['Все', 'Облигации', 'Акции', 'Опционы', 'Фьючерсы'],
        'detail_default': 'Все',
    },
    'Худшие результаты': {
        'chart': 'bar', 'calc': False,
        'detail': ['Все', 'Облигации', 'Акции', 'Опционы', 'Фьючерсы'],
        'detail_default': 'Все',
    },
    'Архивные бумаги итог': {
        'chart': 'bar', 'calc': False,
        'detail': ['Все', 'Облигации', 'Акции', 'Опционы', 'Фьючерсы'],
        'detail_default': 'Все',
    },
    'Динамика портфеля': {
        'chart': 'line', 'calc': False, 'detail': None,
    },
}


# ══════════════════ КАСТОМНЫЙ QChartView ══════════════════
class _ClickableChartView(QChartView):
    """QChartView, который сообщает о кликах по пустому месту."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bg_click_callback = None

    def mousePressEvent(self, event):
        if self.bg_click_callback:
            self.bg_click_callback()
        super().mousePressEvent(event)


# ══════════════════ ОБЁРТКА НАД QCHART ══════════════════
class ChartWidget(QWidget):
    """Диаграмма-бублик или вертикальная гистограмма с ручными подписями."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.view = _ClickableChartView()
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.view.setFrameShape(QFrame.Shape.NoFrame)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)

        # Своя легенда — вертикальный список, центрированный по горизонтали
        self.legend_box = QWidget()
        self.legend_layout = QVBoxLayout(self.legend_box)
        self.legend_layout.setContentsMargins(0, 8, 0, 0)
        self.legend_layout.setSpacing(3)
        self.legend_box.setVisible(False)

        legend_wrap = QHBoxLayout()
        legend_wrap.addStretch()
        legend_wrap.addWidget(self.legend_box)
        legend_wrap.addStretch()
        lay.addLayout(legend_wrap)

        self._on_click = None
        self._on_bg_click = None
        self._pie_slices = {}
        self._bar_names = []
        self.chart = None
        self.view.bg_click_callback = self._handle_bg_click

        # Для ручных подписей
        self._last_kind = None
        self._bar_values = []
        self._bar_ax_min = 0.0
        self._bar_ax_max = 1.0
        self._label_items = []

        # Для линейного графика — ручные подписи по Y
        self._line_y_min = 0
        self._line_y_max = 1
        self._line_axis_items = []
        self._line_show_labels = False
        self._line_data = []
        self._unit = '₽'
        self._divisor = 1.0
        self._leader_items = []
        self._line_series = None

        self._new_chart()

    def set_background_callback(self, cb):
        self._on_bg_click = cb

    def _handle_bg_click(self):
        if self._on_bg_click:
            self._on_bg_click()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._last_kind == 'bar':
            QTimer.singleShot(30, self._draw_manual_bar_labels)
        elif self._last_kind == 'line':
            QTimer.singleShot(30, self._draw_line_labels)

    def _new_chart(self):
        # Сбрасываем ссылки на слайсы старого чарта — они уже удалены
        # (иначе ловим RuntimeError: QPieSlice has been deleted)
        self._pie_slices = {}
        chart = QChart()
        chart.setAnimationOptions(QChart.AnimationOption.NoAnimation)
        chart.legend().setVisible(False)
        chart.setBackgroundRoundness(0)
        chart.setMargins(QMargins(8, 16, 8, 8))
        t = _t()
        chart.setBackgroundBrush(QBrush(QColor(t['card'])))
        chart.setTitleBrush(QBrush(QColor(t['text'])))
        chart.legend().setLabelColor(QColor(t['text']))
        self.view.setChart(chart)
        self.chart = chart

    def clear(self):
        self._clear_labels()
        self._pie_slices = {}
        self._bar_names = []
        self._on_click = None
        self._last_kind = None
        self._bar_values = []
        self.legend_box.setVisible(False)
        self._new_chart()

    def _clear_labels(self):
        for it in self._label_items:
            sc = it.scene()
            if sc is not None:
                sc.removeItem(it)
        self._label_items = []
        for it in self._line_axis_items:
            sc = it.scene()
            if sc is not None:
                sc.removeItem(it)
        self._line_axis_items = []
        for it in self._leader_items:
            sc = it.scene()
            if sc is not None:
                sc.removeItem(it)
        self._leader_items = []

    # ── Круговая (бублик) ──
    def set_pie(self, data, title, total, on_click=None):
        self._clear_labels()
        self._last_kind = 'pie'
        self._new_chart()
        self.chart.setTitle(title)
        self._on_click = on_click
        self._pie_slices = {}
        t = _t()

        series = QPieSeries()
        series.setHoleSize(0.45)
        series.setPieSize(0.75)

        for i, (name, value) in enumerate(data):
            pct = (value / total * 100) if total else 0
            legend_text = f"{name} — {_fmt(value)} ₽ ({pct:.1f}%)"
            sl = series.append(legend_text, value)
            sl.setProperty('category_name', name)
            color = PIE_COLORS[i % len(PIE_COLORS)]
            sl.setBrush(QBrush(QColor(color)))
            sl.setBorderColor(QColor(t['card']))
            sl.setBorderWidth(2)
            sl.setLabelVisible(False)
            self._pie_slices[name] = sl

        series.clicked.connect(self._pie_clicked)
        self.chart.addSeries(series)

        # Встроенную легенду не используем — рисуем свою
        self.chart.legend().setVisible(False)

        # Очищаем старую
        while self.legend_layout.count():
            item = self.legend_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        for i, (name, value) in enumerate(data):
            pct = (value / total * 100) if total else 0
            color = PIE_COLORS[i % len(PIE_COLORS)]

            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(8)

            swatch = QLabel()
            swatch.setFixedSize(14, 14)
            swatch.setStyleSheet(
                f"background:{color}; border-radius:3px;")
            rl.addWidget(swatch)

            text = QLabel(f"{name} — {_fmt(value)} ₽ ({pct:.1f}%)")
            text.setStyleSheet(
                f"color:{t['text']};"
                f" font-size:13px; font-family:'{settings.get('font_family', 'Segoe UI')}';")
            rl.addWidget(text)
            rl.addStretch()

            self.legend_layout.addWidget(row)

        self.legend_box.setVisible(True)

    def _pie_clicked(self, sl):
        for s in list(self._pie_slices.values()):
            try:
                s.setExploded(False)
            except RuntimeError:
                pass
        try:
            sl.setExploded(True)
            sl.setExplodeDistanceFactor(0.1)
        except RuntimeError:
            pass
        if self._on_click:
            name = sl.property('category_name')
            if name:
                self._on_click(name)

    def highlight_pie(self, name):
        for s in list(self._pie_slices.values()):
            try:
                s.setExploded(False)
            except RuntimeError:
                pass
        if name and name in self._pie_slices:
            try:
                sl = self._pie_slices[name]
                sl.setExploded(True)
                sl.setExplodeDistanceFactor(0.1)
            except RuntimeError:
                pass

    def reset_pie_highlight(self):
        for s in list(self._pie_slices.values()):
            try:
                s.setExploded(False)
            except RuntimeError:
                pass

    # ── Гистограмма ──
    def set_bar(self, data, title, on_click=None, force_color=None):
        self._clear_labels()
        self._last_kind = 'bar'
        self.legend_box.setVisible(False)
        self._new_chart()
        self.chart.setTitle(title)
        self._on_click = on_click
        self._bar_names = [n for n, _ in data]
        self._bar_values = [v for _, v in data]
        t = _t()
        values = self._bar_values

        vmin = min(values) if values else 0
        vmax = max(values) if values else 0

        all_pos = all(v >= 0 for v in values)
        all_neg = all(v <= 0 for v in values)

        if force_color == 'pos' or (force_color is None and all_pos):
            series = QBarSeries()
            s = QBarSet('')
            for v in values:
                s.append(v)
            s.setColor(QColor(COLOR_POS))
            series.append(s)
            y_min, y_max = 0, vmax * 1.25 if vmax else 1
        elif force_color == 'neg' or (force_color is None and all_neg):
            series = QBarSeries()
            s = QBarSet('')
            for v in values:
                s.append(v)
            s.setColor(QColor(COLOR_NEG))
            series.append(s)
            # запас снизу — чтобы подписи под столбиками влезли
            y_min, y_max = vmin * 1.55 if vmin else -1, 0
        else:
            series = QStackedBarSeries()
            sp = QBarSet('Прибыль')
            sn = QBarSet('Убыток')
            for v in values:
                sp.append(max(v, 0))
                sn.append(min(v, 0))
            sp.setColor(QColor(COLOR_POS))
            sn.setColor(QColor(COLOR_NEG))
            series.append(sp)
            series.append(sn)
            y_min, y_max = vmin * 1.55, vmax * 1.25

        # Встроенные подписи выключаем — рисуем вручную
        series.setLabelsVisible(False)

        self.chart.addSeries(series)

        axis_x = QBarCategoryAxis()
        axis_x.append([n for n, _ in data])
        axis_x.setLabelsColor(QColor(t['text']))
        axis_x.setGridLineVisible(False)
        self.chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(axis_x)

        axis_y = QValueAxis()
        axis_y.setLabelsColor(QColor(t['text']))
        axis_y.setGridLineColor(QColor(t['border']))
        axis_y.setLabelFormat('%.0f')
        axis_y.setRange(y_min, y_max)
        self.chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_y)

        self._bar_ax_min = y_min
        self._bar_ax_max = y_max

        series.clicked.connect(self._bar_clicked)

        # Рисуем подписи вручную после того, как layout посчитается
        QTimer.singleShot(60, self._draw_manual_bar_labels)

    def _draw_manual_bar_labels(self):
        """Рисуем подписи поверх столбиков в правильных местах."""
        self._clear_labels()
        if self._last_kind != 'bar' or not self._bar_values:
            return

        scene = self.chart.scene()
        if scene is None:
            return
        plot = self.chart.plotArea()
        if plot.isEmpty() or plot.width() <= 0 or plot.height() <= 0:
            # layout ещё не посчитан — попробуем ещё раз чуть позже
            QTimer.singleShot(80, self._draw_manual_bar_labels)
            return

        n = len(self._bar_values)
        col_w = plot.width() / n
        span = self._bar_ax_max - self._bar_ax_min
        if span == 0:
            span = 1

        font = QFont(settings.get('font_family', 'Segoe UI'), 9)
        font.setBold(True)

        for i, val in enumerate(self._bar_values):
            x_center = plot.left() + col_w * (i + 0.5)
            # Y точки val на графике
            y_val = plot.bottom() - (val - self._bar_ax_min) / span * plot.height()

            text = f"{val:+,.0f} ₽".replace(',', ' ')
            item = QGraphicsSimpleTextItem(text)
            item.setBrush(QBrush(QColor(COLOR_POS if val >= 0 else COLOR_NEG)))
            item.setFont(font)
            br = item.boundingRect()

            if val >= 0:
                # Над верхушкой столбика
                item.setPos(x_center - br.width() / 2,
                            y_val - br.height() - 4)
            else:
                # Под нижней точкой столбика, но не ниже границы plot
                y_pos = y_val + 4
                max_y = plot.bottom() - br.height() - 2
                if y_pos > max_y:
                    y_pos = max_y
                item.setPos(x_center - br.width() / 2, y_pos)

            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            scene.addItem(item)
            self._label_items.append(item)

    def _bar_clicked(self, index, barset):
        if self._on_click and 0 <= index < len(self._bar_names):
            self._on_click(self._bar_names[index])
            
    # ── Линейный график ──
    # ── Линейный график ──
    # ── Линейный график ──
    def set_line(self, data, title, show_labels=False):
        """data: [(month_label, value)]. Линия по месяцам."""
        self._clear_labels()
        self._last_kind = 'line'
        self._line_show_labels = show_labels
        self._line_data = list(data)
        self.legend_box.setVisible(False)
        self._new_chart()
        self.chart.setTitle(title)
        self._on_click = None
        # Большой левый отступ — для Y-подписей вручную
        self.chart.setMargins(QMargins(80, 24, 24, 24))
        t = _t()

        series = QLineSeries()
        series.setPointsVisible(True)

        pen = QPen(QColor(t['primary']))
        pen.setWidth(2)
        series.setPen(pen)

        for i, (_, v) in enumerate(data):
            series.append(i, v)

        # Сохраняем серию, чтобы потом получать точные координаты точек
        self._line_series = series

        # Встроенные подписи точек выключаем — рисуем свои
        series.setPointLabelsVisible(False)

        self.chart.addSeries(series)

        axis_x = QBarCategoryAxis()
        axis_x.append([name for name, _ in data])
        axis_x.setLabelsColor(QColor(t['text']))
        axis_x.setGridLineVisible(False)
        axis_x.setLabelsFont(
            QFont(settings.get('font_family', 'Segoe UI'), 8))
        self.chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(axis_x)

        axis_y = QValueAxis()
        axis_y.setLabelsVisible(False)
        axis_y.setGridLineColor(QColor(t['border']))

        values = [v for _, v in data]
        step = 500000
        if values:
            vmin, vmax = min(values), max(values)
            y_min = int(vmin // step) * step
            y_max = int(vmax // step) * step + step
            if y_max <= y_min:
                y_max = y_min + step
        else:
            y_min, y_max = 0, step

        self._line_y_min = y_min
        self._line_y_max = y_max

        # Единицы измерения — по максимальному значению
        max_val = max(abs(v) for v in values) if values else 0
        if max_val >= 1_000_000:
            self._unit = 'M'
            self._divisor = 1_000_000.0
        elif max_val >= 100_000:
            self._unit = 'K'
            self._divisor = 1_000.0
        else:
            self._unit = '₽'
            self._divisor = 1.0

        axis_y.setRange(y_min, y_max)
        axis_y.setTickType(QValueAxis.TickType.TicksDynamic)
        axis_y.setTickInterval(step)
        axis_y.setTickAnchor(0)

        self.chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_y)

        QTimer.singleShot(80, self._draw_line_labels)

    def _fmt_num(self, raw):
        """Форматирует число с учётом единиц измерения."""
        v = raw / self._divisor
        if self._unit == '₽':
            return f"{v:,.0f}".replace(',', ' ') + " ₽"
        if self._unit == 'K':
            return f"{v:,.0f}".replace(',', ' ') + "K ₽"
        # M
        s = f"{v:,.2f}".replace(',', ' ').replace('.', ',')
        return s + "M ₽"
        
    def _fmt_short(self, raw):
        """Короткий формат для подписи точки (без ₽)."""
        v = raw / self._divisor
        if self._unit == '₽':
            return f"{v:,.0f}".replace(',', ' ')
        if self._unit == 'K':
            return f"{v:,.0f}K".replace(',', ' ')
        s = f"{v:,.2f}".replace(',', ' ').replace('.', ',')
        return s + "M"        

    def _draw_line_labels(self):
        """Y-подписи и подписи точек по РЕАЛЬНЫМ координатам из чарта."""
        if self._last_kind != 'line':
            return
        for it in self._line_axis_items:
            sc = it.scene()
            if sc is not None:
                sc.removeItem(it)
        self._line_axis_items = []
        for it in self._leader_items:
            sc = it.scene()
            if sc is not None:
                sc.removeItem(it)
        self._leader_items = []

        scene = self.chart.scene()
        if scene is None or self._line_series is None:
            return
        plot = self.chart.plotArea()
        if plot.isEmpty() or plot.height() <= 0:
            QTimer.singleShot(80, self._draw_line_labels)
            return

        t = _t()
        font = QFont(settings.get('font_family', 'Segoe UI'), 9)
        font_b = QFont(settings.get('font_family', 'Segoe UI'), 8)
        font_b.setBold(True)

        span = self._line_y_max - self._line_y_min
        if span <= 0:
            return

        # ── Y-подписи ──
        step = 500000
        v = self._line_y_min
        while v <= self._line_y_max:
            y_pos = plot.bottom() - (v - self._line_y_min) / span * plot.height()
            text = self._fmt_num(v)
            item = QGraphicsSimpleTextItem(text)
            item.setBrush(QBrush(QColor(t['text_muted'])))
            item.setFont(font)
            br = item.boundingRect()
            item.setPos(plot.left() - br.width() - 8,
                        y_pos - br.height() / 2)
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            scene.addItem(item)
            self._line_axis_items.append(item)
            v += step

        # ── Подписи точек ──
        if not self._line_show_labels or not self._line_data:
            return

        # Точные экранные координаты каждой точки из чарта
        pts = []
        for i, (_, val) in enumerate(self._line_data):
            try:
                data_pt = self._line_series.at(i)
                screen_pt = self.chart.mapToPosition(
                    data_pt, self._line_series)
                pts.append((screen_pt.x(), screen_pt.y(), val))
            except Exception:
                continue

        if not pts:
            return

        segments = []
        for i in range(len(pts) - 1):
            segments.append((pts[i][0], pts[i][1],
                             pts[i + 1][0], pts[i + 1][1]))

        def _seg_hits_rect(lx1, ly1, lx2, ly2, rx1, ry1, rx2, ry2):
            dx = lx2 - lx1
            dy = ly2 - ly1
            p = (-dx, dx, -dy, dy)
            q = (lx1 - rx1, rx2 - lx1, ly1 - ry1, ry2 - ly1)
            u1, u2 = 0.0, 1.0
            for pi, qi in zip(p, q):
                if pi == 0:
                    if qi < 0:
                        return False
                else:
                    t_ = qi / pi
                    if pi < 0:
                        if t_ > u2: return False
                        if t_ > u1: u1 = t_
                    else:
                        if t_ < u1: return False
                        if t_ < u2: u2 = t_
            return True

        def _line_hits(rect):
            rx1, ry1, rx2, ry2 = rect
            for (sx1, sy1, sx2, sy2) in segments:
                if _seg_hits_rect(sx1, sy1, sx2, sy2, rx1, ry1, rx2, ry2):
                    return True
            return False

        occupied = []

        def _label_hits(rect, pad=4):
            x1, y1, x2, y2 = rect
            for (rx1, ry1, rx2, ry2) in occupied:
                if (rx1 - pad < x2 and x1 < rx2 + pad and
                        ry1 - pad < y2 and y1 < ry2 + pad):
                    return True
            return False

        GAP = 10
        for x_pos, y_pos, val in pts:
            text = self._fmt_short(val)
            item = QGraphicsSimpleTextItem(text)
            item.setBrush(QBrush(QColor(t['primary'])))
            item.setFont(font_b)
            br = item.boundingRect()
            w, h = br.width(), br.height()

            chosen = None

            # 1) Над точкой — этажами вверх
            for k in range(40):
                yy = y_pos - h - GAP - k * (h + 4)
                if yy < plot.top() + 2:
                    break
                xx = x_pos - w / 2
                if xx < plot.left() + 2:
                    xx = plot.left() + 2
                if xx + w > plot.right() - 2:
                    xx = plot.right() - w - 2
                rect = (xx, yy, xx + w, yy + h)
                if _label_hits(rect) or _line_hits(rect):
                    continue
                chosen = (xx, yy)
                break

            # 2) Под точкой — этажами вниз
            if chosen is None:
                for k in range(40):
                    yy = y_pos + GAP + k * (h + 4)
                    if yy + h > plot.bottom() - 2:
                        break
                    xx = x_pos - w / 2
                    if xx < plot.left() + 2:
                        xx = plot.left() + 2
                    if xx + w > plot.right() - 2:
                        xx = plot.right() - w - 2
                    rect = (xx, yy, xx + w, yy + h)
                    if _label_hits(rect) or _line_hits(rect):
                        continue
                    chosen = (xx, yy)
                    break

            # 3) Fallback — над точкой без проверок
            if chosen is None:
                xx = max(plot.left() + 2,
                         min(x_pos - w / 2, plot.right() - w - 2))
                yy = max(plot.top() + 2, y_pos - h - GAP)
                chosen = (xx, yy)

            cx, cy = chosen
            item.setPos(cx, cy)
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            scene.addItem(item)
            self._line_axis_items.append(item)
            occupied.append((cx, cy, cx + w, cy + h))


# ══════════════════ СТРАНИЦА ══════════════════
class ReportPage(QWidget):
    """Отчёт: слева две таблицы (основная + детали), справа диаграмма."""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        t = QLabel("ОТЧЁТ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addSpacing(12)

        bar.addWidget(QLabel("Раздел:"))
        self.section_combo = QComboBox()
        self.section_combo.addItems(list(SECTIONS_CONFIG.keys()))
        self.section_combo.currentTextChanged.connect(self._on_section_change)
        bar.addWidget(self.section_combo)

        self.detail_label = QLabel("Детализация:")
        bar.addWidget(self.detail_label)
        self.detail_combo = QComboBox()
        self.detail_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.detail_combo)

        self.calc_label = QLabel("Расчёт:")
        bar.addWidget(self.calc_label)
        self.calc_combo = QComboBox()
        self.calc_combo.addItems(["По закупочным", "По текущим"])
        self.calc_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.calc_combo)

        # ── Специфично для «Динамика портфеля» ──
        self.hist_period_label = QLabel("Период:")
        bar.addWidget(self.hist_period_label)

        self.hist_period_combo = QComboBox()
        self.hist_period_combo.addItems(["Все", "Год", "Произвольный"])
        self.hist_period_combo.currentTextChanged.connect(
            self._on_hist_period_changed)
        bar.addWidget(self.hist_period_combo)

        self.hist_year_combo = QComboBox()
        for y in range(2020, 2035):
            self.hist_year_combo.addItem(str(y))
        self.hist_year_combo.setCurrentText(str(QDate.currentDate().year()))
        self.hist_year_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.hist_year_combo)

        self.hist_date_from = QDateEdit()
        self.hist_date_from.setCalendarPopup(True)
        self.hist_date_from.setDisplayFormat("dd.MM.yyyy")
        self.hist_date_from.setDate(QDate.currentDate().addYears(-1))
        self.hist_date_from.dateChanged.connect(self.refresh)
        bar.addWidget(self.hist_date_from)

        self.hist_date_to = QDateEdit()
        self.hist_date_to.setCalendarPopup(True)
        self.hist_date_to.setDisplayFormat("dd.MM.yyyy")
        self.hist_date_to.setDate(QDate.currentDate())
        self.hist_date_to.dateChanged.connect(self.refresh)
        bar.addWidget(self.hist_date_to)

        self.chk_line_labels = QCheckBox("Показывать данные на графике")
        self.chk_line_labels.setChecked(False)
        self.chk_line_labels.stateChanged.connect(self.refresh)
        bar.addWidget(self.chk_line_labels)

        bar.addStretch()

        b1 = QPushButton("🔄 Обновить")
        b1.clicked.connect(self.refresh)
        bar.addWidget(b1)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        layout.addLayout(bar)

        tt = _t()
        self.summary = QLabel("")
        self.summary.setStyleSheet(
            f"font-size: 13px; font-weight: 600; color: {tt['text']};"
            f" background: {tt['card']}; border-radius: 8px;"
            f" padding: 10px 16px; border: 1px solid {tt['border']};")
        layout.addWidget(self.summary)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(0)

        self.v_split = QSplitter(Qt.Orientation.Vertical)

        self.table = QTableWidget()
        self.table.setObjectName('report_main')
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Категория", "Сумма", "Доля"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setColumnWidth(1, 160)
        self.table.setColumnWidth(2, 110)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.v_split.addWidget(self.table)

        self.bottom_widget = QWidget()
        bl = QVBoxLayout(self.bottom_widget)
        bl.setContentsMargins(0, 6, 0, 0)
        bl.setSpacing(4)

        self.details_title = QLabel("ДЕТАЛИ — выберите категорию на диаграмме")
        self.details_title.setObjectName("PageTitle")
        bl.addWidget(self.details_title)

        self.details_table = QTableWidget()
        self.details_table.setObjectName('report_details')
        self.details_table.setColumnCount(4)
        self.details_table.setHorizontalHeaderLabels(
            ["Наименование", "Счёт", "Сумма", "Доля"])
        hd = self.details_table.horizontalHeader()
        hd.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hd.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        self.details_table.setColumnWidth(1, 120)
        self.details_table.setColumnWidth(2, 140)
        self.details_table.setColumnWidth(3, 110)
        self.details_table.verticalHeader().setVisible(False)
        self.details_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.details_table.setAlternatingRowColors(True)
        self.details_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        bl.addWidget(self.details_table)
        self.v_split.addWidget(self.bottom_widget)

        self.v_split.setSizes([400, 250])
        left_lay.addWidget(self.v_split)

        splitter.addWidget(left)

        self.chart_widget = ChartWidget()
        self.chart_widget.set_background_callback(self._on_chart_bg_click)
        splitter.addWidget(self.chart_widget)

        splitter.setSizes([700, 700])
        layout.addWidget(splitter, 1)

        self._current_flat = []
        self._current_total = 0.0

        self.table.itemSelectionChanged.connect(
            self._on_table_selection_changed)

        self._on_section_change()
        self.refresh()

        try:
            from ui.main_window import _bind_column_width_save
            _bind_column_width_save(self.table, 'report_main')
            _bind_column_width_save(self.details_table, 'report_details')
        except Exception:
            pass

    def _on_section_change(self):
        section = self.section_combo.currentText()
        cfg = SECTIONS_CONFIG.get(section, {})

        detail_items = cfg.get('detail')
        show_detail = bool(detail_items)
        show_calc = cfg.get('calc', False)

        if show_detail:
            self.detail_combo.blockSignals(True)
            self.detail_combo.clear()
            self.detail_combo.addItems(detail_items)
            default = cfg.get('detail_default')
            if default and default in detail_items:
                self.detail_combo.setCurrentText(default)
            self.detail_combo.blockSignals(False)

        self.detail_label.setVisible(show_detail)
        self.detail_combo.setVisible(show_detail)
        self.calc_label.setVisible(show_calc)
        self.calc_combo.setVisible(show_calc)

        # Контролы для «Динамика портфеля»
        is_history = (section == 'Динамика портфеля')
        self.hist_period_label.setVisible(is_history)
        self.hist_period_combo.setVisible(is_history)
        self.chk_line_labels.setVisible(is_history)
        if is_history:
            period = self.hist_period_combo.currentText()
            self.hist_year_combo.setVisible(period == "Год")
            self.hist_date_from.setVisible(period == "Произвольный")
            self.hist_date_to.setVisible(period == "Произвольный")
        else:
            self.hist_year_combo.setVisible(False)
            self.hist_date_from.setVisible(False)
            self.hist_date_to.setVisible(False)

        # Скрыть/показать нижнюю таблицу для bar/line-разделов
        chart_kind = cfg.get('chart')
        self.bottom_widget.setVisible(chart_kind not in ('bar', 'line'))

        self.refresh()
        
    def _on_hist_period_changed(self):
        """Переключение типа периода в «Динамика портфеля»."""
        section = self.section_combo.currentText()
        is_history = (section == 'Динамика портфеля')
        period = self.hist_period_combo.currentText()
        self.hist_year_combo.setVisible(is_history and period == "Год")
        self.hist_date_from.setVisible(
            is_history and period == "Произвольный")
        self.hist_date_to.setVisible(
            is_history and period == "Произвольный")
        self.refresh()        

    # ══════════════════ СБОРЩИКИ ДАННЫХ ══════════════════
    # Формат flat: [(category, name, account, value), ...]

    def _bond_value_for_acc(self, b, acc, use_current):
        qty = acc['qty']
        if qty <= 0:
            return 0.0
        if use_current:
            price = b.get('current_price_rub') or b.get('manual_price_rub') or 0
        else:
            price = acc['avg_price'] or 0
        return price * qty

    def _stock_value_for_acc(self, s, acc, use_current):
        qty = acc['qty']
        if qty <= 0:
            return 0.0
        if use_current:
            price = s.get('current_price') or s.get('manual_price') or 0
        else:
            price = acc['avg_price'] or 0
        return price * qty

    def _collect_assets_flat(self, use_current):
        r = []
        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            for acc in pos['accounts']:
                v = self._stock_value_for_acc(s, acc, use_current)
                if v > 0:
                    r.append(('Акции', s['name'] or s['ticker'],
                              acc['account_name'], v))
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            btype = b.get('bond_type', 'Корп')
            ctype = (b.get('currency_type') or 'RUB').upper()
            if btype in ('Гос', 'Муниц'):
                cat = 'ОФЗ / Муниципальные'
            elif ctype == 'RUB':
                cat = 'Облигации РФ — Корпоративные'
            else:
                cat = 'Облигации — Валютные корпоративные'
            for acc in pos['accounts']:
                v = self._bond_value_for_acc(b, acc, use_current)
                if v > 0:
                    r.append((cat, b['name'] or b['ticker'],
                              acc['account_name'], v))
        free = db.get_free_cash()
        if free > 0:
            r.append(('Свободные средства', 'Свободные средства',
                      '—', free))
        return r

    def _aggregate_flat(self, flat, level):
        if level == 'Подробно':
            return flat
        result = []
        for cat, name, acc, val in flat:
            if level == 'Укрупненно':
                if cat in ('ОФЗ / Муниципальные',
                           'Облигации РФ — Корпоративные'):
                    new_cat = 'Облигации РФ'
                elif cat == 'Облигации — Валютные корпоративные':
                    new_cat = 'Облигации валютные'
                else:
                    new_cat = cat
            else:
                if cat in ('ОФЗ / Муниципальные',
                           'Облигации РФ — Корпоративные',
                           'Облигации — Валютные корпоративные'):
                    new_cat = 'Облигации'
                else:
                    new_cat = cat
            result.append((new_cat, name, acc, val))
        return result

    def _collect_by_currency_flat(self, use_current):
        r = []
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            cur = (b.get('currency_type') or 'RUB').upper()
            for acc in pos['accounts']:
                v = self._bond_value_for_acc(b, acc, use_current)
                if v > 0:
                    r.append((cur, b['name'] or b['ticker'],
                              acc['account_name'], v))
        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            for acc in pos['accounts']:
                v = self._stock_value_for_acc(s, acc, use_current)
                if v > 0:
                    r.append(('RUB', s['name'] or s['ticker'],
                              acc['account_name'], v))
        return r

    def _collect_by_account_flat(self, use_current):
        r = []
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            for acc in pos['accounts']:
                v = self._bond_value_for_acc(b, acc, use_current)
                if v > 0:
                    r.append((acc['account_name'],
                              b['name'] or b['ticker'],
                              acc['account_name'], v))
        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            for acc in pos['accounts']:
                v = self._stock_value_for_acc(s, acc, use_current)
                if v > 0:
                    r.append((acc['account_name'],
                              s['name'] or s['ticker'],
                              acc['account_name'], v))
        return r

    def _collect_bonds_by_amortization_flat(self, use_current):
        r = []
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            cat = 'С амортизацией' if b.get('amortization') else 'Без амортизации'
            for acc in pos['accounts']:
                v = self._bond_value_for_acc(b, acc, use_current)
                if v > 0:
                    r.append((cat, b['name'] or b['ticker'],
                              acc['account_name'], v))
        return r

    def _collect_bonds_by_offer_flat(self, use_current):
        r = []
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            cat = 'С офертой' if b.get('offer') else 'Без оферты'
            for acc in pos['accounts']:
                v = self._bond_value_for_acc(b, acc, use_current)
                if v > 0:
                    r.append((cat, b['name'] or b['ticker'],
                              acc['account_name'], v))
        return r

    def _collect_bonds_by_coupon_type_flat(self, use_current):
        r = []
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            cat = 'Плавающий' if b.get('coupon_type') == 'Флоат' else 'Фиксированный'
            for acc in pos['accounts']:
                v = self._bond_value_for_acc(b, acc, use_current)
                if v > 0:
                    r.append((cat, b['name'] or b['ticker'],
                              acc['account_name'], v))
        return r

    def _collect_bonds_by_type_flat(self, use_current):
        r = []
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            btype = b.get('bond_type', 'Корп')
            if btype == 'Гос':
                cat = 'Государственные'
            elif btype == 'Муниц':
                cat = 'Муниципальные'
            else:
                cat = 'Корпоративные'
            for acc in pos['accounts']:
                v = self._bond_value_for_acc(b, acc, use_current)
                if v > 0:
                    r.append((cat, b['name'] or b['ticker'],
                              acc['account_name'], v))
        return r

    def _collect_stocks_by_dividends_flat(self, use_current):
        r = []
        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            cat = 'С дивидендами' if s.get('has_dividends') else 'Без дивидендов'
            for acc in pos['accounts']:
                v = self._stock_value_for_acc(s, acc, use_current)
                if v > 0:
                    r.append((cat, s['name'] or s['ticker'],
                              acc['account_name'], v))
        return r

    def _collect_financial_flat(self):
        r = []
        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            if (pos['total_result'] == 0 and pos['qty'] == 0
                    and not pos['blocks']):
                continue
            r.append(('Облигации', b['name'] or b['ticker'], '—',
                      pos['total_result']))
        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            if (pos['total_result'] == 0 and pos['qty'] == 0
                    and not pos['blocks']):
                continue
            r.append(('Акции', s['name'] or s['ticker'], '—',
                      pos['total_result']))
        for o in db.get_options():
            pos = db.get_option_position(o['id'])
            if (pos['total_result'] == 0 and pos['qty'] == 0
                    and not pos['blocks']):
                continue
            name = f"{o['base_asset']} {o['option_type']}"
            r.append(('Опционы', name, '—', pos['total_result']))
        for f in db.get_futures():
            pos = db.get_future_position(f['id'])
            if (pos['total_result'] == 0 and pos['qty'] == 0
                    and not pos['blocks']):
                continue
            name = f['base_asset'] or '—'
            r.append(('Фьючерсы', name, '—', pos['total_result']))
        return r

    def _collect_top_flat(self, instrument, worst):
        items = []

        def _add(cat, name, val):
            items.append((cat, name, '—', val))

        if instrument in ('Облигации', 'Все'):
            for b in db.get_bonds():
                pos = db.get_bond_position(b['id'])
                if (pos['total_result'] == 0 and pos['qty'] == 0
                        and not pos['blocks']):
                    continue
                _add('Облигации', b['name'] or b['ticker'],
                     pos['total_result'])
        if instrument in ('Акции', 'Все'):
            for s in db.get_stocks():
                pos = db.get_stock_position(s['id'])
                if (pos['total_result'] == 0 and pos['qty'] == 0
                        and not pos['blocks']):
                    continue
                _add('Акции', s['name'] or s['ticker'],
                     pos['total_result'])
        if instrument in ('Опционы', 'Все'):
            for o in db.get_options():
                pos = db.get_option_position(o['id'])
                if (pos['total_result'] == 0 and pos['qty'] == 0
                        and not pos['blocks']):
                    continue
                name = f"{o['base_asset']} {o['option_type']}"
                _add('Опционы', name, pos['total_result'])
        if instrument in ('Фьючерсы', 'Все'):
            for f in db.get_futures():
                pos = db.get_future_position(f['id'])
                if (pos['total_result'] == 0 and pos['qty'] == 0
                        and not pos['blocks']):
                    continue
                name = f['base_asset'] or '—'
                _add('Фьючерсы', name, pos['total_result'])

        if worst:
            items = [x for x in items if x[3] < 0]
            items.sort(key=lambda x: x[3])
        else:
            items = [x for x in items if x[3] > 0]
            items.sort(key=lambda x: -x[3])
        return items[:10]

    def _collect(self, section, use_current, detail_value):
        if section == 'Распределение по активам':
            flat = self._collect_assets_flat(use_current)
            return self._aggregate_flat(flat, detail_value)
        if section == 'Распределение по валюте':
            return self._collect_by_currency_flat(use_current)
        if section == 'Распределение по счетам':
            return self._collect_by_account_flat(use_current)
        if section == 'Облигации — амортизация':
            return self._collect_bonds_by_amortization_flat(use_current)
        if section == 'Облигации — оферты':
            return self._collect_bonds_by_offer_flat(use_current)
        if section == 'Облигации — тип купона':
            return self._collect_bonds_by_coupon_type_flat(use_current)
        if section == 'Облигации — тип облигации':
            return self._collect_bonds_by_type_flat(use_current)
        if section == 'Акции — дивиденды':
            return self._collect_stocks_by_dividends_flat(use_current)
        if section == 'Финансовый результат по инструментам':
            return self._collect_financial_flat()
        if section == 'Лучшие результаты':
            return self._collect_top_flat(detail_value or 'Все', worst=False)
        if section == 'Худшие результаты':
            return self._collect_top_flat(detail_value or 'Все', worst=True)
        return []

    def refresh(self):
        t = _t()
        section = self.section_combo.currentText()
        cfg = SECTIONS_CONFIG.get(section, {})

        # Восстанавливаем 3 колонки, если ушли с особого раздела
        if (section not in ('Архивные бумаги итог', 'Динамика портфеля')
                and self.table.columnCount() != 3):
            self._reset_main_table_columns()
        # Если ушли с «Динамики» на «Архивные» — надо 5 колонок
        if (section == 'Архивные бумаги итог'
                and self.table.columnCount() != 5):
            pass  # _refresh_archived сам перестроит

        # Особый раздел — обрабатывается отдельно
        if section == 'Архивные бумаги итог':
            detail_items = cfg.get('detail')
            detail_value = (self.detail_combo.currentText()
                            if detail_items else 'Все')
            self._refresh_archived(detail_value or 'Все')
            return

        # Особый раздел — динамика портфеля
        if section == 'Динамика портфеля':
            self._refresh_portfolio_history()
            return

        show_calc = cfg.get('calc', False)
        use_current = ((self.calc_combo.currentText() == "По текущим")
                       if show_calc else False)
        detail_items = cfg.get('detail')
        detail_value = (self.detail_combo.currentText()
                        if detail_items else None)

        flat = self._collect(section, use_current, detail_value)

        preserve_negative = section in (
            'Финансовый результат по инструментам',
            'Лучшие результаты',
            'Худшие результаты',
        )
        if not preserve_negative:
            flat = [x for x in flat if x[3] and x[3] > 0]

        if not flat:
            self.summary.setText("Нет данных для отображения")
            self.table.blockSignals(True)
            self.table.setRowCount(0)
            self.table.blockSignals(False)
            self.details_table.setRowCount(0)
            self.chart_widget.clear()
            return

        grouped = defaultdict(float)
        for cat, _, _, v in flat:
            grouped[cat] += v

        self._current_flat = flat
        total = sum(grouped.values())
        self._current_total = total

        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        items_sorted = sorted(grouped.items(), key=lambda x: -abs(x[1]))
        self.table.setRowCount(len(items_sorted) + 1)
        for i, (name, value) in enumerate(items_sorted):
            self.table.setItem(i, 0, QTableWidgetItem(name))
            amt = QTableWidgetItem(f"{_fmt(value)} ₽")
            amt.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(i, 1, amt)

            pct = (value / total * 100) if total else 0
            pct_item = QTableWidgetItem(
                f"{pct:+.2f}%" if total else '—')
            pct_item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
            pct_item.setForeground(QColor(t['primary']))
            f = pct_item.font(); f.setBold(True); pct_item.setFont(f)
            self.table.setItem(i, 2, pct_item)

        total_row = len(items_sorted)
        t_name = QTableWidgetItem("ИТОГО")
        f = t_name.font(); f.setBold(True); t_name.setFont(f)
        t_name.setBackground(QColor(t['primary_lt']))
        t_name.setForeground(QColor(t['primary']))
        self.table.setItem(total_row, 0, t_name)

        t_amt = QTableWidgetItem(f"{_fmt_signed(total)} ₽")
        t_amt.setTextAlignment(Qt.AlignmentFlag.AlignRight
                               | Qt.AlignmentFlag.AlignVCenter)
        f = t_amt.font(); f.setBold(True); t_amt.setFont(f)
        t_amt.setBackground(QColor(t['primary_lt']))
        t_amt.setForeground(
            QColor(t['primary']) if total >= 0 else QColor(COLOR_NEG))
        self.table.setItem(total_row, 1, t_amt)

        t_pct = QTableWidgetItem("—")
        t_pct.setTextAlignment(Qt.AlignmentFlag.AlignRight
                               | Qt.AlignmentFlag.AlignVCenter)
        f = t_pct.font(); f.setBold(True); t_pct.setFont(f)
        t_pct.setBackground(QColor(t['primary_lt']))
        t_pct.setForeground(QColor(t['primary']))
        self.table.setItem(total_row, 2, t_pct)

        self.table.setSortingEnabled(False)
        self.table.blockSignals(False)
        _center_all_cells_report(self.table, skip_columns=[0])

        count_label = ("Показано"
                       if section in ('Лучшие результаты',
                                      'Худшие результаты')
                       else "Категорий")
        parts = [
            f"Общая сумма: <b>{_fmt_signed(total)} ₽</b>",
            f"{count_label}: <b>{len(grouped)}</b>",
        ]
        if show_calc:
            parts.append(
                f"Расчёт: <b>{self.calc_combo.currentText().lower()}</b>")
        if detail_items:
            parts.append(f"Раздел: <b>{detail_value.lower()}</b>")
        self.summary.setText("  ·  ".join(parts))

        chart_kind = cfg.get('chart', 'pie')
        if chart_kind == 'bar':
            if section == 'Лучшие результаты':
                bar_data = [(n, v) for _, n, _, v in flat]
                self.chart_widget.set_bar(
                    bar_data, section, on_click=self._on_slice_clicked,
                    force_color='pos')
            elif section == 'Худшие результаты':
                bar_data = [(n, v) for _, n, _, v in flat]
                self.chart_widget.set_bar(
                    bar_data, section, on_click=self._on_slice_clicked,
                    force_color='neg')
            else:
                bar_data = sorted(grouped.items(), key=lambda x: -x[1])
                self.chart_widget.set_bar(
                    bar_data, section, on_click=self._on_slice_clicked)
        else:
            pie_data = sorted(grouped.items(), key=lambda x: -x[1])[:15]
            self.chart_widget.set_pie(
                pie_data, section, total,
                on_click=self._on_slice_clicked)

        self._clear_details()

        try:
            from ui.main_window import _restore_column_widths
            _restore_column_widths(self.table)
            _restore_column_widths(self.details_table)
        except Exception:
            pass

    def _on_slice_clicked(self, category):
        rows = [(name, acc, v) for cat, name, acc, v in self._current_flat
                if cat == category]
        if not rows:
            self._clear_details()
            return
        rows.sort(key=lambda x: -abs(x[2]))
        cat_total = sum(v for _, _, v in rows)

        self.details_title.setText(f"ДЕТАЛИ — {category}")
        self.details_table.setSortingEnabled(False)
        self.details_table.setRowCount(len(rows))
        t = _t()
        for i, (name, acc, value) in enumerate(rows):
            self.details_table.setItem(i, 0, QTableWidgetItem(name))
            self.details_table.setItem(i, 1, QTableWidgetItem(acc or '—'))
            amt = QTableWidgetItem(f"{_fmt(value)} ₽")
            amt.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                 | Qt.AlignmentFlag.AlignVCenter)
            amt.setForeground(
                QColor(COLOR_POS if value >= 0 else COLOR_NEG))
            self.details_table.setItem(i, 2, amt)

            pct = (value / cat_total * 100) if cat_total else 0
            pct_item = QTableWidgetItem(f"{pct:.2f}%")
            pct_item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
            pct_item.setForeground(QColor(t['primary']))
            f = pct_item.font(); f.setBold(True); pct_item.setFont(f)
            self.details_table.setItem(i, 3, pct_item)

        self.details_table.setSortingEnabled(True)
        _center_all_cells_report(self.details_table, skip_columns=[0])

        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.text() == category:
                self.table.blockSignals(True)
                self.table.selectRow(r)
                self.table.blockSignals(False)
                break

    def _on_table_selection_changed(self):
        items = self.table.selectedItems()
        if not items:
            self._clear_details()
            self.chart_widget.reset_pie_highlight()
            return
        row = items[0].row()
        name_item = self.table.item(row, 0)
        if not name_item:
            self._clear_details()
            self.chart_widget.reset_pie_highlight()
            return
        name = name_item.text()
        if name == "ИТОГО":
            self.table.blockSignals(True)
            self.table.clearSelection()
            self.table.blockSignals(False)
            self._clear_details()
            self.chart_widget.reset_pie_highlight()
            return

        self._on_slice_clicked(name)

        section = self.section_combo.currentText()
        if SECTIONS_CONFIG.get(section, {}).get('chart') == 'pie':
            self.chart_widget.highlight_pie(name)

    def _on_chart_bg_click(self):
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.blockSignals(False)
        self._clear_details()
        self.chart_widget.reset_pie_highlight()

    def _clear_details(self):
        self.details_title.setText(
            "ДЕТАЛИ — выберите категорию на диаграмме")
        self.details_table.setRowCount(0)

    # ─────────────── Архивные бумаги (№17) ───────────────
    def _reset_main_table_columns(self):
        """Возвращает основную таблицу к 3 колонкам (обычные разделы)."""
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Категория", "Сумма", "Доля"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 160)
        self.table.setColumnWidth(2, 110)
        
    def _collect_archived(self, instrument):
        """Список архивных бумаг: [(тип, наименование, invested, result)]."""
        rows = []

        def _add(type_name, name, pos):
            invested = 0.0
            for blk in pos['blocks']:
                for op in blk['operations']:
                    if op['quantity'] > 0:
                        invested += op['price'] * op['quantity']
            rows.append((type_name, name, invested, pos['total_result']))

        if instrument in ('Все', 'Облигации'):
            for b in db.get_bonds():
                pos = db.get_bond_position(b['id'])
                if pos['is_archived']:
                    _add('Облигация', b['name'] or b['ticker'], pos)
        if instrument in ('Все', 'Акции'):
            for s in db.get_stocks():
                pos = db.get_stock_position(s['id'])
                if pos['is_archived']:
                    _add('Акция', s['name'] or s['ticker'], pos)
        if instrument in ('Все', 'Опционы'):
            for o in db.get_options():
                pos = db.get_option_position(o['id'])
                if pos['is_archived']:
                    name = f"{o['base_asset']} {o['option_type']}"
                    _add('Опцион', name, pos)
        if instrument in ('Все', 'Фьючерсы'):
            for f in db.get_futures():
                pos = db.get_future_position(f['id'])
                if pos['is_archived']:
                    name = f['base_asset'] or '—'
                    _add('Фьючерс', name, pos)

        rows.sort(key=lambda x: x[3])  # худшие сверху
        return rows
        
    def _collect_portfolio_history(self, period="Все", year=None,
                                   date_from=None, date_to=None):
        """Возвращает [(month_label, total_value), ...] по закупочным ценам."""
        from collections import defaultdict
        from database import calculate_position

        # Собираем все операции по всем бумагам в один список
        all_ops = []
        for b in db.get_bonds():
            for op in db.get_bond_operations(b['id']):
                all_ops.append(('bond', b['id'], op))
        for s in db.get_stocks():
            for op in db.get_stock_operations(s['id']):
                all_ops.append(('stock', s['id'], op))
        for f in db.get_funds():
            for op in db.get_fund_operations(f['id']):
                all_ops.append(('fund', f['id'], op))
        for o in db.get_options():
            for op in db.get_option_operations(o['id']):
                all_ops.append(('option', o['id'], op))
        for fu in db.get_futures():
            for op in db.get_future_operations(fu['id']):
                all_ops.append(('future', fu['id'], op))

        if not all_ops:
            return []

        dates = [op['operation_date'][:10] for _, _, op in all_ops]
        first_month = min(dates)[:7]

        from datetime import date as _d
        last_month = _d.today().strftime('%Y-%m')

        # Список месяцев от первого до текущего
        months = []
        y, m = int(first_month[:4]), int(first_month[5:7])
        while True:
            months.append(f"{y:04d}-{m:02d}")
            if f"{y:04d}-{m:02d}" >= last_month:
                break
            m += 1
            if m > 12:
                m = 1
                y += 1

        # Фильтр по периоду
        if period == "Год" and year:
            months = [mm for mm in months if mm[:4] == str(year)]
        elif period == "Произвольный" and date_from and date_to:
            months = [mm for mm in months
                      if date_from <= mm <= date_to]

        # Группируем операции по (тип, id)
        grouped = defaultdict(list)
        for kind, aid, op in all_ops:
            grouped[(kind, aid)].append(op)

        month_names = ['', 'янв', 'фев', 'мар', 'апр', 'май', 'июн',
                       'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']

        result = []
        for month in months:
            y = int(month[:4])
            m = int(month[5:7]) + 1
            if m > 12:
                m = 1
                y += 1
            next_month = f"{y:04d}-{m:02d}"

            total = 0.0
            for (kind, aid), ops in grouped.items():
                ops_before = [o for o in ops
                              if o['operation_date'][:7] < next_month]
                if not ops_before:
                    continue
                use_total = kind in ('option', 'future')
                pos = calculate_position(ops_before,
                                         use_total_amount=use_total)
                qty = pos['qty']
                avg = pos['avg_price']
                if qty > 0 and avg:
                    total += qty * avg

            yy = int(month[:4]) % 100
            mm = int(month[5:7])
            label = f"{month_names[mm]}.{yy:02d}"
            result.append((label, total))

        return result        

    def _refresh_archived(self, instrument):
        """Рендер раздела «Архивные бумаги итог»."""
        t = _t()
        rows = self._collect_archived(instrument)

        # Перестроить таблицу под 5 колонок
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(
            ["№", "Наименование", "Вид", "Результат ₽", "Результат %"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 45)
        self.table.setColumnWidth(2, 100)
        self.table.setColumnWidth(3, 140)
        self.table.setColumnWidth(4, 100)

        self._clear_details()

        if not rows:
            self.summary.setText(
                f"Нет архивных бумаг (раздел: {instrument.lower()})")
            self.table.blockSignals(True)
            self.table.setRowCount(0)
            self.table.blockSignals(False)
            self.chart_widget.clear()
            return

        total_result = sum(x[3] for x in rows)

        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for i, (type_name, name, invested, result) in enumerate(rows):
            num_item = QTableWidgetItem(str(i + 1))
            num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(i, 0, num_item)

            self.table.setItem(i, 1, QTableWidgetItem(name))

            type_item = QTableWidgetItem(type_name)
            type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if type_name == 'Облигация':
                type_item.setForeground(QColor('#60A5FA'))
            elif type_name == 'Акция':
                type_item.setForeground(QColor('#34D399'))
            elif type_name == 'Опцион':
                type_item.setForeground(QColor('#A78BFA'))
            elif type_name == 'Фьючерс':
                type_item.setForeground(QColor('#FBBF24'))
            self.table.setItem(i, 2, type_item)

            res_item = QTableWidgetItem(f"{_fmt_signed(result)} ₽")
            res_item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
            res_item.setForeground(
                QColor(COLOR_POS if result >= 0 else COLOR_NEG))
            f = res_item.font(); f.setBold(True); res_item.setFont(f)
            self.table.setItem(i, 3, res_item)

            pct = (result / invested * 100) if invested else 0
            pct_item = QTableWidgetItem(
                f"{pct:+.2f}%" if invested else "—")
            pct_item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
            pct_item.setForeground(
                QColor(COLOR_POS if result >= 0 else COLOR_NEG))
            f = pct_item.font(); f.setBold(True); pct_item.setFont(f)
            self.table.setItem(i, 4, pct_item)

        self.table.blockSignals(False)
        self.table.setSortingEnabled(False)

        # Сводка
        c = (COLOR_POS if total_result >= 0 else COLOR_NEG)
        self.summary.setText(
            f"Архивных бумаг: <b>{len(rows)}</b>  ·  "
            f"Общий результат: "
            f"<b style='color:{c}'>{_fmt_signed(total_result)} ₽</b>  ·  "
            f"Раздел: <b>{instrument.lower()}</b>")

        # Гистограмма — результат по каждой бумаге
        bar_data = [(name, result) for _, name, _, result in rows]
        self.chart_widget.set_bar(
            bar_data, "Архивные бумаги", on_click=None)

        try:
            from ui.main_window import _restore_column_widths
            _restore_column_widths(self.table)
        except Exception:
            pass
            
    def _refresh_portfolio_history(self):
        """Рендер раздела «Динамика портфеля»."""
        t = _t()
        period = self.hist_period_combo.currentText()
        year = int(self.hist_year_combo.currentText())
        date_from = self.hist_date_from.date().toString("yyyy-MM")
        date_to = self.hist_date_to.date().toString("yyyy-MM")
        history = self._collect_portfolio_history(
            period=period, year=year,
            date_from=date_from, date_to=date_to)

        # Перестроить таблицу под 2 колонки
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(["Месяц", "Стоимость"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        self._clear_details()

        if not history:
            self.summary.setText("Нет данных по операциям")
            self.table.blockSignals(True)
            self.table.setRowCount(0)
            self.table.blockSignals(False)
            self.chart_widget.clear()
            return

        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(history))
        for i, (label, value) in enumerate(history):
            self.table.setItem(i, 0, QTableWidgetItem(label))
            self.table.setItem(i, 1, QTableWidgetItem(f"{_fmt(value)} ₽"))
            # Выравнивание применяем ПОСЛЕ setItem
            m = self.table.item(i, 0)
            m.setTextAlignment(Qt.AlignmentFlag.AlignHCenter |
                               Qt.AlignmentFlag.AlignVCenter)
            a = self.table.item(i, 1)
            a.setTextAlignment(Qt.AlignmentFlag.AlignHCenter |
                               Qt.AlignmentFlag.AlignVCenter)

        self.table.setSortingEnabled(False)
        self.table.blockSignals(False)

        # Сводка
        first_val = history[0][1] if history else 0
        last_val = history[-1][1] if history else 0
        delta = last_val - first_val
        c = COLOR_POS if delta >= 0 else COLOR_NEG
        self.summary.setText(
            f"Месяцев: <b>{len(history)}</b>  ·  "
            f"Текущая стоимость: <b>{_fmt(last_val)} ₽</b>  ·  "
            f"Рост с начала: "
            f"<b style='color:{c}'>{_fmt_signed(delta)} ₽</b>")

        show_labels = self.chk_line_labels.isChecked()
        self.chart_widget.set_line(history, "Динамика портфеля",
                                   show_labels=show_labels)           

    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(self.table, self, "Отчёт"):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")