"""Inline instrument card, following Companion's I-DETAIL composition.

The existing PositionDetails still owns every operation, receipt and parameter.
Only its presentation widgets move; no second financial ledger is constructed.
"""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QFontMetrics
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QSplitter, QScrollArea, QFrame

from features.portfolio.dossier import position_metrics
from features.portfolio.read_model import KINDS
from ui.account_labels import account_label
from ui.companion import is_archive
from ui.companion_art import mascot
from ui.companion_holdings import label, panel, money
from ui.portfolio_page import fmt


class CompanionSecurity(QScrollArea):
    def __init__(self, owner):
        super().__init__(owner.page)
        self.owner = owner
        self.page = owner.page
        self.setObjectName('CpSecurityScroll')
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.content = QWidget()
        self.content.setObjectName('CpSecurity')
        self.setWidget(self.content)
        root = QVBoxLayout(self.content)
        self.page_layout = root
        root.setContentsMargins(0, 8, 0, 0)
        root.setSpacing(16)
        self.back = QPushButton('← К реестру')
        self.back.clicked.connect(self.return_to_list)
        root.addWidget(self.back, 0, Qt.AlignmentFlag.AlignLeft)
        heading = QHBoxLayout()
        self.friend = QLabel()
        self.friend.setPixmap(mascot())
        self.friend.setFixedSize(76, 76)
        heading.addWidget(self.friend)
        identity = QVBoxLayout()
        identity.setSpacing(5)
        self.title = label('', 'CpHoldingTitle')
        self.subtitle = label('', 'CpHoldingMuted')
        identity.addWidget(self.title)
        identity.addWidget(self.subtitle)
        heading.addLayout(identity, 1)
        root.addLayout(heading)

        self.accounts_panel, self.accounts_box = panel('CpHoldingSummary')
        root.addWidget(self.accounts_panel)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(14)
        self.ledger_panel, ledger = panel()
        self.ledger_panel.setMinimumWidth(360)
        ledger.addWidget(label('История бумаги', 'CpHoldingSection'))
        ledger.addWidget(self.page.details.tabs, 1)
        self.page.details.tabs.show()
        left = QWidget()
        left.setObjectName('CpSecurityDocuments')
        self.documents = QVBoxLayout(left)
        self.documents.setContentsMargins(0, 0, 0, 0)
        self.documents.addWidget(self.ledger_panel, 1)
        self.splitter.addWidget(left)
        self.parameters, self.parameter_box = panel('CpHoldingInspector')
        self.parameters.setMinimumWidth(275)
        self.parameters.setMaximumWidth(380)
        self.parameter_box.addWidget(label('Параметры и результат', 'CpHoldingSection'))
        self.attach_summary()
        self.splitter.addWidget(self.parameters)
        self.splitter.setSizes([880, 345])
        root.addWidget(self.splitter, 1)
        self.note = label('', 'CpHoldingMuted')
        root.addWidget(self.note)
        self.page.details.setProperty('companionFullPage', True)
        self.page.details.refresh_summary_geometry()
        self.set_theme(self.page._theme)

    def attach_summary(self):
        area = self.page.details.summary_area
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.parameter_box.addWidget(area, 1)
        area.show()

    def show_position(self, row):
        self.row = row
        self.page.details.set_compact(False)
        self.title.setText(str(row['name']))
        legs = row.get('detail_legs', row['legs'])
        currency = row.get('unit') or 'единица цены не подтверждена'
        self.subtitle.setText(KINDS[row['kind']] + ' · ' + str(row.get('ticker') or 'Тикер не задан') + ' · ' + currency)
        self.back.setText('← ' + ('К позициям счёта' if self.owner.accounts else 'К реестру') + ' · ' + self.page.account.currentText())
        while self.accounts_box.count():
            item = self.accounts_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        strip = QWidget()
        strip.setStyleSheet('background:transparent;')
        accounts = QHBoxLayout(strip)
        accounts.setContentsMargins(0, 0, 0, 0)
        accounts.setSpacing(24)
        groups = row.get('accounts') or [row]
        for group in groups:
            scoped = {**row, **group}
            value = position_metrics(scoped)['value']
            cell = QVBoxLayout()
            cell.setSpacing(5)
            name = group.get('display_account') or group.get('name') if group is not row else None
            if not name:
                name = ', '.join(sorted({account_label(leg['account_name']) for leg in legs}))
            cell.addWidget(label(account_label(name), 'CpHoldingMuted'))
            cell.addWidget(label(fmt(scoped['qty'], 4).rstrip('0').rstrip(',') + ' ед.  ·  ' + money(value, scoped.get('unit') or 'единица неизвестна'), 'CpHoldingSection'))
            accounts.addLayout(cell, 1)
        self.accounts_box.addWidget(strip)
        self.note.setText(self.page.details.note.text() + ' Цены — сохранённые, подключение к брокеру не выполнялось.')
        self._readable_ledgers()

    def return_to_list(self):
        self.page.show_list()
        self.page.tree.setFocus(Qt.FocusReason.BacktabFocusReason)

    def set_theme(self, theme):
        archive = is_archive(theme)
        self.friend.setVisible(not archive)
        target = self.documents if archive else self.page_layout
        if target.indexOf(self.accounts_panel) < 0:
            current = self.page_layout if archive else self.documents
            current.removeWidget(self.accounts_panel)
            target.insertWidget(0 if archive else self.page_layout.indexOf(self.splitter), self.accounts_panel)
        inherited = self.owner.styleSheet().replace('CpHoldings', 'CpSecurity')
        self.setStyleSheet(inherited +
                           'QScrollArea#CpSecurityScroll,QWidget#CpSecurityDocuments {background:transparent;border:0;} '
                           'QScrollArea#CpSecurityScroll > QWidget {background:transparent;}')
        self._readable_ledgers()

    def _readable_ledgers(self):
        if self.page.details.tabs.parentWidget() is not self.ledger_panel:
            return
        for table in (self.page.details.trades, self.page.details.payments):
            table.setMinimumHeight(260)
            font = QFont(table.font())
            font.setPixelSize(getattr(self.page.details, '_font_px', 17))
            fm = QFontMetrics(font)
            values = {0: fm.horizontalAdvance('9999') + 20, 1: fm.horizontalAdvance('30.12.2026') + 28}
            if table is self.page.details.trades:
                samples = {2: 'Покупка', 3: '123 456,0000', 4: '123 456,78', 5: '1 234 567,89', 6: '12 345,67', 7: '12 345,67', 8: 'Цена × количество'}
            else:
                samples = {2: 'Дивиденд', 3: 'Облигационный', 4: '1 234 567,89 ₽'}
            values.update({i: fm.horizontalAdvance(text) + 28 for i, text in samples.items()})
            table.setProperty('readableColumnMinimums', values)
            table.setProperty('companionDossierLedger', True)
            if hasattr(table, 'companion_columns'):
                table.companion_columns.schedule()
            else:
                table.proportional_columns.apply()
