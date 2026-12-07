"""One-instrument report using the Companion table and chart widgets."""
from decimal import Decimal

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from features.company_logos import saved_base_asset
from features.portfolio.instrument_history import build_history, catalogue, open_change
from ui.account_labels import account_label
from ui.bank_workspace import POSITION_TYPE
from ui.companion_reports import ReportCanvas
from ui.company_branding import IssuerAvatar
from ui.dropdown import BelowComboBox
from ui.instrument_search import InstrumentPicker


HEADERS = ('Дата', 'Операция', 'Счёт', 'Кол-во', 'Цена', 'Движение денег')
COMPONENTS = ('Закрытые сделки', 'Выплаты', 'Комиссии сделок', 'Вариационная маржа')
NOTE = ('Сохранённые операции Т-Банка. Итог до налогов и переоценки открытой позиции. '
        'Возврат номинала виден в журнале. В итог входит только результат погашения с проверенной себестоимостью. '
        'Учтены комиссии с подтверждённой привязкой к бумаге, валюты показаны отдельно. Закрытые сделки рассчитаны без НКД.')


def money(value, unit, *, signed=False):
    if value is None:
        return '—'
    amount = f'{value:+,.2f}' if value and signed else f'{value:,.2f}'
    return amount.translate(str.maketrans({',': ' ', '.': ','})) + (' ₽' if unit == 'RUB' else f' {unit}' if unit else '')


class InstrumentHistoryPage(QWidget):
    def __init__(self, branding=None):
        super().__init__()
        self.branding = branding
        self.theme = 'companion_light'
        self.dataset = self.today = None
        self.choices = {}
        self.selection = None
        self.rows = []
        self.totals = {}
        self.series = {}
        self.note = NOTE
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        filters = QGridLayout()
        self.paper = InstrumentPicker()
        self.account = BelowComboBox()
        for column, (label, field) in enumerate((('Бумага', self.paper), ('Счёт', self.account))):
            field.setAccessibleName(label)
            filters.addWidget(QLabel(label), 0, column)
            filters.addWidget(field, 1, column)
        filters.setColumnStretch(0, 3)
        filters.setColumnStretch(1, 1)
        layout.addLayout(filters)
        self.title = QLabel()
        self.title.setObjectName('CpSectionTitle')
        self.title.setWordWrap(True)
        heading = QHBoxLayout()
        self.avatar = IssuerAvatar(self, size=30)
        heading.addWidget(self.avatar)
        heading.addWidget(self.title, 1)
        layout.addLayout(heading)
        self.summary = QLabel()
        self.summary.setObjectName('CpContextValue')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.details = QLabel()
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        graph_heading = QHBoxLayout()
        graph_heading.addWidget(QLabel('Накопленный результат¹'), 1)
        self.currency = BelowComboBox()
        self.currency.setAccessibleName('Валюта графика результата')
        graph_heading.addWidget(self.currency)
        layout.addLayout(graph_heading)
        self.chart = ReportCanvas()
        self.chart.mode = 'line'
        self.chart.setMinimumHeight(175)
        self.chart.setMaximumHeight(220)
        self.chart.setAccessibleName('Накопленный результат по датам операций')
        layout.addWidget(self.chart)
        self.tabs = QTabWidget()
        self.table = QTreeWidget()
        self.table.setHeaderLabels(HEADERS)
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setAccessibleName('Все операции выбранной бумаги')
        self.tabs.addTab(self.table, 'Журнал операций')
        self.cycles = QTreeWidget()
        self.cycles.setHeaderLabels(('Вход', 'Выход', 'Дней', 'Счёт', 'Результат сделок до комиссий'))
        self.cycles.setRootIsDecorated(False)
        self.cycles.setAlternatingRowColors(True)
        self.tabs.addTab(self.cycles, 'Закрытые циклы')
        layout.addWidget(self.tabs, 1)
        self.paper.combo.currentIndexChanged.connect(self.render)
        self.account.currentIndexChanged.connect(self.render)
        self.currency.currentIndexChanged.connect(self.render_chart)

    def set_source(self, dataset, groups, today):
        self.dataset, self.today = dataset, today
        self.choices = catalogue(dataset, groups) if dataset is not None else {}
        previous = self.account.currentData()
        blocked = self.account.blockSignals(True)
        self.account.clear()
        self.account.addItem('Все счета', None)
        if dataset is not None:
            for account in dataset.selected(None):
                self.account.addItem(account_label(account['name']), account['id'])
        self.account.setCurrentIndex(max(0, self.account.findData(previous)))
        self.account.blockSignals(blocked)
        self.paper.set_choices(self.choices, self.selection)
        self.render()

    def select_paper(self, key):
        self.paper.combo.setCurrentIndex(self.paper.index_for(key))

    def render(self):
        key = self.paper.combo.currentData() or self.selection
        self.selection = key if key in self.choices else None
        paper = self.choices.get(self.selection)
        self.table.clear()
        self.cycles.clear()
        cycles = []
        self.summary.clear()
        self.details.clear()
        self.rows, self.totals, self.series = [], {}, {}
        self.note = NOTE
        self.title.setText('Выберите бумагу из списка' if self.choices else 'Нет сохранённого списка бумаг Т-Банка')
        self.avatar.set_issuer({
            'name': paper['name'], 'ticker': paper['ticker'],
            'base_asset': saved_base_asset(self.dataset, paper.get('instrumentUid')),
            'kind': {'share': 'stock', 'etf': 'fund', 'futures': 'future'}.get(paper['kind'], paper['kind']),
        } if paper else None)
        if paper:
            self.title.setText(f"{paper['name']} · {POSITION_TYPE[paper['kind']]}")
            self.rows, self.totals, self.series, notes = build_history(
                self.dataset, paper, self.account.currentData(), self.today, cycles=cycles)
            if notes:
                self.note += ' ' + ' '.join(notes)
            descriptions, headlines = [], []
            for unit, metrics in sorted(self.totals.items()):
                headlines.append(money(sum(metrics.values(), Decimal(0)), unit, signed=True))
                descriptions.extend(f'{label} {money(metrics[label], unit, signed=True)}'
                                    for label in COMPONENTS if label in metrics)
            label = 'Частичный итог до налога¹' if notes else 'Итог до налога¹'
            self.summary.setText(label + ' · ' + (' | '.join(headlines) or 'Нет подтверждённой суммы'))
            counts = [sum(row[1] == kind for row in self.rows) for kind in ('Покупка', 'Продажа', 'Купон', 'Дивиденд')]
            descriptions.append('Покупки: {} · продажи: {} · купоны: {} · дивиденды: {}'.format(*counts))
            mark, mark_missing = open_change(self.dataset, paper, self.account.currentData())
            if mark:
                descriptions.append('Переоценка открытой позиции' + (' (частично)' if mark_missing else '') + ' · '
                                    + ' | '.join(money(value, unit, signed=True) for unit, value in sorted(mark.items())))
            elif mark_missing:
                descriptions.append('Переоценка открытой позиции · нет сопоставимых цен')
            if not self.rows:
                descriptions.append('Нет сохранённых операций в выбранном срезе.')
            self.details.setText('  ·  '.join(descriptions))
            for day, kind, account, count, price_unit, price, unit, value in self.rows:
                item = QTreeWidgetItem(self.table, [day.strftime('%d.%m.%Y'), kind, account_label(account),
                                                   str(count) if count is not None else '—',
                                                   money(price, price_unit), money(value, unit, signed=True)])
                for column in range(3, 6):
                    item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for column in range(6):
                self.table.resizeColumnToContents(column)
            for first, last, days, account, unit, value in sorted(cycles, key=lambda row: row[1]):
                QTreeWidgetItem(self.cycles, [first.strftime('%d.%m.%Y'), last.strftime('%d.%m.%Y'),
                                             str(days), account_label(account), money(value, unit, signed=True)])
            if not cycles:
                QTreeWidgetItem(self.cycles, ['Нет закрытых циклов по сохранённым операциям'])
            for column in range(5):
                self.cycles.resizeColumnToContents(column)
        previous = self.currency.currentText()
        blocked = self.currency.blockSignals(True)
        self.currency.clear()
        self.currency.addItems(sorted(self.series, key=lambda unit: (unit != 'RUB', unit)))
        if self.currency.findText(previous) >= 0:
            self.currency.setCurrentText(previous)
        self.currency.blockSignals(blocked)
        self.currency.setEnabled(self.currency.count() > 1)
        self.render_chart()

    def render_chart(self):
        unit = self.currency.currentText()
        values = sorted(self.series.get(unit, {}).items())
        total = Decimal(0)
        cumulative = []
        for _, change in values:
            total += change
            cumulative.append(total)
        self.chart.labels = [day.strftime('%d.%m.%y') for day, _ in values]
        self.chart.series = [('', cumulative)] if values else []
        self.chart.unit = '₽' if unit == 'RUB' else unit
        self.chart.hover = self.chart.active = -1
        self.chart.update()

    def set_theme(self, theme):
        self.theme = theme
        self.avatar.refresh_icon()
        self.chart.theme = theme
        self.chart.update()
