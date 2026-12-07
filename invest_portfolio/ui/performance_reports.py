"""Portfolio attribution and index comparison in Companion's report workspace."""
from datetime import date, timedelta
from decimal import Decimal

from PyQt6.QtCore import QDate, QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import QDateEdit, QGridLayout, QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from features.company_logos import saved_base_asset
from features.portfolio.performance_reports import INDICES, benchmark, contributions, fetch_index
from ui.account_labels import account_label
from ui.companion_reports import ReportCanvas
from ui.company_branding import ISSUER_ROLE, IssuerNameDelegate
from ui.dropdown import BelowComboBox
from ui.instrument_history import money
from ui.instrument_search import InstrumentSearchEdit
from features.portfolio.instrument_history import catalogue


CONTRIBUTION_HEADERS = ('Бумага', 'Валюта', 'Сделки', 'Выплаты', 'Комиссии', 'Вар. маржа',
                        'Переоценка', 'Доступный итог', 'Покрытие')
BENCHMARK_HEADERS = ('Дата оценки', 'Счёт за период', 'Индекс за период', 'Счёт · база 100', 'Индекс · база 100')
ATTRIBUTION_NOTE = ('Подтверждённые закрытия, зачисления, вариационная маржа и привязанные комиссии '
                    'за период. Валюты раздельно. Переоценка доступна, если на начало позиции не было '
                    'и остаток к концу нулевой либо оценён брокером на выбранную дату.')
BENCHMARK_NOTE = ('Оценки Т-Банка и индекс полной доходности Мосбиржи. Для счёта — приближённая '
                  'доходность Modified Dietz с учётом дат пополнений и выводов. Обе серии нормированы '
                  'к 100 на начале сплошного участка. Пробел означает отсутствие сопоставимых данных.')


class PerformanceJob(QThread):
    finished_data = pyqtSignal(object, str)

    def __init__(self, callback, parent):
        super().__init__(parent)
        self.callback = callback

    def run(self):
        try:
            data = self.callback()
        except Exception:
            self.finished_data.emit(None, 'Данные недоступны. Проверьте покрытие истории или доступ к Мосбирже.')
        else:
            self.finished_data.emit(data, '')


class PerformancePage(QWidget):
    open_paper = pyqtSignal(object)

    def __init__(self, branding=None):
        super().__init__()
        self.branding = branding
        self.theme = 'companion_light'
        self.mode = ''
        self.bank = None
        self.groups = ()
        self.note = ''
        self.job = None
        self.rows = []
        self._instrument_tickers = {}
        self._instrument_metadata = {}
        self._index_data = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        fields = QGridLayout()
        self.account = BelowComboBox()
        self.start, self.end = (QDateEdit(calendarPopup=True, displayFormat='dd.MM.yyyy') for _ in range(2))
        self.index = BelowComboBox()
        for code, name in INDICES.items():
            self.index.addItem(name, code)
        for column, (caption, control) in enumerate((('Счёт', self.account), ('С даты', self.start),
                                                     ('По дату', self.end))):
            control.setAccessibleName(caption)
            fields.addWidget(QLabel(caption), 0, column)
            fields.addWidget(control, 1, column)
        layout.addLayout(fields)
        actions = QHBoxLayout()
        self.search = InstrumentSearchEdit('Название или тикер в результатах')
        actions.addWidget(self.search, 1)
        self.index.setAccessibleName('Индекс полной доходности')
        actions.addWidget(self.index, 1)
        self.calculate = QPushButton('Рассчитать')
        actions.addWidget(self.calculate)
        layout.addLayout(actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.chart = ReportCanvas()
        self.chart.mode = 'line'
        self.chart.unit = 'п.'
        self.chart.setMinimumHeight(200)
        layout.addWidget(self.chart)
        self.table = QTreeWidget()
        self.table.setItemDelegateForColumn(0, IssuerNameDelegate(self.table, self))
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)
        self.calculate.clicked.connect(self.refresh)
        self.search.textChanged.connect(self.render)
        self.table.itemActivated.connect(self._open)
        for field in (self.account, self.index):
            field.currentIndexChanged.connect(self._invalidate)
        for field in (self.start, self.end):
            field.dateChanged.connect(self._invalidate)

    def _invalidate(self):
        self.rows = []
        self.status.setText('Нажмите «Рассчитать», чтобы применить выбранный период и счёт.')
        self.render()

    def set_source(self, mode, bank, groups, today):
        if self.mode != mode or self.bank is not bank:
            self.mode, self.bank, self.groups = mode, bank, groups
            self.account.blockSignals(True)
            self.account.clear()
            self.account.addItem('Все счета', None)
            if bank is not None:
                for account in bank.selected(None):
                    self.account.addItem(account_label(account['name']), account['id'])
            self.account.blockSignals(False)
            self.end.setDate(QDate(today.year, today.month, today.day))
            since = today.replace(day=1) if mode == 'contribution' else today - timedelta(days=400)
            self.start.setDate(QDate(since.year, since.month, since.day))
            self._invalidate()
        self.index.setVisible(mode == 'benchmark')
        self.chart.setVisible(mode == 'benchmark')
        self.search.setVisible(mode == 'contribution')
        self.note = BENCHMARK_NOTE if mode == 'benchmark' else ATTRIBUTION_NOTE

    def refresh(self):
        if self.job is not None:
            return
        if self.bank is None:
            self.status.setText('Нужны сохранённые снимки Т-Банка.')
            return
        start, end = self.start.date().toPyDate(), self.end.date().toPyDate()
        if end < start or end > date.today():
            self.status.setText('Укажите корректный период до сегодняшней даты.')
            return
        mode, bank, groups = self.mode, self.bank, self.groups
        account, index_code = self.account.currentData(), self.index.currentData()
        def calculate():
            if mode == 'contribution':
                return contributions(bank, groups, account, start, end)
            cache_key = index_code, start, end
            levels = self._index_data.get(cache_key)
            if levels is None:
                levels = fetch_index(index_code, start, end)
                if levels:
                    self._index_data[cache_key] = levels
            return benchmark(bank, account, start, end, levels)
        self._query = (mode, account, index_code, start, end)
        self.calculate.setEnabled(False)
        self.status.setText('Загружаем данные и рассчитываем отчёт…')
        self.job = PerformanceJob(calculate, self)
        self.job.finished_data.connect(self._finish)
        self.job.finished.connect(self._clear_job)
        self.job.start()

    def _finish(self, rows, error):
        query = (self.mode, self.account.currentData(), self.index.currentData(),
                 self.start.date().toPyDate(), self.end.date().toPyDate())
        if query != self._query:
            return
        self.rows = rows or []
        if self.mode == 'contribution' and self.rows:
            papers = catalogue(self.bank, self.groups)
            self._instrument_tickers = {key: paper['ticker'] for key, paper in papers.items()}
            self._instrument_metadata = papers
        available = rows and (self.mode != 'benchmark' or any(row[3] is not None for row in rows))
        self.status.setText(error or (f'Строк: {len(rows)}' if available else 'За этот период нет сопоставимых данных.'))
        self.render()

    def _clear_job(self):
        self.job.deleteLater()
        self.job = None
        self.calculate.setEnabled(True)

    def _open(self, item, _column):
        if self.mode == 'contribution':
            self.open_paper.emit(item.data(0, Qt.ItemDataRole.UserRole))

    def set_theme(self, theme):
        self.theme = theme
        self.table.viewport().update()
        self.chart.theme = theme
        self.chart.update()

    def render(self):
        self.table.clear()
        if self.mode == 'contribution':
            from shared.instrument_search import prefix_match
            self.table.setHeaderLabels(CONTRIBUTION_HEADERS)
            self.search.set_choices((name, self._instrument_tickers.get(key)) for key, name, *_ in self.rows)
            for key, name, unit, *parts, status in self.rows:
                if prefix_match(self.search.text(), name, self._instrument_tickers.get(key)):
                    item = QTreeWidgetItem(self.table, [name, unit, *(money(value, unit, signed=True) for value in parts), status])
                    item.setData(0, Qt.ItemDataRole.UserRole, key)
                    paper = self._instrument_metadata.get(key, {})
                    kind = paper.get('kind')
                    item.setData(0, ISSUER_ROLE, {
                        'name': name, 'ticker': self._instrument_tickers.get(key),
                        'base_asset': saved_base_asset(self.bank, paper.get('instrumentUid')),
                        'kind': {'share': 'stock', 'etf': 'fund', 'futures': 'future'}.get(kind, kind),
                    })
        else:
            self.table.setHeaderLabels(BENCHMARK_HEADERS)
            labels, balance, index = [], [], []
            for day, p, i, cumulative, base in self.rows:
                values = [money(value * 100, '%', signed=True) if value is not None else '—' for value in (p, i)]
                QTreeWidgetItem(self.table, [day.strftime('%d.%m.%Y'), *values, money(cumulative, ''), money(base, '')])
                labels.append(day.strftime('%m.%y'))
                balance.append(cumulative)
                index.append(base)
            self.chart.labels = labels
            self.chart.series = [('Счёт', balance), (self.index.currentData() or 'Индекс', index)] if labels else []
            self.chart.update()
        for column in range(self.table.columnCount()):
            self.table.resizeColumnToContents(column)
