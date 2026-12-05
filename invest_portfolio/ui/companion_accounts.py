"""Account overview: allocation, capital and realized income."""
from math import cos, pi, sin

from PyQt6.QtCore import QEasingCurve, QPointF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QTabBar, QVBoxLayout, QWidget

from features.portfolio.account_summary import account_income, scope_summary
from features.portfolio.read_model import KINDS
from ui.account_labels import account_label
from ui.companion import series_colors
from ui.companion_art import icon
from ui.horizon import TOKENS
from ui.horizon_tabs import motion_allowed
from ui.portfolio_page import fmt


def cash(value):
    return 'Нет данных' if value is None else fmt(value) + ' ₽'


def signed(value, suffix):
    return ('+' if value > 0 else '−' if value < 0 else '') + fmt(abs(value)) + suffix


class Allocation(QWidget):
    """A proportional strip bends into the selected account's allocation ring."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme = 'companion_light'
        self.values = ()
        self.complete = False
        self.progress = 1.0
        self.setMinimumSize(148, 178)
        self.setAccessibleName('Структура активов по классам')
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(240)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setEasingCurve(QEasingCurve.Type.OutExpo)
        self.animation.valueChanged.connect(self._advance)

    def _advance(self, value):
        self.progress = value
        self.update()

    def set_values(self, values, complete, animate):
        self.animation.stop()
        self.values = values
        self.complete = complete
        self.progress = 1.0
        if animate and self.isVisible() and motion_allowed(self) and complete and any(values):
            self.animation.start()
        self.update()

    def paintEvent(self, event):
        palette = TOKENS[self.theme]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = max(24, min(self.width(), self.height()) / 2 - 12)
        cx, cy = self.width() / 2, self.height() / 2
        total = sum(value for value in self.values if value is not None)
        valid = self.complete and total > 0 and all(value is not None and value >= 0 for value in self.values)
        p.setPen(Qt.PenStyle.NoPen)
        if not valid:
            track = QPainterPath()
            track.setFillRule(Qt.FillRule.OddEvenFill)
            track.addEllipse(QPointF(cx, cy), radius, radius)
            track.addEllipse(QPointF(cx, cy), radius * .76, radius * .76)
            p.fillPath(track, QColor(palette['divider']))
        else:
            start = 0.0
            t = self.progress
            strip = self.width() - 20
            for value, color in zip(self.values, series_colors(self.theme)):
                end = start + float(value / total)
                if end == start:
                    continue
                step = max(3, int((end - start) * 96))
                points = []
                for inner in (False, True):
                    fractions = [start + (end - start) * i / step for i in range(step + 1)]
                    if inner:
                        fractions.reverse()
                    for fraction in fractions:
                        angle = fraction * 2 * pi - pi / 2
                        r = radius * (.76 if inner else 1)
                        x = (10 + strip * fraction) * (1 - t) + (cx + cos(angle) * r) * t
                        y = (cy + (9 if inner else -9)) * (1 - t) + (cy + sin(angle) * r) * t
                        points.append(QPointF(x, y))
                shape = QPainterPath(points[0])
                for point in points[1:]:
                    shape.lineTo(point)
                shape.closeSubpath()
                p.fillPath(shape, QColor(color))
                start = end
        if self.progress > .85:
            p.setPen(QColor(palette['text']))
            font = QFont(self.font())
            font.setPixelSize(16)
            font.setBold(True)
            p.setFont(font)
            if valid:
                text = (f'{total / 1_000_000:.2f} млн ₽' if total >= 1_000_000 else
                        f'{total / 1000:.1f} тыс. ₽' if total >= 1000 else cash(total)).replace('.', ',')
            else:
                text = 'Нет активов' if self.complete and total == 0 else 'Неполная\nоценка'
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)


class AccountOverview(QWidget):
    def __init__(self, page, panel, label):
        super().__init__()
        self.page = page
        self.theme = 'companion_light'
        self._selection = object()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(15)
        self.selector = QTabBar()
        self.selector.setDrawBase(False)
        self.selector.setExpanding(False)
        self.selector.setAccessibleName('Счёт на обзоре')
        for key, name in [(None, 'Все счета'), *((a['id'], account_label(a['name'])) for a in page.model.accounts)]:
            self.selector.setTabData(self.selector.addTab(name), key)
        self.selector.currentChanged.connect(self._choose)
        root.addWidget(self.selector)
        top = QHBoxLayout()
        top.setSpacing(15)
        allocation, body = panel()
        body.addWidget(label('Структура активов', 'CpHoldingSection'))
        chart_row = QHBoxLayout()
        self.chart = Allocation()
        chart_row.addWidget(self.chart, 2)
        legend = QVBoxLayout()
        legend.setSpacing(5)
        self.legend = []
        for name in KINDS.values():
            row = QHBoxLayout()
            mark = QLabel('●')
            mark.setFixedWidth(14)
            row.addWidget(mark)
            name_label = label(name, 'CpAccountLegendName')
            values = label('', 'CpAccountDetail')
            group = QVBoxLayout()
            group.setSpacing(1)
            group.addWidget(name_label)
            group.addWidget(values)
            row.addLayout(group, 1)
            legend.addLayout(row)
            self.legend.append((mark, values))
        chart_row.addLayout(legend, 3)
        body.addLayout(chart_row, 1)
        self.position_counts = label('', 'CpAccountLegendName')
        body.addWidget(self.position_counts)
        self.allocation_note = label('', 'CpAccountDetail')
        body.addWidget(self.allocation_note)
        top.addWidget(allocation, 3)
        flows, details = panel()
        details.addWidget(label('Последние движения', 'CpHoldingSection'))
        self.recent = []
        for _ in range(3):
            line = label('', 'CpAccountDetail')
            details.addWidget(line)
            self.recent.append(line)
        details.addStretch()
        self.activity_note = label('', 'CpAccountDetail')
        details.addWidget(self.activity_note)
        top.addWidget(flows, 2)
        root.addLayout(top)

        shelf, box = panel('CpHoldingSummary')
        metrics = QHBoxLayout()
        metrics.setSpacing(16)
        self.values = {}
        for title, entries in (
            ('Внесённый капитал', [('net', 'Внесено за вычетом выводов'), ('incoming', 'Пополнения'), ('outgoing', 'Выводы')]),
            ('Текущие активы', [('value', 'Оценка по сохранённым ценам'), ('cost', 'Куплены на'), ('change', 'Изменение оценки')]),
            ('Заработано до налога', [('result', 'Итог по счёту'), ('trade', 'Результат сделок'), ('paid', 'Купоны и дивиденды')]),
        ):
            column = QVBoxLayout()
            column.setSpacing(5)
            column.addWidget(label(title, 'CpAccountLegendName'))
            for index, (key, caption) in enumerate(entries):
                column.addWidget(label(caption, 'CpAccountDetail'))
                value = label('', 'CpHoldingValue' if index == 0 else 'CpAccountFigure')
                column.addWidget(value)
                self.values[key] = value
            column.addStretch()
            metrics.addLayout(column, 1)
        box.addLayout(metrics)
        root.addWidget(shelf)
        self.income_note = label('', 'CpAccountDetail')
        root.addWidget(self.income_note)
        root.addStretch()

    def _choose(self, index):
        self.page.account.setCurrentIndex(self.page.account.findData(self.selector.tabData(index)))

    def set_theme(self, theme):
        self.theme = theme
        self.chart.theme = theme
        for index in range(self.selector.count()):
            title = self.selector.tabText(index)
            kind = {'Облигационный': 'bond', 'Акционный': 'stock', 'ИИС': 'portfolio'}.get(title, 'accounts')
            self.selector.setTabIcon(index, icon(kind, theme))
        self.refresh(scope_summary(self.page.model, 'all', self.page.account.currentData(), self.page.cash_flows))

    def refresh(self, metrics):
        identity = self.page.account.currentData()
        animate = self._selection != identity and self.isVisible()
        self._selection = identity
        blocked = self.selector.blockSignals(True)
        for index in range(self.selector.count()):
            if self.selector.tabData(index) == identity:
                self.selector.setCurrentIndex(index)
                break
        self.selector.blockSignals(blocked)
        slices = [scope_summary(self.page.model, key, identity)['value'] for key in KINDS]
        values = [value['amount'] for value in slices]
        total = metrics['value']['amount']
        complete = (metrics['value']['complete'] and all(item['complete'] for item in slices)
                    and all(value is not None and value >= 0 for value in values)
                    and sum(value for value in values if value is not None) == total)
        self.chart.set_values(values, complete, animate)
        for (mark, detail), color, value in zip(self.legend, series_colors(self.theme), values):
            mark.setStyleSheet('color:' + color + ';')
            share = '  ·  ' + fmt(value / total * 100, 1) + '%' if complete and total else ''
            detail.setText(cash(value) + share)
        self.allocation_note.setText('По сохранённым ценам' if complete else 'По части активов нет рублёвой оценки')
        self.position_counts.setText(
            f"Действующие / архивные  ·  {metrics['positions']['amount']} / {metrics['archive']['amount']}"
        )

        ledger = self.page.cash_flows
        funds = ledger.total(identity)
        rows = [row for row in ledger.rows if row['valid'] and (identity is None or row['account_id'] == identity)]
        rows.sort(key=lambda row: (row['day'], row['id']), reverse=True)
        for widget, row in zip(self.recent, [*rows[:3], None, None, None]):
            widget.setVisible(row is not None)
            if row is not None:
                day = row['day'].split('-')
                caption = 'Пополнение' if row['kind'] == 'Ввод' else 'Вывод'
                account = ' · ' + account_label(row['account']) if identity is None else ''
                widget.setText(f'{day[2]}.{day[1]}.{day[0]}  ·  {caption}{account}\n' + signed(row['amount'] if row['kind'] == 'Ввод' else -row['amount'], ' ₽'))
        self.activity_note.setText(f'Операций в журнале: {funds["count"]}' if rows else 'В журнале нет подтверждённых движений по этому выбору')
        cash_values = {key: funds[key] if rows else None for key in ('incoming', 'outgoing', 'net')}
        for key, value in cash_values.items():
            self.values[key].setText(cash(value))
        for key in ('value', 'cost', 'trade'):
            item = metrics[key]
            self.values[key].setText(cash(item['amount']))
            self.values[key].setToolTip(item['note'])
        delta = metrics['delta']['amount']
        percent = metrics['percent']['amount']
        change = signed(delta, ' ₽') if delta is not None else 'Нет сопоставимой оценки'
        if percent is not None:
            change += ' / ' + signed(percent, '%')
        self.values['change'].setText(change)
        colors = TOKENS[self.theme]
        tone = colors['text'] if delta is None or delta == 0 else colors['positive'] if delta > 0 else colors['negative']
        self.values['change'].setStyleSheet('color:' + tone + ';')
        earnings = account_income(self.page.model, identity, metrics['trade'])
        for key in ('paid', 'result'):
            self.values[key].setText(cash(earnings[key]))
        notes = ['Купоны ' + cash(earnings['coupons']) + ' · Дивиденды ' + cash(earnings['dividends']) + '.']
        if not earnings['result_complete'] or not metrics['value']['complete'] or (rows and not funds['complete']):
            notes.append('Часть записей ещё требует сверки.')
        self.values['result'].setToolTip('Результат сделок + купоны и дивиденды, до налога. Оценка активов не включает свободные деньги.')
        self.income_note.setText(' '.join(notes))
