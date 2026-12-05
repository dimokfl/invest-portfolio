"""Companion report workspace over the existing read-only portfolio contracts."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from sqlite3 import Error as SQLiteError
from typing import NamedTuple
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QPointF, QRectF, Qt, QSize, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QTabBar,
    QTreeWidget, QTreeWidgetItem, QHeaderView, QSizePolicy, QVBoxLayout, QWidget, QBoxLayout,
)

from features.portfolio.account_summary import scope_summary
from features.portfolio.bank_view import MOSCOW_TIME, PAYOUTS, quantity
from features.fx_history import FxHistory, history_path
from features.income.receipt_period import estimate_dividends, monthly_totals, receipt_amounts, twelve_months
from features.income.valuation import ValuationBasis
from features.portfolio.dossier import position_metrics
from features.portfolio.read_model import KINDS
from shared.instrument_search import prefix_match
from ui.dropdown import BelowComboBox
from ui.account_labels import account_label
from ui.instrument_search import InstrumentSearchEdit
from ui.companion import archive_button, archive_heading, archive_label_colors, is_archive, series_colors
from ui.companion_art import icon, screen_mark
from ui.companion_home import POSITION_QUOTE_KINDS, QUOTE_KINDS, LiveQuotes, annual_values, bank_operating_result, bank_totals
from ui.horizon import TOKENS

ZERO = Decimal(0)
ROLE = Qt.ItemDataRole.UserRole
ASSET_COLORS = {
    'Облигации': '#1552CA', 'Акции': '#F1AE23', 'Фонды': '#70228C', 'Валюты': '#11AE91',
    'Опционы': '#B32735', 'Фьючерсы': '#E175BD', 'Структурные продукты': '#17151D', 'ЦФА': '#9C7A42',
}
REPORTS = {
    'overview': ('Инвестиции · Главная', 'Состояние портфеля, выплаты и сохранённые результаты.'),
    'structure': ('Распределение по активам', 'Структура сохранённой стоимости текущих активов.'),
    'results': ('Инструменты и компоненты результата', 'Результат операций, полученные выплаты и итог за всю историю.'),
    'instruments': ('Текущие и архивные инструменты', 'Уникальные бумаги по классам и состоянию позиции.'),
    'funding': ('Пополнения и выводы', 'Движение собственного капитала по счетам.'),
    'payouts': ('Купоны и дивиденды', 'Полученные выплаты по сохранённой истории.'),
}


class ReceiptRow(NamedTuple):
    day: date
    name: str
    account: str
    kind: str
    amount: Decimal | None
    currency: str | None
    status: str = 'received'
    source_ref: str = ''
    note: str = ''
    ticker: str = ''


RECEIPT_STATUSES = {'received': 'Получено', 'waiting': 'Ждёт зачисления',
                    'announced': 'Объявлено', 'estimated': 'Прогноз купонов',
                    'dividend_forecast': 'Прогноз дивидендов'}
INCOME_COLORS = (
    ('#3062A4', '#A43E28', '#16493B', '#66518C', '#B98B23'),
    ('#83AEED', '#E4957C', '#548F7C', '#B8A6E7', '#F0D587'),
)
RECEIPT_COLORS = (
    ('#324F70', '#A36628', '#4A746D', '#829AB4'),
    ('#99B9DB', '#E0A568', '#83B5A9', '#71879E'),
)


def yield_text(value, decimals=2):
    return '—' if value is None else f'{value:.{decimals}f}'.replace('.', ',') + ' %'


def amount(value, unit='₽'):
    if value is None:
        return 'Нет данных'
    digits = 0 if unit == 'шт.' else 2
    return f'{value:,.{digits}f}'.replace(',', ' ').replace('.', ',') + ' ' + unit


def home_accounts(accounts):
    order = {'Облигационный': 0, 'Акционный': 1, 'ИИС': 2}
    return sorted(accounts, key=lambda entry: order.get(account_label(entry['name']), len(order)))


def text_label(text='', name=None):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(True)
    return label


def font(painter, size, bold=False):
    value = QFont('Segoe UI')
    value.setPixelSize(size)
    value.setBold(bold)
    painter.setFont(value)


class HomeLine(QLabel):
    """Keep the dashboard's compact rows aligned while preserving text for hover and accessibility."""

    def __init__(self, text, role):
        super().__init__(text)
        self.full_text = text
        self.setObjectName(role)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(text)
        self.setToolTip(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight,
                                                   self.contentsRect().width()))


class ReportCanvas(QWidget):
    selected = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName('CompanionCanvas')
        self.setMinimumHeight(245)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.theme = 'companion_light'
        self.mode = 'ring'
        self.dashboard = False
        self.allocation_legend = False
        self.asset_allocation = False
        self.bar_totals = True
        self.payout_labels = []
        self.income_colors = False
        self.center_months = False
        self.entries = []
        self.series = []
        self.connect_sources = False
        self.labels = []
        self.complete = True
        self.unit = '₽'
        self.regions = []
        self.hover = -1
        self.active = 0
        self.setAccessibleName('Инфографика отчёта')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.regions = []
        colors = TOKENS[self.theme]
        if self.mode in ('line', 'bars'):
            self._line(painter, colors)
        elif self.mode in ('signed', 'allocation-bars'):
            self._signed(painter, colors)
        else:
            self._ring(painter, colors)

    def _ring(self, p, c):
        values = [value for _, value in self.entries]
        valid = self.complete and values and all(value is not None and value >= 0 for value in values)
        total = sum(values, ZERO) if valid else None
        if self.allocation_legend:
            total = sum((value for value in values if value is not None and value > ZERO), ZERO) or None
        size = min(194, self.height() - 40, self.width() * (.29 if self.dashboard else .38))
        ring = QRectF(12 if self.dashboard else 24, (self.height() - size) / 2, size, size)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if not total or not self.asset_allocation:
            p.setPen(QPen(QColor(c['divider']), 18))
            p.drawEllipse(ring)
        angle = 90 * 16
        palette = series_colors(self.theme)
        if self.asset_allocation:
            palette = [ASSET_COLORS.get(label, c['accent']) for label, _ in self.entries]
        elif self.dashboard and not self.allocation_legend:
            palette = ('#1552CA', '#F1AE23', '#70228C', '#11AE91', '#B32735', '#E175BD', '#17151D')
        elif self.allocation_legend:
            palette = [*palette, *(['#729ED2', '#D5BD79', '#AFB8B7'] if not self.theme.endswith('_light')
                                  else ['#385B94', '#88712A', '#465B59'])]
        if total:
            cumulative = ZERO
            for index, (_, value) in enumerate(self.entries):
                if value is None or value <= ZERO:
                    continue
                cumulative += value
                end = 1440 - round(cumulative / total * 5760)
                span = angle - end
                if span:
                    gap = (min(36 if self.dashboard else 28, span // 5)
                           if span < 5760 and not self.asset_allocation else 0)
                    cap = Qt.PenCapStyle.FlatCap if self.dashboard or self.allocation_legend else Qt.PenCapStyle.RoundCap
                    pen = QPen(QColor(palette[index % len(palette)]), 18, Qt.PenStyle.SolidLine, cap)
                    p.setPen(pen)
                    p.drawArc(ring, angle - gap, -span + 2 * gap)
                angle = end
        p.setPen(QColor(c['text']))
        font(p, 18, True)
        center = amount(total, self.unit) if total is not None else 'Неполные данные'
        if self.dashboard:
            if total is None:
                center = ('—' if self.allocation_legend else 'Неполные\nданные')
            elif total >= 1_000_000:
                center = f'{total / 1_000_000:.2f} млн'.replace('.', ',')
            elif total >= 1000:
                center = f'{total / 1000:.1f} тыс.'.replace('.', ',')
            font(p, 17, True)
        while p.fontMetrics().horizontalAdvance(center) > ring.width() - 24 and p.font().pixelSize() > 11:
            font(p, p.font().pixelSize() - 1, True)
        p.drawText(ring if self.dashboard else ring.adjusted(10, -10, -10, -10),
                   Qt.AlignmentFlag.AlignCenter, center)
        p.setPen(QColor(c['muted']))
        font(p, 12)
        if not self.dashboard:
            p.drawText(ring.adjusted(10, 16, -10, 16), Qt.AlignmentFlag.AlignCenter, 'в выбранном составе')
        left = ring.right() + (22 if self.dashboard else 36)
        if self.allocation_legend and (not valid or not total):
            self._draw_allocation_legend(p, c, palette, left, total)
            return
        row_height = min(48, (self.height() - 16) / max(1, len(self.entries)))
        top = (self.height() - row_height * len(self.entries)) / 2
        for index, (label, value) in enumerate(self.entries):
            region = QRectF(left - 8, top + index * row_height, self.width() - left, row_height)
            self.regions.append(region)
            if not self.dashboard and index in (self.hover, self.active):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c['secondary']))
                p.drawRoundedRect(region, 10, 10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(palette[index % len(palette)]))
            p.drawEllipse(QPointF(left + 3, region.center().y()), 4, 4)
            p.setPen(QColor(c['text']))
            font(p, 15 if self.dashboard else 14, self.dashboard or index == self.active)
            label_width = max(20, region.width() * .50 - 22)
            if self.dashboard:
                label_width = max(20, int(region.width() - 23))
            p.drawText(QRectF(left + 17, region.y(), label_width, row_height / 2 if self.dashboard else row_height), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(label_width)))
            right = QRectF(left + label_width + 18, region.y() + 3, region.width() - label_width - 32, row_height / 2)
            if self.dashboard:
                right = QRectF(left + 17, region.center().y(), max(0, region.width() - 25), row_height / 2)
                font(p, 13)
                value_text = amount(value, self.unit)
                if total and value is not None:
                    value_text += f' · {value / total * 100:.1f}%'.replace('.', ',')
                p.drawText(right, Qt.AlignmentFlag.AlignVCenter, value_text)
                continue
            font(p, 13, True)
            p.drawText(right, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, amount(value, self.unit))
            p.setPen(QColor(c['muted']))
            font(p, 12)
            share = f'{value / total * 100:.1f} %'.replace('.', ',') if total and value is not None else 'Доля не рассчитана'
            p.drawText(right.translated(0, row_height / 2 - 3), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, share)

    def _draw_allocation_legend(self, p, c, palette, left, total):
        row_height = 31
        top = (self.height() - row_height * len(self.entries)) / 2
        width = max(1, self.width() - left - 27)
        if not self.entries:
            p.setPen(QColor(c['muted']))
            font(p, 13)
            p.drawText(QRectF(left, 0, max(1, self.width() - left - 10), self.height()),
                       Qt.AlignmentFlag.AlignVCenter,
                       'Нет оценённых активов' if self.complete else 'Нет данных по активам')
        for index, (label, value) in enumerate(self.entries):
            y = top + index * row_height
            self.regions.append(QRectF(left - 4, y, width + 23, row_height))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(palette[index]))
            p.drawEllipse(QPointF(left + 4, y + 8), 4, 4)
            p.setPen(QColor(c['text']))
            font(p, 14, True)
            title_rect = QRectF(left + 17, y, width, 16)
            p.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(width)))
            p.setPen(QColor(c['muted']))
            font(p, 13)
            text = amount(value, self.unit)
            if total and value is not None and value > ZERO:
                text += f' · {value / total * 100:.1f} %'.replace('.', ',')
            p.drawText(QRectF(left + 17, y + 16, width, 15), Qt.AlignmentFlag.AlignVCenter, text)

    def _signed(self, p, c):
        # Every category uses the same signed horizontal axis, with no bars.
        if self.allocation_legend and not self.entries:
            p.setPen(QColor(c['muted']))
            font(p, 14)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       'Нет оценённых активов' if self.complete else 'Нет данных по активам')
            return
        known = [value for _, value in self.entries if value is not None]
        low = min([ZERO, *known])
        high = max([ZERO, *known])
        span = high - low or Decimal(1)
        font(p, 14, True)
        figures = [amount(value) if self.allocation_legend else
                   ('+' if value is not None and value > ZERO else '') + amount(value)
                   for _, value in self.entries]
        figure_width = min(self.width() // 2, max(map(p.fontMetrics().horizontalAdvance, figures), default=0))
        font(p, 14, self.allocation_legend)
        label_width = max(map(p.fontMetrics().horizontalAdvance, (label for label, _ in self.entries)), default=0)
        right = self.width() - figure_width - 24
        label_width = min(label_width, max(24, right - 85))
        left = label_width + 30
        width = max(1, right - left)
        zero = left + float(-low / span) * width
        bottom = self.height() - 30
        p.setPen(QPen(QColor(c['divider']), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(zero, 12), QPointF(zero, bottom))
        font(p, 12)
        p.setPen(QColor(c['muted']))
        p.drawText(QRectF(zero - 30, bottom, 60, 22), Qt.AlignmentFlag.AlignCenter, '0 ₽')
        row_height = min(47, (bottom - 12) / max(1, len(self.entries)))
        top = (bottom - row_height * len(self.entries) + 12) / 2 if self.allocation_legend else 12
        for index, ((label, value), value_text) in enumerate(zip(self.entries, figures)):
            y = top + index * row_height
            region = QRectF(8, y, self.width() - 16, row_height - 3)
            self.regions.append(region)
            if index == self.hover or (index == self.active and
                                       (not self.allocation_legend or self.hasFocus())):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c['secondary']))
                p.drawRoundedRect(region, 9, 9)
            font(p, 14, self.allocation_legend)
            p.setPen(QColor(c['text']))
            label_text = p.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, label_width)
            p.drawText(QRectF(16, y, label_width, row_height - 3), Qt.AlignmentFlag.AlignVCenter, label_text)
            tone = QColor(c['muted'] if value is None else c['negative'] if value < 0 else c['positive'])
            if value is not None:
                x = left + float((value - low) / span) * width
                p.setPen(Qt.PenStyle.NoPen)
                if self.mode == 'allocation-bars':
                    p.setBrush(QColor(ASSET_COLORS.get(label, c['accent'])))
                    p.drawRect(QRectF(min(x, zero), region.center().y() - 6, abs(x - zero), 12))
                else:
                    p.setBrush(tone)
                    p.drawEllipse(QPointF(x, y + row_height / 2 - 1), 7, 7)
            font(p, 14, True)
            p.setPen(tone)
            value_text = p.fontMetrics().elidedText(value_text, Qt.TextElideMode.ElideRight, figure_width)
            p.drawText(QRectF(right + 12, y, figure_width, row_height - 3),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, value_text)

    def _line(self, p, c):
        empty_receipts = self.payout_labels and all(value is None and not partial
                                                    for value, _, partial in self.payout_labels)
        if not self.labels or not self.series or empty_receipts:
            p.setPen(QColor(c['muted']))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'В этом периоде нет сохранённых записей')
            return
        bars = self.mode == 'bars'
        count = len(self.labels)
        positive = [ZERO] * count
        negative = [ZERO] * count
        if bars:
            known = [sum((max(ZERO, values[i] or ZERO) for _, values in self.series), ZERO) for i in range(count)]
            known += [sum((min(ZERO, values[i] or ZERO) for _, values in self.series), ZERO) for i in range(count)]
        else:
            known = [value for _, values in self.series for value in values if value is not None]
        low = min([ZERO, *known])
        high = max([ZERO, *known])
        span = high - low or Decimal(1)
        show_legend = len(self.series) > 1 or bool(self.series[0][0])
        left, right, top, bottom = 72, self.width() - 26, 34 if show_legend else 18, self.height() - 37
        font(p, 12)
        legend_positions = []
        if show_legend:
            x, y = left, 9
            for label, _ in self.series:
                width = p.fontMetrics().horizontalAdvance(label) + 40
                if x > left and x + width > right:
                    x, y = left, y + 17
                legend_positions.append((x, y))
                x += width
            top += y - 9
        if self.payout_labels:
            top += 30
        for tick in range(4):
            y = bottom - (bottom - top) * tick / 3
            p.setPen(QPen(QColor(c['divider']), 1, Qt.PenStyle.DotLine))
            p.drawLine(QPointF(left, y), QPointF(right, y))
            value = low + span * Decimal(tick) / 3
            p.setPen(QColor(c['muted']))
            p.drawText(QRectF(0, y - 10, left - 12, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f'{value / 1000:.1f}'.replace('.', ',') + ' тыс.')
        centered = bars or self.center_months or count == 1
        cell_width = (right - left) / (count if centered else count - 1)
        x_values = [left + cell_width * (index + (0.5 if centered else 0)) for index in range(count)]
        if not known:
            p.setPen(QColor(c['muted']))
            p.drawText(QRectF(left, top, right - left, bottom - top), Qt.AlignmentFlag.AlignCenter,
                       'Нет сохранённых оценок за этот период')
        if bars and 0 <= self.active < count:
            p.fillRect(QRectF(x_values[self.active] - cell_width / 2, top, cell_width, bottom - top), QColor(c['hover']))
        palette = (RECEIPT_COLORS[not self.theme.endswith('_light')]
                   if bars and not is_archive(self.theme) else series_colors(self.theme))
        if bars and self.income_colors:
            palette = INCOME_COLORS[not self.theme.endswith('_light')]
        if self.connect_sources and not bars:
            resolved = [next(((label, values[i]) for label, values in self.series if values[i] is not None), None)
                        for i in range(count)]
            for index, (left_point, right_point) in enumerate(zip(resolved, resolved[1:])):
                if left_point is None or right_point is None or left_point[0] == right_point[0]:
                    continue
                uncertain = 'Оценённая часть' in (left_point[0], right_point[0])
                p.setPen(QPen(QColor(c['muted']), 1.6,
                              Qt.PenStyle.DashLine if uncertain else Qt.PenStyle.SolidLine))
                p.drawLine(*(QPointF(x_values[i], bottom - float((entry[1] - low) / span) * (bottom - top))
                             for i, entry in ((index, left_point), (index + 1, right_point))))
        for index, (label, values) in enumerate(self.series):
            color = QColor(palette[index % len(palette)])
            if show_legend:
                legend_x, legend_y = legend_positions[index]
                if bars:
                    p.fillRect(QRectF(legend_x, legend_y, 13, 10), color)
                else:
                    p.setPen(QPen(color, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawLine(legend_x, legend_y + 5, legend_x + 14, legend_y + 5)
                p.setPen(QColor(c['muted']))
                p.drawText(legend_x + 22, legend_y + 9, label)
            if bars:
                width = min(56, cell_width * 0.55)
                p.save()
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                for month, value in enumerate(values):
                    if not value:
                        continue
                    stack = positive if value > 0 else negative
                    y0 = bottom - float((stack[month] - low) / span) * (bottom - top)
                    stack[month] += value
                    y1 = bottom - float((stack[month] - low) / span) * (bottom - top)
                    p.fillRect(QRectF(x_values[month] - width / 2, min(y0, y1), width, abs(y0 - y1)), color)
                p.restore()
                continue
            points = [QPointF(x, bottom - float((value - low) / span) * (bottom - top)) if value is not None else None
                      for x, value in zip(x_values, values)]
            path = QPainterPath()
            previous = None
            for point in points:
                if point is not None:
                    path.moveTo(point) if previous is None else path.lineTo(point)
                previous = point
            if self.dashboard and index == 0 and len(points) > 1 and all(point is not None for point in points):
                area = QPainterPath(path)
                area.lineTo(points[-1].x(), bottom)
                area.lineTo(points[0].x(), bottom)
                area.closeSubpath()
                shade = QColor(color)
                shade.setAlpha(38)
                p.fillPath(area, shade)
            p.setPen(QPen(color, 2.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            for point in points:
                if point is not None:
                    p.setBrush(QColor(c['inspector']))
                    p.drawEllipse(point, 5 if self.center_months else 3, 5 if self.center_months else 3)
        for index, x in enumerate(x_values):
            self.regions.append(QRectF(x - cell_width / 2, top, cell_width, bottom - top))
            if bars and self.payout_labels:
                value, percent, partial = self.payout_labels[index]
                cap = max(positive[index], ZERO)
                y = bottom - float((cap - low) / span) * (bottom - top)
                p.setPen(QColor(c['text']))
                font(p, 12, True)
                if value is None and not partial:
                    continue
                value_label = '—' if value is None else amount(value)
                if value is not None and p.fontMetrics().horizontalAdvance(value_label) > cell_width - 4:
                    value_label = f'{value:,.0f}'.replace(',', ' ') + ' ₽'
                if value is not None and p.fontMetrics().horizontalAdvance(value_label) > cell_width - 4:
                    value_label = f'{value / 1000:.1f}'.replace('.', ',') + ' тыс. ₽'
                if partial and value is not None:
                    value_label = '≈ ' + value_label
                slot = QRectF(x - cell_width / 2 + 1, y - 31, cell_width - 2, 15)
                label = p.fontMetrics().elidedText(value_label, Qt.TextElideMode.ElideRight, int(slot.width()))
                p.drawText(slot, Qt.AlignmentFlag.AlignCenter, label)
                font(p, 12)
                p.setPen(QColor(c['muted']))
                p.drawText(slot.translated(0, 15), Qt.AlignmentFlag.AlignCenter, yield_text(percent))
            elif bars and self.bar_totals and positive[index] and cell_width >= 50:
                total = positive[index] + negative[index]
                y = bottom - float((positive[index] - low) / span) * (bottom - top)
                p.setPen(QColor(c['muted']))
                p.drawText(QRectF(x - cell_width/2, y - 17, cell_width, 16), Qt.AlignmentFlag.AlignCenter,
                           f'{total / 1000:.1f}'.replace('.', ',') + ' тыс.')
            step = max(1, (count * 47 + int(right - left) - 1) // max(1, int(right - left)))
            if index == count - 1 or (index % step == 0 and index <= count - 1 - step):
                p.setPen(QColor(c['muted']))
                p.drawText(QRectF(x - 32, bottom + 10, 64, 22), Qt.AlignmentFlag.AlignCenter, self.labels[index])
        if 0 <= self.hover < len(x_values):
            p.setPen(QPen(QColor(c['accent']), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x_values[self.hover], top), QPointF(x_values[self.hover], bottom))

    def mouseMoveEvent(self, event):
        self.hover = next((index for index, rect in enumerate(self.regions) if rect.contains(event.position())), -1)
        if self.hover >= 0:
            if self.mode in ('line', 'bars'):
                value = self.labels[self.hover] + '\n' + '\n'.join(
                    (label + ' · ' if label else '') + amount(values[self.hover], self.unit)
                    for label, values in self.series)
                if self.payout_labels:
                    total, percent, partial = self.payout_labels[self.hover]
                    value += '\nИтого · ' + amount(total) + ' / ' + yield_text(percent)
                    if partial:
                        value += '\nИзвестная часть выплат'
            else:
                value = self.entries[self.hover][0] + '\n' + amount(self.entries[self.hover][1], self.unit)
            self.setToolTip(value)
        else:
            self.setToolTip('')
        self.update()

    def leaveEvent(self, event):
        self.hover = -1
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.hover >= 0:
            self.active = self.hover
            self.selected.emit(self.active)
            self.update()

    def keyPressEvent(self, event):
        count = len(self.labels) if self.mode in ('line', 'bars') else len(self.entries)
        if count and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.active = (self.active + (1 if event.key() == Qt.Key.Key_Right else -1)) % count
            self.selected.emit(self.active)
            self.update()
        elif count and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.selected.emit(self.active)
        else:
            super().keyPressEvent(event)


class MetricTrend(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(42)
        self.values = ()
        self.percent_labels = ()
        self.signed = False
        self.theme = 'companion_light'
        self.hide()

    def paintEvent(self, event):
        known = [value for value in self.values if value is not None]
        if not known:
            return
        low, high = min(ZERO, min(known)), max(ZERO, max(known))
        span = high - low or Decimal(1)
        step = (self.width() - 4) / max(1, len(self.values))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = TOKENS[self.theme]
        baseline = 39 - 19 * float(-low / span)
        font(p, 11, True)
        for i, value in enumerate(self.values):
            if value is None:
                continue
            point = QPointF(2 + step * (i + .5), 39 - 19 * float((value - low) / span))
            color = palette['positive' if value > 0 else 'negative'] if self.signed and value else palette['accent']
            if i < len(self.percent_labels) and self.percent_labels[i]:
                p.setPen(QColor(color))
                p.drawText(QRectF(point.x() - step / 2, 0, step, 16), Qt.AlignmentFlag.AlignCenter,
                           self.percent_labels[i])
            p.fillRect(QRectF(point.x() - step * .28, min(point.y(), baseline), step * .56,
                             max(1, abs(baseline - point.y()))), QColor(color))


class CompanionReports(QWidget):
    """Purpose-built report composition, independent of the historical layout."""
    report_changed = pyqtSignal(str)
    portfolio_requested = pyqtSignal(str, object)

    def __init__(self, context):
        super().__init__()
        self.context = context
        self.model = None
        self.flows = None
        self.snapshot = None
        self.receipt_bank = None
        self.report = 'structure'
        self.theme = 'companion_light'
        self.selected_key = None
        self.selected_month = None
        self._refreshing = False
        self.setObjectName('CompanionReports')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(740)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 8, 16, 18)
        root.setSpacing(14)
        heading = QHBoxLayout()
        self.screen_emblem = QLabel()
        self.screen_emblem.setScaledContents(True)
        self.screen_emblem.setFixedSize(52, 52)
        heading.addWidget(self.screen_emblem)
        titles = QVBoxLayout()
        titles.setSpacing(5)
        self.title = text_label('', 'CpTitle')
        self.subtitle = text_label('', 'CpSubtitle')
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        heading.addLayout(titles, 1)
        self.account_breakdown_toggle = QPushButton('По счетам')
        self.account_breakdown_toggle.setCheckable(True)
        self.account_breakdown_toggle.setAccessibleName('Показать разбивку итогов по счетам')
        self.account_breakdown_toggle.toggled.connect(self._fit_home_appearance)
        self.account_breakdown_toggle.hide()
        heading.addWidget(self.account_breakdown_toggle, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(heading)
        self.archive_cover = QFrame()
        self.archive_cover.setObjectName('CpArchiveCover')
        cover = QVBoxLayout(self.archive_cover)
        cover.setContentsMargins(12, 7, 12, 7)
        self.archive_basis = text_label('Данные требуют сверки', 'CpArchiveBasis')
        self.archive_basis.setWordWrap(False)
        self.archive_basis.setMinimumHeight(27)
        cover.addWidget(self.archive_basis, 0, Qt.AlignmentFlag.AlignLeft)
        figures = QGridLayout()
        figures.setHorizontalSpacing(12)
        self.archive_values = []
        for index, caption in enumerate(('Полная стоимость', 'Активы', 'Деньги на счетах', 'Обязательства')):
            figures.addWidget(text_label(caption, 'CpContextCaption'), 0, index)
            value = text_label('—', 'CpContextValue')
            figures.addWidget(value, 1, index)
            figures.setColumnStretch(index, 1)
            self.archive_values.append(value)
        cover.addLayout(figures)
        root.addWidget(self.archive_cover)
        self.archive_periods = QFrame()
        self.archive_periods.setObjectName('CpArchiveCover')
        periods = QGridLayout(self.archive_periods)
        periods.setContentsMargins(0, 0, 9, 0)
        self.archive_period_rows = []
        for index, caption in enumerate(('Текущий год', 'Всё время')):
            period = text_label(caption, 'CpArchivePeriod')
            period.setProperty('referencePeriod', 'history' if index else 'current')
            income = text_label('', 'CpArchivePeriodValue')
            result = text_label('', 'CpArchivePeriodValue')
            periods.addWidget(period, index, 0)
            periods.addWidget(income, index, 1)
            periods.addWidget(result, index, 2)
            self.archive_period_rows.append((period, income, result))
        periods.setColumnStretch(0, 2)
        periods.setColumnStretch(1, 3)
        periods.setColumnStretch(2, 3)
        root.addWidget(self.archive_periods)
        self.context_band = QFrame()
        self.context_band.setObjectName('CpContextBand')
        band = QHBoxLayout(self.context_band)
        band.setContentsMargins(16, 10, 16, 10)
        self.context_values = []
        self.context_coverage = []
        self.context_icons = []
        self.context_captions = []
        self.context_trends = []
        self.home_metric_details = []
        self.account_breakdowns = []
        self.bank_data = None
        for caption, kind in (
            ('Стоимость активов', 'sprout'), ('Изменение цены остатка', 'income'),
            ('Полученные выплаты', 'data'), ('Результат · вся история', 'analytics'),
        ):
            if self.context_icons:
                divider = QFrame()
                divider.setObjectName('CpContextDivider')
                divider.setFixedWidth(1)
                band.addWidget(divider)
            cell = QVBoxLayout()
            cell.setSpacing(4)
            caption_row = QHBoxLayout()
            caption_row.setSpacing(7)
            mark = QLabel()
            mark.setObjectName('CpContextIcon')
            mark.setFixedSize(28, 28)
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            caption_row.addWidget(mark)
            title = text_label(caption, 'CpContextCaption')
            self.context_captions.append((title, caption))
            caption_row.addWidget(title, 1)
            self.context_icons.append((mark, kind))
            val = text_label('—', 'CpContextValue')
            coverage = text_label('', 'CpContextCaption')
            coverage.setWordWrap(True)
            coverage.hide()
            cell.addLayout(caption_row)
            cell.addWidget(val)
            cell.addWidget(coverage)
            metric_details = QWidget()
            metric_details.setObjectName('CpHomeContent')
            metric_layout = QVBoxLayout(metric_details)
            metric_layout.setContentsMargins(0, 0, 0, 0)
            metric_layout.setSpacing(4)
            self.home_metric_details.append(metric_details)
            trend = MetricTrend()
            metric_layout.addWidget(trend)
            self.context_trends.append(trend)
            breakdown = QWidget()
            breakdown.setObjectName('CpHomeContent')
            breakdown_layout = QGridLayout(breakdown)
            breakdown_layout.setContentsMargins(0, 0, 0, 0)
            breakdown_layout.setHorizontalSpacing(5)
            self.account_breakdowns.append((breakdown, breakdown_layout))
            metric_layout.addWidget(breakdown)
            cell.addWidget(metric_details)
            band.addLayout(cell, 125 if len(self.context_captions) == 2 else 100)
            self.context_values.append(val)
            self.context_coverage.append(coverage)
        root.addWidget(self.context_band)
        self.home_content = QWidget()
        self.home_content.setObjectName('CpHomeContent')
        home = QGridLayout(self.home_content)
        home.setContentsMargins(0, 4, 0, 0)
        home.setSpacing(16)
        self.home_grid = home
        self.home_value_panel = QFrame()
        self.home_value_panel.setObjectName('CpSurface')
        value_layout = QVBoxLayout(self.home_value_panel)
        value_layout.setContentsMargins(16, 12, 16, 12)
        value_heading = QHBoxLayout()
        value_heading.addWidget(text_label('Стоимость портфеля по годам ¹', 'CpSectionTitle'), 1)
        self.home_value_current = text_label('—', 'CpSectionTitle')
        value_heading.addWidget(self.home_value_current)
        value_layout.addLayout(value_heading)
        self.home_value_basis = text_label('', 'CpBasis')
        self.home_value_basis.setWordWrap(True)
        value_layout.addWidget(self.home_value_basis)
        self.home_snapshot_button = QPushButton()
        self.home_snapshot_button.setCheckable(True)
        self.home_snapshot_button.setVisible(False)
        value_layout.addWidget(self.home_snapshot_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.home_snapshot_details = text_label('', 'CpBasis')
        self.home_snapshot_details.setWordWrap(True)
        self.home_snapshot_details.setVisible(False)
        self.home_snapshot_button.toggled.connect(self.home_snapshot_details.setVisible)
        value_layout.addWidget(self.home_snapshot_details)
        self.home_value_chart = ReportCanvas()
        self.home_value_chart.dashboard = True
        self.home_value_chart.mode = 'line'
        self.home_value_chart.setMinimumHeight(215)
        self.home_value_chart.setAccessibleName('История стоимости портфеля по годам')
        value_layout.addWidget(self.home_value_chart)
        self.home_chart_info = []
        self.upcoming_panel, self.upcoming_rows = self._home_list('Ближайшие события')
        self.home_chart_panels = []
        for caption, mode, report in (
            ('Полученные выплаты', 'bars', 'payouts'),
            ('Структура активов', 'ring', 'structure'),
        ):
            surface = QFrame()
            surface.setObjectName('CpSurface')
            box = QVBoxLayout(surface)
            box.setContentsMargins(16, 12, 16, 12)
            top = QHBoxLayout()
            top.addWidget(text_label(caption, 'CpSectionTitle'), 1)
            button = QPushButton('Подробнее')
            button.setAccessibleName('Открыть отчёт: ' + caption)
            button.clicked.connect(lambda checked=False, key=report: self.set_report(key))
            top.addWidget(button)
            box.addLayout(top)
            note = text_label('', 'CpBasis')
            box.addWidget(note)
            chart = ReportCanvas()
            chart.mode = mode
            chart.dashboard = True
            chart.asset_allocation = mode == 'ring'
            chart.setMinimumHeight(215)
            chart.setAccessibleName(caption)
            chart.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            box.addWidget(chart)
            self.home_chart_info.append((chart, note))
            self.home_chart_panels.append(surface)
        self.mover_rows = []
        self.mover_panels = []
        self._movers_stacked = False
        for caption in ('Топ роста за день (акции и облигации)', 'Топ падений за день (акции и облигации)'):
            surface, rows = self._home_list(caption)
            self.mover_panels.append(surface)
            self.mover_rows.append(rows)
        self._home_grid_archive = None
        self.companion_home_rows = [QHBoxLayout() for _ in range(3)]
        for row in self.companion_home_rows:
            row.setSpacing(14)
        self.public_quotes = None
        root.addWidget(self.home_content)
        self.home_content.hide()
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.currentChanged.connect(self.refresh)
        root.addWidget(self.tabs)
        self.filters = QWidget()
        self.filters.setObjectName('CpFilters')
        filters = QHBoxLayout(self.filters)
        filters.setContentsMargins(0, 0, 0, 0)
        filters.setSpacing(10)
        self.account_filter = BelowComboBox()
        self.account_filter.setMinimumWidth(175)
        self.account_filter.setAccessibleName('Счёт отчёта')
        self.kind_filter = BelowComboBox()
        self.kind_filter.setMinimumWidth(180)
        self.kind_filter.setAccessibleName('Класс активов')
        self.kind_filter.addItem('Все активы', 'all')
        for key, label in KINDS.items():
            self.kind_filter.addItem(label, key)
        self.year_filter = BelowComboBox()
        self.year_filter.setAccessibleName('Период отчёта')
        self.year_filter.addItem('Вся история', None)
        for widget in (self.account_filter, self.kind_filter, self.year_filter):
            filters.addWidget(widget)
            widget.currentIndexChanged.connect(self._scope_changed)
        filters.addStretch()
        self.basis = text_label('', 'CpBasis')
        filters.addWidget(self.basis)
        root.addWidget(self.filters)
        self.main_card = QFrame()
        self.main_card.setObjectName('CpSurface')
        main = QHBoxLayout(self.main_card)
        self.main_layout = main
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(24)
        graphic = QVBoxLayout()
        self.chart_title = text_label('', 'CpSectionTitle')
        graphic.addWidget(self.chart_title)
        self.chart = ReportCanvas()
        self.chart.selected.connect(self._chart_selected)
        graphic.addWidget(self.chart, 1)
        main.addLayout(graphic, 3)
        self.inspector = QFrame()
        self.inspector.setObjectName('CpInspector')
        self.inspector.setMinimumWidth(255)
        self.inspector.setMaximumWidth(325)
        inspector = QVBoxLayout(self.inspector)
        inspector.setContentsMargins(18, 16, 18, 16)
        inspector.setSpacing(10)
        self.detail_heading = text_label('', 'CpSectionTitle')
        self.detail_amount = text_label('', 'CpLargeAmount')
        self.detail_note = text_label('', 'CpDetailNote')
        self.detail_text = text_label('', 'CpDetailText')
        for label in (self.detail_heading, self.detail_amount, self.detail_note, self.detail_text):
            inspector.addWidget(label)
        inspector.addStretch()
        self.open_positions = QPushButton('Открыть в Портфеле →')
        self.open_positions.clicked.connect(lambda: self.portfolio_requested.emit(self.selected_key or 'all', self.account_filter.currentData()))
        inspector.addWidget(self.open_positions)
        main.addWidget(self.inspector, 1)
        root.addWidget(self.main_card)
        self.table = QTreeWidget()
        self.table.setObjectName('CpReportTable')
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(False)
        self.table.setMinimumHeight(190)
        self.table.setMaximumHeight(280)
        self.table.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._table_selected)
        root.addWidget(self.table)
        self.notice = text_label('', 'CpNotice')
        root.addWidget(self.notice)
        root.addStretch()

    def configure_receipts(self):
        self.setProperty('receiptWorkspace', True)
        self.receipt_filter = BelowComboBox()
        self.receipt_filter.setAccessibleName('Вид выплаты')
        for title, key in (('Купоны и дивиденды', None), ('Только купоны', 'Купон'), ('Только дивиденды', 'Дивиденд')):
            self.receipt_filter.addItem(title, key)
        self.filters.layout().insertWidget(1, self.receipt_filter)
        self.receipt_filter.currentIndexChanged.connect(self._scope_changed)
        self.receipt_search = InstrumentSearchEdit('Начните вводить название или тикер')
        self.receipt_search.setAccessibleName('Поиск бумаги в доходе')
        self.layout().insertWidget(self.layout().indexOf(self.main_card), self.receipt_search)
        self.receipt_search.textChanged.connect(self._scope_changed)
        self.receipt_summary = QFrame()
        self.receipt_summary.setObjectName('CpContextBand')
        summary = QGridLayout(self.receipt_summary)
        summary.setContentsMargins(16, 10, 16, 10)
        summary.setHorizontalSpacing(18)
        summary.setVerticalSpacing(10)
        for column in range(4):
            summary.setColumnStretch(column, 1)
        self.receipt_values = []
        for caption, cell in (('Получено', 1), ('Ещё ожидается', 2), ('Итого за период', 0),
                              ('Доходность выплат', 3), ('Поступило выплат', 7),
                              ('В среднем в месяц', 4), ('В среднем в день', 5), ('Ждут зачисления', 6)):
            column = QVBoxLayout()
            column.setSpacing(3)
            column.addWidget(text_label(caption, 'CpContextCaption'))
            value = text_label('—', 'CpContextValue')
            column.addWidget(value)
            row, position = divmod(cell, 4)
            summary.addLayout(column, row, position)
            self.receipt_values.append(value)
        self.layout().insertWidget(self.layout().indexOf(self.main_card), self.receipt_summary)
        self.layout().setStretch(self.layout().indexOf(self.table), 1)
        self.receipt_documents = QWidget()
        self.receipt_documents.setObjectName('CpHomeContent')
        self.receipt_documents_layout = QHBoxLayout(self.receipt_documents)
        self.receipt_documents_layout.setContentsMargins(0, 0, 0, 0)
        self.receipt_pages = QVBoxLayout()
        self.receipt_documents_layout.addLayout(self.receipt_pages, 1)
        self.receipt_documents.hide()
        self.chart.setMinimumHeight(205)
        self.chart.setAccessibleName('Купоны и дивиденды по месяцам')
        self.open_positions.hide()
        self._reset_receipt_inspector()
        self.set_report('payouts')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, 'main_layout'):return
        narrow = self.width() < 1000
        self.main_layout.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        self.inspector.setMaximumWidth(16777215 if narrow else 325)
        if hasattr(self, 'receipt_documents_layout'):
            self.receipt_documents_layout.setDirection(
                QBoxLayout.Direction.TopToBottom if self.width() < 800 else QBoxLayout.Direction.LeftToRight)
        stacked = event.size().width() < 1100
        if stacked != self._movers_stacked:
            self._movers_stacked = stacked
            if self.report == 'overview':
                self._render_market_movers()
        if getattr(self, '_upcoming_widgets', None):
            self._layout_upcoming()

    def set_scope(self, model, kind='all', account=None, flows=None, reset=False):
        if self.model is model and not reset:
            self.flows = flows
            self.refresh()
            return
        self.model, self.flows = model, flows
        self.account_filter.blockSignals(True)
        self.account_filter.clear()
        self.account_filter.addItem('Все счета', None)
        for entry in model.accounts:
            self.account_filter.addItem(account_label(entry['name']), entry['id'])
        self.account_filter.setCurrentIndex(max(0, self.account_filter.findData(account)))
        self.account_filter.blockSignals(False)
        self.kind_filter.blockSignals(True)
        self.kind_filter.setCurrentIndex(max(0, self.kind_filter.findData(kind)))
        self.kind_filter.blockSignals(False)
        self.set_report(self.report)

    def set_report(self, key):
        if key not in REPORTS:
            return
        self.report = key
        self.selected_month = None
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        options = {
            'structure': [('Текущая оценка', 'value'), ('Стоимость покупки', 'cost')],
            'results': [('Результат операций', 'trade'), ('Полный доступный результат', 'total'), ('Полученные выплаты', 'paid')],
            'instruments': [('Текущие', 'positions'), ('Архивные', 'archive')],
            'funding': [('По месяцам', 'funding')],
            'payouts': [('Полученные выплаты', 'payouts')],
            'overview': [('Состояние портфеля', 'value')],
        }[key]
        for label, value in options:
            index = self.tabs.addTab(label)
            self.tabs.setTabData(index, value)
        self.tabs.setCurrentIndex(0)
        self.tabs.blockSignals(False)
        self.title.setText(REPORTS[key][0])
        self.subtitle.setText(REPORTS[key][1])
        if key == 'overview' and self.property('reportWorkspace'):
            self.title.setText('Обзор отчётов')
            self.subtitle.setText('Состав активов, выплаты и движение денег.')
            for chart, _ in self.home_chart_info:
                chart.setMinimumHeight(190)
        self.context_band.setVisible(key == 'overview')
        self.home_content.setVisible(key == 'overview')
        self._fit_home_appearance()
        self.tabs.setVisible(key != 'overview' and not self.property('receiptWorkspace'))
        self.filters.setVisible(key != 'overview' or bool(self.property('reportWorkspace')))
        self.main_card.setVisible(key != 'overview')
        self.table.setVisible(key != 'overview')
        self.notice.setVisible(key != 'overview')
        temporal = key in ('payouts', 'funding')
        self.open_positions.setVisible(not temporal)
        self.year_filter.setVisible(temporal)
        self.kind_filter.setVisible(key != 'funding' and not self.property('receiptWorkspace'))
        if self.property('receiptWorkspace'):
            self.title.setText('Доход')
            self.subtitle.setText('Журнал полученных купонов и дивидендов.')
        if temporal:
            self._populate_years()
        self.refresh()
        self.report_changed.emit(key)

    def _populate_years(self):
        previous = self.year_filter.currentData()
        if self.report == 'payouts':
            years = ({row[0].year for row in self.receipt_bank.events(None, PAYOUTS)}
                     if self.receipt_bank is not None else {row.day.year for row in self._history()})
        else:
            years = {date.fromisoformat(row['day']).year for row in self.flows.rows if row['valid']} if self.flows else set()
        self.year_filter.blockSignals(True)
        self.year_filter.clear()
        self.year_filter.addItem('Вся история', None)
        if self.property('receiptWorkspace'):
            today = self._receipt_today()
            years.update(range(min([today.year, *years]), max([today.year + 2, *years]) + 1))
            self.year_filter.addItem('На год вперёд', 'forward')
        for year in sorted(years, reverse=True):
            self.year_filter.addItem(str(year), year)
        self.year_filter.setCurrentIndex(max(0, self.year_filter.findData(previous)))
        self.year_filter.blockSignals(False)

    def _history(self):
        if self.snapshot is None:
            from features.income.application_service import IncomeApplicationService
            self.snapshot = IncomeApplicationService(self.context).load_snapshot()
        return tuple(self.snapshot.history)

    def _receipt_today(self):
        return self.context.clock.now().astimezone(ZoneInfo(self.context.config.timezone)).date()

    def set_receipt_bank(self, bank):
        switched = bank is not self.receipt_bank
        self.receipt_bank = bank
        if switched or bank is not None:
            accounts = bank.accounts if bank is not None else self.model.accounts
            selected = None if switched else self.account_filter.currentData()
            self.account_filter.blockSignals(True)
            self.account_filter.clear()
            self.account_filter.addItem('Все счета', None)
            for entry in accounts:
                self.account_filter.addItem(account_label(entry['name']), entry['id'])
            self.account_filter.setCurrentIndex(max(0, self.account_filter.findData(selected)))
            self.account_filter.blockSignals(False)
        if switched:
            self.selected_month = None
        self._populate_years()
        self.refresh()

    def _scope_changed(self):
        self.selected_month = None
        self.refresh()

    def refresh(self, *_):
        if self.model is None or self._refreshing:
            return
        self._refreshing = True
        try:
            account = self.account_filter.currentData()
            receipt = self.property('receiptWorkspace')
            if receipt:
                self._receipt_report(account)
            else:
                kind = 'all' if self.report == 'funding' else self.kind_filter.currentData()
                self.metrics = scope_summary(self.model, kind, account, self.flows if kind == 'all' else None)
                for title, caption in self.context_captions:
                    title.setText(caption)
                for label, coverage, key in zip(self.context_values, self.context_coverage, ('value', 'delta', 'paid', 'total')):
                    item = self.metrics[key]
                    partial = item['amount'] is not None and not item['complete']
                    label.setText(amount(item['amount']))
                    coverage.setText('Известная часть' if partial else '')
                    coverage.setVisible(partial)
                    label.setToolTip(item['note'])
            if not receipt and self.report in ('payouts', 'funding'):
                self._temporal_report(account, kind)
            elif not receipt:
                self._class_report(account, kind)
            if self.report == 'overview':
                self._refresh_home()
            for column in range(self.table.columnCount()):
                if column != 1:
                    self.table.resizeColumnToContents(column)
            if self.report in ('funding', 'payouts'):
                self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
                self.table.setColumnWidth(0, max(116, self.table.columnWidth(0)))
            visible_rows = max(1, min(12 if receipt else 6, self.table.topLevelItemCount()))
            if receipt:
                self.table.setMinimumHeight(46 + min(4, visible_rows) * 36)
                self.table.setMaximumHeight(46 + visible_rows * 36)
            else:
                self.table.setFixedHeight(46 + visible_rows * 36)
            self.chart.update()
        finally:
            self._refreshing = False

    @staticmethod
    def _home_list(caption):
        surface = QFrame()
        surface.setObjectName('CpSurface')
        outer = QVBoxLayout(surface)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.addWidget(text_label(caption, 'CpSectionTitle'))
        rows = QGridLayout()
        rows.setHorizontalSpacing(12)
        rows.setVerticalSpacing(5)
        outer.addLayout(rows)
        outer.addStretch()
        return surface, rows

    @staticmethod
    def _clear_home_grid(grid):
        while grid.count():
            grid.takeAt(0).widget().deleteLater()

    @staticmethod
    def _percent(value, base):
        return value * 100 / base if value is not None and base is not None and base > 0 else None

    @staticmethod
    def _home_tone(label, value):
        label.setProperty('financialTone', ('positive' if value > 0 else 'negative') if value else 'neutral')

    def _home_metrics(self, rows, funding_details=None, *, sales_details=()):
        titles = ('Чистые пополнения', 'Операционная прибыль', 'Купоны и дивиденды', 'Общий доход')
        definitions = (
            'Пополнения минус выводы, включая денежные переводы между счетами. За всю историю, в рублях.',
            'Результат закрытых сделок Т-Банка до торговых комиссий плюс проведённая вариационная маржа и отдельные операционные начисления. До налога.',
            'Фактически полученные купоны и дивиденды в рублях за всю историю.',
            'Операционная прибыль плюс полученные купоны и дивиденды. До налога.',
        )
        for index, (title, definition) in enumerate(zip(titles, definitions)):
            values = [row[index + 1] for row in rows]
            total = sum((value for value in values if value is not None), ZERO) if any(
                value is not None for value in values) else None
            all_known = bool(rows) and all(row[5][index] for row in rows)
            has_bases = all(row[1] is not None for row in rows)
            percent = self._percent(total, sum((row[1] for row in rows), ZERO)) if index == 1 and has_bases else None
            percent_complete = all_known and all(row[5][0] for row in rows)
            self.context_captions[index][0].setText(title)
            label, coverage = self.context_values[index], self.context_coverage[index]
            total_text = ('+' if index == 1 and total is not None and total > 0 else '') + amount(total)
            ratio = self._home_percent_text(percent, percent_complete)
            label.setText(f'{total_text} / {ratio}' if ratio else total_text)
            label.setToolTip(definition + (' Процент от чистых пополнений.' if index == 1 else '') +
                             (' Знак ≈ отмечает расчёт по доступным данным.' if ratio and not percent_complete else ''))
            note = 'Известная часть' if total is not None and not all_known else ''
            sales_note = ''
            if index in (1, 3) and sales_details:
                currencies = sorted({unit for _, foreign in sales_details for unit in foreign})
                partial = any(not known for known, _ in sales_details)
                details = []
                for row, (known, foreign) in zip(rows, sales_details):
                    account_note = []
                    if not known:
                        account_note.append('результат продаж известен частично')
                    if foreign:
                        account_note.append('вне суммы в ₽: ' + ', '.join(
                            amount(value, unit) for unit, value in sorted(foreign.items())))
                    if account_note:
                        details.append(f'{row[0]} — ' + ' · '.join(account_note))
                if partial:
                    note = 'Продажи учтены частично'
                elif currencies:
                    note = 'Продажи в ' + ', '.join(currencies) + ' учтены отдельно'
                sales_note = '\n'.join(details)
            coverage.setText(note or ' ')
            coverage.setToolTip(sales_note)
            coverage.show()
            trend = self.context_trends[index]
            trend.signed = index == 1
            trend.values = tuple(values)
            trend.percent_labels = tuple(self._home_percent_text(self._percent(value, row[1]), row[5][0] and row[5][1])
                                         for row, value in zip(rows, values)) if index == 1 else ()
            trend.setAccessibleName(' · '.join(f'{row[0]} {ratio}' for row, ratio in zip(rows, trend.percent_labels) if ratio))
            trend.setVisible(bool(rows))
            trend.update()
            breakdown, grid = self.account_breakdowns[index]
            self._clear_home_grid(grid)
            for column, (row, value) in enumerate(zip(rows, values)):
                title_cell = text_label(row[0], 'CpContextCaption')
                figure_text = amount(value) if value is not None else ('Нет данных' if index == 1 else '—')
                if index == 1 and value is not None and value > 0:
                    figure_text = '+' + figure_text
                figure = HomeLine(figure_text, 'CpHomeAccountAmount')
                figure.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                title_cell.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                if index == 0 and funding_details is not None:
                    details = funding_details[column]
                    figure.setToolTip('\n'.join(f'{name} · {amount(part)}' for name, part in zip(
                        ('Пополнения', 'Выводы', 'Переводы на счёт', 'Переводы со счёта'), details)))
                if index == 1:
                    self._home_tone(figure, value)
                if index in (1, 3) and sales_details:
                    known, foreign = sales_details[column]
                    if not known or foreign:
                        figure.setToolTip(self.context_coverage[index].toolTip())
                grid.setColumnStretch(column, 1)
                grid.addWidget(figure, 0, column)
                grid.addWidget(title_cell, 1, column)
            breakdown.setVisible(bool(rows))

    @staticmethod
    def _home_percent_text(percent, complete):
        if percent is None:
            return ''
        return ('' if complete else '≈ ') + f'{percent:+.2f}%'.replace('.', ',')

    def _recent_payouts(self, chart, groups, today):
        current = today.year * 12 + today.month - 1
        months = [divmod(current + offset, 12) for offset in range(-5, 1)]
        self._monthly_chart(chart, {(year, month + 1): groups.get((year, month + 1), (ZERO, ZERO))
                                    for year, month in months} if groups else {}, PAYOUTS)

    def _paint_upcoming(self, events):
        grid = self.upcoming_rows
        self._clear_home_grid(grid)
        self._upcoming_widgets = []
        self._upcoming_columns = None
        if not events:
            grid.addWidget(text_label('Нет ближайших объявленных выплат', 'CpBasis'), 0, 0)
            return
        weekdays = ('Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс')
        for row in events[:10]:
            surface = QFrame()
            surface.setObjectName('CpPaymentRow')
            surface.setProperty('paymentKind', 'coupon' if row.kind == 'Купон' else 'dividend')
            layout = QHBoxLayout(surface)
            layout.setContentsMargins(4, 4, 8, 4)
            layout.setSpacing(7)
            calendar = QFrame()
            calendar.setObjectName('CpPaymentDate')
            calendar.setFixedWidth(44)
            date_box = QVBoxLayout(calendar)
            date_box.setContentsMargins(1, 3, 1, 3)
            date_box.setSpacing(0)
            for value, role in ((f'{row.day:%d.%m}', 'CpPaymentDateValue'),
                                (weekdays[row.day.weekday()], 'CpPaymentType')):
                part = text_label(value, role)
                part.setAlignment(Qt.AlignmentFlag.AlignCenter)
                date_box.addWidget(part)
            layout.addWidget(calendar)
            details = QVBoxLayout()
            details.setSpacing(2)
            headline = QHBoxLayout()
            headline.setSpacing(4)
            name = text_label(row.name, 'CpUpcomingInstrument')
            name.setWordWrap(True)
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            headline.addWidget(name, 1)
            headline.addWidget(text_label(row.kind, 'CpPaymentType'))
            details.addLayout(headline)
            currency = '₽' if row.currency == 'RUB' else row.currency or ''
            count = f'{row.eligible_quantity.normalize():f} шт. · ' if row.eligible_quantity is not None else ''
            payment = text_label(count + amount(row.amount, currency), 'CpUpcomingAmount')
            payment.setWordWrap(True)
            payment.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            details.addWidget(payment)
            layout.addLayout(details, 1)
            surface.setToolTip(f'{row.day:%d.%m.%Y} · {row.name} · {row.account} · {row.kind}')
            self._upcoming_widgets.append(surface)
        self._layout_upcoming()

    def _layout_upcoming(self):
        columns = 1 if self.width() < 1050 else 2
        if self._upcoming_columns == columns:
            return
        self._upcoming_columns = columns
        grid = self.upcoming_rows
        while grid.count():
            grid.takeAt(0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, int(columns == 2))
        for index, widget in enumerate(self._upcoming_widgets):
            column, line = divmod(index, 5 if columns == 2 else 10)
            grid.addWidget(widget, line, column)

    def _quote_instruments(self):
        if self.bank_data is None:
            return set()
        return {position['instrumentUid'] for _, position in self.bank_data.position_records(None, None)
                if position.get('instrumentUid') and position.get('instrumentType') in POSITION_QUOTE_KINDS
                and quantity(position.get('quantity'))}

    def enable_market_quotes(self, broker):
        if not callable(getattr(broker, 'read_market_changes', None)):
            return
        if self.public_quotes is None:
            self.public_quotes = LiveQuotes(broker, self._quote_instruments, self)
            self.public_quotes.changed.connect(self._render_market_movers)
        self.public_quotes.start()

    def _render_market_movers(self):
        bank = self.bank_data
        quotes = self.public_quotes
        today = self.context.clock.now().astimezone(MOSCOW_TIME).date()
        key = bank.ledger_key(self.account_filter.currentData()) if bank is not None else None
        accounts = home_accounts(bank.selected(key)) if bank is not None else ()
        changes = defaultdict(dict)
        missing_names = []
        if bank is not None and quotes is not None:
            tickers = bank.position_tickers(key)
            for account, position in bank.position_records(key, None):
                kind = position.get('instrumentType')
                uid = position.get('instrumentUid')
                if kind not in QUOTE_KINDS or not quantity(position.get('quantity')):
                    continue
                if uid in quotes.values:
                    value, at = quotes.values[uid]
                    if at.date() == today and value:
                        ticker = position.get('ticker') or tickers.get(uid)
                        figi = position.get('figi')
                        identifier = str(ticker or figi or '')
                        name = bank.instrument_name(ticker, figi, self.model.groups)
                        if name.casefold() in {str(ticker).casefold(), str(figi).casefold(),
                                               'инструмент не указан'}:
                            name = quotes.names.get(uid)
                        changes[account['id']][uid] = value, name, identifier, at
        for positive, grid in zip((True, False), self.mover_rows):
            self._clear_home_grid(grid)
            for column in range(3):
                grid.setColumnStretch(column, 0)
            if not accounts:
                grid.addWidget(text_label('Подключите счёт с открытыми позициями', 'CpBasis'), 0, 0)
                continue
            for column, account in enumerate(accounts):
                group_row, group_column = (column, 0) if self._movers_stacked else (0, column)
                grid.setColumnStretch(group_column, 1)
                section = QFrame()
                section.setObjectName('CpMoverGroup')
                section.setProperty('direction', 'up' if positive else 'down')
                rows = QGridLayout(section)
                rows.setContentsMargins(7, 6, 7, 6)
                rows.setHorizontalSpacing(4)
                rows.setVerticalSpacing(3)
                rows.setColumnStretch(0, 1)
                rows.addWidget(HomeLine(account_label(account['name']), 'CpMoverAccount'), 0, 0, 1, 2)
                entries = sorted(((uid, row) for uid, row in changes[account['id']].items()
                                  if (row[0] > 0) == positive),
                                 key=lambda entry: (-entry[1][0] if positive else entry[1][0],
                                                    entry[1][2], entry[0]))
                for number, (uid, (value, name, identifier, at)) in enumerate(entries[:5], 1):
                    if name is None:
                        missing_names.append(uid)
                    title = name or 'Название недоступно'
                    label = text_label(title, 'CpMoverName')
                    label.setTextFormat(Qt.TextFormat.PlainText)
                    policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    policy.setHeightForWidth(True)
                    label.setSizePolicy(policy)
                    label.setWordWrap(True)
                    label.setAccessibleName(title)
                    label.setToolTip(f'{title}\n{identifier}' if identifier else title)
                    result = text_label(f'{value:+.2f}%'.replace('.', ','), 'CpHomeAccountAmount')
                    result.setToolTip(f'Последняя биржевая сделка {at:%d.%m в %H:%M} МСК · API Т-Банка')
                    result.setWordWrap(False)
                    self._home_tone(result, value)
                    rows.addWidget(label, number, 0)
                    rows.addWidget(result, number, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if not entries:
                    rows.addWidget(text_label('Пока нет данных', 'CpBasis'), 1, 0, 1, 2)
                rows.setRowStretch(6, 1)
                grid.addWidget(section, group_row, group_column)
            last = quotes.last_success if quotes is not None else None
            if quotes is not None and quotes.error:
                caption = 'API Т-Банка · ' + quotes.error
            elif last:
                caption = f'API Т-Банка · получено {last:%d.%m в %H:%M} МСК'
                if not any(at.date() == today for _, at in quotes.values.values()):
                    caption += ' · нет сделок за сегодня с сопоставимой ценой закрытия'
            else:
                caption = 'API Т-Банка · ожидаем котировки'
            caption += ' · обновление каждые 5 минут'
            status = text_label(caption, 'CpBasis')
            status.setWordWrap(True)
            status.setToolTip('Изменение цены последней биржевой сделки к предыдущему закрытию.')
            status.setAccessibleName(caption)
            if self._movers_stacked:
                grid.addWidget(status, len(accounts), 0)
            else:
                grid.addWidget(status, 1, 0, 1, len(accounts))
        if quotes is not None:
            quotes.request_names(missing_names)

    def _refresh_home(self):
        if self.bank_data is not None:
            self._refresh_bank_home()
            return
        account = self.account_filter.currentData()
        today = self.context.clock.now().date()
        names = []
        for entry in home_accounts(self.model.accounts):
            if account is not None and entry['id'] != account:
                continue
            totals = scope_summary(self.model, 'all', entry['id'], self.flows)
            metrics = [totals.get(field, {'amount': None, 'complete': False}) for field in ('net', 'trade', 'paid')]
            net, trade, paid = (item['amount'] for item in metrics)
            names.append((account_label(entry['name']), net, trade, paid,
                          trade + paid if trade is not None and paid is not None else None,
                          tuple(item['complete'] for item in metrics) + (all(item['complete'] for item in metrics[1:]),)))
        self._home_metrics(names)
        payout, structure = self.home_chart_info
        groups = defaultdict(lambda: [ZERO, ZERO])
        rows_for_period = []
        for row in self._history():
            if (account is None or row.account_id == account) and row.kind in PAYOUTS and row.day <= today:
                groups[row.day.year, row.day.month][PAYOUTS.index(row.kind)] += row.amount
                if row.currency == 'RUB':
                    rows_for_period.append((row.day, row.amount))
        self._archive_home_figures(today, rows_for_period)
        self._recent_payouts(payout[0], groups, today)
        payout[1].setText('Купоны и дивиденды · последние 6 месяцев')
        structure[0].entries = self.chart.entries.copy()
        structure[0].mode = 'ring'
        structure[0].complete = self.chart.complete
        structure[1].setText('По сохранённым ценам')
        self.home_value_chart.labels = []
        self.home_value_chart.series = []
        self.home_value_current.clear()
        self.home_value_basis.clear()
        self.home_snapshot_button.setChecked(False)
        self.home_snapshot_button.hide()
        future = [row for year in (today.year, today.year + 1) for row in self.snapshot.rows_for_year(year)
                  if (account is None or row.account_id == account) and row.day >= today
                  and row.kind in PAYOUTS and row.status == 'announced']
        self._paint_upcoming(sorted(future, key=lambda row: (row.day, row.name)))
        self._render_market_movers()
        for chart in (payout[0], structure[0], self.home_value_chart):
            chart.update()

    def _refresh_bank_home(self):
        bank = self.bank_data
        key = bank.ledger_key(self.account_filter.currentData())
        today = self.context.clock.now().astimezone(bank.zone).date()
        rows, funding_details, sales_details = [], [], []
        for entry in home_accounts(bank.selected(key)):
            remote = entry['id']
            (net, net_complete, funding), (paid, paid_complete) = bank_totals(bank, remote, today)
            funding_details.append(funding)
            realized, trade_complete, sales_known, foreign_sales = bank_operating_result(
                self.model, bank, remote, today)
            sales_details.append((sales_known, foreign_sales))
            confirmed = [value for value in (realized, paid) if value is not None]
            rows.append((account_label(entry['name']), net, realized, paid,
                         sum(confirmed, ZERO) if confirmed else None,
                         (net_complete, trade_complete, paid_complete, trade_complete and paid_complete)))
        self._home_metrics(rows, funding_details, sales_details=sales_details)
        months, _ = bank.portfolio_months(key, None, today, history='checked')
        years = annual_values(months)
        self.home_value_chart.labels = [str(year) for year, _ in years]
        has_partial = any(row is not None and row.unpriced for _, row in years)
        self.home_value_chart.connect_sources = False
        full = [row.value if row is not None and not row.unpriced else None for _, row in years]
        self.home_value_chart.series = [('Полная оценка' if has_partial else '', full)]
        if has_partial:
            self.home_value_chart.series.append(
                ('Оценённая часть', [row.value if row is not None and row.unpriced else None for _, row in years])
            )
        self.home_value_current.setText(amount(bank.total(key, 'totalAmountPortfolio')))
        self.home_value_current.setToolTip(bank.snapshot_label(key))
        status = bank.snapshot_summary(key)
        snapshots = bank.account_snapshot_times(key)
        self.home_snapshot_button.setVisible(bool(snapshots))
        self.home_snapshot_button.setText(status or 'Даты снимков по счетам')
        self.home_snapshot_details.setText('\n'.join(
            f"{account_label(entry['name'])} · "
            + (f"{stamp:%d.%m.%Y %H:%M}" if stamp is not None else 'снимка нет')
            + (' · не обновился' if failed else '')
            for entry, stamp, failed in snapshots
        ))
        partial_notes = []
        for year, row in years:
            if row is not None and row.listing_closes:
                partial_notes.append(f'{year} · {amount(row.value)} · иностранные акции по ценам закрытия NYSE, '
                                     'USD по курсу Банка России на 31.12.2021')
            if row is None or not row.unpriced:
                continue
            missing = ', '.join(dict.fromkeys(instrument for _, instrument, _ in row.missing_details if instrument))
            partial_notes.append(f'{year} · оценённая часть {amount(row.value)} · вне оценки: '
                                 + (missing or str(row.unpriced)))
        basis = 'Последняя полная оценка каждого года · ₽'
        self.home_value_basis.setText('\n'.join((basis, *partial_notes)))
        self.home_value_chart.setToolTip(self.home_value_basis.text())
        self.home_value_chart.update()
        self._history()
        upcoming = [row for year in (today.year, today.year + 1)
                    for row in self.snapshot.bank_payment_timeline(bank, key, year, self.model.groups, as_of=today)
                    if row.day >= today and row.status in ('announced', 'waiting') and row.kind in PAYOUTS]
        self._paint_upcoming(sorted(upcoming, key=lambda row: (row.day, row.name, row.account)))
        payout, structure = self.home_chart_info
        income = [row for row in bank.events(key, PAYOUTS) if row[0] <= today and row[-1] is not None]
        self._recent_payouts(payout[0], bank.monthly(income, PAYOUTS), today)
        payout[1].setText('Купоны и дивиденды · последние 6 месяцев · ₽')
        values = bank.structure(key)
        derivatives = {'Фьючерсы': 'futures', 'Опционы': 'option'}
        securities = [value for name, value in values if name in ('Облигации', 'Акции', 'Фонды')]
        assets = sum(securities, ZERO) if securities and all(value is not None for value in securities) else None
        self._archive_home_figures(today, ((row[0], row[-1]) for row in income if row[3] == 'RUB'),
                                   (bank.total(key, 'totalAmountPortfolio'), assets,
                                    bank.total(key, 'totalAmountCurrencies'), None),
                                   status)
        structure[0].entries = [(name, value) for name, value in values if name not in derivatives and value != ZERO]
        structure[0].mode = 'signed' if any(v is not None and v < 0 for _, v in structure[0].entries) else 'ring'
        structure[0].complete = len(bank.observed(key)) == len(bank.selected(key))
        derivative_values = dict(values)
        derivative_notes = [
            f'{name}: {amount(derivative_values.get(name))}'
            for name, kind in derivatives.items()
            if any(quantity(position.get('quantity')) for _, position in bank.position_records(key, kind))
        ]
        structure[1].setWordWrap(True)
        structure[1].setText('По оценкам Т-Банка' + (
            '\nСрочные позиции · показатель Т-Банка · ' + ' · '.join(derivative_notes)
            if derivative_notes else ''
        ))
        payout[0].update()
        structure[0].update()
        if self.public_quotes is not None:
            self.public_quotes.positions_changed()
        self._render_market_movers()

    @staticmethod
    def _monthly_chart(chart, groups, labels):
        months = []
        if groups:
            current, last = min(groups), max(groups)
            while current <= last:
                months.append(current)
                year, month = current
                current = (year + 1, 1) if month == 12 else (year, month + 1)
        chart.labels = [f'{month:02d}.{str(year)[2:]}' for year, month in months]
        chart.series = [(label, tuple(groups[month][index] for month in months))
                        for index, label in enumerate(labels)] if months else []
        return months

    def _class_report(self, account, kind):
        metric = self.tabs.tabData(self.tabs.currentIndex()) or 'value'
        kinds = list(KINDS) if kind == 'all' else [kind]
        summaries = {key: scope_summary(self.model, key, account) for key in kinds}
        self.chart.unit = 'шт.' if metric in ('positions', 'archive') else '₽'
        self.chart.mode = 'signed' if self.report == 'results' else 'ring'
        self.chart.entries = [(KINDS[key], values[metric]['amount']) for key, values in summaries.items()]
        self.chart.complete = all(values[metric]['complete'] for values in summaries.values())
        expected = self.metrics[metric]['amount']
        known = [value for _, value in self.chart.entries]
        if expected is None or any(value is None for value in known) or sum(known, ZERO) != expected:
            self.chart.complete = False
        self.chart_title.setText(self.tabs.tabText(self.tabs.currentIndex()) + ' · по классам')
        self.basis.setText('Текущие остатки · RUB' if self.report in ('structure', 'overview') else
                           'Уникальные бумаги' if self.report == 'instruments' else 'Вся сохранённая история · RUB')
        self._set_table(['Класс активов', 'Инструменты', 'Значение', 'Доля', 'Данные'])
        total = expected if self.chart.mode == 'ring' and self.chart.complete and expected and expected > 0 else None
        for key, values in summaries.items():
            item = values[metric]
            value = item['amount']
            share = f'{value / total * 100:.1f} %'.replace('.', ',') if total and value is not None else '—'
            self._row([KINDS[key], amount(values['positions']['amount'], 'шт.'), amount(value, self.chart.unit),
                       share, 'Известная часть' if not item['complete'] else 'Сохранённые данные'], key)
        selected = self.selected_key if self.selected_key in kinds else kinds[0]
        self._select_key(selected)
        self._class_detail(selected, metric, summaries[selected])
        partial = not self.metrics[metric]['complete']
        self.notice.setText(('Известная часть данных. ' if partial else 'По сохранённым данным. ') + self.metrics[metric]['note'])

    def _receipt_report(self, account):
        period = self.year_filter.currentData()
        today = self._receipt_today()
        start = (today.year, today.month) if period == 'forward' else (period, 1) if isinstance(period, int) else None
        months = twelve_months(*start) if start else []
        payment_kind = self.receipt_filter.currentData()
        categories = (payment_kind,) if payment_kind else PAYOUTS
        bank = self.receipt_bank
        pending_available = False
        pending_note = 'В сохранённом учёте нет статуса зачисления от Т-Банка.'
        self._history()
        if bank is None:
            rows = [ReceiptRow(row.day, row.name, row.account, row.kind, row.amount, 'RUB',
                               source_ref=row.source_ref, note=row.note)
                    for row in self._history() if row.kind in categories
                    and (account is None or row.account_id == account)]
            self.basis.setText('Сохранённый учёт')
            notice = 'Суммы по сохранённым записям. Налоги по отдельным выплатам требуют сверки.'
            valuation = self.snapshot.valuation_bases.get(account)
            quantities = None
        else:
            years = ({year for year, _ in months} if months else
                     {day.year for day, *_ in bank.events(account, categories)} | {today.year})
            ticker_lookup = getattr(bank, 'position_tickers', None)
            tickers = ticker_lookup(account) if ticker_lookup else {}
            reference = getattr(bank, 'security_reference', {})
            def receipt(row):
                uid = getattr(row, 'bank_instrument', None)
                info = reference.get(uid, {})
                return ReceiptRow(row.day, info.get('name') or row.name, row.account, row.kind, row.amount,
                                  row.currency, row.status, row.source_ref, row.note,
                                  info.get('ticker') or tickers.get(uid, ''))
            timeline = [
                row
                for year in sorted(years)
                for row in self.snapshot.bank_payment_timeline(bank, account, year, self.model.groups, as_of=today)
            ]
            rows = [receipt(row) for row in timeline
                    if row.kind in categories and (months or row.status in ('received', 'waiting'))]
            if months and months[-1] >= (today.year, today.month) and 'Дивиденд' in categories:
                rows.extend(receipt(row) for row in estimate_dividends(bank, account, today, set(months), timeline))
            self.basis.setText('Т-Банк')
            notice = bank.snapshot_label(account)
            if not bank.complete_history(account):
                notice += ' · показаны доступные записи'
            pending_available = bank.complete_history(account)
            pending_note = ('Срок по графику наступил или брокер начал зачисление. '
                            'Сумма показывается, если доступна рублёвая оценка каждой ожидающей выплаты.')
            capital = bank.total(account, 'totalAmountPortfolio')
            valuation = ValuationBasis(capital or ZERO, capital is not None, ())
        if bank is None and months and months[-1] >= (today.year, today.month):
            for year in sorted({year for year, month in months}):
                future = self.snapshot.rows_for_year(year, quantities=quantities)
                for row in future:
                    if row.status not in ('announced', 'estimated') or row.kind not in categories or row.day <= today:
                        continue
                    if bank is None and account is not None and row.account_id != account:
                        continue
                    source = ('График выплат Т-Банка' if row.source_ref == 'График выплат Т-Банка'
                              else 'Опубликованный график' if row.status == 'announced' else 'Расчёт Companion')
                    rows.append(ReceiptRow(row.day, row.name, row.account, row.kind, row.amount, row.currency, row.status, source,
                                           row.note))
        self.receipt_search.set_choices((row.name, row.ticker) for row in rows)
        rows = sorted((row for row in rows if (not months or (row.day.year, row.day.month) in months)
                       and prefix_match(self.receipt_search.text(), row.name, row.ticker)),
                      key=lambda row: (row.status != 'received',
                                       -row.day.toordinal() if row.status == 'received' else row.day.toordinal()))
        statuses = tuple(RECEIPT_STATUSES)
        groups = defaultdict(lambda: [ZERO] * len(statuses))
        for month in months:
            groups[month]
        book = getattr(self.snapshot, 'fx_book', None)
        profile = getattr(self.context.config, 'data_dir', None)
        history = FxHistory(history_path(profile)) if profile else None

        @lru_cache(maxsize=None)
        def rates_on(day):
            if history is not None:
                try:
                    effective, rates = history.on(day)
                except (SQLiteError, ArithmeticError):
                    effective, rates = None, {}
                if effective and (day - effective).days <= 7:
                    return rates
            if book and 0 <= (day - book.effective_date).days <= 7:
                return book.rates
            return {}

        projected = receipt_amounts(rows, today, lambda code, day: rates_on(day).get(code or ''))
        totals = monthly_totals(rows, projected)
        unavailable = {(row.day.year, row.day.month) for row, value in zip(rows, projected, strict=True)
                       if value is None}
        for row, value in zip(rows, projected, strict=True):
            if value is not None:
                groups[(row.day.year, row.day.month)][statuses.index(row.status)] += value
        self.chart.mode = 'bars'
        self.chart.income_colors = True
        self._months = self._monthly_chart(self.chart, groups, tuple(RECEIPT_STATUSES.values()))
        self.chart.payout_labels = [
            (value, valuation.percent(value) if valuation and value is not None else None, month in unavailable)
            for month in self._months for value in [totals.get(month)]
        ] if months else []
        self.chart.active = self._months.index(self.selected_month) if self.selected_month in self._months else -1
        if self.chart.active < 0:
            self.selected_month = None
        visible = [row for row in rows if self.selected_month is None
                   or (row.day.year, row.day.month) == self.selected_month]
        self._payment_rows = visible
        self._reset_receipt_inspector()
        self._set_table(['Дата', 'Инструмент', 'Выплата', 'Счёт', 'Статус', 'Сумма'])
        for index, row in enumerate(visible):
            unit = '₽' if row.currency == 'RUB' else row.currency or ''
            self._row([row.day.strftime('%d.%m.%Y'), row.name, row.kind, account_label(row.account),
                       RECEIPT_STATUSES[row.status],
                       amount(row.amount, unit)], index)
        rub = [(row, value) for row, value in zip(rows, projected, strict=True) if value is not None]
        received = [value for row, value in rub if row.status == 'received']
        expected = [value for row, value in rub if row.status != 'received']
        total = sum(received + expected, ZERO)
        percent = valuation.percent(total) if valuation is not None and rub else None
        average_months = self._months
        days = sum(monthrange(year, month)[1] for year, month in average_months)
        mean_month = amount(total / len(average_months)) if rub and average_months else '—'
        mean_day = amount(total / days) if rub and days else '—'
        if percent is not None and days:
            mean_month += ' / ' + yield_text(percent / len(average_months))
            mean_day += ' / ' + yield_text(percent / days, 3)
        waiting = [value for row, value in zip(rows, projected, strict=True) if row.status == 'waiting']
        waiting_total = sum(waiting, ZERO) if waiting and None not in waiting else None
        waiting_text = str(len(waiting)) if waiting or pending_available else 'Нет данных'
        if waiting_total is not None:
            waiting_text += f' · {amount(waiting_total)}'
        values = (amount(sum(received, ZERO)) if received else 'Нет записей',
                  amount(sum(expected, ZERO)) if expected else '—', amount(total) if rub else '—',
                  '≈ ' + f'{percent:.2f}'.replace('.', ',') + ' %' if percent is not None else 'Нет оценки',
                  str(sum(row.status == 'received' for row in rows)), mean_month, mean_day, waiting_text)
        for widget, value in zip(self.receipt_values, values):
            widget.setText(value)
        yield_basis = amount(valuation.amount) if valuation is not None and valuation.complete else 'нет полной оценки'
        self.receipt_values[3].setToolTip(f'Полученные и ожидаемые выплаты в ₽ ÷ сохранённая оценка выбранных счетов ({yield_basis}) × 100%. Процент за выбранный период.')
        self.receipt_values[5].setToolTip(f'Итог за период ÷ число календарных месяцев ({len(average_months)}).')
        self.receipt_values[6].setToolTip(f'Итог за период ÷ число календарных дней ({days}).')
        self.receipt_values[7].setToolTip(pending_note)
        title = 'Купоны и дивиденды по месяцам · ₽'
        dividend_forecast = sum((value for row, value in rub if row.status == 'dividend_forecast'), ZERO)
        if dividend_forecast:
            title += f' · Из них прогноз дивидендов {amount(dividend_forecast)}'
        if self.selected_month:
            selected_year, selected_month = self.selected_month
            title += f'   ·   Выбрано {selected_month:02d}.{selected_year}'
        self.chart_title.setText(title)
        self.chart.setToolTip('Нажмите на месяц, чтобы увидеть его выплаты. Повторное нажатие возвращает весь период.')
        if any(row.currency != 'RUB' for row in rows):
            notice += ' · валютные суммы в графике оценены по сохранённым курсам ЦБ: на дату зачисления для факта, на текущую дату для ожидаемых. В журнале валюта Т-Банка.'
        missing = projected.count(None)
        if missing:
            notice += f' · известно не всё: выплат без рублёвой оценки {missing}'
            self.basis.setText(self.basis.text() + ' · Известная часть')
        if months and months[-1] >= (today.year, today.month):
            notice += (' · Т-Банк, сохранённые графики и частичный прогноз' if bank else
                       ' · прогноз частичный, по сохранённым графикам и доступным позициям')
        if percent is not None:
            notice += f' · база доходности {yield_basis}'
        self.notice.setText(notice)

    def _temporal_report(self, account, kind):
        year = self.year_filter.currentData()
        groups = defaultdict(lambda: [ZERO, ZERO])
        if self.report == 'payouts':
            rows = [row for row in self._history()
                    if (account is None or row.account_id == account)
                    and (year is None or row.day.year == year)
                    and (kind == 'all' or getattr(row, 'asset_type', None) == kind)]
            rows.sort(key=lambda row: row.day, reverse=True)
            for row in rows:
                groups[(row.day.year, row.day.month)][0 if row.kind == 'Купон' else 1] += row.amount
            labels = ('Купоны', 'Дивиденды / прочие')
            incoming = sum((row.amount for row in rows), ZERO)
            self._set_table(['Дата', 'Инструмент', 'Выплата', 'Счёт', 'Сумма по источнику'])
            visible = [row for row in rows if self.selected_month is None or (row.day.year, row.day.month) == self.selected_month]
            for index, row in enumerate(visible):
                self._row([row.day.strftime('%d.%m.%Y'), row.name, row.kind, account_label(row.account), amount(row.amount)], index)
            self._payment_rows = visible
            self.detail_heading.setText('Получено по источникам')
            self.detail_amount.setText(amount(incoming) if rows else 'Нет записей')
            self.detail_note.setText(f'{len(rows)} записей · ' + (str(year) if year else 'вся история'))
            coupon = sum((row.amount for row in rows if row.kind == 'Купон'), ZERO)
            self.detail_text.setText('Купоны\n' + amount(coupon) + '\n\nДругие выплаты\n' + amount(incoming - coupon))
            self.notice.setText('Полученные записи по сохранённым источникам. Налоговая база отдельных сумм требует сверки. Прогноз и возврат номинала в этот график не включены.')
        else:
            rows = [row for row in self.flows.rows if row['valid'] and (account is None or row['account_id'] == account)
                    and (year is None or date.fromisoformat(row['day']).year == year)] if self.flows else []
            rows.sort(key=lambda row: row['day'], reverse=True)
            for row in rows:
                day = date.fromisoformat(row['day'])
                groups[(day.year, day.month)][0 if row['kind'] == 'Ввод' else 1] += row['amount']
            labels = ('Внесено', 'Выведено')
            incoming = sum((row['amount'] for row in rows if row['kind'] == 'Ввод'), ZERO)
            outgoing = sum((row['amount'] for row in rows if row['kind'] == 'Вывод'), ZERO)
            self._set_table(['Дата', 'Счёт', 'Движение', 'Сумма, ₽'])
            for row in rows:
                day = date.fromisoformat(row['day'])
                if self.selected_month is None or (day.year, day.month) == self.selected_month:
                    self._row([day.strftime('%d.%m.%Y'), account_label(row['account']), row['kind'], amount(row['amount'])], row['id'])
            complete = self.flows.total(account)['complete'] if self.flows else False
            self.detail_heading.setText('Чистый поток')
            self.detail_amount.setText(amount(incoming - outgoing) if complete else 'Нет полной оценки')
            self.detail_note.setText(str(year) if year else 'Вся сохранённая история')
            self.detail_text.setText('Всего внесено\n' + amount(incoming) + '\n\nВыведено\n' + amount(outgoing))
            self.notice.setText('Сохранённые вводы и выводы. Внутренние переводы и валюта требуют сверки. Чистый поток — движение капитала, не инвестиционная прибыль.')
        self.chart.mode = 'line'
        self._months = self._monthly_chart(self.chart, groups, labels)
        self.chart_title.setText('Выплаты по месяцам' if self.report == 'payouts' else 'Движение капитала по месяцам')
        self.basis.setText('Суммы по сохранённым записям · RUB')

    def _set_table(self, columns):
        self.table.blockSignals(True)
        self.table.clear()
        self.table.setColumnCount(len(columns))
        self.table.setHeaderLabels(columns)
        for index in range(len(columns)):
            self.table.header().setSectionResizeMode(index, QHeaderView.ResizeMode.Stretch if index == 1 else QHeaderView.ResizeMode.ResizeToContents)
        self.table.blockSignals(False)

    def _row(self, values, key):
        item = QTreeWidgetItem(self.table, values)
        item.setData(0, ROLE, key)
        item.setSizeHint(0, QSize(0, 36))
        for index, value in enumerate(values):
            item.setToolTip(index, value)
        return item

    def _select_key(self, key):
        self.table.blockSignals(True)
        for index in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(index)
            if item.data(0, ROLE) == key:
                self.table.setCurrentItem(item)
                break
        self.table.blockSignals(False)
        self.selected_key = key

    def _class_detail(self, key, metric, values):
        self.detail_heading.setText('Состав · ' + KINDS[key])
        item = values[metric]
        self.detail_amount.setText(amount(item['amount'], self.chart.unit))
        self.detail_note.setText('Известная часть' if not item['complete'] else self.tabs.tabText(self.tabs.currentIndex()))
        rows = self.model.select(key, self.account_filter.currentData(), 'current', '')
        lines = []
        for row in rows[:2]:
            value = position_metrics(row)['value'] if row.get('unit') == 'RUB' else None
            lines.append(str(row['name']) + '\n' + amount(value))
        if len(rows) > 2:
            lines.append('Ещё ' + str(len(rows) - 2) + ' · в Портфеле')
        basis = 'Текущая оценка позиций\nНе является составом результата' if self.report == 'results' else 'Текущая оценка позиций'
        self.detail_text.setText(basis + '\n\n' + '\n\n'.join(lines) if lines else 'Текущих позиций в этом составе нет.')
        self.detail_amount.setToolTip(item['note'])

    def _chart_selected(self, index):
        if self.report in ('funding', 'payouts'):
            if index < len(self._months):
                month = self._months[index]
                self.selected_month = None if self.selected_month == month else month
                self.refresh()
        else:
            kinds = list(KINDS) if self.kind_filter.currentData() == 'all' else [self.kind_filter.currentData()]
            if index < len(kinds):
                self._select_key(kinds[index])
                self._table_selected()

    def _table_selected(self):
        if self._refreshing:
            return
        item = self.table.currentItem()
        if item is None:
            return
        key = item.data(0, ROLE)
        if self.report == 'payouts' and isinstance(key, int) and key < len(self._payment_rows):
            row = self._payment_rows[key]
            self.detail_heading.setText(row.name)
            currency = getattr(row, 'currency', 'RUB')
            self.detail_amount.setText(amount(row.amount, '₽' if currency == 'RUB' else currency or ''))
            self.detail_note.setText(row.day.strftime('%d.%m.%Y') + ' · ' + account_label(row.account))
            if isinstance(row, ReceiptRow):
                self.detail_note.setText(self.detail_note.text() + ' · ' + RECEIPT_STATUSES[row.status])
                self.detail_text.setText('\n\n'.join(filter(None, (row.kind, row.source_ref, row.note))))
                self.inspector.show()
            else:
                self.detail_text.setText(row.kind + '\n\n' + (getattr(row, 'note', '') or 'Сохранённая запись') + '\n\nИсточник · ' + str(getattr(row, 'source_ref', 'Не указан')))
        elif key in KINDS:
            self.selected_key = key
            metric = self.tabs.tabData(self.tabs.currentIndex())
            values = scope_summary(self.model, key, self.account_filter.currentData())
            self._class_detail(key, metric, values)
            kinds = list(KINDS) if self.kind_filter.currentData() == 'all' else [self.kind_filter.currentData()]
            self.chart.active = kinds.index(key)
            self.chart.update()

    def set_theme(self, theme):
        self.theme = theme
        archive = is_archive(theme)
        self.screen_emblem.setPixmap(screen_mark('analytics', theme))
        self._fit_home_appearance()
        if hasattr(self, 'receipt_documents'):
            self._arrange_receipt_documents(archive)
        self.chart.theme = theme
        self.home_value_chart.theme = theme
        self.home_value_chart.update()
        for trend in self.context_trends:
            trend.theme = theme
            trend.update()
        for chart, _ in self.home_chart_info:
            chart.theme = theme
            chart.update()
        c = TOKENS[theme]
        for mark, kind in self.context_icons:
            mark.setPixmap(icon(kind, theme, c['accent']).pixmap(20, 20))
        panel = ('qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FFFBF6,stop:1 #F7F0E7)' if theme.endswith('_light')
                 else 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #304B36,stop:1 #203D2E)')
        if archive:
            panel = c['inspector']
        self.setStyleSheet(
            'QWidget#CompanionReports {background:transparent;color:' + c['text'] + ';} QLabel {background:transparent;}'
            'QWidget#CpHomeContent,QWidget#CpFilters {background:transparent;}'
            'QLabel#CpTitle {font-size:29px;font-weight:700;} QLabel#CpSubtitle {font-size:15px;color:' + c['muted'] + ';}'
            'QLabel#CpBreadcrumb,QLabel#CpBasis,QLabel#CpUpcomingAmount {font-size:13px;color:' + c['muted'] + ';}'
            'QFrame#CpSurface,QFrame#CpContextBand {background:' + panel + ';border:1px solid ' + c['border'] + ';border-radius:20px;}'
            'QFrame#CpInspector {background:' + c['secondary'] + ';border:0;border-radius:15px;}'
            'QLabel#CpSectionTitle {font-size:16px;font-weight:600;} QLabel#CpLargeAmount {font-size:26px;font-weight:700;}'
            'QLabel#CpDetailNote,QLabel#CpDetailText {font-size:13px;color:' + c['muted'] + ';}'
            'QLabel#CpContextCaption {font-size:13px;color:' + c['muted'] + ';}'
            'QLabel#CpContextIcon {background:' + c['secondary'] + ';border-radius:14px;}'
            'QFrame#CpContextDivider {background:' + c['divider'] + ';border:0;}'
            'QLabel#CpContextValue {font-size:22px;font-weight:600;} QWidget#CompanionCanvas {background:transparent;}'
            'QLabel#CpHomeAccountAmount,QLabel#CpUpcomingInstrument {font-size:13px;font-weight:600;}'
            'QLabel#CpHomeAccountAmount[financialTone="positive"] {color:' + c['positive'] + ';}'
            'QLabel#CpHomeAccountAmount[financialTone="negative"] {color:' + c['negative'] + ';}'
            'QFrame#CpPaymentRow {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 ' + c['secondary'] + ',stop:1 ' + c['inspector'] + ');border-radius:10px;}'
            'QFrame#CpPaymentDate {background:' + c['hover'] + ';border-radius:8px;}'
            'QFrame#CpPaymentRow[paymentKind="coupon"] QLabel#CpPaymentType {color:' + c['positive'] + ';}'
            'QLabel#CpPaymentDateValue {font-size:12px;font-weight:650;}'
            'QLabel#CpPaymentType {font-size:11px;font-weight:600;color:' + c['muted'] + ';}'
            'QFrame#CpMoverGroup {background:' + c['secondary'] + ';border-radius:10px;}'
            'QFrame#CpMoverGroup[direction="up"] QLabel#CpMoverAccount {color:' + c['positive'] + ';}'
            'QFrame#CpMoverGroup[direction="down"] QLabel#CpMoverAccount {color:' + c['negative'] + ';}'
            'QLabel#CpMoverAccount {font-size:13px;font-weight:700;} QLabel#CpMoverName {font-size:13px;font-weight:600;}'
            'QTreeWidget#CpReportTable {background:' + panel + ';color:' + c['text'] + ';border:1px solid ' + c['border'] + ';border-radius:0;font-size:14px;}'
            'QTreeWidget#CpReportTable::item {padding:6px 12px;border-bottom:1px solid ' + c['divider'] + ';}'
            'QTreeWidget#CpReportTable::item:selected {background:' + c['selected'] + ';color:' + c['selected_text'] + ';}'
            'QTreeWidget#CpReportTable QHeaderView::section {background:' + c['header'] + ';color:' + c['text'] + ';font-size:13px;font-weight:600;border:0;padding:9px 12px;}'
            'QLabel#CpNotice {background:' + c['secondary'] + ';border:1px solid ' + c['border'] + ';border-radius:12px;padding:12px;font-size:13px;color:' + c['muted'] + ';}'
            + (
                'QFrame#CpSurface,QFrame#CpContextBand,QFrame#CpInspector {border-radius:6px;}'
                'QFrame#CpSurface,QFrame#CpContextBand {border-top:3px solid ' + c['accent'] + ';}'
                'QFrame#CpArchiveCover {background:' + c['inspector'] + ';border:1px solid ' + c['border'] + ';border-radius:5px;}'
                'QLabel#CpArchiveBasis {background:' + c['secondary'] + ';padding:3px 8px;border-radius:5px;}'
                'QLabel#CpArchivePeriod {font-weight:700;padding:6px 9px;}'
                'QLabel#CpArchivePeriodValue {padding:3px 6px;}'
                'QWidget#CompanionReports[archiveOverview="true"] {background:' + c['workspace'] + ';'
                'border:1px solid ' + c['border'] + ';border-top:3px solid ' + c['accent'] + ';border-radius:6px;}'
                'QLabel#CpTitle,QLabel#CpSectionTitle {font-family:Georgia;}'
                'QLabel#CpTitle {font-size:31px;color:' + archive_heading(theme) + ';}'
                'QLabel#CpArchivePeriod[referencePeriod="current"] {background:' + archive_button('archive_light') +
                ';color:' + archive_label_colors('archive_light')[1] + ';}'
                'QLabel#CpArchivePeriod[referencePeriod="history"] {background:' + archive_button('archive') +
                ';color:' + archive_label_colors('archive')[1] + ';}'
                'QTreeWidget#CpReportTable QHeaderView::section {border-bottom:1px solid ' + c['border'] + ';}'
                if archive else ''
            )
        )
        self.chart.update()

    def _arrange_receipt_documents(self, archive):
        root = self.layout()
        index = root.indexOf(self.receipt_documents)
        if archive and index < 0:
            index = root.indexOf(self.main_card)
            for widget in (self.main_card, self.table):
                root.removeWidget(widget)
                self.receipt_pages.addWidget(widget)
            self.main_layout.removeWidget(self.inspector)
            self.receipt_documents_layout.addWidget(self.inspector)
            root.insertWidget(index, self.receipt_documents, 1)
        elif not archive and index >= 0:
            root.removeWidget(self.receipt_documents)
            for offset, widget in enumerate((self.main_card, self.table)):
                self.receipt_pages.removeWidget(widget)
                root.insertWidget(index + offset, widget)
            self.receipt_documents_layout.removeWidget(self.inspector)
            self.main_layout.addWidget(self.inspector, 1)
        self.receipt_documents.setVisible(archive)
        self.inspector.setMaximumWidth(325 if archive or self.width() >= 1000 else 16777215)
        if self.table.currentItem() is None:
            self._reset_receipt_inspector()

    def _reset_receipt_inspector(self):
        archive = is_archive(self.theme) and self.property('receiptWorkspace')
        self.inspector.setVisible(bool(archive))
        if archive:
            self.detail_heading.setText('Выплата')
            self.detail_amount.clear()
            self.detail_note.clear()
            self.detail_text.setText('Выберите строку в журнале.')

    def _fit_home_appearance(self):
        home = self.report == 'overview' and not self.property('reportWorkspace')
        archive = home and is_archive(self.theme)
        if home:
            self.title.setText('Главная' if archive else REPORTS['overview'][0])
        self.setProperty('archiveOverview', archive)
        self.archive_cover.setVisible(archive)
        self.archive_periods.setVisible(archive)
        self.account_breakdown_toggle.setVisible(archive)
        self.context_band.setVisible(self.report == 'overview' and
                                     (not archive or self.account_breakdown_toggle.isChecked()))
        for detail in self.home_metric_details:
            detail.setVisible(not archive or self.account_breakdown_toggle.isChecked())
        if self._home_grid_archive != archive:
            self._arrange_home_grid(archive)

    def _arrange_home_grid(self, archive):
        self._home_grid_archive = archive
        grid = self.home_grid
        payout, structure = self.home_chart_panels
        rising, falling = self.mover_panels
        widgets = (self.home_value_panel, structure, self.upcoming_panel, payout, rising, falling)
        for widget in widgets:
            grid.removeWidget(widget)
        for row in self.companion_home_rows:
            while row.count():
                row.takeAt(0)
            if row.parent() is grid:
                grid.removeItem(row)
                row.setParent(None)
        for column in range(10):
            grid.setColumnStretch(column, 1 if archive else 0)

        if archive:
            placements = ((2, 0, 6), (2, 6, 4), (0, 6, 4), (3, 0, 10), (0, 0, 6), (1, 0, 6))
            for widget, (row, column, width) in zip(widgets, placements):
                grid.addWidget(widget, row, column, 2 if widget is self.upcoming_panel else 1, width)
            return

        # Companion's rows each divide the full width independently.
        pairs = (((self.home_value_panel, 3), (structure, 2)),
                 ((self.upcoming_panel, 2), (payout, 3)),
                 ((rising, 1), (falling, 1)))
        for index, (row, pair) in enumerate(zip(self.companion_home_rows, pairs)):
            for widget, stretch in pair:
                row.addWidget(widget, stretch)
            grid.addLayout(row, index, 0, 1, 10)

    def _archive_home_figures(self, today, payouts, values=(None, None, None, None), basis=''):
        for label, value in zip(self.archive_values, values):
            label.setText(amount(value))
        self.archive_basis.setText(basis or 'Данные требуют сверки')
        self.archive_basis.setToolTip(basis)
        payouts = list(payouts)
        for index, (period, income, result) in enumerate(self.archive_period_rows):
            selected = [value for day, value in payouts if value is not None and (index or day.year == today.year)]
            period.setText('Всё время' if index else f'Текущий год {today.year}')
            income.setText('Доход от выплат · ' + amount(sum(selected, ZERO) if selected else None))
            total = self.context_values[-1].text()
            covered = self.context_coverage[-1].text().strip()
            result.setText('Общий результат · ' + (
                total if index and not covered and total not in ('—', 'Нет данных') else 'Требует сверки'))

    def fit_home_charts(self, default_height):
        archive = is_archive(self.theme)
        for chart, _ in self.home_chart_info:
            has_points = any(value is not None for _, value in chart.entries) or any(
                value is not None for _, values in chart.series for value in values)
            chart.setMinimumHeight((min(default_height, 154) if has_points else 82) if archive else default_height)
        self.home_value_chart.setMinimumHeight(
            (152 if self.home_value_chart.labels else 82) if archive else 215)
