"""Complete report navigation, preserving the earlier summary as a separate view."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from html import escape
from math import atan2, degrees, hypot
from string import Template
from PyQt6.QtCore import QEvent, QEasingCurve, QPointF, QRect, Qt, QRectF, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QBrush,QLinearGradient,QPainter,QPainterPath,QColor,QPen,QPixmap,QIcon
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,
    QLineEdit,QPushButton,QStackedWidget,QTreeWidget,QTreeWidgetItem,QHeaderView,QScrollArea,
    QFrame,QSizePolicy,QToolTip,QFileDialog,QMessageBox,QStyle,QStyleOptionViewItem)
from features.company_logos import saved_base_asset
from features.portfolio.bank_view import CLASSES, LEDGER_KINDS
from features.portfolio.report_catalog import (BANK_FACT_REPORTS, CASH_CLASS, CATALOG, SLICES, POSITION_REPORTS,
                                               bank_asset_report, bank_fact_report, build_report, payout_share_basis, ZERO)
from features.portfolio.read_model import KINDS
from features.portfolio.bank_trade_reports import bank_trade_report
from shared.instrument_search import prefix_match
from ui.bank_workspace import POSITION_TYPE
from ui.instrument_history import InstrumentHistoryPage
from ui.instrument_search import InstrumentSearchEdit
from ui.performance_reports import PerformancePage
from ui.portfolio_heatmap import PortfolioHeatmap
from ui.analytics_workspace import number_text
from ui.monitoring_theme import PALETTES
from ui.account_labels import account_label
from ui.companion import ROLE_PAIRS, archive_heading, is_archive, series_colors
from ui.companion_art import icon
from ui.horizon import TOKENS
from ui.horizon_tabs import motion_allowed
from ui.dropdown import BelowComboBox as QComboBox
from ui.company_branding import ISSUER_ROLE, IssuerNameDelegate
from ui.responsive_tables import ReportHeader,ReportTableItem,WrappedReportNames,center_report_table,center_report_row


RESULT_SIGN = Qt.ItemDataRole.UserRole + 2


def result_ink(theme, sign):
    light = theme == 'light' or theme.endswith('_light')
    if sign and sign > 0:
        return QColor(ROLE_PAIRS['positive'][0 if light else 1])
    if sign and sign < 0:
        return QColor(ROLE_PAIRS['negative'][0 if light else 1])
    return QColor('#151515' if light else '#F5F1E9')


def summary_value(text, sign=None):
    role = 'positive' if sign and sign > 0 else 'negative' if sign and sign < 0 else 'neutral'
    return f'<span style="font-size:14pt; font-weight:650; color:${role}">{escape(text)}</span>'


class SignedReportValues(WrappedReportNames):
    def paint(self, painter, option, index):
        if not index.data(RESULT_SIGN) or not option.state & QStyle.StateFlag.State_Selected:
            return super().paint(painter, option, index)
        prepared = QStyleOptionViewItem(option)
        self.initStyleOption(prepared, index)
        style = prepared.widget.style()
        area = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, prepared, prepared.widget)
        text, prepared.text = prepared.text, ''
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, prepared, painter, prepared.widget)
        painter.save()
        painter.setClipRect(option.rect, Qt.ClipOperation.IntersectClip)
        painter.setPen(index.data(Qt.ItemDataRole.ForegroundRole).color())
        painter.setFont(prepared.font)
        painter.drawText(area, int(prepared.displayAlignment) | Qt.TextFlag.TextWordWrap, text)
        painter.restore()


REPORT_TREE = (
    ('Структура портфеля', (
        ('Классы активов', 'assets', 'Классы активов'),
        ('Валюты', 'currency', ''), ('Счета', 'accounts', ''),
        ('Эмитенты и отрасли', 'concentration', 'Эмитенты'),
        ('Акции по дивидендности', 'dividends', 'Распределение'),
        ('Бумаги и топ позиций', 'assets', 'Бумаги'),
        ('Тепловая карта', 'heatmap', ''),
    )),
    ('Облигации', (
        ('Тип бумаги', 'bondtype', ''), ('Тип купона', 'coupon', ''),
        ('Амортизация', 'amortization', ''), ('Оферты', 'offers', ''),
    )),
    ('История стоимости', (
        ('Рыночная стоимость', 'bank:monthly', ''),
        ('Закупочная стоимость', 'growth', 'Стоимость покупки остатка'),
        ('Сравнение с индексом', 'benchmark', ''),
    )),
    ('Доход', (('Полученные выплаты', 'planfact', 'По периодам'),
               ('Источники выплат', 'planfact', 'По инструментам'))),
    ('Результат торговли', (
        ('Результат по бумагам', 'result', 'Результат операций'),
        ('История и результат по бумаге', 'instrument_history', ''),
        ('Вклад бумаг за период', 'contribution', ''),
        ('Архив и закрытые циклы', 'archive', ''), ('Вариационная маржа', 'margin', ''),
    )),
    ('Деньги и расходы', (
        ('Пополнения и выводы', 'funding', ''), ('Остатки и блокировки', 'bank:cash', ''),
        ('Комиссии', 'fees', ''), ('Фактические налоги', 'taxes', ''),
    )),
)

RANKING_REPORTS = frozenset(('result', 'best', 'worst'))
TRADE_REPORTS = frozenset(('growth', 'result', 'best', 'worst', 'archive'))
SOURCE_REPORTS = POSITION_REPORTS | TRADE_REPORTS | BANK_FACT_REPORTS.keys()
REPORT_ALIASES = {
    'bank:structure': ('assets', 'Классы активов'), 'bank:concentration': ('assets', 'Бумаги'),
    'bank:payouts': ('planfact', ''), 'bank:funding': ('funding', ''), 'bank:margin': ('margin', ''),
}
REPORT_DESCRIPTIONS = {
    ('assets', 'Классы активов'): 'Распределение по классам активов с детализацией состава каждого класса.',
    ('assets', 'Бумаги'): 'Список бумаг и топ позиций по стоимости.',
    ('planfact', 'По периодам'): 'Фактически полученные купоны и дивиденды по годам или месяцам. Прогноз доступен в основном разделе «Доход».',
    ('planfact', 'По инструментам'): 'Фактически полученные купоны и дивиденды в разрезе бумаг и счетов.',
    ('result', 'Результат операций'): 'Результат сделок по всем выбранным бумагам, с фильтром прибыли и убытка.',
    ('instrument_history', ''): 'Сделки, выплаты и итог по одной бумаге, включая закрытые позиции.',
    ('contribution', ''): 'Вклад бумаг в результат за выбранный период.',
    ('archive', ''): 'Закрытые позиции и отдельные циклы от открытия до полного закрытия.',
}


def display(value,unit='RUB'):
    return 'Нет данных' if value is None else number_text(value)+(' ₽' if unit=='RUB' else ' '+unit)


def derivative_subtotal(entries, unit):
    derivatives = [entry for entry in entries if entry.asset_kind in ('future', 'option') or entry.detail_label]
    if not derivatives:
        return None, ''
    labels = {entry.detail_label for entry in derivatives if entry.detail_label}
    if len(labels) != 1:
        return None, ''
    label = next(iter(labels))
    if any(entry.unit != unit or entry.detail_amount is None for entry in derivatives):
        return None, label
    return sum((entry.detail_amount for entry in derivatives), ZERO), label


def report_day(value):
    for candidate in (value[:10], value[:7] + '-01' if len(value) == 7 else ''):
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            continue
    return None


def month_keys(first, last):
    start, end = report_day(first), report_day(last)
    for ordinal in range(start.year * 12 + start.month - 1, end.year * 12 + end.month):
        year, month = divmod(ordinal, 12)
        yield f'{year:04d}-{month + 1:02d}'


class RingChart(QWidget):
    selected = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.theme = 'dark'
        self.unit = 'RUB'
        self.partial = False
        self.total = ZERO
        self.sectors = []
        self.selected_index = None
        self.reveal = QVariantAnimation(self)
        self.reveal.setDuration(500)
        self.reveal.setEasingCurve(QEasingCurve.Type.Linear)
        self.reveal.setStartValue(0.0)
        self.reveal.setEndValue(1.0)
        self.reveal.valueChanged.connect(lambda _: self.update())
        self.setMinimumSize(240, 230)
        self.setAccessibleName('Кольцевая диаграмма. Сектор и строка таблицы выбирают одну категорию.')

    def set_values(self, values, theme, unit, partial, *, remainder=None):
        self.theme, self.unit, self.partial = theme, unit, partial
        self.remainder = remainder
        self.total = sum(values, ZERO)
        self.sectors = []
        offset = 0.0
        for index, value in enumerate(values):
            if value > ZERO:
                sweep = float(value / self.total) * 360
                self.sectors.append((index, offset, sweep))
                offset += sweep
        self.update()

    def set_selection(self, index):
        self.selected_index = index
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if not event.spontaneous():
            self.play_reveal()

    def play_reveal(self):
        self.reveal.stop()
        if self.sectors and motion_allowed(self):
            self.reveal.start()

    def hideEvent(self, event):
        self.reveal.stop()
        super().hideEvent(event)

    def _geometry(self):
        side = min(self.width() - 48, self.height() - 50, 292)
        rect = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        return rect, side * 0.15

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = TOKENS.get(self.theme, PALETTES[self.theme])
        palette = series_colors(self.theme)
        rect, width = self._geometry()
        painter.setPen(QPen(QColor(colors['border']), width))
        painter.drawEllipse(rect)
        animated = self.reveal.state() == QVariantAnimation.State.Running
        extent = 360 * self.reveal.currentValue() if animated else 360
        for index, start, sweep in self.sectors:
            if start >= extent:
                break
            start_angle = round((90 - start) * 16)
            end_angle = round((90 - min(start + sweep, extent)) * 16)
            if start_angle == end_angle:
                continue
            color = QColor(colors['border'] if index == self.remainder else palette[index % len(palette)])
            painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawArc(rect, start_angle, end_angle - start_angle)
            if index == self.selected_index:
                ink = QColor('#17251B' if self.theme.endswith('_light') else '#111D13')
                ink.setAlpha(90)
                hatch = QBrush(ink, Qt.BrushStyle.BDiagPattern)
                painter.setPen(QPen(hatch, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                painter.drawArc(rect, start_angle, end_angle - start_angle)
        hole = rect.adjusted(width, width, -width, -width)
        font = painter.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2 if font.pointSizeF() > 0 else 14)
        painter.setFont(font)
        painter.setPen(QColor(colors['text']))
        center = display(self.total, self.unit) if self.total else 'Нет данных для круга'
        painter.drawText(hole.translated(0, -7 if self.total else 0),
                         Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, center)
        if self.total:
            font.setBold(False)
            font.setPointSizeF(9)
            painter.setFont(font)
            painter.setPen(QColor(colors['muted']))
            caption = 'Известная часть' if self.partial else 'Всего'
            painter.drawText(hole.translated(0, 17), Qt.AlignmentFlag.AlignCenter, caption)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        rect, width = self._geometry()
        radius = rect.width() / 2
        point = event.position() - rect.center()
        if abs(hypot(point.x(), point.y()) - radius) > width / 2:
            return
        angle = (90 - degrees(atan2(-point.y(), point.x()))) % 360
        if self.reveal.state() == QVariantAnimation.State.Running and angle > 360 * self.reveal.currentValue():
            return
        for index, start, sweep in self.sectors:
            if start <= angle < start + sweep:
                self.selected.emit(index)
                return

def rank_result_groups(groups, key, limit):
    values = [group for group in groups if group['amount'] and not group['unknown']]
    gains = sorted((group for group in values if group['amount'] > ZERO), key=lambda group: -group['amount'])
    losses = sorted((group for group in values if group['amount'] < ZERO), key=lambda group: group['amount'])
    if key == 'best':
        return gains[:limit]
    if key == 'worst':
        return list(reversed(losses[:limit]))
    half = limit // 2
    return gains[:half] + list(reversed(losses[:half]))


def change_summary(entries, unit):
    eligible = [entry for entry in entries if entry.unit == unit]
    matched = [entry for entry in eligible if entry.change is not None and (entry.cost_basis is not None or entry.amount is not None)]
    if not matched:
        return None, None, False
    value = sum((entry.change for entry in matched), ZERO)
    basis = sum((entry.cost_basis if entry.cost_basis is not None else entry.amount for entry in matched), ZERO)
    return value, value / basis * 100 if basis > ZERO else None, len(matched) < len(entries)


def format_change(value, percent, unit, partial=False):
    if value is None:
        return '—'
    sign = '+' if value > 0 else ''
    rate = f'{percent:+.2f}'.replace('.', ',') if percent else '0,00'
    return sign + display(value, unit) + (f' / {rate} %' if percent is not None else '') + (' *' if partial else '')


def change_cell(value, percent, unit, partial=False):
    text = format_change(value, percent, unit, partial)
    return ' / '.join(part.replace(' ', '\u00a0') for part in text.split(' / '))


class CartesianReport(QWidget):
    selected = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.entries = []
        self.theme = 'dark'
        self.unit = 'RUB'
        self.line = False
        self.temporal = False
        self.annual = False
        self.signed = False
        self.active = None
        self.hit_regions = []
        self.horizontal = False
        self.filled = False
        self.use_data_range = False
        self.setMinimumSize(240, 240)
        self.setAccessibleName('График отчёта')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = PALETTES[self.theme]
        self.hit_regions = []
        known = [value for _, _, value in self.entries if value is not None]
        if not known:
            painter.setPen(QColor(colors['muted']))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'Нет данных для графика')
            return
        if self.horizontal and min(known) >= ZERO and max(known) > ZERO:
            self._horizontal_bars(painter, colors, max(known))
            return

        low, high = (min(known), max(known)) if self.use_data_range else (min(ZERO, min(known)), max(ZERO, max(known)))
        if self.use_data_range and low == high:
            low -= max(abs(low) * Decimal('.02'), Decimal('.000001'))
            high += max(abs(high) * Decimal('.02'), Decimal('.000001'))
        span = high - low or Decimal(1)
        scale = max(abs(high), abs(low))
        divisor, suffix = (1_000_000, ' млн') if scale >= 1_000_000 else (1000, ' тыс.') if scale >= 1000 else (1, '')
        top, bottom = 28, self.height() - 43
        ticks = {low} if self.use_data_range else {ZERO}
        if high != low:
            for i in range(5):
                tick = low + span * Decimal(i) / 4
                if float(abs(tick) / span) * (bottom - top) >= 19:
                    ticks.add(tick)
        labels = {tick: (format(tick, '.6g').replace('.', ',') if self.use_data_range else
                         number_text(tick / divisor, 1 if suffix else 0) + suffix) for tick in ticks}
        left = max(painter.fontMetrics().horizontalAdvance(text) for text in labels.values()) + 16
        width = max(1, self.width() - left - 14)
        cell = width / len(self.entries)

        def ordinate(value):
            return bottom - float((value - low) / span) * (bottom - top)

        if self.filled and self.line:
            self._fill_line(painter, left, cell, top, ordinate(ZERO), ordinate)
        for tick in sorted(ticks):
            y = ordinate(tick)
            painter.setPen(QPen(QColor(colors.get('divider', colors['border'])), 1,
                                Qt.PenStyle.DotLine if tick else Qt.PenStyle.SolidLine))
            painter.drawLine(QPointF(left, y), QPointF(left + width, y))
            painter.setPen(QColor(colors['muted']))
            painter.drawText(QRectF(2, y - 8, left - 10, 16),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, labels[tick])

        painter.setPen(QColor(colors['muted']))
        painter.drawText(8, 18, '₽' if self.unit == 'RUB' else self.unit)
        label_count = max(2, width // (72 if self.temporal else 42))
        stride = max(1, (len(self.entries) + int(label_count) - 1) // int(label_count))
        previous = None
        for slot, (index, label, value) in enumerate(self.entries):
            x = left + cell * (slot + .5)
            rect = QRectF(x - cell / 2, top, cell, bottom - top + 32)
            self.hit_regions.append((rect, index, label, value))
            if index is not None and index == self.active and not self.filled:
                painter.fillRect(rect, QColor(colors['selected']))
            if value is not None:
                y = ordinate(value)
                tones = series_colors(self.theme)
                tone = QColor(colors['negative'] if value < 0 else colors['positive'] if self.signed else colors['accent'] if self.temporal
                              else tones[index % len(tones)])
                if self.line:
                    painter.setPen(QPen(tone, 2))
                    point = QPointF(x, y)
                    if previous is not None:
                        painter.drawLine(previous, point)
                    next_missing = slot == len(self.entries) - 1 or self.entries[slot + 1][2] is None
                    if len(self.entries) <= 24 or index == self.active or (previous is None and next_missing):
                        painter.setBrush(tone)
                        painter.drawEllipse(point, 2.5, 2.5)
                    previous = point
                elif value:
                    baseline = ordinate(ZERO)
                    bar_width = min(36, cell * .62)
                    painter.fillRect(QRectF(x - bar_width / 2, min(y, baseline), bar_width,
                                           max(1., abs(y - baseline))), tone)
            else:
                previous = None

            last_slot = len(self.entries) - 1
            show_label = slot % stride == 0
            if self.temporal:
                show_label = (slot in (0, last_slot) or
                              (show_label and (last_slot - slot) * cell >= 60))
            if show_label:
                painter.setPen(QColor(colors['muted']))
                text = (label if self.annual else label[5:7] + '.' + label[2:4]) if self.temporal else (
                    painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(cell - 5))
                    if cell >= 68 else str(slot + 1))
                label_width = 64 if self.temporal else cell
                label_left = min(max(0, x - label_width / 2), self.width() - label_width)
                painter.drawText(QRectF(label_left, bottom + 9, label_width, 20),
                                 Qt.AlignmentFlag.AlignCenter, text)

    def _horizontal_bars(self, painter, colors, maximum):
        metrics = painter.fontMetrics()
        left = min(self.width() * .36, max(metrics.horizontalAdvance(label) for _, label, _ in self.entries) + 12)
        values = [display(value, self.unit) for _, _, value in self.entries]
        right = max(metrics.horizontalAdvance(value) for value in values) + 14
        available = max(1, self.width() - left - right)
        height = min(36, (self.height() - 16) / len(self.entries))
        tones = series_colors(self.theme)
        for row, ((index, label, value), amount) in enumerate(zip(self.entries, values)):
            y = 8 + row * height
            region = QRectF(0, y, self.width(), height)
            self.hit_regions.append((region, index, label, value))
            if index == self.active:
                painter.fillRect(region, QColor(colors['selected']))
            painter.setPen(QColor(colors['text']))
            painter.drawText(QRectF(5, y, left - 12, height), Qt.AlignmentFlag.AlignVCenter,
                             metrics.elidedText(label, Qt.TextElideMode.ElideRight, int(left - 12)))
            if value is not None:
                bar = available * float(value / maximum)
                color = QColor(tones[row % len(tones)])
                painter.fillRect(QRectF(left, y + height * .22, bar, height * .56), color)
                painter.drawText(QRectF(left + bar + 6, y, right, height), Qt.AlignmentFlag.AlignVCenter, amount)

    def _fill_line(self, painter, left, cell, top, baseline, ordinate):
        shade = QColor('#A95162' if self.theme.endswith('_light') else '#A35764')
        shade.setAlpha(122)
        clear = QColor(shade)
        clear.setAlpha(8)
        gradient = QLinearGradient(0, top, 0, baseline)
        gradient.setColorAt(0, shade)
        gradient.setColorAt(1, clear)
        path = QPainterPath()
        points = []
        for slot, (_, _, value) in enumerate([*self.entries, (None, '', None)]):
            if value is not None:
                points.append(QPointF(left + cell * (slot + .5), ordinate(value)))
                continue
            if len(points) > 1:
                path.moveTo(points[0].x(), baseline)
                for point in points:
                    path.lineTo(point)
                path.lineTo(points[-1].x(), baseline)
                path.closeSubpath()
            points.clear()
        painter.fillPath(path, QBrush(gradient))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            for rect, index, _, _ in self.hit_regions:
                if rect.contains(event.position()):
                    if index is not None:
                        self.selected.emit(index)
                    return

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            for rect, _, label, value in self.hit_regions:
                if rect.contains(QPointF(event.pos())):
                    QToolTip.showText(event.globalPos(), label + ' · ' + display(value, self.unit), self)
                    return True
        return super().event(event)


class AnalyticsPage(QWidget):
    currency_requested = pyqtSignal()
    back_requested=pyqtSignal()
    def __init__(self, parent=None, *, branding=None):
        super().__init__(parent);self.model=None;self.flows=None;self.taxes=None;self.financing=None;self.theme='dark';self.report=None;self.current_groups=[]
        self._refreshing=False
        self.branding = branding
        self._rendered_report = None
        self._bank_class_details = {}
        self._source_choices = {}
        self._report_chart_key = None
        self.show_technical_details = False
        self._scope_entries = ()
        self._navigation_override = None
        self._navigation_resize = QTimer(self)
        self._navigation_resize.setSingleShot(True)
        self._navigation_resize.timeout.connect(self._fit_navigation)
        root=QVBoxLayout(self);root.setContentsMargins(16,8,16,12);root.setSpacing(7)
        self.heading_panel = QWidget()
        self.heading_panel.setObjectName('ReportHeading')
        heading = QHBoxLayout(self.heading_panel)
        heading.setContentsMargins(0, 0, 0, 0)
        self.report_title = QLabel('Отчёты')
        self.report_title.setObjectName('ScreenTitle')
        self.report_title.setWordWrap(True)
        heading.addWidget(self.report_title, 1)
        self.source_picker = QComboBox()
        self.source_picker.setAccessibleName('Источник отчёта')
        self.source_picker.addItem('Т-Банк', True)
        self.source_picker.addItem('Сохранённый учёт', False)
        self.source_picker.hide()
        self.source_picker.currentIndexChanged.connect(self._source_changed)
        heading.addWidget(self.source_picker, 0, Qt.AlignmentFlag.AlignTop)
        currency_link = QPushButton('Курсы валют')
        currency_link.clicked.connect(self.currency_requested.emit)
        heading.addWidget(currency_link)
        export = QPushButton('В Excel')
        export.clicked.connect(self.export_excel)
        heading.addWidget(export)
        self.navigation_toggle = QPushButton('Свернуть дерево')
        self.navigation_toggle.clicked.connect(self._toggle_navigation)
        heading.addWidget(self.navigation_toggle, 0, Qt.AlignmentFlag.AlignTop)
        root.addWidget(self.heading_panel)
        self.catalog = QComboBox()
        self.catalog.setAccessibleName('Выбор отчёта')
        for key, title in CATALOG:
            self.catalog.addItem(title, key)
        self.catalog.addItem('История и результат по бумаге', 'instrument_history')
        self.catalog.addItem('Вклад бумаг за период', 'contribution')
        self.catalog.addItem('Сравнение с индексом', 'benchmark')
        self.catalog.addItem('Тепловая карта', 'heatmap')
        self.catalog.hide()
        self.report_body = QHBoxLayout()
        self.report_body.setSpacing(14)
        root.addLayout(self.report_body, 1)
        self.workspace = QVBoxLayout()
        self.workspace.setSpacing(0)
        self.report_body.addLayout(self.workspace, 1)
        self._build_navigator()
        self._fit_navigation()
        self.bank_view = None
        self.bank_scroll = None
        self.bank_asset_source = False
        self._account_uses_bank = False
        self._scope_accounts = {False: None, True: None}
        self.page = QWidget()
        layout = QVBoxLayout(self.page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.workspace.addWidget(self.page, 1)
        self.instrument_history = InstrumentHistoryPage(self.branding)
        self.instrument_history.hide()
        self.workspace.addWidget(self.instrument_history, 1)
        self.performance = PerformancePage(self.branding)
        self.performance.hide()
        self.performance.open_paper.connect(self._open_performance_paper)
        self.workspace.addWidget(self.performance, 1)
        self.heatmap = PortfolioHeatmap(self.branding)
        self.heatmap.hide()
        self.workspace.addWidget(self.heatmap, 1)
        self.fx_book = None
        grid=QGridLayout();grid.setSpacing(6)
        self.report_filters = grid
        self.account=QComboBox();self.kind=QComboBox();self.pricing=QComboBox();self.slice=QComboBox();self.year=QComboBox();self.state=QComboBox()
        for key in ('all',*KINDS):self.kind.addItem(KINDS.get(key,'Все активы'),key)
        self.pricing.addItem('Рыночная структура','value');self.pricing.addItem('Покупка и результат','cost')
        for label,key in (('Все позиции','all'),('Текущие','current'),('Закрытые','closed')):self.state.addItem(label,key)
        self.filter_fields = ((self.account,'Счёт'),(self.kind,'Класс активов'),(self.pricing,'Оценка'),
                              (self.slice,'Срез'),(self.year,'Период'),(self.state,'Позиции'))
        for index,(widget,name) in enumerate(self.filter_fields):
            widget.setAccessibleName(name);widget.setToolTip(name);widget.setMinimumWidth(0);widget.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            grid.addWidget(widget,index//3,index%3);grid.setColumnStretch(index%3,1)
            widget.currentIndexChanged.connect(self.refresh)
        layout.addLayout(grid)
        tools=QHBoxLayout();self.search=InstrumentSearchEdit('Поиск по отчёту');tools.addWidget(self.search,1)
        self.search.combo.setPlaceholderText('Список бумаг')
        self.currency=QComboBox();self.currency.setAccessibleName('Валюта сумм');tools.addWidget(self.currency)
        self.plot_currency = QComboBox()
        self.plot_currency.setAccessibleName('Валюта графика')
        self.plot_currency.setToolTip('Валюта графика при открытых итогах по всем валютам')
        self.plot_currency.hide()
        tools.addWidget(self.plot_currency)
        self.limit=QComboBox()
        for label,value in (('10 категорий',10),('20 категорий',20),('50 категорий',50),('Все категории',0)):self.limit.addItem(label,value)
        self.limit.setCurrentIndex(1);tools.addWidget(self.limit)
        self.chart_mode=QComboBox()
        self.chart_mode.setAccessibleName('Вид диаграммы')
        for label,key in (('Авто','auto'),('Круговая','donut'),('Столбцы','bars'),('Линия','line')):self.chart_mode.addItem(label,key)
        tools.addWidget(self.chart_mode);layout.addLayout(tools)
        self.paper_scope = QComboBox()
        self.paper_scope.setAccessibleName('Количество бумаг')
        self.paper_scope.addItem('Все бумаги', False)
        self.paper_scope.addItem('Топ 10', True)
        self.paper_scope.currentIndexChanged.connect(self._render)
        tools.insertWidget(1, self.paper_scope)
        self.payment_scope = QComboBox()
        self.payment_scope.setAccessibleName('Вид выплаты')
        for label, kind in (('Купоны и дивиденды', 'all'), ('Купоны', 'bond'), ('Дивиденды', 'stock')):
            self.payment_scope.addItem(label, kind)
        self.payment_scope.currentIndexChanged.connect(self.refresh)
        tools.insertWidget(1, self.payment_scope)
        self.result_scope = QComboBox()
        self.result_scope.setAccessibleName('Знак результата')
        for label, key in (('Весь результат', 'result'), ('Прибыль', 'best'), ('Убыток', 'worst')):
            self.result_scope.addItem(label, key)
        self.result_scope.currentIndexChanged.connect(self._result_filter_changed)
        tools.insertWidget(1, self.result_scope)
        self.ranking_limit = QComboBox()
        self.ranking_limit.setAccessibleName('Количество инструментов в рейтинге')
        for count in (10, 20):
            self.ranking_limit.addItem(f'{count} инструментов', count)
        self.ranking_limit.setCurrentIndex(1)
        self.ranking_limit.currentIndexChanged.connect(self._render)
        tools.addWidget(self.ranking_limit)
        self.status = QLabel()
        self._summary_html = Template('')
        self.status.setObjectName('Muted')
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.setWordWrap(True)
        self.status.setContentsMargins(0, 3, 0, 3)
        layout.addWidget(self.status)
        self.note=QLabel();self.note.setWordWrap(True);self.note.setObjectName('Muted');layout.addWidget(self.note)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);layout.addWidget(scroll,1)
        content=QWidget();body=QVBoxLayout(content);body.setContentsMargins(0,0,0,0);body.setSpacing(12);scroll.setWidget(content)
        charts=QHBoxLayout();charts.setSpacing(14)
        self.compare_layout = charts
        self.chart_views=QStackedWidget();self.ring=RingChart();self.plot=CartesianReport()
        self.chart_views.addWidget(self.ring);self.chart_views.addWidget(self.plot)
        chart_scroll=QScrollArea();chart_scroll.setWidgetResizable(True);chart_scroll.setWidget(self.chart_views);chart_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chart_scroll=chart_scroll
        charts.addWidget(chart_scroll, 5)
        charts.setAlignment(chart_scroll, Qt.AlignmentFlag.AlignTop)
        self.groups=QTreeWidget();self.groups.setHeader(ReportHeader(self.groups));self.groups.setHeaderLabels(['Категория','Сумма','Доля']);self.groups.setRootIsDecorated(False);self.groups.setAlternatingRowColors(True)
        center_report_table(self.groups)
        self._wrap_report_names(self.groups, 0)
        self.groups.setItemDelegateForColumn(0, IssuerNameDelegate(self.groups, self))
        self.groups.setItemDelegateForColumn(1, SignedReportValues(self.groups))
        self.groups.setItemDelegateForColumn(2, SignedReportValues(self.groups))
        self.groups.setMinimumWidth(0);self.groups.setMinimumHeight(240);self.groups.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.groups.setColumnWidth(1,208);self.groups.setColumnWidth(2,102);charts.addWidget(self.groups, 6);body.addLayout(charts)
        self.detail_hint=QLabel('Выберите категорию на диаграмме или в таблице — ниже появится её состав.');self.detail_hint.setObjectName('Muted');self.detail_hint.setWordWrap(True);body.addWidget(self.detail_hint)
        self.content_scroll=scroll
        self.details=QTreeWidget();self.details.setHeader(ReportHeader(self.details));self.details.setHeaderLabels(['Дата','Инструмент','Счёт','Сумма','Источник / пояснение','Δ','Кол-во','Доля','Тикер','Вид','Ближайшая дата']);self.details.setRootIsDecorated(False);self.details.setAlternatingRowColors(True);self.details.setMinimumHeight(200)
        center_report_table(self.details)
        self._wrap_report_names(self.details, 1)
        self.details.setItemDelegateForColumn(1, IssuerNameDelegate(self.details, self))
        self.details.setItemDelegateForColumn(3, SignedReportValues(self.details))
        self.details.setItemDelegateForColumn(5, SignedReportValues(self.details))
        self.details.setColumnHidden(7, True)
        self.details.header().moveSection(8, 2)
        self.details.setColumnHidden(8, True)
        self.details.header().moveSection(9, 3)
        self.details.setColumnHidden(9, True)
        self.details.setColumnHidden(10, True)
        self.details.header().setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        for index,width in enumerate((110,210,150,155,350)):self.details.setColumnWidth(index,width)
        body.addWidget(self.details)
        self.catalog.currentIndexChanged.connect(self._report_changed)
        self.search.textChanged.connect(self._filter_report)
        self.currency.currentIndexChanged.connect(self._render);self.limit.currentIndexChanged.connect(self._render);self.chart_mode.currentIndexChanged.connect(self._render)
        self.plot_currency.currentIndexChanged.connect(self._render)
        self.groups.currentItemChanged.connect(self._details)
        self.ring.selected.connect(self._select);self.plot.selected.connect(self._select)

    @staticmethod
    def _wrap_report_names(table, column):
        table.setProperty('reportDataTable', True)
        table.setWordWrap(True)
        table.setUniformRowHeights(False)
        table.setItemDelegateForColumn(column, WrappedReportNames(table))

    def attach_bank_view(self, widget):
        self.bank_view = widget
        widget.set_technical_details(self.show_technical_details)
        self.bank_scroll = QScrollArea()
        self.bank_scroll.setWidgetResizable(True)
        self.bank_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.bank_scroll.setWidget(widget)
        self.bank_scroll.hide()
        self.workspace.addWidget(self.bank_scroll, 1)
        for key, title in (
            ('structure', 'Т-Банк · структура портфеля'), ('positions', 'Т-Банк · позиции'),
            ('monthly', 'Т-Банк · стоимость портфеля по месяцам'),
            ('concentration', 'Т-Банк · концентрация по бумагам'),
            ('payouts', 'Т-Банк · купоны и дивиденды'), ('funding', 'Т-Банк · пополнения и выводы'),
            ('margin', 'Т-Банк · вариационная маржа'),
            ('cash', 'Т-Банк · остатки и блокировки'),
        ):
            self.catalog.addItem(title, 'bank:' + key)
        self._sync_navigation()

    def _build_navigator(self):
        self.navigation_panel = QFrame()
        self.navigation_panel.setObjectName('ReportNavigation')
        self.navigation_panel.setFixedWidth(266)
        layout = QVBoxLayout(self.navigation_panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        caption = QLabel('Разделы отчётов')
        caption.setObjectName('ReportNavigationTitle')
        layout.addWidget(caption)
        self.navigation = QScrollArea()
        self.navigation.setObjectName('ReportNavigationScroll')
        self.navigation.setAccessibleName('Дерево отчётов')
        self.navigation.setFrameShape(QFrame.Shape.NoFrame)
        self.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.navigation.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName('ReportNavigationContent')
        branches = QVBoxLayout(content)
        branches.setContentsMargins(0, 0, 0, 0)
        branches.setSpacing(2)
        self.navigation.setWidget(content)
        layout.addWidget(self.navigation, 1)
        self.report_body.addWidget(self.navigation_panel)
        self.report_nodes = {}
        self.report_branches = []
        self._report_parents = {}
        self._selected_report = None
        for title, reports in REPORT_TREE:
            branch = QPushButton()
            branch.setObjectName('ReportBranch')
            branch.setCheckable(True)
            branch.setAccessibleName(title)
            branches.addWidget(branch)
            self.report_branches.append(branch)

            children = QWidget()
            entries = QVBoxLayout(children)
            entries.setContentsMargins(18, 0, 0, 0)
            entries.setSpacing(2)
            branches.addWidget(children)
            self._set_report_branch(branch, children, title, not self.report_nodes)
            branch.toggled.connect(
                lambda expanded, b=branch, c=children, name=title:
                self._set_report_branch(b, c, name, expanded)
            )
            for label, key, slice_name in reports:
                route = (key, slice_name)
                button = QPushButton(label)
                button.setObjectName('ReportLeaf')
                button.setCheckable(True)
                description = REPORT_DESCRIPTIONS.get(route, '')
                if description:
                    button.setToolTip(description)
                    button.setAccessibleDescription(description)
                button.clicked.connect(lambda checked, route=route: self._navigation_selected(route))
                entries.addWidget(button)
                self.report_nodes[route] = button
                self._report_parents[button] = branch
        branches.addStretch()

    @staticmethod
    def _set_report_branch(branch, children, title, expanded):
        branch.setChecked(expanded)
        branch.setText(('▾  ' if expanded else '▸  ') + title)
        branch.setAccessibleDescription('Развёрнуто' if expanded else 'Свёрнуто')
        children.setVisible(expanded)

    def _navigation_selected(self, route):
        self.open_report(*route)

    def open_report(self, key, slice_name='', *, reset_kind=True):
        key, slice_name = REPORT_ALIASES.get(key, (key, slice_name))
        index = self.catalog.findData(key)
        if index < 0:
            return
        if key in ('result', 'best', 'worst'):
            blocked = self.result_scope.blockSignals(True)
            self.result_scope.setCurrentIndex(self.result_scope.findData(key))
            self.result_scope.blockSignals(blocked)
        blocked = self.catalog.blockSignals(True)
        same_report = self.catalog.currentIndex() == index
        self.catalog.setCurrentIndex(index)
        self.catalog.blockSignals(blocked)
        if same_report and not slice_name:
            self._sync_navigation()
        else:
            self._report_changed(preferred_slice=slice_name, reset_kind=reset_kind)

    def _result_filter_changed(self):
        self.open_report(self.result_scope.currentData(), 'Результат операций', reset_kind=False)

    def _source_changed(self):
        self._source_choices[self.catalog.currentData()] = self.source_picker.currentData()
        self.refresh()

    def _uses_bank_source(self, key):
        return self.bank_view is not None and (getattr(self, 'broker_only', False)
                                              or self._source_choices.get(key, self.bank_asset_source))

    def _sync_navigation(self):
        key = self.catalog.currentData()
        slice_name = self.slice.currentText()
        if key in ('best', 'worst'):
            route = ('result', 'Результат операций')
        elif key == 'assets':
            route = ('assets', 'Бумаги' if slice_name == 'Бумаги' else 'Классы активов')
        elif key == 'result':
            route = ('result', 'Компоненты результата' if slice_name == 'Компоненты результата' else 'Результат операций')
        elif key == 'planfact':
            route = ('planfact', 'По инструментам' if slice_name == 'По инструментам' else 'По периодам')
        else:
            route = REPORT_ALIASES.get(key, (key, slice_name))
        node = self.report_nodes.get(route) or self.report_nodes.get((key, ''))
        if node is not None:
            if self._selected_report is not None and self._selected_report is not node:
                self._selected_report.setChecked(False)
            self._selected_report = node
            node.setChecked(True)
            self._report_parents[node].setChecked(True)
            self.navigation.ensureWidgetVisible(node, 0, 4)
            self.report_title.setText(node.text())
            self.report_title.setToolTip(node.toolTip())
        else:
            self.report_title.setText(self.catalog.currentText() or 'Отчёты')
            self.report_title.setToolTip('')
        enabled = self.bank_view is not None and self._supports_bank_source(key)
        self.source_picker.setVisible(enabled and not getattr(self, 'broker_only', False))
        blocked = self.source_picker.blockSignals(True)
        self.source_picker.setCurrentIndex(0 if self._uses_bank_source(key) else 1)
        self.source_picker.blockSignals(blocked)
        for route in (('bank:monthly', ''), ('bank:cash', '')):
            node = self.report_nodes[route]
            active = self.bank_view is not None
            node.setDisabled(not active)
            node.setToolTip(node.text() if active else 'Для этого отчёта нужны снимки Т-Банка')

    def _toggle_navigation(self):
        self._navigation_override = self.navigation_panel.isHidden()
        self._fit_navigation()

    def _fit_navigation(self):
        archive = is_archive(self.theme)
        threshold = 980 if archive else 1130
        show = self._navigation_override if self._navigation_override is not None else self.width() >= threshold
        if show == self.navigation_panel.isHidden():
            self.navigation_panel.setVisible(show)
        caption = 'Свернуть дерево' if show else 'Дерево отчётов'
        if self.navigation_toggle.text() != caption:
            self.navigation_toggle.setText(caption)
        if hasattr(self, 'compare_layout'):
            direction = (QHBoxLayout.Direction.TopToBottom if self._archive_growth() or show and self.width() < 1000
                         else QHBoxLayout.Direction.LeftToRight)
            if self.compare_layout.direction() != direction:
                self.compare_layout.setDirection(direction)
            self._fit_report_comparison(self.catalog.currentData() in RANKING_REPORTS or
                                        self.catalog.currentData() == 'assets' and self.slice.currentText() == 'Бумаги')

    def _fit_report_comparison(self, papers):
        growth = self._archive_growth()
        chart_height = 266 if growth else 318
        self.chart_scroll.setFixedHeight(chart_height)
        if growth:
            row_height = max(29, self.groups.fontMetrics().height() + 12)
            height = min(230, 39 + row_height * max(2, self.groups.topLevelItemCount()))
        else:
            height = max(chart_height, self.content_scroll.viewport().height() - 8) if papers else chart_height
        self.groups.setFixedHeight(height)

    def _archive_growth(self):
        return is_archive(self.theme) and self.catalog.currentData() == 'growth'

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._navigation_resize.isActive():
            self._navigation_resize.start(0)

    def set_bank_asset_source(self, enabled):
        if self.bank_asset_source != enabled:
            self.bank_asset_source = enabled
            if self._supports_bank_source(self.catalog.currentData()):
                self._sync_navigation()
                self._sync_scope_accounts()
                self.refresh()

    def refresh_bank_assets(self):
        if self.catalog.currentData() in ('instrument_history', 'contribution', 'benchmark', 'heatmap'):
            self.refresh()
            return
        if self._account_uses_bank:
            self._scope_accounts[True] = self.account.currentData()
            self._sync_scope_accounts(rebuild=True)
            self.refresh()

    def _supports_bank_source(self, key):
        return key in SOURCE_REPORTS

    def _sync_scope_accounts(self, *, rebuild=False):
        key = self.catalog.currentData()
        use_bank = self._uses_bank_source(key) and self._supports_bank_source(key)
        if not rebuild:
            self._scope_accounts[self._account_uses_bank] = self.account.currentData()
        if rebuild or self._account_uses_bank != use_bank:
            self._account_uses_bank = use_bank
            was_blocked = self.account.blockSignals(True)
            self.account.clear()
            self.account.addItem('Все счета', None)
            entries = self.bank_view.dataset.accounts if use_bank else getattr(self.model, 'accounts', ())
            for entry in entries:
                self.account.addItem(account_label(entry['name']), entry['id'])
            self.account.setCurrentIndex(max(0, self.account.findData(self._scope_accounts[use_bank])))
            self.account.blockSignals(was_blocked)
        if use_bank:
            bank_years = {int(value[:4]) for snapshot in self.bank_view.dataset.snapshots.values()
                          for event in snapshot.get('operations', ())
                          if (value := str(event.get('date') or ''))[:4].isdigit()}
            existing = {self.year.itemData(i) for i in range(self.year.count())}
            for year in sorted(bank_years - existing, reverse=True):
                self.year.addItem(str(year), year)
        index = self.kind.findData('cash')
        if use_bank and key == 'assets' and index < 0:
            self.kind.addItem(CASH_CLASS, 'cash')
        elif (not use_bank or key != 'assets') and index >= 0:
            was_blocked = self.kind.blockSignals(True)
            if self.kind.currentIndex() == index:
                self.kind.setCurrentIndex(0)
            self.kind.removeItem(index)
            self.kind.blockSignals(was_blocked)

    def set_scope(self,model,kind,account,flows=None,*,taxes=None,financing=None,as_of=None):
        self.as_of=as_of
        self.model=model;self.flows=flows;self.taxes=taxes;self.financing=financing;self._refreshing=True
        self._scope_accounts[False] = account
        self._sync_scope_accounts(rebuild=True)
        self.kind.setCurrentIndex(max(0,self.kind.findData(kind)))
        years={str(op.get('operation_date') or '')[:4] for row in model.groups for leg in row['legs'] for op in leg['operations']}
        years|={str(p.get('payment_date') or '')[:4] for row in model.groups for p in row.get('payments',[])}
        years|={str(p.get('payment_date') or '')[:4] for p in getattr(model,'receipt_rows',()) or ()}
        years|={str(r.get('day') or '')[:4] for r in getattr(flows,'rows',())}
        years|={str(r.day)[:4] for r in (*tuple(taxes or ()),*tuple(financing or ()))}
        self.year.clear();self.year.addItem('Вся сохранённая история',None)
        for year in sorted((y for y in years if len(y)==4 and y.isdigit()),reverse=True):self.year.addItem(year,int(year))
        self._refreshing=False;self._report_changed()
    def set_theme(self,theme):
        self.instrument_history.set_theme(theme if theme in TOKENS else 'companion_light')
        self.performance.set_theme(theme if theme in TOKENS else 'companion_light')
        self.heatmap.set_theme(theme if theme in TOKENS else 'companion_light')
        self.theme = theme if theme in PALETTES else 'dark'
        archive = is_archive(theme)
        self.navigation_panel.setFixedWidth(220 if archive else 266)
        target = self.workspace if archive else self.layout()
        if target.indexOf(self.heading_panel) < 0:
            other = self.layout() if archive else self.workspace
            other.removeWidget(self.heading_panel)
            target.insertWidget(0, self.heading_panel)
            self.report_body.removeWidget(self.navigation_panel)
            if archive:
                self.report_body.insertWidget(0, self.navigation_panel)
            else:
                self.report_body.addWidget(self.navigation_panel)
            self._arrange_report_filters(archive)
        colors = TOKENS.get(theme, PALETTES[self.theme])
        for table in (self.groups, self.details):
            table.header().sort_color = QColor(colors['text'])
            table.header().viewport().update()
        self.setStyleSheet('QComboBox:disabled {color:' + colors['muted'] +
                           ';background:' + colors['secondary'] + ';border:1px solid ' + colors['divider'] + ';}'
                           'QFrame#ReportNavigation {background:' + colors['inspector'] + ';border:1px solid ' +
                           colors['divider'] + ';border-radius:16px;}'
                           'QLabel#ReportNavigationTitle {background:transparent;font-size:15px;font-weight:700;padding:4px;}'
                           'QScrollArea#ReportNavigationScroll, QWidget#ReportNavigationContent {background:transparent;border:0;}'
                           'QPushButton#ReportBranch, QPushButton#ReportLeaf {background:transparent;border:1px solid transparent;'
                           'border-radius:8px;min-height:29px;text-align:left;padding:3px 6px;font-size:14px;}'
                           'QPushButton#ReportBranch {font-weight:700;}'
                           'QPushButton#ReportBranch:hover, QPushButton#ReportLeaf:hover {background:' + colors['hover'] + ';}'
                           'QPushButton#ReportLeaf:checked {background:' + colors['selected'] +
                           ';color:' + colors['selected_text'] + ';}'
                           'QPushButton#ReportBranch:focus, QPushButton#ReportLeaf:focus {border-color:' + colors['accent'] + ';}'
                           + (
                               'QFrame#ReportNavigation {border-radius:6px;border-color:' + colors['border'] + ';}'
                               'QLabel#ReportNavigationTitle {font-family:Georgia;color:' + archive_heading(theme) + ';}'
                               'QWidget#ReportHeading {background:transparent;border-bottom:1px solid ' + colors['divider'] + ';}'
                               'QPushButton#ReportLeaf:checked {border-left:3px solid ' + colors['accent'] + ';}'
                               if archive else ''
                           ))
        for branch, glyph in zip(self.report_branches, ('portfolio', 'sprout', 'calendar', 'income', 'analytics', 'accounts')):
            branch.setIcon(icon(glyph, theme, colors['accent']))
        if self.bank_view is not None:
            self.bank_view.set_theme(theme)
        for chart in (self.ring, self.plot):
            chart.theme = self.theme
            chart.update()
        self._show_archive_plot()
        self._fit_navigation()
        self._recolor_rows()
        self._recolor_summary()

    def _recolor_summary(self):
        self.status.setText(self._summary_html.safe_substitute(
            neutral=result_ink(self.theme, 0).name(),
            positive=result_ink(self.theme, 1).name(),
            negative=result_ink(self.theme, -1).name(),
        ))

    def _arrange_report_filters(self, archive):
        grid = self.report_filters
        for widget, _ in self.filter_fields:
            grid.removeWidget(widget)
        for column in range(6):
            grid.setColumnStretch(column, 1 if archive or column < 3 else 0)
        if archive:
            grid.addWidget(self.slice, 0, 0, 1, 6)
            for column, widget in enumerate((self.account, self.kind, self.pricing, self.year, self.state)):
                span = 2 if widget is self.account else 1
                grid.addWidget(widget, 1, column + (column > 0), 1, span)
        else:
            for index, (widget, _) in enumerate(self.filter_fields):
                grid.addWidget(widget, index // 3, index % 3)
    def _recolor_rows(self):
        palette = series_colors(self.theme)
        for table, columns in ((self.groups, (1, 2)), (self.details, (3, 5))):
            for row in range(table.topLevelItemCount()):
                item = table.topLevelItem(row)
                for column in columns:
                    item.setForeground(column, result_ink(self.theme, item.data(column, RESULT_SIGN)))
                if table is self.groups:
                    index = item.data(0, Qt.ItemDataRole.UserRole)
                    self._color_group(item, palette[index % len(palette)])

    @staticmethod
    def _color_group(item, color):
        swatch = QPixmap(12, 12)
        swatch.fill(QColor(color))
        icon = QIcon(swatch)
        icon.addPixmap(swatch, QIcon.Mode.Selected)
        item.setIcon(0, icon)

    def _set_result(self, item, column, value):
        sign = (value > 0) - (value < 0) if value is not None else 0
        item.setData(column, RESULT_SIGN, sign)
        item.setForeground(column, result_ink(self.theme, sign))
    def _report_changed(self,*_,preferred_slice='',reset_kind=True):
        if self._refreshing:return
        key=self.catalog.currentData()
        instrument_history = key == 'instrument_history'
        performance = key in ('contribution', 'benchmark')
        heatmap = key == 'heatmap'
        self.instrument_history.setVisible(instrument_history)
        self.performance.setVisible(performance)
        self.heatmap.setVisible(heatmap)
        self.page.setVisible(not (instrument_history or performance or heatmap))
        if instrument_history or performance or heatmap:
            if self.bank_scroll is not None:
                self.bank_scroll.hide()
            self._sync_navigation()
            self.refresh()
            return
        if reset_kind:
            blocked = self.kind.blockSignals(True)
            self.kind.setCurrentIndex(self.kind.findData('all'))
            self.kind.blockSignals(blocked)
        if self.bank_view is not None:
            bank_key = key.startswith('bank:') if isinstance(key, str) else False
            self.bank_scroll.setVisible(bank_key)
            self.page.setVisible(not bank_key)
            if bank_key:
                self._sync_navigation()
                key = key.removeprefix('bank:')
                if key == 'positions':
                    self.bank_view.show_screen('portfolio')
                else:
                    self.bank_view.report.setCurrentIndex(self.bank_view.report.findData(key))
                    self.bank_view.show_screen('analytics')
                return
        self.slice.blockSignals(True)
        self.slice.clear()
        choices = SLICES.get(key, ('Основной срез',))
        if key == 'assets':
            choices = ('Бумаги',) if preferred_slice == 'Бумаги' else ('Классы активов', 'Подробно', 'Укрупнённо')
        elif key == 'dividends' and preferred_slice == 'Распределение':
            choices = ('Распределение',)
        elif key == 'growth':
            choices = ('Стоимость покупки остатка',)
        self.slice.addItems(choices)
        if preferred_slice:
            self.slice.setCurrentText(preferred_slice)
        self.slice.blockSignals(False)
        if key == 'assets':
            self.pricing.blockSignals(True)
            self.pricing.setCurrentIndex(self.pricing.findData('cost'))
            self.pricing.blockSignals(False)
        self._sync_scope_accounts()
        self.slice.setEnabled(len(choices) > 1)
        self.refresh()

    def _open_performance_paper(self, key):
        account = self.performance.account.currentData()
        self.open_report('instrument_history')
        self.instrument_history.account.setCurrentIndex(max(0, self.instrument_history.account.findData(account)))
        self.instrument_history.select_paper(key)

    def _configure_filters(self):
        key = self.catalog.currentData()
        selected_slice = self.slice.currentText()
        self.paper_scope.setVisible(key == 'assets' and selected_slice == 'Бумаги')
        self.payment_scope.setVisible(key == 'planfact')
        if key == 'planfact':
            self.slice.setItemText(0, 'По годам' if self.year.currentData() is None else 'По месяцам')
        self.result_scope.setVisible(key in ('result', 'best', 'worst') and selected_slice != 'Компоненты результата')
        fixed={'amortization':'bond','offers':'bond','coupon':'bond','bondtype':'bond','dividends':'stock','margin':'future','funding':'all','taxes':'all'}
        if key == 'growth' and selected_slice == 'Пополнения и выводы':
            fixed['growth'] = 'all'
        self.kind.setEnabled(key not in fixed and key != 'planfact')
        if key in fixed:
            self.kind.blockSignals(True);self.kind.setCurrentIndex(self.kind.findData(fixed[key]));self.kind.blockSignals(False)
        dividend_distribution = key == 'dividends' and selected_slice == 'Распределение'
        self.year.setEnabled(not dividend_distribution and key not in ('assets','currency','accounts','amortization','offers','coupon','bondtype','concentration'))
        self.state.setEnabled(key in ('result','best','worst','archive') and selected_slice != 'Компоненты результата')
        self.pricing.setItemText(0, 'Рыночная структура' if key == 'assets' else 'По сохранённым ценам')
        self.pricing.setItemText(1, 'Покупка и результат' if key == 'assets' else 'По стоимости покупки')
        self.pricing.setEnabled(dividend_distribution or key in ('assets','currency','accounts','amortization','offers','coupon','bondtype','concentration'))
        self.pricing.setVisible(self.pricing.isEnabled())
        self.state.setVisible(self.state.isEnabled())
        self.kind.setVisible(key != 'planfact')
    def refresh(self,*_):
        if self._refreshing or self.model is None or self.catalog.currentData()=='summary' or str(self.catalog.currentData()).startswith('bank:'):return
        key = self.catalog.currentData()
        if key == 'instrument_history':
            self.instrument_history.set_source(self.bank_view.dataset if self.bank_view is not None else None,
                                               self.model.groups, self.as_of or date.today())
            return
        if key in ('contribution', 'benchmark'):
            self.performance.set_source(key, self.bank_view.dataset if self.bank_view is not None else None,
                                        self.model.groups, self.as_of or date.today())
            return
        if key == 'heatmap':
            self.heatmap.set_source(self.bank_view.dataset if self.bank_view is not None else None,
                                    self.model.groups, self.fx_book)
            return
        self._sync_scope_accounts()
        self._configure_filters()
        self._sync_navigation()
        filters = dict(kind=self.kind.currentData(), account=self.account.currentData(),
                       pricing=self.pricing.currentData() if self.pricing.isEnabled() else 'value',
                       slice_name=self.slice.currentText())
        if key == 'planfact':
            filters['kind'] = self.payment_scope.currentData()
        self._bank_class_details = {}
        if self._account_uses_bank and key in TRADE_REPORTS:
            dataset = self.bank_view.dataset
            self.report = bank_trade_report(dataset, self.model, key, account=filters['account'],
                                            kind=filters['kind'], year=self.year.currentData(),
                                            state=self.state.currentData() if self.state.isEnabled() else 'all',
                                            slice_name=filters['slice_name'], as_of=self.as_of)
            if key == 'result' and filters['slice_name'] == 'Компоненты результата' and filters['kind'] == 'all':
                for part in ('planfact', 'fees', 'taxes', 'margin'):
                    facts = bank_fact_report(dataset, self.model, part, account=filters['account'], kind='all',
                                             year=self.year.currentData(), slice_name='', as_of=self.as_of)
                    for fact in facts.entries:
                        if part == 'planfact':
                            fact.group = fact.event_kind
                    self.report.entries.extend(facts.entries)
        elif self._account_uses_bank and key in BANK_FACT_REPORTS and not (
                key == 'dividends' and filters['slice_name'] == 'Распределение'):
            self.report = bank_fact_report(self.bank_view.dataset, self.model, key, account=filters['account'],
                                           kind=filters['kind'], year=self.year.currentData(),
                                           slice_name=filters['slice_name'], as_of=self.as_of)
        elif self._account_uses_bank:
            self.report = bank_asset_report(self.bank_view.dataset, self.model, **filters, report_key=key)
            if key == 'assets' and filters['slice_name'] in ('Классы активов', 'Общее') and filters['pricing'] == 'value':
                positions = bank_asset_report(self.bank_view.dataset, self.model, **(filters | {'slice_name': 'Бумаги'}))
                details = defaultdict(list)
                for entry in positions.entries:
                    kind = entry.identity[0] if entry.identity else None
                    if kind in CLASSES and kind != 'currency':
                        details[CLASSES[kind][0], entry.account].append(entry)
                self._bank_class_details = details
        else:
            self.report = build_report(self.model,self.catalog.currentData(),**filters,
                                       state=self.state.currentData() if self.state.isEnabled() else 'all',
                                       year=self.year.currentData() if self.year.isEnabled() else None,
                                       flows=self.flows,taxes=self.taxes,financing=self.financing,as_of=self.as_of)
        warnings=[] if self._account_uses_bank else getattr(self.model,'warnings',[])
        if warnings:self.report.note+=' Ограничения источника: '+'; '.join(warnings[:3])+'.'
        gaps=[] if self._account_uses_bank else [g for g in getattr(self.model,'source_position_gaps',()) if (self.account.currentData() is None or g.get('account_id')==self.account.currentData()) and (self.kind.currentData()=='all' or g.get('kind')==self.kind.currentData())]
        self.source_incomplete=bool(gaps) or self.report.source_incomplete
        if gaps:self.report.note+=f' Несопоставленных позиций источника: {len(gaps)}. Общие доли не подтверждены.'
        if not self._account_uses_bank and key in ('dividends','planfact','result'):
            receipts=self.model.receipt_total(self.kind.currentData(),self.account.currentData())
            if receipts is not None and not receipts.get('complete',False):self.report.note+=' Покрытие выплат неполное; показан только доступный учёт.'
        self._scope_entries = tuple(self.report.entries)
        self.search.set_choices((entry.name, entry.ticker) for entry in self._scope_entries)
        self._filter_report()

    def _filter_report(self, *_):
        key = self.catalog.currentData()
        if self._refreshing or self.report is None or self.page.isHidden():
            return
        query = self.search.text().strip()
        self.report.entries = ([entry for entry in self._scope_entries
                                if prefix_match(query, entry.name, entry.account, entry.group, entry.ticker)]
                               if query else list(self._scope_entries))
        previous=self.currency.currentText();self.currency.blockSignals(True);self.currency.clear()
        units = {entry.unit for entry in self.report.entries}
        if self.report.include_unconverted_in_rub:
            units.add('RUB')
        if key == 'planfact' and len(units) > 1:
            self.currency.addItem('Все валюты', 'all')
            if self._rendered_report != key:
                previous = 'Все валюты'
        self.currency.addItems(sorted(units) or ['RUB'])
        if self.currency.findText(previous) >= 0:self.currency.setCurrentText(previous)
        elif self.currency.findText('RUB') >= 0:self.currency.setCurrentText('RUB')
        self.currency.setEnabled(self.currency.count() > 1)
        self.currency.blockSignals(False);self._render()
    def set_technical_details(self, enabled):
        if self.show_technical_details != enabled:
            self.show_technical_details = enabled
            if self.bank_view is not None:
                self.bank_view.set_technical_details(enabled)
            if self.report is not None:
                self._render()

    def _render(self,*_):
        if self.report is None:return
        key = self.catalog.currentData()
        slice_name = self.slice.currentText()
        payout_periods = key == 'planfact' and slice_name != 'По инструментам'
        payout_sources = key == 'planfact' and not payout_periods
        annual = payout_periods and self.year.currentData() is None
        temporal = self.report.chart == 'line' or payout_periods
        chart_key = (key, slice_name)
        if self._report_chart_key != chart_key:
            self._report_chart_key = chart_key
            self.chart_mode.blockSignals(True)
            self.chart_mode.setCurrentIndex(self.chart_mode.findData('donut' if chart_key == ('assets', 'Бумаги') else 'auto'))
            self.chart_mode.blockSignals(False)
            self.limit.blockSignals(True)
            self.limit.setCurrentIndex(self.limit.findData(0 if temporal else 20))
            self.limit.blockSignals(False)
        all_units = self.currency.currentData() == 'all'
        units = sorted({entry.unit for entry in self.report.entries})
        self.plot_currency.setVisible(all_units)
        if all_units and [self.plot_currency.itemText(i) for i in range(self.plot_currency.count())] != units:
            old = self.plot_currency.currentText()
            self.plot_currency.blockSignals(True)
            self.plot_currency.clear()
            self.plot_currency.addItems(units)
            self.plot_currency.setCurrentText(old if old in units else 'RUB' if 'RUB' in units else next(iter(units), ''))
            self.plot_currency.blockSignals(False)
        unit = self.plot_currency.currentText() if all_units else self.currency.currentText() or 'RUB'
        groups = [dict(group, unit=currency) for currency in (units if all_units else [unit])
                  for group in self.report.groups(currency)]
        purchase = self.report.purchase_result
        structure = key in POSITION_REPORTS and (key != 'dividends' or slice_name == 'Распределение')
        new_report = key != self._rendered_report
        self._rendered_report = key
        papers = key == 'assets' and self.slice.currentText() == 'Бумаги'
        ranking = key in RANKING_REPORTS
        margin = key == 'margin'
        margin_by_contract = margin and slice_name == 'По инструментам'
        full_height = papers or ranking
        self.ranking_limit.setVisible(ranking)
        if temporal:groups.sort(key=lambda g:(g['name'],g['unit']))
        else:groups.sort(key=lambda g:(g['amount'] is None,-abs(g['amount'] or ZERO),g['name']))
        if key=='best':groups.sort(key=lambda g:(g['amount'] is None or bool(g['unknown']),-(g['amount'] or ZERO)))
        elif key=='worst':groups.sort(key=lambda g:(g['amount'] is None or bool(g['unknown']),g['amount'] if g['amount'] is not None else ZERO))
        known=[g['amount'] for g in groups if g['amount'] is not None]
        total=sum(known,ZERO) if known and not all_units else None
        all_groups = groups
        unknown=sum(g['unknown'] for g in groups);full_count=len(groups)
        self.chart_mode.setEnabled(bool(groups) and not (papers or ranking or margin))
        self._fit_report_comparison(full_height)
        self.detail_hint.setVisible(not full_height)
        self.details.setVisible(not full_height)
        self.limit.setVisible(not (papers or ranking or margin))
        self.limit.setEnabled(full_count > 10 and not all_units)
        top_papers = papers and self.paper_scope.currentData()
        full_paper_basis = sum((entry.amount for entry in self._scope_entries
                                if entry.unit == unit and entry.amount is not None and entry.amount > ZERO), ZERO)
        if papers and not self._scope_entries:
            full_paper_basis = sum((value for value in known if value > ZERO), ZERO)
        limit=0 if papers or ranking or margin or all_units else self.limit.currentData() or 0
        if ranking:
            groups = rank_result_groups(groups, key, self.ranking_limit.currentData())
        if top_papers:
            groups = sorted((g for g in groups if g['amount'] is not None and g['amount'] > 0),
                            key=lambda g: -g['amount'])[:10]
        if limit and len(groups)>limit:
            tail=groups[:-limit] if temporal else groups[limit:]
            groups=groups[-limit:] if temporal else groups[:limit]
            if self.report.chart=='donut' and self.chart_mode.currentData() in ('auto','donut'):
                values=[g['amount'] for g in tail if g['amount'] is not None]
                groups.append(dict(name='Остальные категории',unit=unit,amount=sum(values,ZERO) if values else None,unknown=sum(g['unknown'] for g in tail),entries=[e for g in tail for e in g['entries']]))
        bank_distribution = key == 'assets' and self._account_uses_bank
        excluded = {CLASSES[kind][0] for kind in ('futures', 'option')} if bank_distribution and not self.report.shares_supported else set()
        ring_values = [max(g['amount'] or ZERO, ZERO) if g['name'] not in excluded else ZERO for g in groups]
        partial_ring = bool(unknown or self.source_incomplete or any(
            (g['amount'] or ZERO) < 0 or (g['name'] in excluded and g['amount']) for g in groups))
        self.current_groups=groups
        show_shares = self.report.chart == 'donut' and (bank_distribution or self.report.shares_supported)
        self.groups.setColumnHidden(2, not (purchase or show_shares or papers or ranking or payout_sources))
        group_header = self.groups.header()
        target = 1 if ranking else 2
        if group_header.visualIndex(2) != target:
            group_header.moveSection(group_header.visualIndex(2), target)
        self.groups.setProperty('structureTable', structure)
        self.details.setProperty('structureTable', structure)
        self.details.setProperty('positionRegister', structure)
        self.details.setWordWrap(not structure)
        policy = Qt.ScrollBarPolicy.ScrollBarAlwaysOn if structure else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        self.details.setVerticalScrollBarPolicy(policy)
        self.groups.headerItem().setText(1, 'Покупка' if purchase else 'Сумма')
        self.groups.headerItem().setToolTip(1, 'Стоимость покупки открытых позиций' if purchase else '')
        self.groups.headerItem().setText(2, 'Тип актива' if ranking else 'Δ' if purchase and not papers else 'Доля')
        self.groups.headerItem().setToolTip(2, 'Доля от доступных выплат в той же валюте до поиска и ограничения списка.' if payout_sources else '')
        self.details.setColumnHidden(0, structure)
        self.details.setColumnHidden(8, not (structure or any(entry.ticker for entry in self.report.entries)))
        self.details.setColumnHidden(9, not (margin or key == 'planfact' and self.payment_scope.currentData() == 'all'))
        self.details.headerItem().setText(1, 'Название' if structure else 'Инструмент')
        self.details.setColumnHidden(4, not self.show_technical_details)
        self.details.setColumnHidden(5, not (purchase or structure))
        self.details.setColumnHidden(6, not structure)
        self.details.setColumnHidden(7, not structure or papers)
        self.details.headerItem().setToolTip(7, 'Доля среди известных сумм внутри выбранной категории')
        self.details.headerItem().setText(3, 'Сумма')
        self.details.headerItem().setToolTip(3, 'Стоимость покупки' if purchase else 'Оценка позиции' if structure else '')
        if structure and self.details.sortColumn() == 0:
            self.details.header().setSortIndicator(3, Qt.SortOrder.DescendingOrder)
        if not structure and self.details.header().isSectionHidden(self.details.sortColumn()):
            self.details.header().setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        self.groups.headerItem().setText(0, 'Название' if ranking else 'Бумага' if papers or payout_sources else 'Фьючерс' if margin_by_contract else 'Год' if annual else 'Месяц' if temporal else 'Категория')
        ring_note = (' Кольцо и доли показывают известные положительные суммы в выбранной валюте. '
                     'Прочие строки доступны в таблице.') if key == 'assets' and partial_ring else ''
        extra_note = ''
        if purchase:
            extra_note = ' С покупки: изменение оценки открытых позиций в валюте и процентах. * — неполный результат.'
        if all_units:
            extra_note += f' Таблица показывает все валюты отдельно. На графике — {unit}.'
        if payout_sources:
            extra_note += (' Доля считается до поиска и ограничения списка. В валюте с неизвестной суммой, '
                           'несопоставленной выплатой или списанием доля скрыта.')
        self.note.setText(self.report.note + ring_note + extra_note)
        self.note.setVisible(not getattr(self, 'external_notes', False) and
                             (not structure or self.show_technical_details or (self._account_uses_bank and key != 'assets')))
        scope_hint = 'Δ — изменение оценки с покупки. * — известная часть.' if structure else ''
        if key == 'concentration' and slice_name == 'Эмитенты':
            scope_hint = 'Эмитенты объединяют выпуски одного юридического лица. Холдинги — в срезах групп компаний.'
        self.status.setToolTip(scope_hint)
        self.detail_hint.setText('Выберите категорию на диаграмме или в таблице — ниже появится её состав.' if groups else 'Нет категорий для детализации. Измените фильтры.')
        incomplete = bool(unknown or self.source_incomplete)
        coverage = ' · Известная часть' if incomplete else ''
        shown_total = summary_value(display(total, unit)) if total is not None else 'Нет данных'
        status = f'Итого · {shown_total}{coverage} · Категорий: {len(groups)} из {full_count}'
        if unknown:
            status += f' · Строк без суммы: {unknown}'
        if all_units:
            summaries = []
            for currency in units:
                values = [g['amount'] for g in all_groups if g['unit']==currency and g['amount'] is not None]
                if values:
                    summaries.append(summary_value(display(sum(values, ZERO), currency)))
            status = 'Итого по валютам · ' + (' · '.join(summaries) or 'Нет данных') + coverage
            if unknown:
                status += f' · Строк без суммы: {unknown}'
        if bank_distribution and not self.report.shares_supported:
            status = f'Классов: {full_count} · Строк без суммы: {unknown}'
        if purchase:
            change, percent, partial = change_summary(self.report.entries, unit)
            change_text = format_change(change, percent, unit, partial)
            status = f'Стоимость покупки · {shown_total}{coverage} · Δ {summary_value(change_text, change)}'
            if structure and slice_name != 'Классы активов':
                status += ' · Валюта облигаций — по номиналу'
        if papers:
            status = f'Бумаг: {len(groups)} из {full_count} · Доля в выбранном портфеле{coverage}'
        if ranking:
            positive = sum(g['amount'] is not None and g['amount'] > ZERO for g in groups)
            negative = sum(g['amount'] is not None and g['amount'] < ZERO for g in groups)
            status = f'Прибыльных: {positive} · Убыточных: {negative}'
        if margin:
            summaries = []
            if all_units:
                for currency in units:
                    amounts = [g['amount'] for g in groups if g['unit'] == currency and g['amount'] is not None]
                    if amounts:
                        net = sum(amounts, ZERO)
                        summaries.append(summary_value(format_change(net, None, currency), net))
            elif total is not None:
                summaries.append(summary_value(format_change(total, None, unit), total))
            status = 'Итог вариационной маржи · ' + (' · '.join(summaries) or 'Нет данных') + coverage
        if key=='growth' and self.slice.currentText()=='Стоимость покупки остатка':
            latest_in_unit = next((group for group in reversed(all_groups) if group['unit'] == unit), None)
            status = 'Последний остаток · Нет данных'
            if latest_in_unit:
                value = latest_in_unit['amount']
                number = summary_value(display(value, unit)) if value is not None else 'Нет данных'
                status = f'Последний остаток · {number} · {escape(latest_in_unit["name"])}'
                if latest_in_unit['unknown']:
                    status += f' · Известная часть, позиций без оценки: {latest_in_unit["unknown"]}'
            status += f' · Показано точек: {len(groups)} из {full_count}'
        payout_totals = payout_share_basis(self._scope_entries) if payout_sources else {}
        if payout_sources and payout_totals.get(unit):
            by_instrument = defaultdict(lambda: ZERO)
            for entry in self._scope_entries:
                if entry.unit == unit:
                    by_instrument[entry.identity] += entry.amount
            share_top = sum(sorted(by_instrument.values(), reverse=True)[:3], ZERO) / payout_totals[unit] * 100
            status += f' · Топ-3 ({escape(unit)}) · {summary_value(number_text(share_top) + " %")}'
        header = self.groups.header()
        sort_key = (key, self.slice.currentText())
        if getattr(self, '_group_sort_key', None) != sort_key:
            self._group_sort_key = sort_key
            column, order = ((0, Qt.SortOrder.AscendingOrder) if temporal else
                             (1, Qt.SortOrder.AscendingOrder if key == 'worst' else Qt.SortOrder.DescendingOrder))
            header.setSortIndicator(column, order)
        self.groups.setSortingEnabled(False)
        self.groups.clear();self.details.clear()
        # Percentages refer to the complete scope, not only top-N rows.
        denominator = (full_paper_basis if papers else sum(ring_values, ZERO) if bank_distribution else
                       sum((e.amount for e in self.report.entries if e.unit==unit and e.amount is not None and e.amount>0),ZERO))
        has_negative=any(value<0 for value in known)
        for index,g in enumerate(groups):
            currency = g['unit']
            share = None
            if payout_totals.get(currency) and g['amount'] is not None:
                share = g['amount'] / payout_totals[currency] * 100
            elif denominator and (papers or bank_distribution) and ring_values[index]:
                share = ring_values[index] / denominator * 100
            elif (denominator and not bank_distribution and self.report.shares_supported
                  and self.report.chart != 'line' and (structure or not partial_ring)
                  and g['amount'] is not None and g['amount'] > ZERO):
                share = g['amount'] / denominator * 100
            amount_text = display(g['amount'], currency) + (' *' if g['unknown'] else '')
            amount_hint = ''
            if g['amount'] is None and g['entries']:
                magnitude, label = derivative_subtotal(g['entries'], currency)
                if magnitude is not None:
                    amount_hint = label
                    amount_text = display(magnitude, unit) + ' · ' + amount_hint.lower()
            change, percent, partial = change_summary(g['entries'], currency) if purchase else (None, None, False)
            result = (change_cell(change, percent, currency, partial) if purchase and not papers else
                      number_text(share) + ' %' if share is not None else '—')
            if ranking:
                kinds = {POSITION_TYPE[LEDGER_KINDS[entry.asset_kind]]
                         for entry in g['entries'] if entry.asset_kind in LEDGER_KINDS}
                result = next(iter(kinds)) if len(kinds) == 1 else '—'
            item=ReportTableItem([g['name'],amount_text,result])
            self._set_result(item, 1, g['amount'] if ranking or margin or (g['amount'] is not None and g['amount'] < 0) else None)
            if structure and g['amount'] is not None:
                item.setToolTip(1, amount_text)
            shown_change = change if purchase and not papers else None
            self._set_result(item, 2, shown_change)
            item.setData(0,Qt.ItemDataRole.UserRole,index)
            item.setData(0,ReportTableItem.SORT_VALUES,{1:g['amount'],2:result.casefold() if ranking else shown_change if purchase and not papers else share})
            item.setToolTip(0, g['name'])
            if ranking or papers or payout_sources or margin_by_contract:
                item.setData(0, ISSUER_ROLE, self._entry_issuer(g['entries'][0], g['name']))
            if amount_hint:
                item.setToolTip(1, amount_hint + ' · ' + display(magnitude, unit))
            center_report_row(item)
            palette = series_colors(self.theme)
            self._color_group(item, palette[index % len(palette)])
            self.groups.addTopLevelItem(item)
        self.groups.setSortingEnabled(True)
        mode = self.chart_mode.currentData()
        mode = self.report.chart if mode == 'auto' else mode
        ring_supported = papers or not (temporal or ranking or margin) and (bank_distribution or
            (key == 'assets' and not has_negative and any(ring_values)) or (
            self.report.shares_supported and not has_negative and not partial_ring))
        self.chart_mode.model().item(self.chart_mode.findData('donut')).setEnabled(ring_supported)
        self.chart_mode.model().item(self.chart_mode.findData('line')).setEnabled(temporal)
        self.chart_mode.model().item(self.chart_mode.findData('bars')).setEnabled(not papers)
        if papers:
            mode = 'donut'
        elif ranking or margin:
            mode = 'bars'
            if self.chart_mode.currentData() != mode:
                blocked = self.chart_mode.blockSignals(True)
                self.chart_mode.setCurrentIndex(self.chart_mode.findData(mode))
                self.chart_mode.blockSignals(blocked)
        if mode == 'donut' and not ring_supported:
            mode = 'line' if temporal else 'bars'
        if mode == 'line' and not temporal:
            mode = 'bars'
        remaining = denominator - sum(ring_values, ZERO) if papers else ZERO
        if remaining > ZERO:
            status += ' · Серый сектор — остальные бумаги'
            ring_values.append(remaining)
        self._summary_html = Template(status)
        self._recolor_summary()
        self.ring.set_values(ring_values, self.theme, unit, partial_ring,
                             remainder=len(groups) if remaining > ZERO else None)
        plotted = [(i,g['name'],g['amount']) for i,g in enumerate(groups) if g['unit'] == unit]
        if not temporal:
            ordered = [point for point in plotted if point[2] is not None and point[2] != ZERO]
            plotted = (ordered or plotted)[:20]
        elif payout_periods:
            periods = {point[1]: point for point in plotted if report_day(point[1] + '-01' if annual else point[1])}
            if periods:
                if annual:
                    keys = (str(year) for year in range(int(min(periods)), int(max(periods)) + 1))
                else:
                    year = self.year.currentData()
                    keys = month_keys(f'{year}-01', f'{year}-12')
                plotted = [periods.get(period, (None, period, None)) for period in keys]
            else:
                plotted = []
        elif mode == 'bars':
            plotted = plotted[-20:]
        if mode == 'bars' and len(plotted) < len(groups) and not all_units:
            caption = 'Последние месяцы' if temporal else 'Наибольшие значения по модулю'
            self.note.setText(self.note.text() + f' {caption} на графике: {len(plotted)}. Остальные доступны в таблице.')
        self.plot.entries = plotted
        self.plot.unit = unit
        self.plot.temporal = temporal
        self.plot.annual = annual
        self.plot.signed = ranking or margin
        self.plot.line = mode == 'line'
        self.plot.theme = self.theme
        self.plot.update()
        if mode == 'donut' and new_report and self.ring.isVisible():
            self.ring.play_reveal()
        self._resolved_chart_mode = mode
        self._show_archive_plot()
        self._fit_navigation()
        if groups:
            first = self.groups.topLevelItem(0)
            if margin_by_contract and self.groups.currentItem() is first:
                self._details(first)
            else:
                self.groups.setCurrentItem(first)
        else:
            self.detail_hint.setText('Нет записей для выбранного источника и фильтров.')
            self.note.setText(self.report.note)

    def _show_archive_plot(self):
        mode = getattr(self, '_resolved_chart_mode', None)
        if mode is None:
            return
        archive = is_archive(self.theme)
        self.plot.horizontal = (archive and self.chart_mode.currentData() == 'auto'
                                and self.catalog.currentData() == 'assets' and mode == 'donut'
                                and self.slice.currentText() != 'Бумаги'
                                and 0 < len(self.plot.entries) <= 6
                                and all(value is not None and value >= ZERO for _, _, value in self.plot.entries))
        self.plot.filled = archive and self.catalog.currentData() == 'growth'
        self.chart_views.setCurrentWidget(self.ring if mode == 'donut' and not self.plot.horizontal else self.plot)
        self.plot.update()

    def _select(self,index):
        for row in range(self.groups.topLevelItemCount()):
            item = self.groups.topLevelItem(row)
            if item.data(0, Qt.ItemDataRole.UserRole) == index:
                self.groups.setCurrentItem(item)
                self.groups.scrollToItem(item)
                break
    def _entry_issuer(self, entry, name):
        identity = entry.identity or ()
        kind = entry.asset_kind or (identity[0] if identity else '')
        uid = identity[1] if len(identity) >= 2 else None
        dataset = self.bank_view.dataset if self.bank_view is not None else None
        reference = getattr(dataset, 'security_reference', {}).get(uid, {})
        ticker = reference.get('ticker') or (entry.ticker if entry.ticker != '—' else '')
        return {'name': name, 'ticker': ticker, 'isin': reference.get('isin'),
                'kind': {'share': 'stock', 'etf': 'fund', 'futures': 'future'}.get(kind, kind),
                'base_asset': saved_base_asset(dataset, uid)}

    def _details(self,item,*_):
        self.details.setSortingEnabled(False)
        self.details.clear()
        self.details.setColumnHidden(10, True)
        index = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        self.ring.set_selection(index)
        self.plot.active = index
        self.plot.update()
        if item is None or self.details.isHidden():
            self.details.setSortingEnabled(True)
            return
        if index is None or index >= len(self.current_groups):
            self.details.setSortingEnabled(True)
            return
        self.detail_hint.setText('Состав категории · ' + self.current_groups[index]['name'])
        group = self.current_groups[index]
        key = self.catalog.currentData()
        scheduled = {'offers': ('С офертой', 'Ближайшая оферта'),
                     'amortization': ('С амортизацией', 'Ближайшая амортизация')}.get(key)
        if scheduled and group['name'] == scheduled[0]:
            self.details.headerItem().setText(10, scheduled[1])
            self.details.setColumnHidden(10, False)
        structure = key in POSITION_REPORTS and (key != 'dividends' or self.slice.currentText() == 'Распределение')
        if key == 'margin' and self.slice.currentText() == 'По инструментам':
            known = [entry.amount for entry in group['entries'] if entry.unit == group['unit'] and entry.amount is not None]
            positive = [value for value in known if value > ZERO]
            negative = [value for value in known if value < ZERO]
            credit = sum(positive, ZERO) if known else None
            debit = sum(negative, ZERO) if known else None
            self.plot.entries = [(None, 'Зачисление', credit), (None, 'Списание', debit)]
            self.plot.update()
            self.detail_hint.setText(group['name'] + ' · Итог ' + format_change(group['amount'], None, group['unit'], bool(group['unknown']))
                                     + ' · Зачислено ' + display(credit, group['unit']) + ' · Списано ' + display(debit, group['unit']))
        entries = [position for entry in group['entries']
                   for position in self._bank_class_details.get((entry.group, entry.account), (entry,))]
        derivative_labels = sorted({entry.detail_label for entry in entries if entry.detail_label})
        if derivative_labels:
            self.detail_hint.setText(self.detail_hint.text() + ' · ' + ' / '.join(derivative_labels))
        self.details.header().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents if derivative_labels else QHeaderView.ResizeMode.Interactive)
        denominators = defaultdict(Decimal)
        for entry in entries:
            if entry.amount is not None and entry.amount > ZERO:
                denominators[entry.unit] += entry.amount
        for e in entries:
            day = report_day(e.day)
            label = f'{day:%d.%m.%Y}' if day is not None and len(e.day) >= 10 else e.day
            show_derivative = e.detail_amount is not None
            value = e.detail_amount if show_derivative else e.amount
            value_text = display(value, e.unit)
            source = f'{e.detail_label} · {e.source}' if e.detail_label else e.source
            change, percent, _ = change_summary([e], e.unit) if self.report.purchase_result or structure else (None, None, False)
            share = (e.amount / denominators[e.unit] * 100
                     if e.amount is not None and e.amount > ZERO and denominators[e.unit] else None)
            ticker = e.ticker if e.ticker and e.ticker != '—' else ''
            name = e.name
            count = '—'
            if e.count is not None:
                count = format(e.count, ',f').replace(',', ' ').replace('.', ',')
                if ',' in count:
                    count = count.rstrip('0').rstrip(',')
            next_event = report_day(e.next_event)
            row=ReportTableItem([label,name,account_label(e.account),value_text,source,
                                 change_cell(change, percent, e.unit),count,
                                 number_text(share) + ' %' if share is not None else '—', ticker or '—',
                                 e.event_kind or '—', f'{next_event:%d.%m.%Y}' if next_event else '—'])
            self._set_result(row, 3, value if value is not None and value < 0 else None)
            self._set_result(row, 5, change)
            row.setData(0,ReportTableItem.SORT_VALUES,{0:day,1:name.casefold(),2:account_label(e.account).casefold(),3:value,5:change,6:e.count,7:share,8:ticker.casefold() or None,9:e.event_kind.casefold(),10:next_event})
            center_report_row(row)
            if name and name != '—' and (ticker or e.asset_kind in LEDGER_KINDS
                                         or e.identity and e.identity[0] not in ('cash', 'currency')):
                row.setData(1, ISSUER_ROLE, self._entry_issuer(e, name))
            text = (name + (' · ' + ticker if ticker else '')) + '\n' + account_label(e.account) + '\n' + value_text
            if show_derivative:
                text += '\n' + e.detail_label
            if e.amount is None and e.detail_amount is None and ticker and e.note.startswith('Цена в пунктах сохранена.'):
                text += '\n' + e.note
            if e.note.endswith('не сверено с выпиской'):
                text += '\n' + e.note
            if self.show_technical_details:
                text += '\n' + e.day + '\n' + source
                if e.note and not e.note.endswith('не сверено с выпиской'):
                    text += '\n' + e.note
            for column in range(row.columnCount()):row.setToolTip(column,text)
            self.details.addTopLevelItem(row)
        self.details.setSortingEnabled(True)

    def export_excel(self):
        from features.report_excel import export_report, report_filename
        title = self.report_title.text()
        summary, details, options = [], [], {}
        if self.catalog.currentData() == 'heatmap':
            chart = self.heatmap.chart
            summary = [(tile.name, 'RUB', tile.value) for tile in chart.tiles]
            details = [(tile.name, tile.ticker, tile.value, round(tile.value / chart.total * 100, 2), tile.change)
                       for tile in chart.tiles]
            caption = ' · '.join((self.heatmap.account.currentText(), self.heatmap.kind.currentText(),
                                  self.heatmap.period.currentText(), self.heatmap.coverage.text()))
            options['detail_columns'] = ('Бумага', 'Тикер', 'Оценка, ₽', 'Доля, %', 'Изменение, %')
        elif self.catalog.currentData() in ('contribution', 'benchmark'):
            performance = self.performance
            caption = performance.note
            if performance.mode == 'contribution':
                summary = [(row[1], row[2], row[8]) for row in performance.rows]
                details = [row[1:] for row in performance.rows]
                options = dict(detail_columns=('Бумага', 'Валюта', 'Сделки', 'Выплаты', 'Комиссии',
                                               'Вариационная маржа', 'Переоценка', 'Доступный итог', 'Покрытие'))
            else:
                summary = [(day, balance, index) for day, _, _, balance, index in performance.rows]
                details = performance.rows
                options = dict(columns=('Дата', 'Счёт · база 100', 'Индекс · база 100'),
                               detail_columns=('Дата', 'Доходность счёта', 'Доходность индекса',
                                               'Счёт · база 100', 'Индекс · база 100'),
                               chart_columns=((2, 'Счёт'), (3, 'Индекс')), temporal=True)
        elif self.catalog.currentData() == 'instrument_history':
            history = self.instrument_history
            summary = [(category, unit, value) for unit, metrics in sorted(history.totals.items())
                       for category, value in metrics.items()]
            summary.extend(('Итог доступных компонентов', unit, sum(metrics.values(), ZERO))
                           for unit, metrics in sorted(history.totals.items()))
            if history.rows and not summary:
                summary = [('Нет подтверждённого итога', '', None)]
            details = [(day, kind, account_label(account), count, price, price_unit, value, unit)
                       for day, kind, account, count, price_unit, price, unit, value in history.rows]
            caption = ' · '.join((history.title.text(), history.account.currentText(), history.note))
            options = dict(detail_columns=('Дата', 'Операция', 'Счёт', 'Кол-во', 'Цена', 'Валюта цены',
                                           'Движение денег', 'Валюта движения'))
        elif self.bank_view is not None and self.bank_scroll is not None and self.bank_scroll.isVisible():
            bank = self.bank_view
            if bank.report.currentData() != 'monthly':
                QMessageBox.information(self, 'Экспорт Excel', 'Откройте основной отчёт для выгрузки этого среза.')
                return
            summary = [(row.month, row.value, row.deposits, row.withdrawals) for row in bank.report_months]
            details = [(row.month, row.valued_on, row.value, bank.valuation_source(row)) for row in bank.report_months]
            caption = f'{bank.account.currentText()} · {bank.period.currentText()} · ₽'
            options = dict(columns=('Месяц', 'Стоимость, ₽', 'Пополнения, ₽', 'Выводы, ₽'),
                           detail_columns=('Месяц', 'Дата оценки', 'Стоимость, ₽', 'Основание'),
                           chart_columns=((2, 'Стоимость'), (3, 'Пополнения'), (4, 'Выводы')), temporal=True)
        elif self.report is not None:
            payout_sources = self.catalog.currentData() == 'planfact' and self.slice.currentText() == 'По инструментам'
            bases = payout_share_basis(self._scope_entries) if payout_sources else {}
            if payout_sources:
                options['columns'] = ('Бумага', 'Валюта', 'Сумма', 'Доля, %')
                options['detail_columns'] = ('Бумага', 'Инструмент', 'Тикер', 'Счёт', 'Валюта', 'Сумма', 'Дата', 'Выплата')
            derivatives = any(entry.detail_amount is not None
                              for group in self.current_groups for entry in group['entries'])
            if derivatives and not payout_sources:
                options['columns'] = ('Категория', 'Валюта', 'Сумма', 'Оценка деривативов', 'Вид оценки')
                options['detail_columns'] = ('Категория', 'Инструмент', 'Тикер', 'Счёт', 'Валюта',
                                             'Сумма', 'Дата', 'Оценка деривативов', 'Вид оценки')
            for group in self.current_groups:
                row = (group['name'], group['unit'], group['amount'])
                if payout_sources:
                    basis = bases.get(group['unit'])
                    row += (round(group['amount'] / basis * 100, 2) if basis and group['amount'] is not None else None,)
                elif derivatives:
                    row += derivative_subtotal(group['entries'], group['unit'])
                summary.append(row)
                for entry in group['entries']:
                    row = (entry.group, entry.name, entry.ticker, account_label(entry.account),
                           entry.unit, entry.amount, entry.next_event or entry.day)
                    if payout_sources:
                        row += (entry.event_kind,)
                    elif derivatives:
                        row += (entry.detail_amount, entry.detail_label)
                    details.append(row)
            caption = ' · '.join((self.account.currentText(), self.slice.currentText(),
                                  self.year.currentText(), self.note.text() if payout_sources else self.report.note))
            options['temporal'] = self.report.chart == 'line'
        if not summary:
            QMessageBox.information(self, 'Экспорт Excel', 'В выбранном срезе нет строк для выгрузки.')
            return
        file, _ = QFileDialog.getSaveFileName(self, 'Выгрузить отчёт', report_filename(title), 'Excel (*.xlsx)')
        if not file:
            return
        if not file.casefold().endswith('.xlsx'):
            file += '.xlsx'
        try:
            export_report(file, title, caption, summary, details, **options)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, 'Экспорт Excel', 'Не удалось записать файл. ' + str(error))
