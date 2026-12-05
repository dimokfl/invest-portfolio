"""Companion compositions over the existing read-only portfolio controllers.

The ledger, row identities, account grouping and calculations remain owned by
PortfolioPage. This view only arranges its controls and data widgets.
"""
from PyQt6.QtCore import Qt, QSize, QEvent
from PyQt6.QtGui import QColor, QFont, QFontMetrics
from PyQt6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QStackedWidget, QTabBar, QTreeWidget, QTreeWidgetItem, QHeaderView,
    QScrollArea, QGridLayout, QSizePolicy,
    QComboBox,
)

from features.portfolio.account_summary import account_income, scope_summary
from features.portfolio.dossier import position_metrics
from features.portfolio.read_model import KINDS
from ui.dropdown import BelowComboBox
from ui.account_labels import account_label
from ui.companion import archive_button, archive_heading, archive_label_colors, is_archive
from ui.companion_art import icon, screen_mark
from ui.companion_accounts import AccountOverview, cash, signed
from ui.horizon import TOKENS
from ui.portfolio_page import ROLE, fmt, meta
from ui.position_details import full_type
from features.portfolio.bank_view import bank_money, quantity


def label(text='', name='CpHoldingText'):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def money(value, unit='₽'):
    return 'Не загружено' if value is None else fmt(value) + ' ' + unit


def panel(name='CpHoldingPanel'):
    frame = QFrame()
    frame.setObjectName(name)
    box = QVBoxLayout(frame)
    box.setContentsMargins(18, 16, 18, 16)
    box.setSpacing(12)
    return frame, box


class CompanionHoldings(QWidget):
    def __init__(self, controller, accounts=False):
        super().__init__(controller)
        self.page = controller
        self.accounts = accounts
        self._funding_widget = controller.account_content.widget(1) if accounts else None
        self._refreshing = False
        self.bank_data = None
        self.setObjectName('CpHoldings')
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 8, 0, 0)
        root.setSpacing(15 if accounts else 9)
        heading = QHBoxLayout()
        self.face = QLabel()
        face_size = 76 if accounts else 56
        self.face.setFixedSize(face_size, face_size)
        heading.addWidget(self.face)
        titles = QVBoxLayout()
        self.timestamp = label('Сохранённый портфель · отдельная копия данных', 'CpHoldingMuted')
        self.title = label('Счета' if accounts else 'Портфель', 'CpHoldingTitle')
        self.subtitle = label('Инвестиционные счета и их состояние.' if accounts else 'Ваши активы · отдельно по классам и счетам.')
        titles.addWidget(self.timestamp)
        self.timestamp.setVisible(accounts)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        self.bank_summary = label('', 'CpHoldingMuted')
        self.bank_summary.hide()
        titles.addWidget(self.bank_summary)
        heading.addLayout(titles, 1)
        self.reports = QPushButton('Открыть отчёты  →')
        self.reports.clicked.connect(controller.analytics_requested.emit)
        if not accounts:
            heading.addWidget(self.reports)
        else:
            self.reports.hide()
        root.addLayout(heading)

        tab_rail = QFrame()
        self.tab_rail = tab_rail
        tab_rail.setObjectName('CpHoldingTabRail')
        tab_layout = QHBoxLayout(tab_rail)
        tab_layout.setContentsMargins(3, 3, 3, 3)
        if accounts:
            self.sections = QTabBar()
            for text in ('Обзор счетов', 'Позиции счёта', 'Пополнения и выводы'):
                self.sections.addTab(text)
            self.sections.setExpanding(False)
            self.sections.setDrawBase(False)
            tab_layout.addWidget(self.sections)
        else:
            # All five asset classes keep their original stable tab identities.
            tab_layout.addWidget(controller.tabs)
        root.addWidget(tab_rail)

        filters = QGridLayout()
        self.filter_layout = filters
        self.filter_widgets = [controller.account]
        controller.account.show()
        if accounts:
            self.filter_widgets.append(controller.asset_class)
        self.filter_widgets.extend([controller.state, controller.search])
        self.density = BelowComboBox()
        self.density.addItem('Краткий реестр', False)
        self.density.addItem('Все столбцы', True)
        self.density.setCurrentIndex(0)
        self.density.setToolTip('Подробный режим сохраняет все столбцы исходного реестра, включая поля каждого класса.')
        self.filter_widgets.extend([self.density, controller.expand])
        if not accounts:
            self.narrow_classes = BelowComboBox()
            self.narrow_classes.setAccessibleName('Класс активов')
            for index in range(controller.tabs.count()):
                self.narrow_classes.addItem(controller.tabs.tabText(index), controller.tabs.tabData(index))
            self.narrow_classes.setCurrentIndex(controller.tabs.currentIndex())
            self.narrow_classes.currentIndexChanged.connect(controller.tabs.setCurrentIndex)
            controller.tabs.currentChanged.connect(self.narrow_classes.setCurrentIndex)
            self.narrow_classes.hide()
        for index, widget in enumerate(self.filter_widgets):filters.addWidget(widget, 0, index)
        root.addLayout(filters)
        self.position_filters = [controller.state, controller.search, self.density, controller.expand]
        if accounts:
            self.position_filters.append(controller.asset_class)

        self.body = QStackedWidget()
        root.addWidget(self.body, 1)
        positions = QWidget()
        position_box = QHBoxLayout(positions)
        position_box.setContentsMargins(0, 0, 0, 0)
        position_box.setSpacing(16)
        table_panel, table_box = panel()
        self.table_heading = label('Реестр активов', 'CpHoldingSection')
        table_box.addWidget(self.table_heading)
        table_box.addWidget(controller.tree, 1)
        table_box.addWidget(controller.empty_state)
        self.table_note = label('Выберите бумагу для просмотра справа. Раскройте строку, чтобы увидеть остатки по счетам.', 'CpHoldingMuted')
        table_box.addWidget(self.table_note)
        position_box.addWidget(table_panel, 1)
        self.security_panel, security = panel('CpHoldingInspector')
        self.security_panel.setMinimumWidth(320)
        self.security_panel.setMaximumWidth(350)
        self.security_title = label('Выберите бумагу', 'CpHoldingSection')
        self.security_identity = label('', 'CpHoldingMuted')
        security.addWidget(self.security_title)
        security.addWidget(self.security_identity)
        self.bank_position = label('', 'CpAccountDetail')
        self.bank_position.hide()
        security.addWidget(self.bank_position)
        self.security_terms = label('', 'CpAccountDetail')
        self.security_terms.hide()
        security.addWidget(self.security_terms)
        self.security_tabs = self.page.details.tabs
        self.security_tabs.tabBar().setObjectName('CpInspectorTabs')
        self.security_tabs.setAccessibleName('Операции по бумаге')
        self.security_tabs.setMinimumHeight(250 if accounts else 125)
        self.parameter_host = QWidget(self)
        self.parameter_host.hide()
        self.parameter_layout = QVBoxLayout(self.parameter_host)
        self.ledger_host = QWidget()
        self.ledger_layout = QVBoxLayout(self.ledger_host)
        self.ledger_layout.setContentsMargins(0, 0, 0, 0)
        security.addWidget(self.ledger_host, 1)
        self.attach_inline_details()
        position_box.addWidget(self.security_panel)
        self.body.addWidget(positions)

        self.summary_panel, summary = panel('CpHoldingSummary')
        shelf_header = QHBoxLayout()
        self.shelf_caption = label('', 'CpAccountLegendName')
        shelf_header.addWidget(self.shelf_caption, 1)
        shelf_header.addWidget(controller.receipt_check)
        self.more_summary = QPushButton('ⓘ')
        self.more_summary.setObjectName('CpShelfInfo')
        self.more_summary.setAccessibleName('Как читать сводку')
        self.more_summary.setToolTip('Как читать сводку')
        self.more_summary.setCheckable(True)
        shelf_header.addWidget(self.more_summary)
        summary.addLayout(shelf_header)
        self.summary_values = []
        self.summary_change = label('', 'CpShelfChange')
        self.summary_change.setProperty('financialTone', 'neutral')
        summary_row = QGridLayout()
        summary_row.setHorizontalSpacing(14)
        summary_row.setVerticalSpacing(10)
        for index in range(6):
            cell = QVBoxLayout()
            cell.setSpacing(2)
            cap, value = label('', 'CpAccountDetail'), label('', 'CpAccountFigure')
            cell.addWidget(cap)
            cell.addWidget(value)
            if index == 2:
                cell.addWidget(self.summary_change)
            row, column = divmod(index, 3)
            summary_row.addLayout(cell, row, column)
            summary_row.setAlignment(cell, Qt.AlignmentFlag.AlignTop)
            summary_row.setColumnStretch(column, 1)
            self.summary_values.append((cap, value))
        summary.addLayout(summary_row)
        self.funding_breakdown = label('', 'CpAccountDetail')
        summary.addWidget(self.funding_breakdown)
        self.footnote = label('', 'CpAccountDetail')
        self.footnote.hide()
        self.more_summary.toggled.connect(self.footnote.setVisible)
        summary.addWidget(self.footnote)
        if accounts:
            root.insertWidget(root.indexOf(self.body), self.summary_panel)
            self._build_accounts()
            self.sections.currentChanged.connect(self._section_changed)
            controller.account.currentIndexChanged.connect(self._account_changed)
        else:
            # As in I-P-BONDS: the dossier begins beside the heading and spans
            # the whole register, rather than occupying a short table cell.
            position_box.removeWidget(self.security_panel)
            top_items = [root.takeAt(0) for _ in range(4)]
            top = QWidget()
            top_row = QHBoxLayout(top)
            top_row.setContentsMargins(0, 0, 0, 0)
            top_row.setSpacing(12)
            left = QVBoxLayout()
            left.setSpacing(9)
            for box in (table_box, security, summary):
                box.setContentsMargins(14, 10, 14, 10)
                box.setSpacing(6)
            summary_row.setVerticalSpacing(5)
            controller.tree.setIndentation(12)
            controller.tree.setProperty('companionRegister', True)
            controller.tree.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
            self.security_tabs.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
            self.table_note.hide()
            self.table_heading.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
            controller.tree.setToolTip('Выберите бумагу для просмотра справа. Раскройте строку, чтобы увидеть остатки по счетам.')
            for item in top_items:
                if item.widget():
                    if item.widget() is self.body:
                        left.addWidget(self.summary_panel)
                    left.addWidget(item.widget(), 1 if item.widget() is self.body else 0)
                elif item.layout():
                    left.addLayout(item.layout())
            top_row.addLayout(left, 1)
            top_row.addWidget(self.security_panel)
            root.insertWidget(0, top, 1)
            filters.removeWidget(controller.search)
            self.filter_widgets.remove(controller.search)
            table_box.removeWidget(self.table_heading)
            table_toolbar = QHBoxLayout()
            self.table_toolbar = table_toolbar
            table_toolbar.addWidget(self.table_heading)
            table_toolbar.addWidget(controller.search, 1)
            table_box.insertLayout(0, table_toolbar)
            for control in (controller.account, controller.state, self.density, self.narrow_classes):
                control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                control.setMinimumContentsLength(10)
        controller.tree.itemSelectionChanged.connect(self.refresh_security)
        self.density.currentIndexChanged.connect(self.size_columns)
        controller._companion_view = self
        controller.tree.outline.hide()
        if accounts:
            self.setMinimumHeight(790)
        controller.tree.setMinimumHeight(180 if accounts else 92)
        self.list_widget = QScrollArea()
        self.list_widget.setWidgetResizable(True)
        self.list_widget.setFrameShape(QFrame.Shape.NoFrame)
        self.list_widget.setWidget(self)
        self.list_widget.viewport().installEventFilter(self)
        controller.workspace.addWidget(self.list_widget)
        controller.workspace.setCurrentWidget(self.list_widget)
        self.set_theme(controller._theme)
        self.refresh()
        if accounts:
            self._section_changed(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, 'filter_widgets'):return
        width = self.list_widget.viewport().width() if hasattr(self, 'list_widget') else self.width()
        self._arrange_filters(width)

    def eventFilter(self, watched, event):
        if hasattr(self, 'list_widget') and watched is self.list_widget.viewport() and event.type() == QEvent.Type.Resize:
            self._arrange_filters(event.size().width())
        return super().eventFilter(watched, event)

    def _arrange_filters(self, width):
        if not self.accounts:
            narrow = width < 920
            self.reports.setVisible(width >= 1040)
            self.subtitle.setVisible(not narrow)
            self.tab_rail.setVisible(not narrow)
            self.narrow_classes.setVisible(narrow)
            self.table_heading.setVisible(not narrow)
            self.security_panel.setFixedWidth(340 if narrow else 348)
            columns = self.page.columns()
            if self.bank_data is not None and self.page.tree.columnCount() == len(columns) + 2:
                self.page.tree.setColumnHidden(len(columns) + 1, not self.density.currentData() and width < 1040)
        else:
            narrow = width < 1050
        fields = self.filter_widgets
        if narrow and not self.accounts:
            fields = [self.narrow_classes, self.page.account, self.page.state]
        columns = (2 if self.accounts else 3) if narrow else len(fields)
        arrangement = (columns, len(fields))
        if getattr(self, '_filter_arrangement', None) == arrangement:
            return
        self._filter_arrangement = arrangement
        for widget in self.filter_widgets:
            self.filter_layout.removeWidget(widget)
        if not self.accounts:
            self.filter_layout.removeWidget(self.narrow_classes)
            for control in (self.density, self.page.expand):
                self.table_toolbar.removeWidget(control)
                if narrow:
                    self.table_toolbar.addWidget(control)
            self._refresh_breakdown_visibility()
        for col in range(self.filter_layout.columnCount()):
            self.filter_layout.setColumnStretch(col, 0)
        for index, widget in enumerate(fields):
            self.filter_layout.addWidget(widget, index // columns, index % columns)
            self.filter_layout.setColumnStretch(index % columns, 1)

    def _refresh_breakdown_visibility(self):
        text = self.funding_breakdown.text()
        narrow = not self.accounts and not self.tab_rail.isVisibleTo(self)
        self.funding_breakdown.setVisible(bool(text) and not narrow)
        self.summary_panel.setToolTip(text if narrow else '')

    def _build_accounts(self):
        self.account_overview = AccountOverview(self.page, panel, label)
        self.body.addWidget(self.account_overview)
        self.body.addWidget(self._funding_widget)
        self.page.cash_chart_area.hide()

    def _account_changed(self, *_):
        index = next((i for i in range(self.page.account_tabs.count()) if self.page.account_tabs.tabData(i) == self.page.account.currentData()), 0)
        self.page.account_tabs.blockSignals(True)
        self.page.account_tabs.setCurrentIndex(index)
        self.page.account_tabs.blockSignals(False)
        self.page._render_cash()
        self.refresh()

    def _section_changed(self, index):
        self.body.setCurrentIndex({0: 1, 1: 0, 2: 2}[index])
        self.page.tree.setVisible(index == 1)
        self.page.account.setVisible(index != 0)
        self.summary_panel.setVisible(index != 0)
        for widget in self.position_filters:
            widget.setVisible(index == 1)
        self.page.section_tabs.blockSignals(True)
        self.page.section_tabs.setCurrentIndex(1 if index == 2 else 0)
        self.page.section_tabs.blockSignals(False)
        if index == 2:
            self.page._render_cash()
        self.refresh()

    def _refresh_shelf(self, kind, account):
        page = self.page
        ledger = getattr(page, 'cash_flows', getattr(page, '_companion_flows', None))
        funds = ledger.total(account) if ledger is not None else None
        funding = self.accounts and self.sections.currentIndex() == 2
        self.shelf_caption.setText(page.account.currentText() + (' · движение денег' if funding else ' · сводка'))
        breakdown = []
        self.summary_change.setVisible(not funding)
        if funding:
            rows = [
                ('Внесено', cash(funds['incoming'] if funds['count'] else None)),
                ('Выведено', cash(funds['outgoing'] if funds['count'] else None)),
                ('Внесено за вычетом выводов', cash(funds['net'])),
                ('Денежные операции', str(funds['count'])),
            ]
            if account is None:
                for entry in page.model.accounts:
                    flow = ledger.total(entry['id'])
                    value = cash(flow['incoming'] if flow['count'] else None)
                    breakdown.append(f"{account_label(entry['name'])} · {value}")
            self.footnote.setText('Суммы за всю сохранённую историю. Внесено за вычетом выводов — вклад деньгами, а не остаток на счёте.')
        else:
            metrics = self.metrics
            earnings = account_income(page.model, account, metrics['trade'], kind)
            amount = lambda key: metrics[key]['amount']
            delta, percent = amount('delta'), amount('percent')
            change = 'Нет сопоставимой оценки'
            if delta is not None:
                change = signed(delta, ' ₽')
                if percent is not None:
                    change += ' / ' + signed(percent, '%')
            self.summary_change.setText(change)
            tone = 'positive' if delta is not None and delta > 0 else 'negative' if delta is not None and delta < 0 else 'neutral'
            if self.summary_change.property('financialTone') != tone:
                self.summary_change.setProperty('financialTone', tone)
                style = self.summary_change.style()
                style.unpolish(self.summary_change)
                style.polish(self.summary_change)
            trade = cash(amount('trade'))
            note = 'Итог до налога складывается из результата сделок и полученных купонов и дивидендов.'
            if not earnings['result_complete'] or not metrics['value']['complete']:
                note += ' Часть операций или оценок требует сверки.'
            self.footnote.setText(note)
            rows = [
                ('Действующие / архивные', f"{amount('positions')} / {amount('archive')}"),
                ('Внесено за вычетом выводов', cash(funds['net'] if funds else None)),
                ('Активы · покупка ' + cash(amount('cost')), cash(amount('value'))),
                ('Купоны и дивиденды', cash(earnings['paid'])),
                ('Результат сделок', trade),
                ('Итог до налога', cash(earnings['result'])),
            ]
            if earnings['paid'] is not None:
                breakdown.append('Купоны ' + cash(earnings['coupons']))
                breakdown.append('Дивиденды ' + cash(earnings['dividends']))
            if kind != 'all':
                breakdown.append('Взносы относятся ко всему счёту')
        for index, (caption, value) in enumerate(self.summary_values):
            visible = index < len(rows)
            caption.setVisible(visible)
            value.setVisible(visible)
            if visible:
                heading, amount_text = rows[index]
                caption.setText(heading)
                value.setText(amount_text)
        self.funding_breakdown.setText('    •    '.join(breakdown))
        self._refresh_breakdown_visibility()

    def refresh(self):
        if self._refreshing:
            return
        self._refreshing = True
        try:
            page = self.page
            kind = 'all' if self.accounts else page.kind
            self.metrics = scope_summary(page.model, kind, page.account.currentData(), getattr(page, 'cash_flows', None))
            self.title.setText('Счета' if self.accounts else KINDS.get(kind, 'Портфель'))
            self.refresh_bank_summary()
            self.table_heading.setText(('Позиции · ' + page.account.currentText()) if self.accounts else KINDS.get(kind, 'Все активы'))
            if self.accounts and self.sections.currentIndex() == 0:
                self.account_overview.refresh(self.metrics)
            else:
                self._refresh_shelf(kind, page.account.currentData())
            self.refresh_security()
            self.size_columns()
        finally:
            self._refreshing = False

    def refresh_security(self):
        item = self.page.tree.currentItem()
        row = item.data(0, ROLE) if item else None
        matches = list(self.bank_data.comparison_positions(row)) if self.bank_data is not None and row else []
        observed = []
        for account, entry in matches:
            qty = quantity(entry.get('quantity'))
            currency, value = bank_money(entry.get('currentPrice'))
            qty_text = '—' if qty is None else f'{qty:f}'.replace('.', ',')
            quote = 'цена недоступна' if value is None else money(value, '₽' if currency == 'RUB' else currency)
            observed.append(f'{account} · {qty_text} · {quote}')
        self.bank_position.setText('Т-Банк\n' + '\n'.join(observed) if observed else '')
        self.bank_position.setVisible(bool(observed))
        self.security_tabs.setEnabled(row is not None)
        tabs = self.security_tabs
        inline = tabs.parentWidget() is self.ledger_host
        if inline:
            tabs.setTabVisible(2, False)
            kind = row['kind'] if row else None
            tabs.setTabVisible(1, kind in ('bond', 'stock', 'future'))
            if kind in ('bond', 'stock', 'future'):
                name = 'Вариационная маржа' if kind == 'future' else 'Выплаты'
                tabs.setTabText(1, f'{name} ({self.page.details.payments.topLevelItemCount()})')
        if row is None:
            self.security_title.setText('Нет выбранной бумаги')
            self.security_identity.clear()
            self.security_terms.hide()
            return
        self.security_title.setText(str(row['name']))
        ticker = row.get('ticker')
        position = [label for label in (ticker if ticker != row['name'] else None, KINDS[row['kind']], row.get('unit')) if label]
        self.security_identity.setText(' · '.join(position))
        legs = row.get('detail_legs', row['legs'])
        fields = []
        if row['kind'] == 'bond':
            coupon = full_type('coupon_type', meta(legs, 'coupon_type'))
            fields = [('Купон', coupon), ('Погашение', meta(legs, 'maturity_date'))]
        elif row['kind'] in ('option', 'future'):
            fields = [('Базовый актив', meta(legs, 'base_asset')), ('Экспирация', meta(legs, 'expiry_date'))]
            if row['kind'] == 'option':
                fields += [('Тип', meta(legs, 'option_type'))]
        terms = ' · '.join(f'{title}: {value}' for title, value in fields if value not in ('—', '', None))
        self.security_terms.setText(terms)
        self.security_terms.setVisible(bool(terms))

    def refresh_bank_summary(self):
        bank = self.bank_data
        if bank is None:
            self.bank_summary.hide()
            return
        key = bank.ledger_key(self.page.account.currentData())
        value = bank.total(key, 'totalAmountPortfolio')
        count = len(bank.positions(key, None))
        text = bank.snapshot_label(key)
        if value is not None:
            text += f' · стоимость портфеля {money(value)} · строк позиций всего {count}'
        short = f'Т-Банк · {money(value)} · {count} позиций' if value is not None else bank.snapshot_label(key)
        self.bank_summary.setText(text if self.accounts or bank.snapshot_summary(key) else short)
        self.bank_summary.setToolTip(text)
        self.bank_summary.show()

    def size_columns(self, *_):
        page = self.page
        if not hasattr(page, 'tree'):
            return
        columns = page.columns()
        extra = len(columns)
        bank_column = extra + 1 if self.bank_data is not None else None
        page.tree.setColumnCount(extra + 1 + (bank_column is not None))
        page.tree.headerItem().setText(extra, 'Стоимость\nпо снимку')
        page.tree.headerItem().setData(extra, ROLE, 'snapshot_value')
        page.tree.header().setSectionResizeMode(extra, QHeaderView.ResizeMode.Interactive)
        if bank_column is not None:
            page.tree.headerItem().setText(bank_column, 'Цена\nТ-Банка')
            page.tree.headerItem().setData(bank_column, ROLE, 'bank_price')
            page.tree.header().setSectionResizeMode(bank_column, QHeaderView.ResizeMode.Interactive)
        from PyQt6.QtWidgets import QTreeWidgetItemIterator
        iterator = QTreeWidgetItemIterator(page.tree)
        while iterator.value():
            item = iterator.value()
            row = item.data(0, ROLE)
            if row:
                val = position_metrics(row)['value']
                unit = row.get('unit')
                item.setText(extra, money(val, unit) if unit else 'Валюта неизвестна')
                item.setData(extra, ROLE + 1, val)
                item.setFont(extra, item.font(1))
                item.setForeground(extra, QColor(TOKENS[page._theme]['text']))
                item.setTextAlignment(extra, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setToolTip(extra, 'Сохранённая оценка текущего остатка. Без свободных денег и НКД. Единицы производных не подменяются рублями.')
                if bank_column is not None:
                    prices = {bank_money(position.get('currentPrice'))
                              for _, position in self.bank_data.comparison_positions(row)}
                    currency, price = next(iter(prices)) if len(prices) == 1 else (None, None)
                    item.setText(bank_column, money(price, '₽' if currency == 'RUB' else currency)
                                 if price is not None else '—')
                    item.setData(bank_column, ROLE + 1, price)
                    item.setTextAlignment(bank_column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    item.setToolTip(bank_column, 'Цена из снимка Т-Банка при однозначном совпадении бумаги и счёта.')
                if not item.text(1) and item.parent() is not None:
                    item.setText(1, account_label(row.get('display_account', '')))
            iterator += 1
        detailed = self.density.currentData()
        page.tree.setProperty('detailedHoldingsRegister', bool(detailed))
        name_column = next(i for i, (key, _) in enumerate(columns) if key == 'name')
        iterator = QTreeWidgetItemIterator(page.tree)
        while iterator.value():
            item = iterator.value()
            for column in range(page.tree.columnCount()):
                alignment = Qt.AlignmentFlag.AlignLeft if column == name_column else Qt.AlignmentFlag.AlignHCenter
                item.setTextAlignment(column, alignment | Qt.AlignmentFlag.AlignVCenter)
            iterator += 1
        for column in range(page.tree.columnCount()):
            alignment = Qt.AlignmentFlag.AlignLeft if column == name_column else Qt.AlignmentFlag.AlignHCenter
            page.tree.headerItem().setTextAlignment(column, alignment | Qt.AlignmentFlag.AlignVCenter)
        for index, (key, _) in enumerate(columns):
            page.tree.setColumnHidden(index, not detailed and key not in ('ordinal', 'name', 'qty'))
        widths = {i: (280 if key == 'name' else 115) for i, (key, _) in enumerate(columns)} | {extra: 185}
        page.tree.setColumnHidden(extra, False)
        if bank_column is not None:
            widths[bank_column] = 130
            page.tree.setColumnHidden(bank_column, not detailed and self.list_widget.viewport().width() < 1040)
        page.column_layout.configure(widths)
        page.tree.setColumnWidth(extra, 185)
        if bank_column is not None:
            page.tree.setColumnWidth(bank_column, 130)
        if hasattr(page.tree, 'companion_columns'):
            page.tree.companion_columns.schedule()

    def attach_inline_details(self):
        details = self.page.details
        details.setProperty('companionFullPage', True)
        details.setProperty('companionInline', True)
        details.setProperty('companionDossier', False)
        details.summary_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for table in (details.trades, details.payments):
            table.setProperty('companionDossierLedger', False)
            if hasattr(table, 'companion_columns'):
                table.companion_columns.schedule()
        details.set_compact(False)
        self.parameter_layout.addWidget(details.summary_area)
        self.ledger_layout.addWidget(details.tabs)
        details.tabs.setTabVisible(2, False)
        self.refresh_security()
        details.summary_area.show()
        details.tabs.show()
        self._fit_inline_ledger_columns()
        details.refresh_summary_geometry()

    def _fit_inline_ledger_columns(self):
        details = self.page.details
        for table in (details.trades, details.payments):
            font = QFont(table.font())
            font.setPixelSize(14)
            metrics = QFontMetrics(font)
            action = 'Погашение' if table is details.trades else 'Дивиденд'
            date_width = metrics.horizontalAdvance('30.12.2026') + 12
            action_width = metrics.horizontalAdvance(action) + 10
            amount_width = metrics.horizontalAdvance('−1 234 567,89') + 12
            table.setProperty('readableColumnMinimums', {1: date_width, 2: action_width})
            amount_column = 5 if table is details.trades else 4
            table.proportional_columns.configure({1: date_width, 2: action_width, amount_column: amount_width})

    def focus_inline(self):
        self.attach_inline_details()
        self.page.workspace.setCurrentWidget(self.list_widget)
        self.reveal_selection()
        self.security_tabs.setFocus(Qt.FocusReason.OtherFocusReason)

    def reveal_selection(self):
        item = self.page.tree.currentItem()
        if item is not None:
            self.page.tree.scrollToItem(item)

    def open_details(self):
        if not self.page.tree.currentItem():
            return
        self.page.details.setProperty('companionInline', False)
        self.page.details.setProperty('companionDossier', True)
        self.page._show_details()
        self.page.details.tabs.setTabVisible(1, True)
        if not hasattr(self.page, '_companion_security'):
            from ui.companion_security import CompanionSecurity
            self.page._companion_security = CompanionSecurity(self)
            self.page.workspace.addWidget(self.page._companion_security)
        card = self.page._companion_security
        card.ledger_panel.layout().addWidget(self.page.details.tabs, 1)
        card.attach_summary()
        card.show_position(self.page.tree.currentItem().data(0, ROLE))
        self.page.workspace.setCurrentWidget(card)

    def set_theme(self, theme):
        c = TOKENS[theme]
        light = theme.endswith('_light')
        material = ('qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FFFAF6,stop:1 #F6EFE7)' if light else 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #2C4934,stop:1 #18392B)')
        archive = is_archive(theme)
        selected, ink = ('#BF7855', '#FFF9F0') if light else ('#D49A70', '#183426')
        if archive:
            material = c['inspector']
            selected, ink = archive_button(theme), archive_label_colors(theme)[1]
        self.setStyleSheet(
            'QWidget#CpHoldings {background:transparent;}'
            'QWidget#CpHoldings QLabel {background:transparent;color:' + c['text'] + ';font-size:14px;}'
            'QWidget#CpHoldings QLabel#CpHoldingTitle {font-size:30px;font-weight:700;}'
            'QWidget#CpHoldings QLabel#CpHoldingSection {font-size:20px;font-weight:600;}'
            'QWidget#CpHoldings QLabel#CpHoldingValue {font-size:23px;font-weight:700;}'
            'QWidget#CpHoldings QLabel#CpAccountLegendName {font-size:15px;font-weight:700;}'
            'QWidget#CpHoldings QLabel#CpAccountDetail {font-size:13px;color:' + c['muted'] + ';}'
            'QWidget#CpHoldings QLabel#CpAccountFigure {font-size:23px;font-weight:700;}'
            'QWidget#CpHoldings QLabel#CpShelfChange {font-size:13px;font-weight:600;color:' + c['muted'] + ';}'
            'QWidget#CpHoldings QLabel#CpShelfChange[financialTone="positive"] {color:' + c['positive'] + ';}'
            'QWidget#CpHoldings QLabel#CpShelfChange[financialTone="negative"] {color:' + c['negative'] + ';}'
            'QWidget#CpHoldings QLabel#CpHoldingMuted {font-size:12px;color:' + c['muted'] + ';}'
            'QFrame#CpHoldingPanel,QFrame#CpHoldingInspector {background:' + material + ';border:1px solid ' + c['border'] + ';border-radius:19px;}'
            'QFrame#CpHoldingSummary {background:' + c['secondary'] + ';border:1px solid ' + c['border'] + ';border-radius:18px;}'
            'QFrame#CpHoldingTabRail {background:' + c['field'] + ';border:1px solid ' + c['border'] + ';border-radius:16px;}'
            'QWidget#CpHoldings QTreeWidget {background:transparent;alternate-background-color:' + c['alternate'] + ';border:0;font-size:15px;outline:0;}'
            'QWidget#CpHoldings QTreeWidget::item {padding:12px 8px;border:0;border-bottom:1px solid ' + c['divider'] + ';}'
            'QWidget#CpHoldings QTreeWidget[companionRegister="true"]::item {padding:7px 5px;}'
            'QWidget#CpHoldings QTreeWidget::item:selected {background:' + c['selected'] + ';color:' + c['selected_text'] + ';}'
            'QWidget#CpHoldings QHeaderView::section {background:transparent;color:' + c['text'] + ';border:0;padding:6px;font-size:12px;}'
            'QWidget#CpHoldings QScrollArea,QWidget#CpHoldings QStackedWidget {background:transparent;border:0;}'
            'QWidget#CpHoldings QTabBar::tab {background:' + c['secondary'] + ';border:0;padding:10px 17px;color:' + c['text'] + ';}'
            'QWidget#CpHoldings QTabBar#CpInspectorTabs::tab {padding:7px 9px;font-size:14px;}'
            'QPushButton#CpShelfInfo {padding:1px 5px;min-height:22px;max-width:24px;border:0;font-size:15px;}'
            'QWidget#CpHoldings QTabWidget::pane {border:0;}'
            'QWidget#CpHoldings QTreeWidget#TradesLedger::item,QWidget#CpHoldings QTreeWidget#PaymentsLedger::item {padding:7px 3px;}'
            'QWidget#CpHoldings QTabBar::tab:selected {background:' + selected + ';color:' + ink + ';border-radius:' + ('5px' if archive else '12px') + ';}'
            'QFrame#CpHoldingTabRail QTabBar::tab:!selected {background:transparent;}'
            'QFrame#CpHoldingTabRail QTabBar#AssetClassTabs::tab {padding:7px 8px;font-size:14px;}'
            'QFrame#CpHoldingTabRail QTabBar::tab:!selected:hover {background:' + c['hover'] + ';}'
            + (
                'QFrame#CpHoldingPanel,QFrame#CpHoldingInspector,QFrame#CpHoldingSummary,QFrame#CpHoldingTabRail {border-radius:6px;}'
                'QLabel#CpHoldingTitle,QLabel#CpHoldingSection {font-family:Georgia;}'
                'QWidget#CpHoldings QLabel#CpHoldingTitle {color:' + archive_heading(theme) + ';}'
                if archive else ''
            )
        )
        if self.accounts:
            for i, kind in enumerate(('accounts', 'portfolio', 'operations')):
                self.sections.setTabIcon(i, icon(kind, theme))
            self.account_overview.set_theme(theme)
        self.face.setPixmap(screen_mark('portfolio', theme).scaled(self.face.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))
        self.reports.setIcon(icon('analytics', theme))
        self.refresh_security()
        if hasattr(self.page, '_companion_security'):
            self.page._companion_security.set_theme(theme)
