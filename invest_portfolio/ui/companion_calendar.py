"""Companion calendar and receipt card over the existing income snapshot.

Projection, FX, principal and account mapping remain in their domain services.
The two screens own only selection, navigation and presentation.
"""
from datetime import date
from decimal import Decimal
from PyQt6.QtCore import Qt, QDate, QPointF, QRectF, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPen, QPixmap, QPainter, QPolygonF, QTextCharFormat
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QTreeWidget, QTreeWidgetItem, QHeaderView, QStackedWidget,
    QScrollArea, QFrame, QTextBrowser, QGridLayout, QBoxLayout,
)
from features.income.application_service import IncomeApplicationService
from features.income.principal import principal_rows
from features.income.snapshot_data import SnapshotRow
from features.portfolio.bank_view import MOSCOW_TIME, PAYOUTS, PRINCIPAL
from shared.instrument_search import prefix_match
from ui.dropdown import BelowComboBox
from ui.account_labels import account_label
from ui.instrument_search import InstrumentSearchEdit
from ui.companion import archive_heading, is_archive
from ui.companion_holdings import label, panel, money
from ui.horizon import TOKENS
from ui.income.calendar_preview import IncomeCalendar
from ui.income.snapshot_reports import SnapshotReportPage
from ui.company_branding import ISSUER_ROLE, IssuerAvatar, IssuerNameDelegate

ZERO = Decimal(0)
MONTHS = ('Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь')
STATUS = {'received': 'Получено', 'waiting': 'Ждёт зачисления', 'announced': 'Объявлено',
          'estimated': 'Прогноз', 'principal': 'Возврат номинала'}

# Shape and colour each identify the status independently.
STATUS_COLORS = {
    'received': ('#282829', '#F2F1EB'),
    'waiting': ('#6A417D', '#D9AEF0'),
    'announced': ('#155CC8', '#75B7FF'),
    'estimated': ('#906100', '#FFD661'),
    'principal': ('#AE2927', '#FF8C83'),
}


def status_mark(painter, rect, status, theme):
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(STATUS_COLORS[status][0 if theme.endswith('_light') else 1]))
    if status == 'received':
        painter.drawEllipse(rect)
    elif status == 'announced':
        painter.drawRect(rect)
    elif status == 'estimated':
        painter.drawPolygon(QPolygonF([QPointF(rect.center().x(), rect.top()), rect.bottomRight(), rect.bottomLeft()]))
    elif status == 'waiting':
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QColor(STATUS_COLORS[status][0 if theme.endswith('_light') else 1]))
        painter.drawEllipse(rect.adjusted(1, 1, -1, -1))
    else:
        painter.drawPolygon(QPolygonF([
            QPointF(rect.center().x(), rect.top()), QPointF(rect.right(), rect.center().y()),
            QPointF(rect.center().x(), rect.bottom()), QPointF(rect.left(), rect.center().y())
        ]))



def row_key(row):
    if row.bank_instrument is not None and row.payment_id is not None:
        return row.account_id, row.payment_id
    return SnapshotReportPage._detail_key(row)


def event_amount(row):
    unit = '₽' if row.currency == 'RUB' else row.currency or ''
    if row.amount is None and row.unit_amount is not None:
        return money(row.unit_amount, unit) + ' за шт.'
    if row.amount is None and row.status == 'announced':
        return 'Сумма не подтверждена'
    return money(row.amount, unit)


def event_total(rows):
    totals = {}
    for row in rows:
        if row.currency and row.amount is not None:
            totals[row.currency] = totals.get(row.currency, ZERO) + row.amount
    parts = [money(value, '₽' if code == 'RUB' else code) for code, value in sorted(totals.items())]
    if any(row.amount is None or not row.currency for row in rows):
        parts.append('часть сумм недоступна' if parts else 'Нет суммы')
    return ' · '.join(parts) if parts else 'Нет записей'


class CompanionMonth(IncomeCalendar):
    def paintCell(self, painter, rect, qday):
        theme = getattr(self, 'theme', 'companion_light')
        c = TOKENS[theme]
        archive = is_archive(theme)
        day = qday.toPyDate()
        inside = (day.year, day.month) == (self.yearShown(), self.monthShown())
        selected = inside and self.date_range is not None and self.date_range[0] <= day <= self.date_range[1]
        active = archive and selected and (day in self.date_range or qday == self.selectedDate())
        radius = 6 if archive else 11
        cell = QRectF(rect).adjusted(2, 2, -2, -2)
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        painter.fillRect(QRectF(rect), QColor(c['inspector']))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#842A38' if active else c['selected'] if selected else c['inspector']))
        painter.drawRoundedRect(cell, radius, radius)
        if inside and (day == self.today or self._grid.hasFocus() and qday == self.selectedDate()):
            painter.setPen(QPen(QColor(c['accent']), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(cell, radius, radius)
        color = QColor('#FFF2DF' if active else c['text'] if inside else c['muted'])
        if not inside:
            color.setAlpha(125)
        painter.setPen(color)
        font = QFont('Cambria' if archive else 'Segoe UI')
        font.setPixelSize(18)
        font.setBold(selected)
        painter.setFont(font)
        painter.drawText(cell.adjusted(0, 0, 0, -8), Qt.AlignmentFlag.AlignCenter, str(day.day))
        statuses = sorted({r.status for r in self.rows if inside and r.day == day})
        for index, status in enumerate(statuses):
            if status in STATUS_COLORS:
                x = cell.center().x() + (index - (len(statuses) - 1) / 2) * 13
                status_mark(painter, QRectF(x - 4, cell.bottom() - 10, 8, 8), status, self.theme)
        painter.restore()


class CompanionCalendar(QStackedWidget):
    instrument_requested = pyqtSignal(object)

    def __init__(self, context, model, data=None, *, branding=None):
        super().__init__()
        self.context, self.model = context, model
        self.bank_data = None
        self._use_current_date = data is None
        self.data = data if data is not None else IncomeApplicationService(context).load_snapshot()
        self.branding = branding
        self.theme = context.settings.get('monitoring_theme', 'companion_light')
        self.selected_dates = None
        self.selected_key = None
        self._year_rows = {}
        self.setObjectName('CpCalendarRoot')
        main = QWidget()
        main.setObjectName('CpCalendar')
        root = QVBoxLayout(main)
        root.setContentsMargins(0, 8, 0, 0)
        root.setSpacing(14)
        root.addWidget(label('Календарь инвестора', 'CpHoldingTitle'))
        root.addWidget(label('Полученные, объявленные и прогнозные выплаты по дням.', 'CpHoldingMuted'))
        controls = QGridLayout()
        self.filter_grid = controls
        self.account = BelowComboBox()
        self.account.addItem('Все счета', None)
        for identity, name in self.data.account_catalog:
            self.account.addItem(account_label(name), identity)
        if 'Без связи со счётом' in self.data.accounts:
            self.account.addItem('Без связи со счётом', 'unresolved')
        self.kind = BelowComboBox()
        for title, value in [('Все выплаты', None), ('Купоны', 'Купон'), ('Дивиденды', 'Дивиденд')]:
            self.kind.addItem(title, value)
        self.status = BelowComboBox()
        self.status.addItem('Все статусы', None)
        for key in ('received', 'waiting', 'announced', 'estimated'):
            self.status.addItem(STATUS[key], key)
        self.range_mode = QCheckBox('Диапазон дат')
        self.sources = QPushButton('Источники и покрытие')
        self.sources.setCheckable(True)
        self.filter_fields = (self.account, self.kind, self.status, self.range_mode, self.sources)
        for column, widget in enumerate(self.filter_fields):
            controls.addWidget(widget, 0, column)
        self.instrument_search = InstrumentSearchEdit('Начните вводить название бумаги')
        self.instrument_search.setAccessibleName('Поиск бумаги в календаре')
        self.instrument_search.textChanged.connect(self.refresh)
        controls.addWidget(self.instrument_search, 1, 0, 1, len(self.filter_fields))
        root.addLayout(controls)
        self.bank_fact = label('', 'CpHoldingMuted')
        self.bank_fact.hide()
        root.addWidget(self.bank_fact)
        body = QHBoxLayout()
        self.body_layout = body
        body.setSpacing(16)
        calendar_panel, box = panel()
        calendar_panel.setMinimumWidth(330)
        nav = QHBoxLayout()
        nav.setSpacing(6)
        self.previous = QPushButton('←')
        self.previous.setFixedWidth(36)
        self.previous.setAccessibleName('Предыдущий месяц')
        self.month = BelowComboBox()
        self.month.setMinimumWidth(130)
        for i, name in enumerate(MONTHS, 1):
            self.month.addItem(name, i)
        self.year = BelowComboBox()
        self.year.setFixedWidth(88)
        history_years = [r.day.year for r in self.data.history]
        source_years = []
        for run in self.data.statement_sources:
            for item in run.get('records', {}).get('principal', ()):
                try: source_years.append(date.fromisoformat(item['day']).year)
                except (KeyError, TypeError, ValueError): pass
        maturity_years = []
        for asset in getattr(self.data, 'assets', {}).values():
            try: maturity_years.append(date.fromisoformat(str(asset.get('maturity_date'))[:10]).year)
            except (TypeError, ValueError): pass
        self.supported_years = range(min([self.data.today.year - 1, *history_years, *source_years]), max([self.data.today.year + 3, *maturity_years, *source_years]) + 1)
        for y in self.supported_years:
            self.year.addItem(str(y), y)
        self.month.setCurrentIndex(self.data.today.month - 1)
        self.year.setCurrentIndex(self.year.findData(self.data.today.year))
        self.next = QPushButton('→')
        self.next.setFixedWidth(36)
        self.next.setAccessibleName('Следующий месяц')
        nav.addWidget(self.previous)
        nav.addWidget(self.month, 1)
        nav.addWidget(self.year)
        nav.addWidget(self.next)
        box.addLayout(nav)
        margins = box.contentsMargins()
        calendar_panel.setMinimumWidth(max(330, nav.minimumSize().width() + margins.left() + margins.right()))
        self.calendar = CompanionMonth()
        self.calendar.today = self.data.today
        self.calendar.setNavigationBarVisible(False)
        self.calendar.setMinimumHeight(315)
        self.calendar.setCurrentPage(self.data.today.year, self.data.today.month)
        box.addWidget(self.calendar, 1)
        legend = QGridLayout()
        legend.setHorizontalSpacing(8)
        legend.setVerticalSpacing(4)
        self.legend_marks = {}
        for idx, key in enumerate(STATUS):
            mark = QLabel()
            mark.setFixedSize(12, 12)
            row, col = divmod(idx, 3)
            legend.addWidget(mark, row, 2 * col)
            legend.addWidget(label(STATUS[key], 'CpHoldingMuted'), row, 2 * col + 1)
            self.legend_marks[key] = mark
        legend.setColumnStretch(6, 1)
        box.addLayout(legend)
        self.whole_month = QPushButton('Весь месяц')
        self.whole_month.clicked.connect(self.clear_dates)
        box.addWidget(self.whole_month, 0, Qt.AlignmentFlag.AlignLeft)
        body.addWidget(calendar_panel, 1)
        right = QVBoxLayout()
        day_panel, day_box = panel()
        day_box.setSpacing(7)
        self.day_title = label('Выплаты месяца', 'CpHoldingSection')
        day_header = QHBoxLayout()
        day_header.addWidget(self.day_title, 1)
        self.open_button = QPushButton('Открыть выплату ↗')
        self.open_button.setObjectName('CpPaymentLink')
        self.open_button.clicked.connect(self.open_selected)
        day_header.addWidget(self.open_button)
        day_box.addLayout(day_header)
        self.selection_total = label('', 'CpPaymentValue')
        self.selection_detail = label('')
        day_box.addWidget(self.selection_total)
        day_box.addWidget(self.selection_detail)

        self.events = QTreeWidget()
        self.events.setProperty('useOwnColumnWidths', True)
        self.events.setColumnCount(3)
        self.events.setHeaderLabels(['Выплата', 'Сумма', 'Статус'])
        self.events.setRootIsDecorated(False)
        self.events.setWordWrap(True)
        self.events.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.events.setItemDelegateForColumn(0, IssuerNameDelegate(self.events, self))
        self.events.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.events.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.events.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.events.header().setStretchLastSection(False)
        self.events.header().sectionResized.connect(lambda *_: self.events.scheduleDelayedItemsLayout())
        self.events.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.events.setMinimumHeight(155)
        day_box.addWidget(self.events, 1)
        self.empty = label('', 'CpHoldingMuted')
        day_box.addWidget(self.empty)
        right.addWidget(day_panel, 1)
        totals_panel, totals_box = panel('CpHoldingSummary')
        self.totals_heading = label('', 'CpHoldingSection')
        totals_box.addWidget(self.totals_heading)
        self.totals = {}
        totals_grid = QGridLayout()
        totals_grid.setHorizontalSpacing(12)
        totals_grid.setVerticalSpacing(5)
        totals_grid.setColumnStretch(0, 1)
        totals_box.addLayout(totals_grid)
        for index, key in enumerate((*STATUS, 'principal_forecast')):
            caption = label({'principal': 'Возврат номинала',
                             'principal_forecast': 'Возврат номинала · прогноз'}.get(key, STATUS.get(key, '')))
            value = label('—', 'CpPaymentValue')
            value.setWordWrap(False)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            totals_grid.addWidget(caption, index, 0)
            totals_grid.addWidget(value, index, 1)
            self.totals[key] = (caption, value)
        for waiting_label in self.totals['waiting']:
            waiting_label.setToolTip('Брокер зарегистрировал выплату, но ещё проводит зачисление.')
        right.addWidget(totals_panel)
        body.addLayout(right, 2)
        root.addLayout(body, 1)
        self.coverage = QTextBrowser()
        self.coverage.setPlainText(self.data.coverage_text())
        self.coverage.setMaximumHeight(150)
        self.coverage.hide()
        self.sources.toggled.connect(self.coverage.setVisible)
        root.addWidget(self.coverage)
        self.notice = label('Суммы — в RUB по представлению снимка. Налог не вычтен; возврат номинала не входит в доход. Отсутствие записи не означает отсутствие обязательства.', 'CpHoldingMuted')
        root.addWidget(self.notice)
        self.main_scroll = QScrollArea()
        self.main_scroll.setWidgetResizable(True)
        self.main_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.main_scroll.setWidget(main)
        self.addWidget(self.main_scroll)
        self.card = PaymentCard(self)
        self.addWidget(self.card)
        for field in (self.account, self.kind, self.status):
            field.currentIndexChanged.connect(self.refresh)
        self.month.currentIndexChanged.connect(self.change_month)
        self.year.currentIndexChanged.connect(self.change_month)
        self.previous.clicked.connect(lambda: self.shift_month(-1))
        self.next.clicked.connect(lambda: self.shift_month(1))
        self.range_mode.toggled.connect(self.clear_dates)
        self.calendar.clicked.connect(self.select_day)
        self.calendar.range_selected.connect(self.select_range)
        self.events.itemSelectionChanged.connect(self._selection_changed)
        self.events.itemActivated.connect(lambda *_: self.open_selected())
        self.set_theme(self.theme)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, 'main_scroll'):
            return
        self._arrange_body()
        compact = self.width() < 1480
        if compact == getattr(self, '_compact_filters', None):
            return
        self._compact_filters = compact
        for widget in self.filter_fields:
            self.filter_grid.removeWidget(widget)
        for index, widget in enumerate(self.filter_fields):
            self.filter_grid.addWidget(widget, 1 if compact and index >= 3 else 0, index - 3 if compact and index >= 3 else index, 1, 2 if compact and index == 4 else 1)

    def _arrange_body(self):
        left, right = (self.body_layout.itemAt(index) for index in range(2))
        minimum = (left.minimumSize().width() + max(410, right.minimumSize().width())
                   + self.body_layout.spacing() + self.main_scroll.verticalScrollBar().sizeHint().width())
        direction = QBoxLayout.Direction.LeftToRight if self.width() >= minimum else QBoxLayout.Direction.TopToBottom
        self.body_layout.setDirection(direction)

    def rows_for_year(self, year):
        if self.bank_data is not None:
            return self._bank_calendar_rows(year)
        if year not in self._year_rows:
            self._year_rows[year] = tuple(self.data.rows_for_year(year)) + principal_rows(self.data, year, SnapshotRow)
        return self._year_rows[year]

    def set_bank_data(self, bank):
        selection = self.account.currentData() if bank is self.bank_data else None
        changed = bank is not self.bank_data
        self.bank_data = bank
        self._year_rows.clear()
        self.account.blockSignals(True)
        self.account.clear()
        self.account.addItem('Все счета', None)
        accounts = [(a['id'], a['name']) for a in bank.accounts] if bank else self.data.account_catalog
        for identity, name in accounts:
            self.account.addItem(account_label(name), identity)
        if bank is None and 'Без связи со счётом' in self.data.accounts:
            self.account.addItem('Без связи со счётом', 'unresolved')
        self.account.setCurrentIndex(max(0, self.account.findData(selection)))
        self.account.blockSignals(False)
        if changed:
            self.selected_key = None
        if bank:
            self.notice.setText('Суммы показаны в валютах брокера. Возврат номинала учитывается отдельно от дохода.')
            years = {day.year for day, *_ in bank.events(None, PAYOUTS + PRINCIPAL)}
            chosen = self.year.currentData()
            self.supported_years = range(min([self.supported_years.start, *years]), self.supported_years.stop)
            self.year.blockSignals(True)
            self.year.clear()
            for year in self.supported_years:
                self.year.addItem(str(year), year)
            self.year.setCurrentIndex(self.year.findData(chosen))
            self.year.blockSignals(False)
        else:
            self.notice.setText('Суммы сохранённого учёта в ₽. Возврат номинала учитывается отдельно от дохода.')
            self.coverage.setPlainText(self.data.coverage_text())
        self.refresh()

    def _bank_calendar_rows(self, year):
        if year in self._year_rows:
            return self._year_rows[year]
        bank = self.bank_data
        tickers = bank.position_tickers(None)
        rows = self.data.bank_payment_timeline(bank, None, year, self.model.groups)
        for day, account, kind, currency, value, event in bank.event_records(
                None, PRINCIPAL, date(year, 1, 1)):
            if day.year != year:
                continue
            identity = event.get('instrumentUid') or event.get('figi')
            ticker = event.get('ticker') or tickers.get(event.get('instrumentUid')) or event.get('figi')
            name = bank.instrument_name(ticker, event.get('figi'), self.model.groups)
            rows.append(SnapshotRow(day, name, kind, account['name'], 'principal', value, 'Т-Банк',
                                    'Сумма операции по данным брокера.', account['id'],
                                    payment_id=event.get('id'), currency=currency, bank_instrument=identity))
        posted = {(row.account_id, row.bank_instrument, row.day, row.kind) for row in rows
                  if row.status == 'principal' and row.bank_instrument}
        rows.extend(row for row in self.data.bank_principal_outlook(bank, None, year, self.model.groups)
                    if (row.account_id, row.bank_instrument, row.day, row.kind) not in posted)
        self._year_rows[year] = tuple(rows)
        return self._year_rows[year]

    def _instrument_fields(self, row):
        info = getattr(self.bank_data, 'security_reference', {}).get(row.bank_instrument, {})
        tickers = getattr(self, '_instrument_tickers', {})
        return (info.get('name') or row.name, info.get('ticker') or tickers.get(row.bank_instrument),
                info.get('isin'), row.bank_instrument, row.name)

    def issuer(self, row):
        name, ticker, isin, *_ = self._instrument_fields(row)
        kind = row.asset_type or ('stock' if row.kind == 'Дивиденд' else 'bond')
        return {'name': name, 'ticker': ticker, 'isin': isin, 'kind': kind}

    def scoped(self, rows, query=None):
        account, kind, status = self.account.currentData(), self.kind.currentData(), self.status.currentData()
        query = self.instrument_search.text() if query is None else query
        return [r for r in rows if (account is None or r.account_id == account or account == 'unresolved' and r.account_id is None)
                and prefix_match(query, *self._instrument_fields(r))
                and (r.status == 'principal' or (kind is None or r.kind == kind) and (status is None or r.status == status))]

    def _principal_is_scheduled(self, row):
        return row.scheduled_day is not None or row.day > self.data.today

    def refresh(self, *_):
        if self._use_current_date and self.bank_data is not None:
            today = self.context.clock.now().astimezone(self.bank_data.zone).date()
            if today != self.data.today:
                self.data = IncomeApplicationService(self.context).load_snapshot()
                self.calendar.today = today
                self._year_rows.clear()
        if self.bank_data is not None:
            bank = self.bank_data
            account = self.account.currentData()
            today = self.context.clock.now().astimezone(MOSCOW_TIME).date()
            fresh, expected = bank.payout_schedule_coverage(account, today)
            note = 'Зачисления и опубликованные графики из Т-Банка.'
            if fresh < expected:
                note += f' Графики на сегодня: обновлено {fresh} из {expected}. Ранее полученные графики показаны при наличии.'
            self.coverage.setPlainText(bank.snapshot_label(account) + '\n' + note)
        year, month = self.year.currentData(), self.month.currentData()
        month_rows = [row for row in self.rows_for_year(year) if row.day.month == month]
        ticker_lookup = getattr(self.bank_data, 'position_tickers', None)
        self._instrument_tickers = ticker_lookup(self.account.currentData()) if ticker_lookup else {}
        self.instrument_search.set_choices(self._instrument_fields(row) for row in self.scoped(month_rows, query=''))
        monthly = sorted(self.scoped(month_rows), key=lambda r: (r.day, r.name, r.account, r.kind, r.source_ref))
        self.calendar.rows = monthly
        self.calendar.date_range = self.selected_dates
        self.calendar.updateCells()
        self.monthly_rows = tuple(monthly)
        self.visible_rows = tuple(r for r in monthly if self.selected_dates is None or self.selected_dates[0] <= r.day <= self.selected_dates[1])
        self.day_title.setText('Выплаты месяца' if self.selected_dates is None else self.selected_dates[0].strftime('%d.%m.%Y') + (' — ' + self.selected_dates[1].strftime('%d.%m.%Y') if self.selected_dates[1] != self.selected_dates[0] else ''))
        self._refresh_selection_total()
        self.totals_heading.setText('Итоги · ' + MONTHS[month - 1].lower() + ' ' + str(year))
        for key, (caption, value) in self.totals.items():
            if key in ('principal_forecast', 'principal'):
                rows = [r for r in monthly if r.status == 'principal' and
                        self._principal_is_scheduled(r) == (key == 'principal_forecast')]
            else:
                rows = [r for r in monthly if r.status == key]
            value.setText(event_total(rows))
            caption.setVisible(bool(rows))
            value.setVisible(bool(rows))
        self.totals_heading.setText(self.totals_heading.text() + (' · нет выплат' if not monthly else ''))
        self._arrange_body()
        self.events.blockSignals(True)
        self.events.clear()
        for row in self.visible_rows:
            status = STATUS.get(row.status, '—')
            if row.status == 'principal':
                status = 'По графику' if self._principal_is_scheduled(row) else 'Получено'
            metadata = f'{row.kind} · {account_label(row.account)} · {row.day:%d.%m.%y}'
            item = QTreeWidgetItem(self.events, [f'{row.name}\n{metadata}', event_amount(row), status])
            item.setData(0, Qt.ItemDataRole.UserRole, row)
            item.setData(0, ISSUER_ROLE, self.issuer(row))
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            schedule_note = (f'\nДата по графику Т-Банка: {row.scheduled_day:%d.%m.%Y}. '
                             'Показан ближайший будний день.' if row.scheduled_day and row.scheduled_day != row.day else '')
            item.setToolTip(0, f'{row.name}\n{metadata}{schedule_note}')
            item.setToolTip(2, row.note if row.status == 'waiting' else STATUS.get(row.status, status))
            if row_key(row) == self.selected_key:
                self.events.setCurrentItem(item)
        if self.events.currentItem() is None and self.events.topLevelItemCount():
            self.events.setCurrentItem(self.events.topLevelItem(0))
        self.events.blockSignals(False)
        self._selection_changed()
        self.empty.setVisible(not self.visible_rows)
        self.empty.setText('Нет выплат по выбранным датам и фильтрам.' if not self.visible_rows else '')
        self.refresh_bank_fact()

    def refresh_bank_fact(self):
        bank = self.bank_data
        if bank is None:
            self.bank_fact.hide()
            return
        key = self.account.currentData()
        text = bank.snapshot_label(key)
        if not bank.complete_history(key):
            text += ' · показана доступная история'
        self.bank_fact.setText(text)
        self.bank_fact.show()

    def _refresh_selection_total(self):
        selected = self.selected_dates is not None
        self.selection_total.setVisible(selected)
        self.selection_detail.setVisible(selected)
        if not selected:
            return
        buckets = {key: [] for key in STATUS}
        for row in self.visible_rows:
            if row.status in buckets:
                buckets[row.status].append(row)
        incomes = buckets['received'] + buckets['waiting'] + buckets['announced'] + buckets['estimated']
        income_statuses = [key for key in buckets if key != 'principal' and buckets[key]]
        summary = f'Выплат: {len(incomes)}'
        if len(income_statuses) == 1:
            summary += f' · {STATUS[income_statuses[0]].lower()} {event_total(incomes)}'
        elif incomes:
            summary += f' · {event_total(incomes)}'
        self.selection_total.setText(summary)
        self.selection_total.setVisible(bool(incomes))
        lines = [f'{STATUS[key]} · {event_total(items)}'
                 for key, items in buckets.items() if items and (key == 'principal' or len(income_statuses) > 1)]
        self.selection_detail.setText('\n'.join(lines))
        self.selection_detail.setVisible(bool(lines))

    def _selection_changed(self):
        item = self.events.currentItem()
        self.selected_key = row_key(item.data(0, Qt.ItemDataRole.UserRole)) if item else None
        self.open_button.setEnabled(item is not None)
        self.open_button.setVisible(item is not None)

    def clear_dates(self, *_):
        self.selected_dates = None
        self.refresh()

    def select_day(self, qday):
        day = qday.toPyDate()
        if self.range_mode.isChecked() and self.selected_dates and self.selected_dates[0] == self.selected_dates[1]:
            self.selected_dates = tuple(sorted((self.selected_dates[0], day)))
        else:
            self.selected_dates = (day, day)
        self.refresh()

    def select_range(self, start, end):
        self.selected_dates = (start, end)
        self.refresh()

    def change_month(self, *_):
        self.selected_dates = None
        self.calendar.setCurrentPage(self.year.currentData(), self.month.currentData())
        self.refresh()

    def shift_month(self, direction):
        current = date(self.year.currentData(), self.month.currentData(), 1)
        new = QDate(current.year, current.month, 1).addMonths(direction)
        index = self.year.findData(new.year())
        if index < 0:
            return
        self.year.blockSignals(True)
        self.month.blockSignals(True)
        self.year.setCurrentIndex(index)
        self.month.setCurrentIndex(new.month() - 1)
        self.year.blockSignals(False)
        self.month.blockSignals(False)
        self.change_month()

    def open_selected(self):
        item = self.events.currentItem()
        if item:
            self.card.show_row(item.data(0, Qt.ItemDataRole.UserRole))
            self.setCurrentWidget(self.card)

    def show_calendar(self):
        self.setCurrentWidget(self.main_scroll)

    def instrument(self, row):
        if row.bank_instrument and self.bank_data:
            bank = self.bank_data
            positions = (*bank.position_records(row.account_id, None), *bank.archived_positions(row.account_id, None))
            return next((position for _, position in positions
                         if row.bank_instrument in (position.get('instrumentUid'), position.get('figi'))), None)
        if row.asset_type is None or row.asset_id is None:
            return None
        account = row.account_id
        if self.bank_data:
            account = next((local for local, remote in self.bank_data.ledger_accounts.items() if remote == account), None)
        return next((r for r in self.model.select(row.asset_type, account, 'all', '') if any(str(raw['id']) == str(row.asset_id) for raw in r['raw_records'])), None)

    def next_payment(self, row):
        if row.asset_type is None or row.asset_id is None:
            return None
        for year in self.supported_years:
            if year < max(row.day.year, self.data.today.year):
                continue
            match = min((r for r in self.rows_for_year(year) if r.day > max(row.day, self.data.today) and r.asset_type == row.asset_type and str(r.asset_id) == str(row.asset_id) and r.account_id == row.account_id and r.kind == row.kind and r.status in (('principal',) if row.status == 'principal' else ('announced', 'estimated'))), key=lambda r: r.day, default=None)
            if match is not None:
                return match
        return None

    def set_theme(self, theme):
        self.theme = theme
        c = TOKENS[theme]
        self.setStyleSheet(
            'QWidget#CpCalendar,QWidget#CpPaymentCard {background:transparent;}'
            'QWidget#CpCalendarRoot QLabel {background:transparent;color:' + c['text'] + ';font-size:15px;}'
            'QWidget#CpCalendarRoot QLabel#CpHoldingTitle {font-size:29px;font-weight:700;}'
            'QWidget#CpCalendarRoot QLabel#CpHoldingSection {font-size:19px;font-weight:600;}'
            'QWidget#CpCalendarRoot QLabel#CpHoldingMuted {font-size:12px;color:' + c['muted'] + ';}'
            'QWidget#CpCalendarRoot QLabel#CpPaymentAmount {font-size:23px;font-weight:700;}'
            'QWidget#CpCalendarRoot QLabel#CpPaymentValue {font-size:15px;font-weight:600;}'
            'QWidget#CpCalendarRoot QPushButton#CpPaymentLink {background:transparent;border:1px solid transparent;'
            'color:' + c['text'] + ';font-size:14px;padding:4px 6px;text-decoration:underline;}'
            'QWidget#CpCalendarRoot QPushButton#CpPaymentLink:hover,QWidget#CpCalendarRoot QPushButton#CpPaymentLink:focus {'
            'border-color:' + c['accent'] + ';border-radius:6px;}'
            'QFrame#CpHoldingPanel {background:' + c['inspector'] + ';border:1px solid ' + c['border'] + ';border-radius:18px;}'
            'QFrame#CpHoldingSummary {background:' + c['secondary'] + ';border:1px solid ' + c['border'] + ';border-radius:18px;}'
            'QWidget#CpCalendarRoot QTreeWidget {background:transparent;border:0;color:' + c['text'] + ';font-size:15px;}'
            'QWidget#CpCalendarRoot QTreeWidget::item {padding:5px 6px;border-bottom:1px solid ' + c['divider'] + ';}'
            'QWidget#CpCalendarRoot QTreeWidget::item:selected {background:' + c['selected'] + ';color:' + c['text'] + ';}'
            'QWidget#CpCalendarRoot QHeaderView::section {background:transparent;color:' + c['text'] + ';border:0;padding:6px;font-size:14px;font-weight:600;}'
            'QWidget#CpCalendarRoot QScrollArea {background:transparent;border:0;}'
            'QWidget#CpCalendarRoot QCheckBox {background:transparent;}'
            'QWidget#CpCalendarRoot QCheckBox::indicator {width:16px;height:16px;border:1px solid ' + c['muted'] + ';border-radius:4px;background:' + c['field'] + ';}'
            'QWidget#CpCalendarRoot QCheckBox::indicator:checked {background:' + c['accent'] + ';}'
            + (
                'QFrame#CpHoldingPanel,QFrame#CpHoldingSummary {border-radius:6px;}'
                'QWidget#CpCalendarRoot QLabel#CpHoldingTitle,QWidget#CpCalendarRoot QLabel#CpHoldingSection {font-family:Georgia;}'
                'QWidget#CpCalendarRoot QLabel#CpHoldingTitle {color:' + archive_heading(theme) + ';}'
                if is_archive(theme) else ''
            )
        )
        self.calendar.theme = theme
        self.calendar.setStyleSheet('QCalendarWidget,QCalendarWidget QAbstractItemView {background:' + c['inspector'] + ';color:' + c['text'] + ';border:0;outline:0;}')
        header = QTextCharFormat()
        header.setForeground(QColor(c['muted']))
        header.setBackground(QColor(c['inspector']))
        self.calendar.setHeaderTextFormat(header)
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            self.calendar.setWeekdayTextFormat(day, header)
        for key, mark in self.legend_marks.items():
            image = QPixmap(12, 12)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            status_mark(painter, QRectF(1, 1, 10, 10), key, theme)
            painter.end()
            mark.setPixmap(image)
        self.calendar.updateCells()
        self.card.avatar.refresh_icon()
        self.card.apply_status_color()


class PaymentCard(QScrollArea):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        page = QWidget()
        page.setObjectName('CpPaymentCard')
        self.setWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 8, 0, 0)
        root.setSpacing(18)
        self.back = QPushButton('← К календарю')
        self.back.clicked.connect(owner.show_calendar)
        root.addWidget(self.back, 0, Qt.AlignmentFlag.AlignLeft)
        self.title = label('', 'CpHoldingTitle')
        self.amount = label('', 'CpPaymentAmount')
        heading = QHBoxLayout()
        self.avatar = IssuerAvatar(owner, size=40)
        heading.addWidget(self.avatar)
        heading.addWidget(self.title, 1)
        self.title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(heading)
        root.addWidget(self.amount)
        facts, box = panel()
        self.facts = {}
        for key, title in [('account', 'Счёт'), ('day', 'Дата'), ('kind', 'Вид выплаты'), ('status', 'Статус')]:
            line = QHBoxLayout()
            caption, value = label(title), label('', 'CpPaymentValue')
            line.addWidget(caption, 1)
            line.addWidget(value, 2)
            box.addLayout(line)
            self.facts[key] = value
        root.addWidget(facts)
        self.next_panel, next_box = panel('CpHoldingSummary')
        next_box.addWidget(label('Ближайшая доступная выплата', 'CpHoldingSection'))
        self.upcoming = label('', 'CpPaymentValue')
        next_box.addWidget(self.upcoming)
        root.addWidget(self.next_panel)
        self.open_instrument = QPushButton('Открыть инструмент')
        self.open_instrument.clicked.connect(lambda: owner.instrument_requested.emit(self.row))
        root.addWidget(self.open_instrument, 0, Qt.AlignmentFlag.AlignLeft)
        root.addStretch()

    def show_row(self, row):
        self.row = row
        principal = row.status == 'principal'
        self.title.setText(row.name)
        self.avatar.set_issuer(self.owner.issuer(row))
        self.amount.setText(event_amount(row))
        self.facts['account'].setText(account_label(row.account))
        day = row.day.strftime('%d.%m.%Y')
        if row.scheduled_day and row.scheduled_day != row.day:
            day += f' · по графику {row.scheduled_day:%d.%m.%Y}'
        self.facts['day'].setText(day)
        self.facts['kind'].setText(row.kind)
        self.facts['status'].setText(STATUS.get(row.status, row.status))
        if principal:
            self.facts['status'].setText('По графику' if self.owner._principal_is_scheduled(row) else 'Получено')
        next_row = self.owner.next_payment(row)
        self.next_panel.setVisible(next_row is not None)
        if next_row is not None:
            status = 'Прогноз' if next_row.status == 'principal' else STATUS[next_row.status]
            self.upcoming.setText(f'{next_row.day:%d.%m.%Y} · {event_amount(next_row)} · {status}')
        linked = self.owner.instrument(row) is not None
        self.open_instrument.setEnabled(linked)
        self.open_instrument.setToolTip('Открыть сохранённую карточку инструмента' if linked else 'Нет однозначной связи с инструментом в портфеле')
        self.back.setText('← К календарю · ' + row.day.strftime('%m.%Y'))
        self.apply_status_color()

    def apply_status_color(self):
        if hasattr(self, 'row'):
            c = TOKENS[self.owner.theme]
            self.amount.setStyleSheet('color:' + c['positive' if self.row.status == 'received' else 'text'] + ';')
