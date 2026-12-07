"""Companion dashboard, portfolio and reports for the bank source."""
from datetime import date, datetime
from decimal import Decimal

from ui.dropdown import BelowComboBox
from ui.instrument_search import InstrumentSearchEdit
from PyQt6.QtCore import QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QBoxLayout, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
    QTabBar, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from features.portfolio.bank_view import (BankDataset, CLASSES, COMPARABLE_INSTRUMENTS, EVENT_TYPES, FUNDING, LEDGER_KINDS,
                                         MARGIN_TYPES, PAYOUTS, ZERO, bank_money, position_valuation, quantity)
from features.portfolio.position_market import live_mark
from features.portfolio.instrument_terms import next_coupon_details, parse_day
from features.portfolio.report_catalog import CASH_CLASS
from shared.instrument_search import prefix_match
from ui.account_labels import account_label
from ui.company_branding import circular_icon, initials
from ui.companion_accounts import signed
from ui.companion import archive_button, archive_heading, archive_label_colors, is_archive, series_colors
from ui.companion_art import icon, mascot, screen_mark
from ui.companion_home import bank_funding
from ui.companion_reports import CompanionReports, ReportCanvas, amount, text_label
from ui.horizon import TOKENS
from ui.horizon_tabs import HorizonTabs
from ui.portfolio_page import meta
from ui.position_details import full_type
from ui.responsive_tables import ReportHeader, ReportTableItem, center_report_row, center_report_table

ASSET_KINDS = {bank: ledger for ledger, bank in LEDGER_KINDS.items()}
ASSET_FIELDS = {
    'bond': (('maturity_date', 'Погашение'), ('rating', 'Рейтинг'),
             ('coupon_rub', 'Ближайший купон'), ('coupon_percent', 'Ставка купона, %')),
    'futures': (('expiry_date', 'Экспирация'), ('direction', 'Позиция')),
    'option': (('option_type', 'Тип опциона'), ('strike', 'Страйк'), ('expiry_date', 'Экспирация'),
               ('direction', 'Позиция')),
}
TRADES = {'OPERATION_TYPE_BUY': 'Покупка', 'OPERATION_TYPE_BUY_CARD': 'Покупка',
          'OPERATION_TYPE_BUY_MARGIN': 'Покупка', 'OPERATION_TYPE_SELL_MARGIN': 'Продажа',
          'OPERATION_TYPE_SELL': 'Продажа', 'OPERATION_TYPE_SELL_CARD': 'Продажа',
          'OPERATION_TYPE_FUTURE_EXPIRATION': 'Экспирация', 'OPERATION_TYPE_OPTION_EXPIRATION': 'Экспирация'}
DIVIDENDS_AND_COUPONS = {key: label for key, label in EVENT_TYPES.items() if label in PAYOUTS}
SORT_VALUES = ReportTableItem.SORT_VALUES
PURCHASE_PERCENT_COLUMN = 13
POSITION_TYPE = {'bond': 'Облигация', 'share': 'Акция', 'futures': 'Фьючерс',
                 'option': 'Опцион', 'etf': 'Фонд', 'currency': 'Валюта'}


def money_text(raw):
    currency, value = bank_money(raw)
    return amount(value, '₽' if currency == 'RUB' else currency or '₽')


def money_unit(raw):
    currency, _ = bank_money(raw)
    return '₽' if currency == 'RUB' else currency or '₽'


def change_text(change, percent, unit):
    if change is None:
        return '—'
    return f'{signed(change, " " + unit)} / {signed(percent, "%")}'


class ArchiveAllocation(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(47)
        self.values = ()
        self.theme = 'archive_light'

    def set_values(self, values, theme):
        self.values = tuple(values)
        self.theme = theme
        self.setToolTip('\n'.join(f'{name} · {amount(value)}' for name, value in values))
        self.setAccessibleName('Оценённые ценные бумаги · ' + self.toolTip().replace('\n', ' · '))
        self.update()

    def paintEvent(self, event):
        total = sum((value for _, value in self.values), ZERO)
        if not total:
            return
        canvas = QPainter(self)
        palette = TOKENS[self.theme]
        canvas.setPen(QColor(palette['text']))
        canvas.drawText(1, 13, 'Состав оценённых ценных бумаг')
        tones = series_colors(self.theme)
        left = 0.0
        for index, (name, value) in enumerate(self.values):
            width = self.width() * float(value / total)
            rect = QRectF(left, 18, width, 28)
            tint = QColor(tones[index % len(tones)])
            canvas.fillRect(rect, tint)
            ink = QColor('#FFF8ED' if tint.lightnessF() < .50 else '#261B17')
            canvas.setPen(ink)
            text = f'{name} · {amount(value)}'
            text_width = canvas.fontMetrics().horizontalAdvance(text)
            if text_width + 12 <= width:
                canvas.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
            left += width


class BankWorkspace(QWidget):
    TITLES = {'overview': 'Инвестиции · Главная', 'portfolio': 'Портфель', 'analytics': 'Отчёты', 'accounts': 'Счета'}
    connections_requested = pyqtSignal()

    def __init__(self, broker, zone, today, *, dataset=None, embedded=False, branding=None, instruments=()):
        super().__init__()
        self.dataset = dataset if dataset is not None else BankDataset(broker, zone)
        self.embedded = embedded
        self.today = today
        self.screen = 'overview'
        self.account_coverage = ''
        self.charts = []
        self.live_prices = {}
        self.theme = 'companion_light'
        self.branding = branding
        self.instrument_info = self._instrument_info(instruments)
        self.logo_timer = QTimer(self, singleShot=True, interval=80)
        self.logo_timer.timeout.connect(self.refresh_position_logos)
        if branding is not None:
            branding.changed.connect(self._logos_available)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 12, 18, 12)
        root.setSpacing(7)
        heading = QHBoxLayout()
        self.emblem = QLabel()
        self.emblem.setPixmap(mascot().scaled(46, 46, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))
        heading.addWidget(self.emblem)
        self.title = text_label('', 'ScreenTitle')
        self.title.setWordWrap(False)
        heading.addWidget(self.title, 1)
        root.addLayout(heading)
        self.title.setVisible(not embedded)
        self.account_tabs = QTabBar()
        self.account_tabs.setDrawBase(False)
        for title in ('Обзор счетов', 'Позиции счёта', 'Пополнения и выводы'):
            self.account_tabs.addTab(title)
        self.account_tabs.currentChanged.connect(self.render)
        root.addWidget(self.account_tabs)
        self.asset_tabs = HorizonTabs()
        self.asset_tabs.setAccessibleName('Классы активов портфеля')
        self.asset_tabs.setExpanding(False)
        self.asset_tabs.setDrawBase(False)
        self.asset_tabs.setIconSize(QSize(21, 21))
        self.asset_choices = ((None, 'Все активы', 'portfolio'), ('bond', 'Облигации', 'bond'),
                              ('share', 'Акции', 'stock'), ('futures', 'Фьючерсы', 'future'),
                              ('option', 'Опционы', 'option'), ('etf', 'Фонды', 'fund'))
        for _, name, glyph in self.asset_choices:
            self.asset_tabs.addTab(icon(glyph, self.theme), name)
        self.asset_tabs.currentChanged.connect(self._show_asset_register)
        root.addWidget(self.asset_tabs)
        controls = QHBoxLayout()
        self.account = BelowComboBox()
        self.account.setAccessibleName('Счёт Т-Банка')
        self.account.currentIndexChanged.connect(self.render)
        self.period = BelowComboBox()
        self.period.setAccessibleName('Период банковских операций')
        self.period.addItem('Последние 12 месяцев', 'recent')
        self.period.addItem('С начала года', 'year')
        self.period.addItem('Вся история', 'all')
        if not embedded:
            self.period.setCurrentIndex(self.period.findData('all'))
        self.period.currentIndexChanged.connect(self.render)
        self.density = BelowComboBox()
        self.density.setAccessibleName('Режим реестра')
        self.density.addItem('Краткий реестр', False)
        self.density.addItem('Подробный реестр', True)
        self.density.setCurrentIndex(1)
        self.density.currentIndexChanged.connect(self.render)
        self.position_state = BelowComboBox()
        self.position_state.setAccessibleName('Состояние позиций')
        for caption, state in (('Текущие', 'current'), ('Архивные', 'archive'), ('Все позиции', 'all')):
            self.position_state.addItem(caption, state)
        self.position_state.currentIndexChanged.connect(self.render)
        self.search = InstrumentSearchEdit('Начните вводить название, тикер или ISIN')
        self.search.setMinimumWidth(0)
        self.search.textChanged.connect(self.render)
        self.report = BelowComboBox()
        self.report.setAccessibleName('Банковский отчёт')
        for title, key in (('Состав портфеля', 'structure'), ('Купоны и дивиденды', 'payouts'),
                           ('Стоимость портфеля по месяцам', 'monthly'),
                           ('Концентрация по бумагам', 'concentration'),
                           ('Вариационная маржа', 'margin'),
                           ('Пополнения и выводы', 'funding'), ('Остатки по счетам', 'cash')):
            self.report.addItem(title, key)
        self.report.currentIndexChanged.connect(self.render)
        for widget in (self.account, self.period, self.position_state, self.density, self.report):
            controls.addWidget(widget)
        controls.addWidget(self.search, 1)
        root.addLayout(controls)
        self.source = text_label('', 'Muted')
        root.addWidget(self.source)

        self.metrics = QFrame()
        self.metrics.setObjectName('PortfolioShelf')
        metric_layout = QHBoxLayout(self.metrics)
        metric_layout.setContentsMargins(16, 12, 16, 12)
        self.values = []
        for caption in ('Стоимость портфеля', 'Купоны и дивиденды', 'Пополнения', 'Выводы'):
            cell = QVBoxLayout()
            cell.addWidget(text_label(caption, 'ShelfCaption'))
            value = text_label('', 'ShelfValue')
            cell.addWidget(value)
            metric_layout.addLayout(cell, 1)
            self.values.append(value)
        root.addWidget(self.metrics)

        overview = QWidget()
        top = QVBoxLayout(overview)
        top.setContentsMargins(0, 0, 0, 0)
        charts = QHBoxLayout()
        for title, mode, weight in (('Купоны и дивиденды', 'line', 3), ('Состав портфеля', 'ring', 2)):
            frame, chart = self.chart_card(title, mode)
            charts.addWidget(frame, weight)
        top.addLayout(charts)
        frame, chart = self.chart_card('Пополнения и выводы', 'line')
        top.addWidget(frame)

        self.positions = self.table()
        self.positions.currentItemChanged.connect(self.show_position)
        position_page = QWidget()
        position_root = QVBoxLayout(position_page)
        position_root.setContentsMargins(0, 0, 0, 0)
        position_root.setSpacing(7)
        position_layout = QHBoxLayout()
        position_root.addLayout(position_layout, 1)
        self.positions.setObjectName('CpBankPositions')
        self.positions.header().setSortIndicator(10, Qt.SortOrder.AscendingOrder)
        self.positions.setIconSize(QSize(26, 26))
        self.positions.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.positions.setTextElideMode(Qt.TextElideMode.ElideRight)
        register = QFrame()
        register.setObjectName('CpBankRegister')
        register_layout = QVBoxLayout(register)
        register_layout.setContentsMargins(7, 7, 7, 7)
        self.cash_pins = QFrame()
        self.cash_pins.setObjectName('CpCashPins')
        self.cash_pins_layout = QGridLayout(self.cash_pins)
        self.cash_pins_layout.setContentsMargins(10, 6, 10, 6)
        self.cash_pins_layout.setHorizontalSpacing(16)
        self.cash_pins_layout.setVerticalSpacing(4)
        register_layout.addWidget(self.cash_pins)
        register_layout.addWidget(self.positions)
        position_layout.addWidget(register, 1)
        self.position_detail = QFrame()
        self.position_detail.setObjectName('CpBankDossier')
        self.position_detail.setFixedWidth(420)
        detail_layout = QVBoxLayout(self.position_detail)
        detail_layout.setContentsMargins(15, 13, 15, 13)
        detail_layout.setSpacing(6)
        self.position_title = text_label('Позиция', 'CpConnectionTitle')
        heading = QHBoxLayout()
        heading.setSpacing(10)
        self.position_logo = QLabel()
        self.position_logo.setFixedSize(64, 64)
        self.position_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(self.position_logo, 0, Qt.AlignmentFlag.AlignTop)
        heading.addWidget(self.position_title, 1)
        detail_layout.addLayout(heading)
        self.position_label = text_label('', 'Muted')
        self.position_values = text_label('', 'CpBankPositionValues')
        self.position_daily = text_label('', 'CpBankDelta')
        self.position_purchase_change = text_label('', 'CpBankDelta')
        for widget in (self.position_title, self.position_label, self.position_values,
                       self.position_daily, self.position_purchase_change):
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setWordWrap(True)
            widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            if widget is not self.position_title:
                detail_layout.addWidget(widget)
        self.position_tabs = QTabWidget()
        self.position_tabs.setDocumentMode(True)
        self.position_tabs.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.position_tabs.setMinimumHeight(72)
        self.position_tabs.tabBar().setObjectName('CpBankPositionTabs')
        self.position_tabs.tabBar().setDrawBase(False)
        self.trades = self.table(70)
        self.receipts = self.table(70)
        self.receipt_page = QWidget()
        receipt_box = QVBoxLayout(self.receipt_page)
        receipt_box.setContentsMargins(0, 4, 0, 0)
        receipt_box.setSpacing(3)
        self.receipt_total = text_label('', 'CpBankDelta')
        self.receipt_total.setWordWrap(True)
        receipt_box.addWidget(self.receipt_total)
        receipt_box.addWidget(self.receipts, 1)
        self.position_tabs.addTab(self.trades, 'Сделки')
        self.position_tabs.addTab(self.receipt_page, 'Выплаты')
        detail_layout.addWidget(self.position_tabs, 1)
        position_layout.addWidget(self.position_detail)
        shelf = QFrame()
        shelf.setObjectName('CpBankSummary')
        shelf_grid = QGridLayout(shelf)
        shelf_grid.setContentsMargins(14, 6, 14, 5)
        shelf_grid.setHorizontalSpacing(12)
        shelf_grid.setVerticalSpacing(1)
        self.shelf_title = text_label('', 'CpBankSummaryTitle')
        self.shelf_title.setWordWrap(False)
        shelf_grid.addWidget(self.shelf_title, 0, 0, 1, 3)
        self.shelf_values = []
        self.shelf_captions = []
        for index, caption in enumerate(('Стоимость портфеля', 'Стоимость покупки', 'Текущая оценка тех же позиций',
                                         'Купоны и дивиденды с начала года', 'Пополнено с начала года', 'Выведено с начала года')):
            row, column = divmod(index, 3)
            caption_label = text_label(caption, 'CpBankCaption')
            caption_label.setWordWrap(False)
            self.shelf_captions.append(caption_label)
            shelf_grid.addWidget(caption_label, 1 + row * 3, column)
            value = text_label('', 'CpBankFigure')
            value.setWordWrap(False)
            shelf_grid.addWidget(value, 2 + row * 3, column)
            shelf_grid.setColumnStretch(column, 1)
            self.shelf_values.append(value)
        self.comparison_coverage = text_label('', 'CpBankCaption')
        self.comparison_coverage.setWordWrap(False)
        shelf_grid.addWidget(self.comparison_coverage, 3, 1)
        self.comparison_delta = text_label('', 'CpBankDelta')
        self.comparison_delta.setWordWrap(False)
        shelf_grid.addWidget(self.comparison_delta, 3, 2)
        self.net_funding = text_label('', 'CpBankCaption')
        self.net_funding.setWordWrap(False)
        shelf_grid.addWidget(self.net_funding, 3, 0)
        position_root.insertWidget(0, shelf)
        self.archive_allocation = ArchiveAllocation()
        self.archive_allocation.hide()
        position_root.insertWidget(1, self.archive_allocation)
        details = QWidget()
        layout = QVBoxLayout(details)
        layout.setContentsMargins(0, 0, 0, 0)
        self.report_frame, self.report_chart = self.chart_card('', 'ring')
        self.report_chart.setMinimumHeight(200)
        self.monthly_value = text_label('', 'CpBankFigure')
        self.monthly_caption = text_label('', 'CpBankCaption')
        self.monthly_caption.setWordWrap(True)
        monthly_summary = QVBoxLayout()
        monthly_summary.setSpacing(1)
        monthly_summary.addWidget(self.monthly_caption)
        monthly_summary.addWidget(self.monthly_value)
        monthly_header = QHBoxLayout()
        monthly_header.addLayout(monthly_summary, 1)
        self.monthly_details = QPushButton('Что не оценено')
        self.monthly_details.clicked.connect(self.show_month_details)
        self.monthly_details.hide()
        monthly_header.addWidget(self.monthly_details)
        self.report_frame.layout().insertLayout(0, monthly_header)
        self.monthly_value.hide()
        self.monthly_caption.hide()
        layout.addWidget(self.report_frame)
        self.funding_frame, self.funding_chart = self.chart_card('Пополнения и выводы', 'bars')
        self.funding_chart.setMinimumHeight(172)
        self.funding_chart.bar_totals = False
        layout.addWidget(self.funding_frame)
        self.funding_frame.hide()
        self.report_table = self.table(120)
        layout.addWidget(self.report_table)
        self.report_months = []
        self.report_chart.selected.connect(self.select_report_month)
        self.funding_chart.selected.connect(self.select_report_month)
        self.report_table.currentItemChanged.connect(self.report_month_changed)
        accounts = QWidget()
        account_layout = QVBoxLayout(accounts)
        self.account_layout = account_layout
        account_layout.setContentsMargins(0, 0, 0, 0)
        self.account_top = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        summary_frame = QFrame()
        summary_frame.setObjectName('PortfolioShelf')
        self.account_summary = summary_frame
        summary = QGridLayout(summary_frame)
        summary.setContentsMargins(14, 10, 14, 10)
        summary.addWidget(text_label('Состояние счёта', 'CpConnectionTitle'), 0, 0, 1, 3)
        self.account_period = text_label('', 'CpBankCaption')
        self.account_period.setWordWrap(True)
        self.account_period.setToolTip('Чистые пополнения = входящие денежные операции минус исходящие, включая переводы. Учтены операции в рублях.')
        summary.addWidget(self.account_period, 1, 0, 1, 3)
        self.account_figures = []
        for index, title in enumerate(('Стоимость портфеля', 'Стоимость покупки¹', 'Текущая оценка¹',
                                       'Внесено', 'Выведено', 'Чистые пополнения',
                                       'Купоны', 'Дивиденды', 'Вариационная маржа')):
            row, column = divmod(index, 3)
            summary.addWidget(text_label(title, 'CpBankCaption'), 2 + row * 2, column)
            figure = text_label('', 'CpBankFigure')
            summary.addWidget(figure, 3 + row * 2, column)
            summary.setColumnStretch(column, 1)
            self.account_figures.append(figure)
        self.account_comparison = text_label('', 'CpBankDelta')
        self.account_comparison.setWordWrap(True)
        summary.addWidget(self.account_comparison, 8, 0, 1, 3)
        self.account_top.addWidget(summary_frame, 3)
        self.allocation_view = BelowComboBox()
        self.allocation_view.setAccessibleName('Представление структуры портфеля')
        self.allocation_view.addItem('Гистограмма', 'allocation-bars')
        self.allocation_view.addItem('Кольцо', 'ring')
        allocation, self.account_allocation = self.chart_card(
            'Структура портфеля по классам активов', 'allocation-bars', control=self.allocation_view)
        self.account_chart_card = allocation
        self.account_allocation.allocation_legend = True
        self.account_allocation.asset_allocation = True
        self.account_allocation.setMinimumHeight(194)
        self.allocation_hint = text_label('', 'CpBankCaption')
        self.allocation_hint.setWordWrap(True)
        self.allocation_hint.hide()
        allocation.layout().addWidget(self.allocation_hint)
        self.allocation_view.currentIndexChanged.connect(self.update_allocation_view)
        allocation.setToolTip('Оценки по последним снимкам Т-Банка. Фьючерсная экспозиция может быть отрицательной.')
        self.account_top.addWidget(allocation, 2)
        account_layout.addLayout(self.account_top)
        self.account_list_caption = text_label('Оценка портфеля по счетам', 'CpConnectionTitle')
        self.account_list = QFrame()
        self.account_list.setObjectName('CpBankRegister')
        account_list = QVBoxLayout(self.account_list)
        account_list.addWidget(self.account_list_caption)
        self.account_totals = self.table(105)
        self.account_totals.setMaximumHeight(155)
        account_list.addWidget(self.account_totals)
        account_layout.addWidget(self.account_list)
        self.account_actions = QFrame()
        self.account_actions.setObjectName('CpBankDossier')
        actions = QVBoxLayout(self.account_actions)
        self.account_action_title = text_label('Счёт', 'CpConnectionTitle')
        actions.addWidget(self.account_action_title)
        self.account_action_buttons = []
        for label, index in (('Позиции счёта →', 1), ('Операции счёта →', 2)):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, tab=index: self._open_selected_account(tab))
            actions.addWidget(button)
            self.account_action_buttons.append(button)
        sources = QPushButton('Источники данных →')
        sources.clicked.connect(lambda _checked=False: self.connections_requested.emit())
        actions.addWidget(sources)
        actions.addStretch(1)
        self.account_actions.hide()
        self.account_totals.currentItemChanged.connect(self._update_account_actions)
        account_layout.addWidget(text_label('Деньги, блокировки и обеспечение', 'CpConnectionTitle'))
        self.account_cash = self.table(130)
        account_layout.addWidget(self.account_cash, 1)
        self.pages = (overview, position_page, details, accounts)
        for page in self.pages:
            root.addWidget(page, 1)
        self.reload_accounts()
        self.render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_detail.setFixedWidth(max(306, min(420, self.width() // 3)))
        direction = (QBoxLayout.Direction.TopToBottom if self.width() < 1020
                     else QBoxLayout.Direction.LeftToRight)
        if self.account_top.direction() != direction:
            self.account_top.setDirection(direction)

    def chart_card(self, title, mode, *, control=None):
        frame = QFrame()
        frame.setObjectName('PortfolioShelf')
        layout = QVBoxLayout(frame)
        if title:
            heading = text_label(title, 'CpConnectionTitle')
            if control is None:
                layout.addWidget(heading)
            else:
                heading.setWordWrap(True)
                header = QHBoxLayout()
                header.addWidget(heading, 1)
                header.addWidget(control)
                layout.addLayout(header)
        chart = ReportCanvas()
        chart.dashboard = bool(title)
        chart.mode = mode
        chart.setMinimumHeight(235)
        chart.setAccessibleName(title or 'График банковского отчёта')
        self.charts.append(chart)
        layout.addWidget(chart)
        return frame, chart

    @staticmethod
    def table(height=150):
        table = QTreeWidget()
        table.setHeader(ReportHeader(table))
        table.setObjectName('BankTable')
        table.setMinimumHeight(height)
        table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        table.setRootIsDecorated(False)
        table.setUniformRowHeights(True)
        table.setAlternatingRowColors(True)
        return table

    @staticmethod
    def fill(table, columns, rows, details=None, sort_values=None):
        report_table = table.objectName() == 'BankTable'
        header = table.header()
        if report_table:
            same_columns = tuple(table.headerItem().text(i) for i in range(table.columnCount())) == tuple(columns)
            sort_column = header.sortIndicatorSection() if same_columns else 0
            sort_order = header.sortIndicatorOrder() if same_columns else Qt.SortOrder.AscendingOrder
            table.setSortingEnabled(False)
        table.setUpdatesEnabled(False)
        try:
            table.clear()
            table.setHeaderLabels(columns)
            table.setColumnCount(len(columns))
            for row_number, row in enumerate(rows):
                item = ReportTableItem(list(row)) if sort_values is not None else QTreeWidgetItem(list(row))
                if details is not None:
                    item.setData(0, Qt.ItemDataRole.UserRole, details[row_number])
                if sort_values is not None:
                    item.setData(0, SORT_VALUES, sort_values[row_number])
                for index, value in enumerate(row):
                    item.setToolTip(index, value)
                if report_table:
                    center_report_row(item)
                table.addTopLevelItem(item)
            header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            header.setMinimumSectionSize(44)
            if report_table:
                center_report_table(table)
                if sort_values is not None:
                    header.setSortIndicator(max(0, sort_column), sort_order)
                    table.setSortingEnabled(True)
        finally:
            table.setUpdatesEnabled(True)

    def reload_accounts(self):
        old = self.account.currentData()
        self.account.blockSignals(True)
        self.account.clear()
        self.account.addItem('Все счета', None)
        for row in self.dataset.accounts:
            self.account.addItem(account_label(row['name']), row['id'])
        self.account.setCurrentIndex(max(0, self.account.findData(old)))
        self.account.blockSignals(False)

    def reload(self):
        self.dataset.reload()
        self.reload_accounts()
        self.render()

    def show_screen(self, screen):
        self.screen = screen
        self.render()

    def set_theme(self, theme):
        self.theme = theme
        archive = is_archive(theme)
        if archive:
            self.emblem.setPixmap(screen_mark('analytics', theme))
        else:
            self.emblem.setPixmap(mascot().scaled(46, 46, Qt.AspectRatioMode.KeepAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation))
        old_owner, owner = (self.account_layout, self.account_top) if archive else (self.account_top, self.account_layout)
        if owner.indexOf(self.account_list) < 0:
            old_owner.removeWidget(self.account_list)
            owner.insertWidget(0 if archive else 1, self.account_list, 3 if archive else 0)
            owner.removeWidget(self.account_summary)
            old_owner.insertWidget(1 if archive else 0, self.account_summary, 0 if archive else 3)
        if archive and self.account_top.indexOf(self.account_actions) < 0:
            self.account_top.removeWidget(self.account_chart_card)
            self.account_top.addWidget(self.account_actions, 2)
            self.account_layout.insertWidget(2, self.account_chart_card)
            self.account_actions.show()
        elif not archive and self.account_top.indexOf(self.account_actions) >= 0:
            self.account_top.removeWidget(self.account_actions)
            self.account_actions.hide()
            self.account_layout.removeWidget(self.account_chart_card)
            self.account_top.addWidget(self.account_chart_card, 2)
        colors = TOKENS[theme]
        tab, ink = archive_label_colors(theme)
        for header in self.findChildren(ReportHeader):
            header.sort_color = QColor(colors['text'])
            header.viewport().update()
        for index, (_, _, glyph) in enumerate(self.asset_choices):
            self.asset_tabs.setTabIcon(index, icon(glyph, theme))
        self.setStyleSheet(
            f'QTreeWidget#BankTable {{ background:{colors["inspector"]};'
            f'alternate-background-color:{colors["alternate"]};border:1px solid {colors["border"]};border-radius:0; }}'
            f'QTreeWidget#BankTable::item {{padding:6px 10px;border-bottom:1px solid {colors["divider"]};}}'
            f'QTreeWidget#BankTable QHeaderView::section {{background:{colors["header"]};'
            f'color:{colors["text"]};border:0;padding:10px;}}'
            f'QFrame#CpBankRegister,QFrame#CpBankDossier {{background:{colors["inspector"]};'
            f'border:1px solid {colors["border"]};border-radius:17px;}}'
            f'QFrame#CpCashPins {{background:{colors["secondary"]};border-radius:9px;}}'
            f'QFrame#CpCashPins QLabel {{background:transparent;color:{colors["text"]};}}'
            f'QLabel#CpCashPin {{font-weight:600;}}'
            f'QTreeWidget#CpBankPositions {{background:{colors["inspector"]};border:0;'
            f'alternate-background-color:{colors["alternate"]};}}'
            f'QTreeWidget#CpBankPositions::item {{padding:8px 6px;border-bottom:1px solid {colors["divider"]};'
            f'border-right:1px solid {colors["divider"]};}}'
            f'QTreeWidget#CpBankPositions QHeaderView::section {{background:{colors["header"]};'
            f'color:{colors["text"]};border:0;border-right:1px solid {colors["divider"]};padding:7px 5px;font-size:13px;}}'
            f'QTreeWidget#CpBankPositions QHeaderView::section:checked {{background:{colors["selected"]};}}'
            f'QFrame#CpBankDossier QLabel {{background:transparent;}}'
            f'QFrame#CpBankDossier QLabel#CpConnectionTitle {{font-size:22px;}}'
            f'QFrame#CpBankDossier QLabel#CpBankPositionValues,QFrame#CpBankDossier QLabel#CpBankDelta {{font-size:15px;}}'
            f'QFrame#CpBankDossier QTreeWidget {{font-size:15px;}}'
            f'QFrame#CpBankDossier QTreeWidget::item {{padding:4px 3px;}}'
            f'QFrame#CpBankDossier QHeaderView::section {{padding:5px 3px;font-size:12px;}}'
            f'QTabBar#CpBankPositionTabs::tab {{padding:7px 10px;font-size:14px;border-radius:8px;}}'
            f'QTabBar#AssetClassTabs::tab {{padding:8px 12px;border:1px solid {colors["border"]};'
            f'border-radius:10px;margin-right:5px;background:{colors["inspector"]};}}'
            f'QTabBar#AssetClassTabs::tab:selected {{background:{colors["secondary"]};font-weight:700;}}'
            f'QFrame#CpBankSummary {{background:{colors["secondary"]};border:1px solid {colors["border"]};border-radius:17px;}}'
            f'QFrame#CpBankSummary QLabel {{background:transparent;color:{colors["text"]};}}'
            f'QLabel#CpBankSummaryTitle {{font-size:15px;font-weight:700;}}'
            f'QLabel#CpBankCaption {{font-size:12px;color:{colors["muted"]};}}'
            f'QLabel#CpBankFigure {{font-size:22px;font-weight:700;}}'
            f'QLabel#CpBankDelta {{font-size:13px;font-weight:600;color:{colors["muted"]};}}'
            f'QLabel#CpBankDelta[tone="positive"] {{color:{colors["positive"]};}}'
            f'QLabel#CpBankDelta[tone="negative"] {{color:{colors["negative"]};}}'
            + (
                f'QFrame#CpBankRegister,QFrame#CpBankDossier,QFrame#CpBankSummary,QFrame#PortfolioShelf '
                f'{{border-radius:5px;border:1px solid {colors["border"]};}}'
                f'QFrame#CpBankDossier {{border-top:4px solid {tab};}}'
                f'QLabel#CpBankSummaryTitle,QLabel#CpConnectionTitle {{font-family:Georgia;color:{archive_heading(theme)};}}'
                f'QTabBar#AssetClassTabs::tab {{border-radius:4px;}}'
                f'QTabBar#AssetClassTabs::tab:selected {{background:{archive_button(theme)};color:{ink};}}'
                if archive else ''
            )
        )
        for chart in self.charts:
            chart.theme = theme
            chart.update()
        self.refresh_position_logos()
        if self.positions.isVisible():
            self.render()

    def _update_account_actions(self, item, _previous=None):
        self.account_action_title.setText(item.text(0) if item is not None else 'Выберите счёт')
        for button in self.account_action_buttons:
            button.setEnabled(item is not None)

    def _open_selected_account(self, tab):
        item = self.account_totals.currentItem()
        if item is None:
            return
        account = item.data(0, Qt.ItemDataRole.UserRole)
        index = self.account.findData(account)
        if index >= 0:
            self.account.setCurrentIndex(index)
            self.account_tabs.setCurrentIndex(tab)

    def start_date(self):
        today = self.today()
        if self.period.currentData() == 'year':
            return date(today.year, 1, 1)
        if self.period.currentData() == 'recent':
            index = today.year * 12 + today.month - 12
            return date(index // 12, index % 12 + 1, 1)
        return None

    def _show_asset_register(self, _index):
        self.render()
        self.positions.horizontalScrollBar().setValue(0)

    def render(self, *_):
        catalogue = self.screen == 'portfolio' and not self.embedded
        key = None if catalogue else self.account.currentData()
        mode = self.report.currentData()
        accounts = self.screen == 'accounts'
        positions = self.screen == 'portfolio' or accounts and self.account_tabs.currentIndex() == 1
        movements = accounts and self.account_tabs.currentIndex() == 2
        selected = self.dataset.selected(key)
        observed = self.dataset.observed(key)
        complete = bool(selected) and len(selected) == len(observed)
        history_complete = complete and all(data.get('pagination_complete') and not data.get('identity_quarantine')
                                            for _, data in observed)
        self.title.setText(self.TITLES[self.screen])
        self.emblem.setVisible(self.screen == 'portfolio' and not self.embedded)
        self.source.setText(self.dataset.snapshot_label(key))
        self.source.setWordWrap(True)
        self.account_tabs.setVisible(accounts)
        self.account.setVisible(not catalogue)
        self.search.setVisible(positions or self.screen == 'analytics' and mode == 'concentration')
        self.asset_tabs.setVisible(self.screen == 'portfolio')
        self.density.setVisible(positions)
        self.position_state.setVisible(positions)
        self.report.setVisible(self.screen == 'analytics' and not self.embedded)
        self.period.setVisible((accounts and not positions) or self.screen == 'overview' or
                               (self.screen == 'analytics' and mode in ('monthly', 'payouts', 'funding', 'margin')))
        self.metrics.setVisible(self.screen == 'overview')
        archive_allocation = is_archive(self.theme) and catalogue and complete and self.asset_tabs.currentIndex() == 0
        if archive_allocation:
            classes = {'Облигации', 'Акции', 'Фонды', 'Структурные продукты', 'ЦФА'}
            values = [(name, value) for name, value in self.dataset.structure(key)
                      if name in classes and value is not None and value > ZERO]
            self.archive_allocation.set_values(values, self.theme)
            archive_allocation = bool(values)
        self.archive_allocation.setVisible(archive_allocation)
        current_page = 1 if positions else 2 if movements else tuple(self.TITLES).index(self.screen)
        for index, page in enumerate(self.pages):
            page.setVisible(index == current_page)
        if positions:
            asset = self.asset_choices[self.asset_tabs.currentIndex()][0] if self.screen == 'portfolio' else None
            self.render_positions(key, asset, selected, observed)
            return
        if accounts and not movements:
            self.render_account_figures(key, complete, history_complete)
            rows = []
            account_keys = []
            previous = self.account_totals.currentItem()
            previous_key = previous.data(0, Qt.ItemDataRole.UserRole) if previous is not None else None
            for account, at, failed in self.dataset.account_snapshot_times(key):
                account_key = account['id']
                account_keys.append(account_key)
                updated = f'{at:%d.%m.%Y %H:%M}' if at else 'Нет снимка'
                if failed:
                    updated += ' · не обновился'
                elif at and at.date() < self.today():
                    updated += ' · сохранённый'
                rows.append((account_label(account['name']), amount(self.dataset.total(account_key, 'totalAmountPortfolio')),
                             str(len(self.dataset.positions(account_key, None))) if at else '—', updated))
            self.fill(self.account_totals, ('Счёт', 'Стоимость портфеля', 'Позиций', 'Последний снимок'),
                      rows, details=account_keys)
            if (is_archive(self.theme) or previous_key is not None) and account_keys:
                selected_row = account_keys.index(previous_key) if previous_key in account_keys else 0
                self.account_totals.setCurrentItem(self.account_totals.topLevelItem(selected_row))
            self._update_account_actions(self.account_totals.currentItem())
            self.show_cash(self.account_cash, observed)
            return
        structure = self.dataset.structure(key)
        payouts = self.dataset.events(key, PAYOUTS, self.start_date())
        funding = self.dataset.events(key, FUNDING, self.start_date())
        if self.screen == 'overview':
            for widget, value in zip(self.values, (self.dataset.total(key, 'totalAmountPortfolio'),
                                                  self.event_total(payouts, PAYOUTS, history_complete),
                                                  self.event_total(funding, FUNDING[:1], history_complete),
                                                  self.event_total(funding, FUNDING[1:], history_complete))):
                widget.setText(amount(value))
            self.set_line(self.charts[0], payouts, PAYOUTS)
            self.set_structure(self.charts[1], structure, complete)
            self.set_line(self.charts[2], funding, FUNDING)
            self.source.setText(self.source.text() + ' · денежные графики в ₽')
        else:
            self.render_report('funding' if movements else mode, observed, structure, payouts, funding, complete)
        if not history_complete and (movements or self.screen == 'overview' or mode in ('payouts', 'funding', 'margin')):
            self.source.setText(self.source.text() + ' · история представлена по доступным записям')

    @staticmethod
    def event_total(rows, categories, complete):
        selected = [(currency, value) for _, _, name, currency, value in rows if name in categories]
        if not complete or any(currency is None for currency, _ in selected):
            return None
        return sum((value for currency, value in selected if currency == 'RUB'), ZERO)

    def render_account_figures(self, key, complete, history_complete):
        start = self.start_date()
        period = f'с {start:%d.%m.%Y}' if start else 'вся история'
        payouts = self.dataset.events(key, PAYOUTS, start)
        margin_types = tuple(MARGIN_TYPES.values())
        margin = self.dataset.events(key, margin_types, start)
        net, funding_complete, flows = bank_funding(self.dataset, key, self.today(), start=start)
        incoming = flows[0] + flows[2] if net is not None else None
        outgoing = flows[1] + flows[3] if net is not None else None
        coverage = ' · пополнения учтены частично' if net is not None and not funding_complete else ''
        self.account_period.setText(f'Денежные операции · {period} · ₽{coverage}')
        comparison = self.dataset.purchase_comparison(key)
        figures = (
            self.dataset.total(key, 'totalAmountPortfolio'),
            comparison.purchase if comparison.matched else None,
            comparison.current if comparison.matched else None,
            incoming, abs(outgoing) if outgoing is not None else None, net,
            self.event_total(payouts, PAYOUTS[:1], history_complete),
            self.event_total(payouts, PAYOUTS[1:], history_complete),
            self.event_total(margin, margin_types, history_complete),
        )
        for label, value in zip(self.account_figures, figures):
            label.setText(amount(value))
        change = comparison.current - comparison.purchase if comparison.matched else None
        comparable = (change_text(change, change / comparison.purchase * 100, '₽')
                      if change is not None else 'нет сопоставимых цен')
        self.account_comparison.setText(f'¹ С покупки · {comparable}')
        self.set_tone(self.account_comparison, change)
        self.account_coverage = (f'Учтено {comparison.matched} из {comparison.positions} позиций'
                                 if not comparison.missing_accounts else
                                 f'{comparison.matched} позиций · есть счета без снимка')
        active_classes = [(name, value) for name, value in self.dataset.structure(key) if value != ZERO]
        self.account_allocation.setMinimumHeight(max(194, 31 * len(active_classes) + 32))
        self.account_allocation.entries = active_classes
        self.account_allocation.complete = complete
        self.update_allocation_view()

    def update_allocation_view(self, *_):
        chart = self.account_allocation
        chart.mode = self.allocation_view.currentData()
        entries = chart.entries
        has_negative = any(value is not None and value < ZERO for _, value in entries)
        partial = not chart.complete or any(value is None for _, value in entries)
        only_positive_ring = chart.mode == 'ring' and (has_negative or partial)
        hint = ('Кольцо показывает известные положительные оценки.' if only_positive_ring else '')
        if partial and entries:
            hint += (' ' if hint else '') + 'Оценка доступна не по всем данным.'
        self.allocation_hint.setText(hint)
        self.allocation_hint.setVisible(bool(hint))
        chart.update()

    @staticmethod
    def _instrument_info(groups):
        instruments = {}
        for group in groups:
            kind = LEDGER_KINDS.get(group['kind'])
            fields = {key: full_type(key, meta(group.get('legs', ()), key))
                      for key, _ in ASSET_FIELDS.get(kind, ())}
            entry = (group['name'], tuple(fields.items()))
            for record in group.get('raw_records', ()):
                for name in ('ticker', 'isin', 'figi', 'instrument_uid'):
                    value = str(record.get(name) or '').strip().upper()
                    if value:
                        instruments.setdefault((kind, value), set()).add(entry)
        return instruments

    def render_cash_pins(self, key, selected, observed):
        layout = self.cash_pins_layout
        while layout.count():
            widget = layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        balances = self.dataset.currency_balances(key)
        self.cash_pins.setVisible(bool(balances))
        if not balances:
            return
        caption = 'Деньги на счетах' if key is None else 'Деньги на счёте'
        layout.addWidget(text_label(caption, 'Muted'), 0, 0)
        for index, (currency, accounts) in enumerate(balances):
            unit = '₽' if currency == 'RUB' else currency
            subtotal = sum((balance for _, balance in accounts), ZERO)
            text = amount(subtotal, unit)
            if len(selected) != len(observed):
                text += ' · частично'
            pin = text_label(text, 'CpCashPin')
            pin.setToolTip('\n'.join(f'{account_label(name)} · {amount(balance, unit)}'
                                     for name, balance in accounts) + '\nОстаток по данным Т-Банка.')
            row, column = divmod(index, 3)
            layout.addWidget(pin, row, column + 1)
        layout.setColumnStretch(4, 1)

    def render_positions(self, key, asset, selected, observed):
        self.render_cash_pins(key, selected, observed)
        query = self.search.text().strip().casefold()
        tickers = self.dataset.position_tickers(key)
        rows, details, sizing_rows, sort_values, suggestions = [], [], [], [], []
        comparable = self.dataset.purchase_comparison(key, asset)
        fields = ASSET_FIELDS.get(asset, ())
        split_purchase_result = asset in ('bond', 'share')
        state = self.position_state.currentData()
        records = [(account, position) for account, position in self.dataset.position_records(key, asset)
                   if position.get('instrumentType') != 'currency' and quantity(position.get('quantity')) != ZERO] if state != 'archive' else []
        use_purchase_weight = self.screen == 'portfolio'
        purchase_total = ZERO
        purchase_weights = {}
        if use_purchase_weight:
            for _, position in records:
                if position.get('instrumentType') not in COMPARABLE_INSTRUMENTS:
                    continue
                currency, average = bank_money(position.get('averagePositionPrice'))
                count = quantity(position.get('quantity'))
                if currency == 'RUB' and average is not None and average > ZERO and count and count > ZERO:
                    basis = average * count
                    purchase_weights[id(position)] = basis
                    purchase_total += basis
        futures = {(account['id'], position.get('instrumentUid')):
                   self.dataset.futures_quote(account['id'], position)
                   for account, position in records if position.get('instrumentType') == 'futures'}
        exposures = [quote[2] for quote in futures.values()]
        gross = sum(exposures, ZERO) if exposures and all(value is not None for value in exposures) else None
        if state != 'current':
            records.extend(self.dataset.archived_positions(key, asset))
        for account, position in records:
            kind = position.get('instrumentType')
            uid = position.get('instrumentUid')
            reference = self.dataset.security_reference.get(uid, {})
            qty = quantity(position.get('quantity'))
            identity = position.get('figi') or position.get('instrumentUid') or '—'
            ticker = position.get('ticker') or tickers.get(position.get('instrumentUid')) or identity
            aliases = set()
            for value in (ticker, identity, position.get('instrumentUid')):
                if value:
                    aliases.update(self.instrument_info.get((kind, value.upper()), ()))
            names = {label for label, _ in aliases if label.casefold() not in {ticker.casefold(), identity.casefold()}}
            name = next(iter(names)) if len(names) == 1 else self.dataset.instrument_name(ticker, identity, ())
            metadata = dict(next(iter(aliases))[1]) if len(aliases) == 1 else {}
            spec = self.derivative_spec(account['id'], position)
            name = spec.get('name') or reference.get('name') or name
            if kind == 'bond' and asset == 'bond':
                metadata.pop('coupon_rub', None)
                metadata.pop('coupon_percent', None)
                maturity = parse_day(reference.get('maturity'))
                if maturity:
                    metadata['maturity_date'] = f'{maturity:%d.%m.%Y}'
                schedule = self.dataset.snapshots.get(account['id'], {}).get('payout_schedules', {}).get(uid, {})
                if coupon := next_coupon_details(self.today(), schedule, reference):
                    payment, currency, per_bond, rate = coupon
                    payment_text = ('сумма не объявлена' if per_bond is None
                                    else amount(per_bond, '₽' if currency == 'RUB' else currency))
                    metadata['coupon_rub'] = f'{payment:%d.%m.%Y} · {payment_text}'
                    if rate is not None:
                        metadata['coupon_percent'] = f'{rate:.4f}'.rstrip('0').rstrip('.').replace('.', ',') + ' %'
                    elif reference.get('floating') is True:
                        metadata['coupon_percent'] = 'Плавающая'
            for source, target in (('expiry', 'expiry_date'), ('optionType', 'option_type'),
                                   ('basicAsset', 'base_asset')):
                if spec.get(source):
                    metadata[target] = spec[source]
            if spec.get('strike'):
                strike = spec['strike']
                metadata['strike'] = amount(Decimal(strike['amount']), '₽' if strike['currency'] == 'RUB' else strike['currency'])
            if position.get('expirationDate'):
                metadata['expiry_date'] = position['expirationDate'][:10]
            if qty:
                metadata['direction'] = 'Длинная' if qty > 0 else 'Короткая'
            value, cost, change, percent = position_valuation(position)
            unit = money_unit(position.get('currentPrice'))
            if use_purchase_weight:
                basis = purchase_weights.get(id(position))
                weight = basis / purchase_total * 100 if basis is not None else None
            else:
                weight = (value / comparable.current * 100
                          if unit == '₽' and change is not None and qty > 0 and comparable.current > 0 else None)
            day_text, day_result, _ = self.daily_display(account['id'], position)
            price = bank_money(position.get('currentPrice'))[1]
            average = bank_money(position.get('averagePositionPrice'))[1]
            price_text = money_text(position.get('currentPrice'))
            average_text = money_text(position.get('averagePositionPrice'))
            mark = live_mark(self.dataset, account['id'], position, self.live_prices)
            if mark is not None and kind != 'futures':
                price = mark[0]
                price_text = amount(price, '₽')
                if qty > ZERO:
                    value = price * qty
                    if cost is not None and bank_money(position.get('averagePositionPrice'))[0] == 'RUB':
                        change = value - cost
                        percent = change / cost * 100
            if kind == 'futures':
                quote = None if position.get('archived') else futures.get((account['id'], position.get('instrumentUid')))
                price, average, value, cost, _ = quote or (None,) * 5
                if mark is not None:
                    price = self.live_prices[position['instrumentUid']][1]
                    value = mark[0] * abs(qty)
                unit = '₽'
                price_text, average_text = amount(price, 'пт'), amount(average, 'пт')
                change, percent = self.dataset.futures_entry_change(position, value, cost)
                snapshot_exposure = quote[2] if quote else None
                weight = (snapshot_exposure / gross * 100 if snapshot_exposure is not None and gross
                          and len(selected) == len(observed) and (asset == 'futures' or not use_purchase_weight)
                          else None)
            valuation_suffix = (' · эксп.' if kind == 'futures' and asset is None else
                                ' · премия' if kind == 'option' and asset is None else '')
            if split_purchase_result:
                purchase_text = '—' if change is None else signed(change, ' ' + unit)
            else:
                purchase_text = change_text(change, percent, unit)
            percent_text = '—' if percent is None else signed(percent, ' %')
            row = (name, account_label(account['name']), CLASSES.get(kind, ('Прочие',))[0],
                         'Закрыта' if position.get('archived') else '—' if qty is None else f'{qty.normalize():f}'.replace('.', ','),
                         price_text, amount(value, unit) + (valuation_suffix if value is not None else ''),
                         average_text,
                         amount(cost, '₽' if kind == 'futures' else money_unit(position.get('averagePositionPrice'))) + (valuation_suffix if cost is not None else ''),
                         day_text, purchase_text,
                         str(len(sizing_rows) + 1), ticker, amount(weight, '%'), percent_text,
                         *(metadata.get(field, '—') for field, _ in fields))
            sizing_rows.append(row)
            suggestions.append((name, ticker, identity))
            if query and not prefix_match(query, name, ticker, identity, position.get('figi')):
                continue
            rows.append(row)
            figi = position.get('figi') or ''
            logo = {'name': name, 'ticker': ticker, 'kind': ASSET_KINDS.get(kind),
                    'isin': figi if figi.startswith(('RU', 'SU', 'XS')) else None,
                    'legs': [{'raw': {**metadata, 'brand': position.get('brand')}}]}
            details.append((account['id'], position, ticker, logo))
            sort_values.append({3: qty, 4: price, 5: value, 6: average,
                                7: cost, 8: day_result, 9: change, 10: len(sizing_rows), 12: weight,
                                PURCHASE_PERCENT_COLUMN: percent})
        self.search.set_choices(suggestions)
        old = self.positions.currentItem()
        old_details = old.data(0, Qt.ItemDataRole.UserRole) if old else None
        old_key = self._position_key(old_details) if old_details else None
        blocked = self.positions.blockSignals(True)
        columns = ('Бумага', 'Счёт', 'Класс', 'Кол-во', 'Цена',
                   {'futures': 'Экспозиция', 'option': 'Текущая\nпремия'}.get(asset, 'Стоимость'),
                   'Средняя\nцена входа', {'futures': 'Экспозиция\nвхода', 'option': 'Премия\nпри входе'}.get(asset, 'Стоимость\nпокупки'),
                   'За день', 'С покупки,\nсумма' if split_purchase_result else
                   'С входа' if asset in ('option', 'futures') else 'С покупки / входа' if asset is None else 'С покупки',
                   '№', 'Тикер / код', 'Доля фьючерсов, %' if asset == 'futures' else
                   'Доля покупки, %' if use_purchase_weight else 'Доля, %',
                   'С покупки, %', *(title for _, title in fields))
        header = self.positions.header()
        sort_column, sort_order = header.sortIndicatorSection(), header.sortIndicatorOrder()
        layout_changed = self.positions.headerItem().text(9) != columns[9]
        self.positions.setSortingEnabled(False)
        self.fill(self.positions, columns, rows, details, sort_values)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.moveSection(header.visualIndex(10), 0)
        if split_purchase_result:
            header.moveSection(header.visualIndex(9), 2)
            header.moveSection(header.visualIndex(PURCHASE_PERCENT_COLUMN), 2)
        else:
            header.moveSection(header.visualIndex(PURCHASE_PERCENT_COLUMN), PURCHASE_PERCENT_COLUMN)
            header.moveSection(header.visualIndex(9), 10)
        self.positions.headerItem().setData(PURCHASE_PERCENT_COLUMN, Qt.ItemDataRole.InitialSortOrderRole,
                                           Qt.SortOrder.AscendingOrder.value)
        detailed = self.density.currentData()
        self.positions.setProperty('detailedHoldingsRegister', bool(detailed))
        self.positions.setProperty('purchaseSortColumns', split_purchase_result)
        for column, heading in enumerate(columns):
            alignment = Qt.AlignmentFlag.AlignLeft if column == 0 else Qt.AlignmentFlag.AlignHCenter
            self.positions.headerItem().setTextAlignment(column, alignment | Qt.AlignmentFlag.AlignVCenter)
            self.positions.setColumnHidden(column, column == 11 or (column == 2 and asset is not None)
                                           or (column == PURCHASE_PERCENT_COLUMN and not split_purchase_result)
                                           or (not detailed and column not in (0, 1, 3, 4, 5, 10)))
            width = max((self.positions.fontMetrics().horizontalAdvance(row[column]) for row in sizing_rows), default=0)
            heading_width = max(header.fontMetrics().horizontalAdvance(line) for line in heading.splitlines())
            header.resizeSection(column, max(heading_width + 30, width + (64 if column == 0 else 34)))
        for index, (_, position, _, _) in enumerate(details):
            item = self.positions.topLevelItem(index)
            _, day_change, daily_note = self.daily_display(details[index][0], position)
            item.setToolTip(8, daily_note)
            since_purchase = sort_values[index][9]
            for column in range(len(columns)):
                alignment = Qt.AlignmentFlag.AlignLeft if column == 0 else Qt.AlignmentFlag.AlignHCenter
                item.setTextAlignment(column, alignment | Qt.AlignmentFlag.AlignVCenter)
            for column, change in ((8, day_change), (9, since_purchase),
                                   (PURCHASE_PERCENT_COLUMN, sort_values[index][PURCHASE_PERCENT_COLUMN])):
                if change:
                    item.setForeground(column, QColor(TOKENS[self.theme]['positive' if change > 0 else 'negative']))
            if position.get('instrumentType') == 'futures':
                quote_at = self.dataset.futures_quote(details[index][0], position)[-1]
                if quote_at:
                    at_local = datetime.fromisoformat(quote_at).astimezone(self.dataset.zone)
                    item.setToolTip(4, f'Последняя биржевая сделка · {at_local:%d.%m.%Y %H:%M}')
                for column in (5, 7):
                    item.setToolTip(column, f'{item.text(column)} · экспозиция в рублях. Финансовый результат см. в вариационной марже.')
                item.setToolTip(9, 'Переоценка открытых контрактов от средней цены входа. Клиринговые проводки показаны во вкладке «Вар. маржа».')
                item.setToolTip(12, 'Доля контракта в сумме абсолютных экспозиций открытых фьючерсов по выбранным счетам.')
        self.positions.headerItem().setToolTip(4, 'Текущая цена в последнем сохранённом снимке счёта. Дата и время показаны над таблицей.')
        self.positions.headerItem().setToolTip(5, 'Цена в снимке × количество. Для облигаций без НКД.')
        self.positions.headerItem().setToolTip(8, 'Изменение за день в деньгах и процентах. Знак ≈ обозначает оценку процента по дневной сумме Т-Банка и стоимости позиции.')
        self.positions.headerItem().setToolTip(9, 'Изменение оценки остатка относительно средней цены покупки. Без выплат, комиссий и НКД.')
        self.positions.headerItem().setToolTip(
            PURCHASE_PERCENT_COLUMN, 'Изменение оценки текущей позиции в процентах от стоимости покупки. '
            'Нажмите, чтобы отсортировать от падения к росту. Повторное нажатие меняет порядок.')
        weight_note = ('Доля в сумме абсолютных экспозиций открытых фьючерсов.' if asset == 'futures' else
                       'Доля в известной рублёвой стоимости покупки открытых позиций выбранного класса и счёта.'
                       if use_purchase_weight else 'Доля от текущей оценки сопоставимых рублёвых позиций.')
        self.positions.headerItem().setToolTip(12, weight_note)
        for index, _ in enumerate(fields, PURCHASE_PERCENT_COLUMN + 1):
            self.positions.headerItem().setToolTip(index, 'Параметры инструмента из сохранённого справочника и текущего снимка.')
        if asset == 'bond':
            self.positions.headerItem().setToolTip(
                PURCHASE_PERCENT_COLUMN + 3,
                'Дата ближайшей выплаты и опубликованная сумма на одну облигацию в валюте выплаты.')
            self.positions.headerItem().setToolTip(
                PURCHASE_PERCENT_COLUMN + 4, 'Опубликованная годовая ставка для ближайшей выплаты.')
        selected_row = next((i for i, detail in enumerate(details) if self._position_key(detail) == old_key), 0)
        selected_item = self.positions.topLevelItem(selected_row) if old_key else None
        if sort_column < 0 or sort_column >= len(columns) or self.positions.isColumnHidden(sort_column):
            sort_column, sort_order = 10, Qt.SortOrder.AscendingOrder
        header.setSortIndicator(sort_column, sort_order)
        self.positions.setSortingEnabled(True)
        self.positions.setCurrentItem(selected_item or self.positions.topLevelItem(0))
        if layout_changed:
            self.positions.horizontalScrollBar().setValue(0)
        self.positions.blockSignals(blocked)
        if hasattr(self.positions, 'companion_columns'):
            self.positions.companion_columns.schedule()
        self.refresh_position_logos()
        self.show_position(self.positions.currentItem())
        self.render_portfolio_shelf(key, asset, comparable, len(rows), selected, observed)

    @staticmethod
    def _position_key(detail):
        account, position, ticker, _ = detail
        identity = position.get('positionUid') or position.get('instrumentUid') or position.get('figi') or ticker
        return account, identity

    def derivative_spec(self, account, position):
        uid = position.get('instrumentUid')
        snapshot = self.dataset.snapshots.get(account, {}).get('derivative_specs', {}).get(uid, {})
        reference = self.dataset.security_reference.get(uid, {}).get('derivative', {})
        return {**snapshot, **reference}

    def _logos_available(self, _):
        if self.positions.isVisible() and not self.logo_timer.isActive():
            self.logo_timer.start()

    def refresh_position_logos(self):
        for index in range(self.positions.topLevelItemCount()):
            item = self.positions.topLevelItem(index)
            _, _, ticker, logo = item.data(0, Qt.ItemDataRole.UserRole)
            artwork = (self.branding.icon(logo, self.theme) if self.branding is not None else
                       circular_icon(None, initials(logo['name']), self.theme))
            item.setIcon(0, artwork)
            item.setToolTip(0, f'{logo["name"]} · {ticker}' if logo['name'] != ticker else ticker)
            if item is self.positions.currentItem():
                self.position_logo.setPixmap(artwork.pixmap(QSize(60, 60)))

    def render_portfolio_shelf(self, key, asset, comparison, filtered, selected, observed):
        complete = self.dataset.complete_history(key)
        start = date(self.today().year, 1, 1)
        payouts = self.dataset.events(key, PAYOUTS, start, kind=asset)
        count = str(comparison.positions) if filtered == comparison.positions else f'{filtered} / {comparison.positions}'
        if self.position_state.currentData() != 'current':
            count = str(filtered)
        if not selected or len(selected) != len(observed):
            count = 'Нет данных' if not observed else f'{count} · частично'
        self.net_funding.setVisible(self.screen == 'accounts')
        captions = ['Стоимость портфеля', 'Стоимость покупки', 'Текущая оценка тех же позиций']
        field = CLASSES[asset][1] if asset is not None else 'totalAmountPortfolio'
        values = [amount(self.dataset.total(key, field)), amount(comparison.purchase if comparison.matched else None),
                  amount(comparison.current if comparison.matched else None)]
        futures_pairs = []
        if asset == 'futures':
            for account, position in self.dataset.position_records(key, asset):
                _, _, current, entry, _ = self.dataset.futures_quote(account['id'], position)
                if current is not None and entry is not None:
                    futures_pairs.append((current, entry))
            captions[1:3] = ['Экспозиция при входе', 'Экспозиция сейчас']
            values[1:3] = [amount(sum((pair[index] for pair in futures_pairs), ZERO) if futures_pairs else None)
                           for index in (1, 0)]
        if self.screen == 'accounts':
            scope = self.account.currentText()
            funding = self.dataset.events(key, FUNDING, start)
            incoming = self.event_total(funding, FUNDING[:1], complete)
            outgoing = self.event_total(funding, FUNDING[1:], complete)
            net = incoming + outgoing if incoming is not None and outgoing is not None else None
            captions += ['Купоны и дивиденды с начала года', 'Пополнено с начала года', 'Выведено с начала года']
            values += [amount(self.event_total(payouts, PAYOUTS, complete)), amount(incoming),
                       amount(abs(outgoing) if outgoing is not None else None)]
            self.net_funding.setText(f'Чистые пополнения · {amount(net)}')
        else:
            scope = self.asset_choices[self.asset_tabs.currentIndex()][1]
            if asset is not None:
                captions[0] = 'Чистая экспозиция по данным банка' if asset == 'futures' else 'Оценка класса по данным банка'
            margin_types = tuple(MARGIN_TYPES.values())
            margin = self.dataset.events(key, margin_types, start, kind=asset)
            for title, total, applies in (
                ('Купоны с начала года', self.event_total(payouts, PAYOUTS[:1], complete), asset in (None, 'bond')),
                ('Дивиденды с начала года', self.event_total(payouts, PAYOUTS[1:], complete), asset in (None, 'share', 'etf')),
                ('Маржа с начала года', self.event_total(margin, margin_types, complete), asset in (None, 'futures')),
            ):
                if applies:
                    captions.append(title)
                    values.append(amount(total))
        state = {'current': 'позиции', 'archive': 'архив', 'all': 'все позиции'}[self.position_state.currentData()]
        self.shelf_title.setText(f'{scope} · {state}: {count}')
        if self.position_state.currentData() == 'archive':
            captions[0] = 'Текущая оценка портфеля' if asset is None else 'Текущая оценка класса'
        for index, (caption, label) in enumerate(zip(self.shelf_captions, self.shelf_values)):
            visible = index < len(values)
            caption.setVisible(visible)
            label.setVisible(visible)
            if visible:
                caption.setText(captions[index])
                label.setText(values[index])
        self.render_purchase_comparison(comparison)
        if asset == 'futures':
            self.comparison_coverage.setText(f'Учтено {len(futures_pairs)} из {comparison.positions} позиций')
            self.comparison_delta.setText('По модулю открытых контрактов' if futures_pairs else 'Требуются котировки и шаг цены')
            for label in (self.comparison_coverage, self.comparison_delta, *self.shelf_values[1:3]):
                label.setToolTip('Абсолютная экспозиция одних и тех же открытых контрактов. Результат клиринга показан в вариационной марже.')

    def render_purchase_comparison(self, comparison):
        self.comparison_coverage.setText(f'Учтено {comparison.matched} из {comparison.positions} позиций'
                                         if not comparison.missing_accounts else
                                         f'{comparison.matched} позиций · есть счета без снимка')
        note = ('Средневзвешенная цена и текущая цена × количество по одним и тем же длинным позициям в рублях. '
                'Валютные остатки, фьючерсы и позиции без сопоставимых цен исключены. Без выплат, комиссий и НКД.')
        for label in (self.comparison_coverage, self.comparison_delta, *self.shelf_values[1:3]):
            label.setToolTip(note)
        change = None
        delta_text = 'Нет сопоставимой оценки'
        if comparison.matched:
            change = comparison.current - comparison.purchase
            percent = change / comparison.purchase * 100
            delta_text = f'{signed(change, " ₽")} / {signed(percent, "%")}'
        self.comparison_delta.setText(delta_text)
        self.set_tone(self.comparison_delta, change)

    @staticmethod
    def set_tone(label, value):
        tone = 'positive' if value and value > 0 else 'negative' if value else 'neutral'
        if label.property('tone') != tone:
            label.setProperty('tone', tone)
            style = label.style()
            style.unpolish(label)
            style.polish(label)

    def daily_display(self, account, position):
        mark = live_mark(self.dataset, account, position, self.live_prices)
        if mark is not None:
            current, previous, closed, at, count = mark
            if previous is not None:
                movement = (current - previous) * count
                change_pct = (current - previous) / previous * 100 * (1 if count > 0 else -1)
                return (change_text(movement, change_pct, '₽'), movement,
                        f'Котировка API Т-Банка {at:%d.%m %H:%M} МСК · закрытие {closed:%d.%m.%Y}.')
        measured = self.dataset.daily_price_change(account, position)
        if measured:
            movement, percent, closed, price = measured
            unit = 'пт' if position.get('instrumentType') == 'futures' else '₽'
            note = f'От вечернего закрытия {date.fromisoformat(closed):%d.%m.%Y} · {amount(price, unit)}.'
            return change_text(movement, percent, '₽'), movement, note
        currency, result, percent, estimated = self.dataset.broker_daily_change(account, position)
        if result is None and percent is None:
            return '—', None, 'Дневное изменение недоступно.'
        unit = '₽' if currency == 'RUB' else currency
        money_text = signed(result, ' ' + unit) if result is not None else '—'
        pct_text = signed(percent, '%') if percent is not None else '—'
        if estimated:
            pct_text = '≈' + pct_text
            note = ('Сумма за день из Т-Банка. Процент оценён по стоимости открытой позиции '
                    'до изменения. Сделки внутри дня и особенности расчёта брокера могут влиять на оценку.')
        elif percent is not None:
            note = 'Дневные показатели из снимка Т-Банка.'
        else:
            note = 'Сумма за день из Т-Банка. Для расчёта процента нет сопоставимой стоимости позиции.'
        return f'{money_text} / {pct_text}', result, note

    def show_position(self, item, *_):
        if item is None:
            self.position_title.setText('Позиция')
            self.position_logo.clear()
            self.position_title.setToolTip('')
            self.position_label.clear()
            self.position_values.setText('Нет позиций для выбранного фильтра.')
            self.position_daily.clear()
            self.position_purchase_change.clear()
            self.position_tabs.hide()
            return
        account, position, ticker, logo = item.data(0, Qt.ItemDataRole.UserRole)
        artwork = self.branding.icon(logo, self.theme) if self.branding is not None else circular_icon(
            None, initials(logo['name']), self.theme)
        self.position_logo.setPixmap(artwork.pixmap(QSize(60, 60)))
        self.position_title.setText(item.text(0))
        kind = position.get('instrumentType')
        meta_lines = [f'Тикер / код  {ticker}', f'Счёт  {item.text(1)}     Тип  {POSITION_TYPE.get(kind, item.text(2))}']
        spec = self.derivative_spec(account, position)
        if spec.get('optionType'):
            meta_lines.append('Тип опциона  ' + spec['optionType'])
        if spec.get('expiry'):
            meta_lines.append(f'Экспирация  {date.fromisoformat(spec["expiry"]):%d.%m.%Y}')
        if spec.get('basicAsset'):
            meta_lines.append('Базовый актив  ' + spec['basicAsset'])
        if position.get('archived'):
            meta_lines.append('Архивная позиция')
        self.position_label.setText('\n'.join(meta_lines))
        self.position_label.setToolTip(self.dataset.snapshot_label(account))
        captions = {'futures': ('Экспозиция', 'Экспозиция входа'),
                    'option': ('Текущая премия', 'Премия при входе')}.get(kind, ('Стоимость', 'Стоимость покупки'))
        self.position_values.setText(f'{captions[0]} · {item.text(5)}\n{captions[1]} · {item.text(7)}')
        daily_text, daily, daily_note = self.daily_display(account, position)
        self.position_daily.setText(f'За день · {daily_text}')
        self.position_daily.setToolTip(daily_note)
        self.set_tone(self.position_daily, daily)
        change = item.data(0, SORT_VALUES)[9]
        holding_label = {'futures': 'С входа', 'option': 'С открытия'}.get(kind, 'С покупки')
        holding_text = item.text(9)
        if change is not None and self.positions.property('purchaseSortColumns'):
            holding_text += f' / {item.text(PURCHASE_PERCENT_COLUMN)}'
        self.position_purchase_change.setText(f'{holding_label} · {holding_text}')
        self.position_purchase_change.setToolTip(item.toolTip(9))
        self.set_tone(self.position_purchase_change, change)
        self.position_title.setToolTip(f'{item.text(0)} · {ticker}' if ticker != item.text(0) else ticker)
        operations = self.dataset.position_operations(account, position)
        receipts = MARGIN_TYPES if kind == 'futures' else DIVIDENDS_AND_COUPONS
        self.fill_position_operations(self.trades, operations, TRADES)
        self.fill_position_operations(self.receipts, operations, receipts)
        payments = [bank_money(row.get('payment')) for row in operations if row.get('type') in receipts]
        currencies = {currency for currency, _ in payments}
        total = sum((value for _, value in payments), ZERO) if len(currencies) == 1 and None not in currencies else None
        currency = next(iter(currencies)) if total is not None else None
        self.receipt_total.setText(f'Итог проводок · {signed(total, " " + ("₽" if currency == "RUB" else currency))}'
                                   if total is not None else 'Нет проводок по инструменту' if not payments else 'Суммы в таблице')
        self.set_tone(self.receipt_total, total)
        self.position_tabs.setTabText(0, f'Сделки ({self.trades.topLevelItemCount()})')
        label = 'Вар. маржа' if kind == 'futures' else 'Выплаты'
        self.position_tabs.setTabText(1, f'{label} ({self.receipts.topLevelItemCount()})')
        self.position_tabs.setTabVisible(1, kind in ('bond', 'share', 'futures'))
        self.position_tabs.show()

    def fill_position_operations(self, table, operations, types):
        rows = []
        for operation in sorted(operations, key=lambda row: row.get('date') or '', reverse=True):
            label = types.get(operation.get('type'))
            if label and operation.get('date'):
                if types is MARGIN_TYPES:
                    _, value = bank_money(operation.get('payment'))
                    # One clearing group may contain credits and debits for different contracts.
                    label = 'Списание' if value is not None and value < 0 else 'Зачисление' if value else 'Клиринг'
                stamp = datetime.fromisoformat(operation['date']).astimezone(self.dataset.zone)
                rows.append((stamp.strftime('%d.%m.%y'), label, money_text(operation.get('payment'))))
        self.fill(table, ('Дата', 'Операция', 'Сумма банка'), rows)
        header = table.header()
        # Give the amount the remaining width after two consistently short columns.
        for column, minimum in ((0, 88), (1, 103)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            width = max((table.fontMetrics().horizontalAdvance(row[column]) for row in rows), default=0) + 16
            header.resizeSection(column, max(minimum, width))
        for index in range(table.topLevelItemCount()):
            table.topLevelItem(index).setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def set_line(chart, rows, categories):
        chart.mode = 'line'
        CompanionReports._monthly_chart(chart, BankDataset.monthly(rows, categories), categories)
        chart.update()

    @staticmethod
    def set_structure(chart, structure, complete):
        chart.mode = 'signed' if any(value is not None and value < 0 for _, value in structure) else 'ring'
        chart.entries = structure
        chart.complete = complete
        chart.update()

    def render_report(self, mode, observed, structure, payouts, funding, complete):
        self.report_frame.setVisible(mode != 'cash')
        self.funding_frame.setVisible(mode == 'monthly')
        self.monthly_value.setVisible(mode == 'monthly')
        self.monthly_caption.setVisible(mode == 'monthly')
        self.monthly_value.setText('Нет данных')
        self.monthly_caption.setText('Рыночная стоимость')
        self.monthly_details.hide()
        self.report_chart.center_months = mode == 'monthly'
        self.report_chart.connect_sources = mode == 'monthly'
        self.report_months = []
        if mode == 'monthly':
            self.render_portfolio_months()
        elif mode == 'structure':
            self.set_structure(self.report_chart, structure, complete)
            amounts = [*structure, (CASH_CLASS, None)]
            self.fill(self.report_table, ('Класс активов', 'Оценка по данным банка'),
                      [(name, amount(value)) for name, value in amounts],
                      sort_values=[{1: value} for _, value in amounts])
            self.source.setText(self.source.text() + ' · свободный остаток не подтверждён')
        elif mode == 'cash':
            self.show_cash(self.report_table, observed)
        elif mode == 'concentration':
            self.render_concentration(self.account.currentData(), complete)
        else:
            if mode == 'margin':
                categories = tuple(MARGIN_TYPES.values())
                rows = self.dataset.events(self.account.currentData(), categories, self.start_date())
            else:
                rows, categories = (payouts, PAYOUTS) if mode == 'payouts' else (funding, FUNDING)
            self.set_line(self.report_chart, rows, categories)
            self.source.setText(self.source.text() + ' · график в ₽, таблица в валютах операций')
            self.fill(self.report_table, ('Дата', 'Счёт', 'Тип', 'Сумма по данным банка'),
                      [(f'{day:%d.%m.%Y}', name, category, amount(value, '₽' if code == 'RUB' else code or '₽'))
                       for day, name, category, code, value in rows],
                      sort_values=[{0: day, 3: (code or '', value) if value is not None else None}
                                   for day, _, _, code, value in rows])

    def set_technical_details(self, enabled):
        self.show_technical_details = enabled
        if self.report.currentData() == 'monthly' and self.report_table.columnCount() > 5:
            self.report_table.setColumnHidden(5, not enabled)

    def render_portfolio_months(self):
        key = self.account.currentData()
        source = 'checked'
        months, through = self.dataset.portfolio_months(key, self.start_date(), self.today(), history=source)
        self.report_months = months
        self.report_chart.mode = 'line'
        labels = [f'{row.month:%m.%y}' for row in months]
        self.report_chart.labels = labels
        categories = (
            ('Снимок Т-Банка', lambda row: not row.estimated),
            ('Расчётная оценка', lambda row: row.estimated and not row.unpriced),
            ('Оценённая часть', lambda row: row.estimated and row.unpriced),
        )
        self.report_chart.series = [
            (label, [row.value if matches(row) else None for row in months])
            for label, matches in categories if any(row.value is not None and matches(row) for row in months)
        ]
        self.funding_chart.labels = labels
        self.funding_chart.series = [('Пополнения', [row.deposits for row in months]),
                                     ('Выводы', [row.withdrawals for row in months])]
        self.fill(self.report_table, ('Месяц', 'Дата оценки', 'Стоимость', 'Пополнения', 'Выводы', 'Основание'),
                  [(f'{row.month:%m.%Y}', f'{row.valued_on:%d.%m.%Y}' if row.valued_on else '—',
                    amount(row.value), amount(row.deposits), amount(row.withdrawals), self.valuation_source(row))
                   for row in months], details=list(range(len(months))),
                  sort_values=[{0: row.month, 1: row.valued_on, 2: row.value, 3: row.deposits, 4: row.withdrawals}
                               for row in months])
        self.report_table.setColumnHidden(5, not getattr(self, 'show_technical_details', False))
        for i in range(self.report_table.topLevelItemCount()):
            item = self.report_table.topLevelItem(i)
            row = months[item.data(0, Qt.ItemDataRole.UserRole)]
            if row.api:
                details = 'Состав и деньги восстановлены по операциям Т-Банка. Возможны отличия по датам расчётов и корпоративным событиям.'
                if row.price_day:
                    details += f'\nКотировки по {row.price_day:%d.%m.%Y} · Мосбиржа и данные Т-Банка · курсы ЦБ на конец месяца'
                if row.unpriced:
                    details += '\nНесверенные позиции, деньги и инструменты без котировок исключены из суммы.'
                if row.opening_confirmed:
                    details = 'Первый отчёт банка подтверждает нулевые входящие остатки. Первые операции начались после конца месяца.'
                elif row.cash_checked:
                    details += '\nПрименены подтверждённые сверкой остатки или обязательства на конец месяца.'
                item.setToolTip(5, details)
            elif row.price_day is not None:
                details = f'Котировки Мосбиржи на {row.price_day:%d.%m.%Y} · курсы ЦБ на дату оценки'
                if row.replayed:
                    details += '\nОстатки по исполненным операциям. Сверено по двум отчётам Т-Банка.'
                    if row.unpriced:
                        details += '\nБез оценки могут быть бумаги без цены, срочные позиции и обязательства по РЕПО.'
                item.setToolTip(5, details)
        self.select_report_month(len(months) - 1)
        self.funding_chart.setAccessibleName('Пополнения и выводы в рублях по месяцам')
        note = ('Последняя оценка в каждом месяце' if key is not None else
                'Сумма оценок за последний общий день месяца')
        coverage = f'Рублёвые движения по {through:%d.%m.%Y}' if through else 'Полнота движений не подтверждена'
        if source != 'statements':
            note = 'История операций Т-Банка · расчётная оценка на конец месяца'
        self.source.setText(f'{note} · пунктир отмечает переход к неполной оценке · {coverage}')

    @staticmethod
    def valuation_source(row):
        if row.api:
            if row.value is None:
                return 'По API · оценки нет'
            if row.opening_confirmed:
                return 'Нулевой остаток при открытии'
            if row.cash_checked:
                return f'API-сверка · неполная ({row.unpriced})' if row.unpriced else 'API-сверка'
            return f'По API · без оценки: {row.unpriced}' if row.unpriced else 'По API · оценка'
        if row.value is None:
            return '—'
        if row.replayed:
            return f'По операциям · без оценки: {row.unpriced}' if row.unpriced else 'По операциям · сверено'
        if row.unpriced:
            return f'Частичная · без оценки: {row.unpriced}'
        return 'Отчёт и котировки' if row.estimated else 'Снимок Т-Банка'

    def select_report_month(self, index):
        if not 0 <= index < len(self.report_months):
            return
        item = next((self.report_table.topLevelItem(i) for i in range(self.report_table.topLevelItemCount())
                     if self.report_table.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == index), None)
        if item is None:
            return
        self.report_table.setCurrentItem(item)
        self.report_table.scrollToItem(item)
        self.report_month_changed(item)

    def report_month_changed(self, item, _previous=None):
        if item is None or not self.report_months:
            return
        index = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(index, int) or not 0 <= index < len(self.report_months):
            return
        row = self.report_months[index]
        day = f'{row.valued_on:%d.%m.%Y}' if row.valued_on else f'{row.month:%m.%Y}'
        source = f' · {self.valuation_source(row)}' if row.estimated else ''
        self.monthly_caption.setText(f'Рыночная стоимость · {day}{source}')
        self.monthly_value.setText(amount(row.value) if row.value is not None else 'Нет данных')
        self.monthly_details.setVisible(bool(row.missing_details))
        self.monthly_details.setText(f'Что не оценено ({len(row.missing_details)})')
        for chart in (self.report_chart, self.funding_chart):
            chart.active = index
            chart.update()

    def show_month_details(self):
        item = self.report_table.currentItem()
        index = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(index, int) or not 0 <= index < len(self.report_months):
            return
        row = self.report_months[index]
        if not row.missing_details:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f'Что не оценено · {row.month:%m.%Y}')
        dialog.resize(850, 440)
        layout = QVBoxLayout(dialog)
        caption = text_label(f'Без оценки: {row.unpriced}. В списке могут быть бумаги, контракты и денежные остатки.', 'Muted')
        caption.setWordWrap(True)
        layout.addWidget(caption)
        table = self.table(160)
        self.fill(table, ('Счёт', 'Инструмент или валюта', 'Причина'), [
            (account_label(account), instrument, reason) for account, instrument, reason in row.missing_details
        ])
        table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть')
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def render_concentration(self, key, complete):
        records = {}
        suggestions = []
        excluded = 0
        for _, position in self.dataset.position_records(key, None):
            kind = position.get('instrumentType')
            if kind not in ('share', 'bond', 'etf'):
                continue
            uid = position.get('instrumentUid') or position.get('figi')
            value, _, _, _ = position_valuation(position)
            if not uid or value is None or bank_money(position.get('currentPrice'))[0] != 'RUB':
                excluded += 1
                continue
            ticker = position.get('ticker') or position.get('figi') or uid
            aliases = set()
            for code in (ticker, uid, position.get('figi')):
                if code:
                    aliases.update(self.instrument_info.get((kind, code.upper()), ()))
            names = {label for label, _ in aliases if label.casefold() not in {ticker.casefold(), uid.casefold()}}
            label = (getattr(self.dataset, 'security_reference', {}).get(uid, {}).get('name')
                     or (next(iter(names)) if len(names) == 1 else self.dataset.instrument_name(ticker, uid, ())))
            suggestions.append((label, ticker, position.get('figi')))
            if not prefix_match(self.search.text(), label, ticker, position.get('figi')):
                continue
            _, previous = records.get(uid, (label, ZERO))
            records[uid] = label, previous + value
        self.search.set_choices(suggestions)
        ranked = sorted(records.values(), key=lambda row: (-row[1], row[0]))
        total = sum((value for _, value in ranked), ZERO)
        top = ranked[:5]
        if len(ranked) > 5:
            top.append(('Остальные бумаги', sum((value for _, value in ranked[5:]), ZERO)))
        self.set_structure(self.report_chart, top, bool(top))
        self.fill(self.report_table, ('Бумага', 'Рыночная оценка', 'Доля в оценённой части'),
                  [(name, amount(value), amount(value / total * 100 if total else None, '%'))
                   for name, value in ranked],
                  sort_values=[{1: value, 2: value / total if total else None} for _, value in ranked])
        note = ' · акции, облигации и фонды с рублёвой оценкой'
        if excluded:
            note += f' · без оценки: {excluded}'
        if not complete:
            note += ' · не все счета обновлены'
        self.source.setText(self.source.text() + note)

    def show_cash(self, table, observed):
        rows, keys = [], []
        for account, data in observed:
            for entry in data.get('cash_availability', {}).get('currencies', []):
                raw = [entry.get(field) for field in ('reported_balance', 'blocked', 'blocked_guarantee')]
                rows.append((account_label(account['name']), entry['currency'], *(money_text(value) for value in raw)))
                keys.append({column: (unit, value) if value is not None else None
                             for column, (unit, value) in enumerate(map(bank_money, raw), 2)})
        self.fill(table, ('Счёт', 'Валюта', 'Остаток банка', 'Блокировки', 'ГО'), rows, sort_values=keys)
