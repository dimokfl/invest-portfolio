"""Read-only dashboard summaries and independent public quote refresh."""
from datetime import datetime
from decimal import Decimal

from PyQt6.QtCore import QObject, QTimer, Qt, pyqtSignal

from features.portfolio.bank_view import EVENT_TYPES, FUNDING, MARGIN_TYPES, MOSCOW_TIME, PAYOUTS, event_asset_kind
from features.portfolio.bank_trade_reports import bank_trade_report


ZERO = Decimal(0)
QUOTE_KINDS = frozenset(('share', 'bond'))
POSITION_QUOTE_KINDS = QUOTE_KINDS | {'etf', 'futures'}
QUOTE_INTERVAL_MS = 5 * 60 * 1000
TRANSFER = {
    'OPERATION_TYPE_INP_MULTI': 'Входящий перевод', 'OPERATION_TYPE_OUT_MULTI': 'Исходящий перевод',
}
HOME_FUNDING = {
    **EVENT_TYPES,
    **TRANSFER,
    'OPERATION_TYPE_INPUT_ACQUIRING': FUNDING[0], 'OPERATION_TYPE_INPUT_SWIFT': FUNDING[0],
    'OPERATION_TYPE_OUTPUT_ACQUIRING': FUNDING[1], 'OPERATION_TYPE_OUTPUT_SWIFT': FUNDING[1],
}
OPERATING_ENTRIES = {
    **MARGIN_TYPES,
    'OPERATION_TYPE_OVERNIGHT': 'Овернайт', 'OPERATION_TYPE_OVER_INCOME': 'Овернайт',
    'OPERATION_TYPE_OVER_COM': 'Комиссия овернайта', 'OPERATION_TYPE_FUNDING': 'Фандинг',
    'OPERATION_TYPE_BROKER_FEE': 'Комиссия фьючерсов',
}


def bank_funding(bank, account, today, *, start=None):
    funding = [ZERO] * 4
    fund_categories = (*FUNDING, *TRANSFER.values())
    coverage = bank.complete_history(account)
    funding_complete = coverage
    seen = False
    for day, _, category, currency, value, _ in bank.event_records(account, fund_categories, start,
                                                                  event_types=HOME_FUNDING):
        if day > today:
            continue
        if not currency or value is None:
            funding_complete = False
        elif currency == 'RUB':
            seen = True
            funding[fund_categories.index(category)] += abs(value)
    net = funding[0] - funding[1] + funding[2] - funding[3] if seen or funding_complete else None
    return net, funding_complete, funding


def bank_totals(bank, account, today):
    funding = bank_funding(bank, account, today)
    coverage = bank.complete_history(account)
    paid_rows = [row for row in bank.events(account, PAYOUTS) if row[0] <= today]
    paid = [value for _, _, _, currency, value in paid_rows if currency == 'RUB' and value is not None]
    paid_complete = coverage and all(currency and value is not None for _, _, _, currency, value in paid_rows)
    return funding, (sum(paid, ZERO) if paid or paid_complete else None, paid_complete)


def bank_operating_result(model, bank, remote, today):
    """Return the RUB result, its completeness, and the coverage of sales by currency."""
    trades = bank_trade_report(bank, model, 'result', account=remote, kind='all', year=None,
                               slice_name='Результат операций', state='all', as_of=today)
    known = [entry.amount for entry in trades.entries if entry.unit == 'RUB' and entry.amount is not None]
    complete = bank.complete_history(remote)
    sales_known = complete and not trades.source_incomplete and all(
        entry.amount is not None and entry.unit for entry in trades.entries)
    foreign_sales = {}
    for entry in trades.entries:
        if entry.amount is not None and entry.unit and entry.unit != 'RUB':
            foreign_sales[entry.unit] = foreign_sales.get(entry.unit, ZERO) + entry.amount
    ordinary_complete = sales_known and not foreign_sales
    ordinary = sum(known, ZERO) if known or ordinary_complete else None
    cash = []
    for day, _, category, currency, value, event in bank.event_records(
            remote, tuple(OPERATING_ENTRIES.values()), event_types=OPERATING_ENTRIES):
        if day > today or category == 'Комиссия фьючерсов' and event_asset_kind(event) != 'futures':
            continue
        if not currency or value is None:
            complete = False
        elif currency == 'RUB':
            cash.append(value)
    parts = [value for value in (ordinary, sum(cash, ZERO) if cash else None)
             if value is not None]
    return (sum(parts, ZERO) if parts else None, ordinary_complete and complete,
            sales_known, foreign_sales)


def annual_values(months):
    if not months:
        return []
    latest = {row.month.year: None for row in months}
    for row in sorted(months, key=lambda entry: entry.month):
        previous = latest[row.month.year]
        if row.value is not None and (previous is None or previous.unpriced or not row.unpriced):
            latest[row.month.year] = row
    return sorted(latest.items())


class LiveQuotes(QObject):
    changed = pyqtSignal()

    def __init__(self, broker, instruments, parent):
        super().__init__(parent)
        self.broker = broker
        self.instruments = instruments
        self.timer = QTimer(self)
        self.timer.setInterval(QUOTE_INTERVAL_MS)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.refresh)
        self.values = {}
        self.marks = {}
        self.last_success = None
        self.error = ''
        self.task = None
        self.name_task = None
        self.names = {}
        self._attempted_names = set()
        self.requested = ()

    def start(self):
        if not self.timer.isActive():
            self.timer.start()
            self.refresh()

    def refresh(self):
        if self.task is not None:
            return
        instruments = tuple(sorted(self.instruments()))
        if not instruments:
            self.requested = ()
            self.values.clear()
            self.marks.clear()
            self.changed.emit()
            return
        from ui.managed_broker import BrokerTask

        self.requested = instruments
        marks = getattr(self.broker, 'read_position_marks', None)
        read = marks if callable(marks) else self.broker.read_market_changes
        self.task = BrokerTask(lambda _: read(instruments), self)
        self.task.succeeded.connect(self._received_marks if callable(marks) else self._received)
        self.task.failed.connect(self._failed)
        self.task.finished.connect(self._finished)
        self.task.start()

    def positions_changed(self):
        if tuple(sorted(self.instruments())) != self.requested:
            self.refresh()

    def _received(self, values):
        self.values = values
        self._attempted_names.clear()
        self.last_success = datetime.now(MOSCOW_TIME)
        self.error = ''

    def _received_marks(self, marks):
        today = datetime.now(MOSCOW_TIME).date()
        retained = {uid: quote for uid, quote in self.marks.items()
                    if uid in self.requested and quote[0].date() == today}
        retained.update(marks)
        self.marks = retained
        self._received({uid: ((price - previous) / previous * 100, at)
                        for uid, (at, price, previous, _) in retained.items() if previous is not None})

    def _failed(self, message):
        self.error = message

    def _finished(self):
        self.task.deleteLater()
        self.task = None
        self.changed.emit()
        self.positions_changed()

    def request_names(self, instrument_ids):
        read_names = getattr(self.broker, 'read_instrument_names', None)
        if self.name_task is not None or not callable(read_names):
            return
        instruments = tuple(uid for uid in dict.fromkeys(instrument_ids)
                            if uid not in self.names and uid not in self._attempted_names)[:30]
        if not instruments:
            return
        from ui.managed_broker import BrokerTask

        self._attempted_names.update(instruments)
        self.name_task = BrokerTask(lambda _: read_names(instruments), self)
        self.name_task.succeeded.connect(self._names_received)
        self.name_task.finished.connect(self._names_finished)
        self.name_task.start()

    def _names_received(self, names):
        self.names.update(names)

    def _names_finished(self):
        self.name_task.deleteLater()
        self.name_task = None
        self.changed.emit()
