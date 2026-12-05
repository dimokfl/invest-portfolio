"""Диалоги добавления/ручного ввода/редактирования."""
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLineEdit, QDialogButtonBox, QMessageBox, QDoubleSpinBox,
    QSpinBox, QComboBox, QDateEdit, QLabel, QPushButton, QCheckBox
)
from PyQt6.QtCore import QDate

from database import db
from settings import settings


RATINGS = [
    'AAA', 'AA+', 'AA', 'AA-',
    'A+', 'A', 'A-',
    'BBB+', 'BBB', 'BBB-',
    'BB+', 'BB', 'BB-',
    'B+', 'B', 'B-',
    'CCC', 'CC', 'C', 'D',
]


# ═════════════════════════ РУЧНАЯ ЦЕНА ОБЛИГАЦИИ ═════════════════════════
class ManualBondPriceDialog(QDialog):
    def __init__(self, bond_id: int, parent=None):
        super().__init__(parent)
        self.bond_id = bond_id
        self.setWindowTitle("Ручной ввод цены")
        self.setMinimumWidth(380)

        b = db.get_bond(bond_id)
        layout = QVBoxLayout(self)

        info = QLabel(
            f"Облигация: <b>{b['name'] if b else '?'}</b><br>"
            f"Тикер: <b>{b['ticker'] if b else '?'}</b>"
        )
        info.setStyleSheet("color: #475569; padding-bottom: 8px;")
        layout.addWidget(info)

        hint = QLabel(
            "Если бумага не найдена на MOEX (например, торгуется на СПБ), "
            "укажите текущую цену в рублях вручную."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #94A3B8; font-size: 11px; padding-bottom: 8px;")
        layout.addWidget(hint)

        form = QFormLayout()
        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 10_000_000)
        self.price_spin.setDecimals(2)
        self.price_spin.setValue(1000.0)
        form.addRow("Цена, ₽:", self.price_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _ok(self):
        db.set_bond_manual_price(self.bond_id, self.price_spin.value())
        self.accept()


# ═════════════════════════ РУЧНАЯ ЦЕНА АКЦИИ ═════════════════════════
class ManualStockPriceDialog(QDialog):
    def __init__(self, stock_id: int, parent=None):
        super().__init__(parent)
        self.stock_id = stock_id
        self.setWindowTitle("Ручной ввод цены акции")
        self.setMinimumWidth(380)

        s = db.get_stock(stock_id)
        layout = QVBoxLayout(self)

        info = QLabel(f"<b>{s['name'] if s else '?'}</b> ({s['ticker'] if s else '?'})")
        info.setStyleSheet("color: #475569; padding-bottom: 8px;")
        layout.addWidget(info)

        form = QFormLayout()
        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 10_000_000)
        self.price_spin.setDecimals(2)
        self.price_spin.setValue(100.0)
        form.addRow("Цена, ₽:", self.price_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _ok(self):
        db.set_stock_manual_price(self.stock_id, self.price_spin.value())
        self.accept()


# ═════════════════════════ ДОБАВЛЕНИЕ ОБЛИГАЦИИ ═════════════════════════
class AddBondDialog(QDialog):
    def __init__(self, bond: dict = None, parent=None):
        super().__init__(parent)
        self.bond = bond
        is_edit = bool(bond)
        super().__init__(parent)
        self.setWindowTitle("Редактировать облигацию" if is_edit
                            else "Добавить облигацию")
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)

        hint = QLabel(
            "Введите тикер и нажмите «Загрузить с MOEX». "
            "Остальные поля заполните при необходимости."
        )
        hint.setStyleSheet("color: #64748B; padding-bottom: 8px;")
        layout.addWidget(hint)

        top = QHBoxLayout()
        self.ticker_input = QLineEdit()
        self.ticker_input.setPlaceholderText("RU000A10FN28")
        top.addWidget(QLabel("Тикер:"))
        top.addWidget(self.ticker_input, 1)
        btn_load = QPushButton("📡 Загрузить с MOEX")
        btn_load.clicked.connect(self._load)
        top.addWidget(btn_load)
        layout.addLayout(top)

        self.status = QLabel("")
        self.status.setStyleSheet("color: #64748B; font-style: italic;")
        layout.addWidget(self.status)

        form = QFormLayout()

        self.f_name = QLineEdit()
        form.addRow("Наименование:", self.f_name)

        self.f_account = QComboBox()
        self.f_account.addItems(["ОСН", "ИИС"])
        form.addRow("Счёт:", self.f_account)

        self.f_issue_date = QDateEdit()
        self.f_issue_date.setCalendarPopup(True)
        self.f_issue_date.setDisplayFormat("dd.MM.yyyy")
        self.f_issue_date.setDate(QDate.currentDate())
        form.addRow("Дата выпуска:", self.f_issue_date)

        self.f_maturity = QDateEdit()
        self.f_maturity.setCalendarPopup(True)
        self.f_maturity.setDisplayFormat("dd.MM.yyyy")
        self.f_maturity.setDate(QDate.currentDate().addYears(3))
        form.addRow("Дата погашения:", self.f_maturity)

        self.f_amortization = QComboBox()
        self.f_amortization.addItems(["Нет", "Да"])
        form.addRow("Амортизация:", self.f_amortization)

        offer_row = QHBoxLayout()
        self.f_offer = QComboBox()
        self.f_offer.addItems(["Нет", "Да"])
        self.f_offer.currentTextChanged.connect(self._on_offer_changed)
        offer_row.addWidget(self.f_offer)
        self.f_offer_date = QDateEdit()
        self.f_offer_date.setCalendarPopup(True)
        self.f_offer_date.setDisplayFormat("dd.MM.yyyy")
        self.f_offer_date.setDate(QDate.currentDate().addYears(2))
        self.f_offer_date.setEnabled(False)
        offer_row.addWidget(QLabel("  Дата:"))
        offer_row.addWidget(self.f_offer_date)
        form.addRow("Оферта:", offer_row)

        self.f_coupon_type = QComboBox()
        self.f_coupon_type.addItems(["Фиксированный", "Плавающий"])
        form.addRow("Тип купона:", self.f_coupon_type)

        self.f_bond_type = QComboBox()
        self.f_bond_type.addItems(["Корпоративная", "Муниципальная", "Государственная"])
        form.addRow("Тип облигации:", self.f_bond_type)

        self.f_rating = QComboBox()
        self.f_rating.addItems([""] + RATINGS)
        form.addRow("Рейтинг:", self.f_rating)

        self.f_currency = QComboBox()
        self.f_currency.addItems(["RUB", "USD", "CNY", "EUR"])
        form.addRow("Валюта:", self.f_currency)

        self.f_nominal_rub = QDoubleSpinBox()
        self.f_nominal_rub.setRange(0, 100_000_000)
        self.f_nominal_rub.setDecimals(2)
        self.f_nominal_rub.setValue(1000.0)
        form.addRow("Номинал, ₽:", self.f_nominal_rub)

        self.f_nominal_cur = QDoubleSpinBox()
        self.f_nominal_cur.setRange(0, 100_000_000)
        self.f_nominal_cur.setDecimals(2)
        form.addRow("Номинал, валюта:", self.f_nominal_cur)

        self.f_coupon_rub = QDoubleSpinBox()
        self.f_coupon_rub.setRange(0, 1_000_000)
        self.f_coupon_rub.setDecimals(2)
        form.addRow("Купон, ₽:", self.f_coupon_rub)

        self.f_coupon_pct = QLineEdit()
        self.f_coupon_pct.setPlaceholderText("20.25 или КС+1.7")
        form.addRow("Купон, %:", self.f_coupon_pct)

        self.f_coupon_cur = QDoubleSpinBox()
        self.f_coupon_cur.setRange(0, 1_000_000)
        self.f_coupon_cur.setDecimals(2)
        form.addRow("Купон, валюта:", self.f_coupon_cur)

        self.f_frequency = QComboBox()
        self.f_frequency.addItems(["12", "4", "2", "1"])
        form.addRow("Частота (раз в год):", self.f_frequency)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        # ── Заполнение при редактировании ──
        if is_edit:
            self.ticker_input.setText(bond.get('ticker', ''))
            self.ticker_input.setEnabled(False)   # тикер не меняем
            self.f_name.setText(bond.get('name') or '')
            self.f_account.setCurrentText(bond.get('account', 'ОСН'))

            if bond.get('issue_date'):
                d = QDate.fromString(bond['issue_date'], "yyyy-MM-dd")
                if d.isValid(): self.f_issue_date.setDate(d)
            if bond.get('maturity_date'):
                d = QDate.fromString(bond['maturity_date'], "yyyy-MM-dd")
                if d.isValid(): self.f_maturity.setDate(d)

            self.f_amortization.setCurrentText('Да' if bond.get('amortization') else 'Нет')

            if bond.get('offer'):
                self.f_offer.setCurrentText('Да')
                if bond.get('offer_date'):
                    d = QDate.fromString(bond['offer_date'], "yyyy-MM-dd")
                    if d.isValid(): self.f_offer_date.setDate(d)

            ct = bond.get('coupon_type', 'Фикс')
            self.f_coupon_type.setCurrentText('Фиксированный' if ct == 'Фикс' else 'Плавающий')

            bt = bond.get('bond_type', 'Корп')
            self.f_bond_type.setCurrentText({
                'Корп': 'Корпоративная',
                'Гос': 'Государственная',
                'Муниц': 'Муниципальная',
            }.get(bt, 'Корпоративная'))

            if bond.get('rating'):
                self.f_rating.setCurrentText(bond['rating'])

            self.f_currency.setCurrentText(bond.get('currency_type') or 'RUB')

            if bond.get('nominal_rub'):
                self.f_nominal_rub.setValue(bond['nominal_rub'])
            if bond.get('nominal_currency'):
                self.f_nominal_cur.setValue(bond['nominal_currency'])
            if bond.get('coupon_rub'):
                self.f_coupon_rub.setValue(bond['coupon_rub'])
            if bond.get('coupon_percent'):
                self.f_coupon_pct.setText(str(bond['coupon_percent']))
            if bond.get('coupon_currency'):
                self.f_coupon_cur.setValue(bond['coupon_currency'])
            if bond.get('coupon_frequency'):
                self.f_frequency.setCurrentText(str(bond['coupon_frequency']))
        layout.addWidget(buttons)

    def _on_offer_changed(self, value):
        self.f_offer_date.setEnabled(value == 'Да')

    def _load(self):
        ticker = self.ticker_input.text().strip().upper()
        if not ticker:
            QMessageBox.warning(self, "Ошибка", "Введите тикер")
            return
        self.status.setText("⏳ Загрузка с MOEX...")
        self.status.repaint()

        from services.moex_api import MoexAPI
        info = MoexAPI().get_bond_info(ticker)
        if not info:
            self.status.setText("⚠️ Тикер не найден на MOEX. Заполните вручную.")
            return

        self.f_name.setText(info.get('name') or '')
        self.f_bond_type.setCurrentText({
            'Корп': 'Корпоративная',
            'Гос': 'Государственная',
            'Муниц': 'Муниципальная',
        }.get(info.get('bond_type'), 'Корпоративная'))
        self.f_currency.setCurrentText(info.get('currency') or 'RUB')
        if info.get('nominal'):
            self.f_nominal_rub.setValue(info['nominal'])
        if info.get('coupon_percent'):
            self.f_coupon_pct.setText(str(info['coupon_percent']))
        if info.get('coupon_value'):
            self.f_coupon_rub.setValue(info['coupon_value'])
        if info.get('coupon_frequency'):
            self.f_frequency.setCurrentText(str(info['coupon_frequency']))
        if info.get('issue_date'):
            d = QDate.fromString(info['issue_date'], "yyyy-MM-dd")
            if d.isValid():
                self.f_issue_date.setDate(d)
        if info.get('maturity_date'):
            d = QDate.fromString(info['maturity_date'], "yyyy-MM-dd")
            if d.isValid():
                self.f_maturity.setDate(d)
        if info.get('amortization'):
            self.f_amortization.setCurrentText('Да')
        if info.get('offer'):
            self.f_offer.setCurrentText('Да')
            if info.get('offer_date'):
                d = QDate.fromString(info['offer_date'], "yyyy-MM-dd")
                if d.isValid():
                    self.f_offer_date.setDate(d)
        self.status.setText(f"✅ Загружено: {info.get('name')}")

    def _ok(self):
        ticker = self.ticker_input.text().strip().upper()
        if not ticker:
            QMessageBox.warning(self, "Ошибка", "Введите тикер")
            return

        offer_date = None
        if self.f_offer.currentText() == 'Да':
            offer_date = self.f_offer_date.date().toString("yyyy-MM-dd")

        coupon_type_short = ('Фикс' if self.f_coupon_type.currentText() == 'Фиксированный'
                             else 'Флоат')
        bond_type_short = {
            'Корпоративная': 'Корп',
            'Муниципальная': 'Муниц',
            'Государственная': 'Гос',
        }[self.f_bond_type.currentText()]

        coupon_pct_text = self.f_coupon_pct.text().strip()
        coupon_formula = coupon_pct_text if '+' in coupon_pct_text else None

        # Название: если счёт ИИС — добавляем приписку
        raw_name = self.f_name.text().strip() or ticker
        account_value = self.f_account.currentText()
        if account_value == 'ИИС' and '(ИИС)' not in raw_name:
            raw_name = f"{raw_name} (ИИС)"

        db.save_bond({
            'ticker': ticker,
            'account': account_value,
            'name': raw_name,
            'issue_date': self.f_issue_date.date().toString("yyyy-MM-dd"),
            'maturity_date': self.f_maturity.date().toString("yyyy-MM-dd"),
            'amortization': 1 if self.f_amortization.currentText() == 'Да' else 0,
            'offer': 1 if self.f_offer.currentText() == 'Да' else 0,
            'offer_date': offer_date,
            'coupon_type': coupon_type_short,
            'bond_type': bond_type_short,
            'rating': self.f_rating.currentText() or None,
            'iis': 1 if self.f_account.currentText() == 'ИИС' else 0,
            'currency_type': self.f_currency.currentText(),
            'nominal_rub': self.f_nominal_rub.value(),
            'nominal_currency': self.f_nominal_cur.value() or None,
            'coupon_rub': self.f_coupon_rub.value() or None,
            'coupon_percent': coupon_pct_text or None,
            'coupon_currency': self.f_coupon_cur.value() or None,
            'coupon_formula': coupon_formula,
            'coupon_frequency': int(self.f_frequency.currentText()),
        })
        self.accept()


# ═════════════════════════ ДОБАВЛЕНИЕ АКЦИИ ═════════════════════════
class AddStockDialog(QDialog):
    def __init__(self, stock: dict = None, parent=None):
        super().__init__(parent)
        self.stock = stock
        is_edit = bool(stock)
        super().__init__(parent)
        self.setWindowTitle("Редактировать акцию" if is_edit
                            else "Добавить акцию")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Введите тикер и нажмите «Загрузить с MOEX».<br>"
            "Например: <b>SBER</b>, <b>GAZP</b>, <b>MGNT</b>."
        )
        hint.setStyleSheet("color: #64748B; padding-bottom: 8px;")
        layout.addWidget(hint)

        form = QFormLayout()
        self.ticker_input = QLineEdit()
        self.ticker_input.setPlaceholderText("SBER")
        form.addRow("Тикер:", self.ticker_input)
        layout.addLayout(form)

        btn_load = QDialogButtonBox()
        btn_load.addButton("📡 Загрузить с MOEX",
                           QDialogButtonBox.ButtonRole.ActionRole)
        btn_load.clicked.connect(self._load)
        layout.addWidget(btn_load)

        self.status = QLabel("")
        self.status.setStyleSheet("color: #64748B; font-style: italic;")
        layout.addWidget(self.status)

        form2 = QFormLayout()
        self.f_name = QLineEdit()
        form2.addRow("Наименование:", self.f_name)

        # Тип бумаги всегда «Акция» — поле убрано

        self.f_div = QComboBox()
        self.f_div.addItems(["Да", "Нет"])
        form2.addRow("Дивиденды:", self.f_div)
        layout.addLayout(form2)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        # ── Заполнение при редактировании ──
        if is_edit:
            self.ticker_input.setText(stock.get('ticker', ''))
            self.ticker_input.setEnabled(False)
            self.f_name.setText(stock.get('name') or '')
            self.f_div.setCurrentText('Да' if stock.get('has_dividends') else 'Нет')        
        layout.addWidget(buttons)

    def _load(self):
        ticker = self.ticker_input.text().strip().upper()
        if not ticker:
            QMessageBox.warning(self, "Ошибка", "Введите тикер")
            return
        self.status.setText("⏳ Загрузка с MOEX...")
        self.status.repaint()

        from services.moex_api import MoexAPI
        info = MoexAPI().get_stock_info(ticker)
        if not info:
            self.status.setText("⚠️ Тикер не найден на MOEX. Заполните вручную.")
            return

        self.f_name.setText(info.get('name') or ticker)
        self.status.setText(f"✅ Загружено: {info.get('name')}")

    def _ok(self):
        ticker = self.ticker_input.text().strip().upper()
        if not ticker:
            QMessageBox.warning(self, "Ошибка", "Введите тикер")
            return
        db.save_stock({
            'ticker': ticker,
            'account': 'ОСН',
            'name': self.f_name.text().strip() or ticker,
            'has_dividends': 1 if self.f_div.currentText() == 'Да' else 0,
            'paper_type': 'Акция',
        })
        self.accept()


# ═════════════════════════ ОПЕРАЦИИ ПО ОБЛИГАЦИЯМ ═════════════════════════
class AddBondOperationDialog(QDialog):
    def __init__(self, bond_id: int, operation: dict = None, parent=None):
        super().__init__(parent)
        self.bond_id = bond_id
        self.operation = operation
        is_edit = bool(operation)
        self.setWindowTitle("Редактировать операцию" if is_edit
                            else "Добавить операцию по облигации")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата покупки:", self.date_edit)

        # ── Счёт ──
        self.account_combo = QComboBox()
        accounts = db.get_accounts()
        default_acc_id = settings.get('last_used_account_id')
        for a in accounts:
            self.account_combo.addItem(a['name'], a['id'])
        # Восстанавливаем
        if is_edit and operation.get('account_id'):
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == operation['account_id']:
                    self.account_combo.setCurrentIndex(i)
                    break
        elif default_acc_id:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == default_acc_id:
                    self.account_combo.setCurrentIndex(i)
                    break
        form.addRow("Счёт:", self.account_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 100_000_000)
        self.price_spin.setDecimals(4)
        self.price_spin.setValue(1000.0)
        form.addRow("Цена покупки (₽):", self.price_spin)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(-10_000_000, 10_000_000)
        self.qty_spin.setValue(1)
        form.addRow("Количество (+/−):", self.qty_spin)

        self.nkd_spin = QDoubleSpinBox()
        self.nkd_spin.setRange(0, 10_000_000)
        self.nkd_spin.setDecimals(2)
        form.addRow("НКД:", self.nkd_spin)

        self.comm_spin = QDoubleSpinBox()
        self.comm_spin.setRange(0, 1_000_000)
        self.comm_spin.setDecimals(2)
        form.addRow("Комиссия:", self.comm_spin)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(operation['operation_date'], "yyyy-MM-dd")
            if d.isValid():
                self.date_edit.setDate(d)
            self.price_spin.setValue(float(operation['price']))
            self.qty_spin.setValue(int(operation['quantity']))
            self.nkd_spin.setValue(float(operation.get('nkd') or 0))
            self.comm_spin.setValue(float(operation.get('commission') or 0))

    def _ok(self):
        account_id = self.account_combo.currentData()
        settings.set('last_used_account_id', account_id)

        data = {
            'bond_id': self.bond_id,
            'account_id': account_id,
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'price': self.price_spin.value(),
            'quantity': self.qty_spin.value(),
            'nkd': self.nkd_spin.value(),
            'commission': self.comm_spin.value(),
        }
        if self.operation:
            db.update_bond_operation(self.operation['id'], data)
        else:
            db.save_bond_operation(data)
        self.accept()


# ═════════════════════════ ОПЕРАЦИИ ПО АКЦИЯМ ═════════════════════════
class AddStockOperationDialog(QDialog):
    def __init__(self, stock_id: int, operation: dict = None, parent=None):
        super().__init__(parent)
        self.stock_id = stock_id
        self.operation = operation
        is_edit = bool(operation)
        self.setWindowTitle("Редактировать операцию" if is_edit
                            else "Добавить операцию по акции")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)

        # ── Счёт ──
        self.account_combo = QComboBox()
        accounts = db.get_accounts()
        default_acc_id = settings.get('last_used_account_id')
        for a in accounts:
            self.account_combo.addItem(a['name'], a['id'])
        if is_edit and operation.get('account_id'):
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == operation['account_id']:
                    self.account_combo.setCurrentIndex(i)
                    break
        elif default_acc_id:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == default_acc_id:
                    self.account_combo.setCurrentIndex(i)
                    break
        form.addRow("Счёт:", self.account_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 1_000_000)
        self.price_spin.setDecimals(4)
        form.addRow("Цена:", self.price_spin)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(-10_000_000, 10_000_000)
        self.qty_spin.setValue(1)
        form.addRow("Количество (+/−):", self.qty_spin)

        self.comm_spin = QDoubleSpinBox()
        self.comm_spin.setRange(0, 1_000_000)
        self.comm_spin.setDecimals(2)
        form.addRow("Комиссия:", self.comm_spin)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(operation['operation_date'], "yyyy-MM-dd")
            if d.isValid():
                self.date_edit.setDate(d)
            self.price_spin.setValue(float(operation['price']))
            self.qty_spin.setValue(int(operation['quantity']))
            self.comm_spin.setValue(float(operation.get('commission') or 0))

    def _ok(self):
        account_id = self.account_combo.currentData()
        settings.set('last_used_account_id', account_id)

        data = {
            'stock_id': self.stock_id,
            'account_id': account_id,
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'price': self.price_spin.value(),
            'quantity': self.qty_spin.value(),
            'commission': self.comm_spin.value(),
        }
        if self.operation:
            db.update_stock_operation(self.operation['id'], data)
        else:
            db.save_stock_operation(data)
        self.accept()


# ═════════════════════════ ДИВИДЕНДЫ ═════════════════════════
class AddOptionOperationDialog(QDialog):
    def __init__(self, option_id: int, operation: dict = None, parent=None):
        super().__init__(parent)
        self.option_id = option_id
        self.operation = operation
        is_edit = bool(operation)
        self._manual_total = False

        self.setWindowTitle("Редактировать операцию" if is_edit
                            else "Добавить операцию по опциону")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)

        # ── Счёт ──
        self.account_combo = QComboBox()
        accounts = db.get_accounts()
        default_acc_id = settings.get('last_used_account_id')
        for a in accounts:
            self.account_combo.addItem(a['name'], a['id'])
        if is_edit and operation.get('account_id'):
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == operation['account_id']:
                    self.account_combo.setCurrentIndex(i)
                    break
        elif default_acc_id:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == default_acc_id:
                    self.account_combo.setCurrentIndex(i)
                    break
        form.addRow("Счёт:", self.account_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(-1_000_000, 1_000_000)
        self.price_spin.setDecimals(4)
        self.price_spin.valueChanged.connect(self._recalc)
        form.addRow("Цена:", self.price_spin)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(-10_000_000, 10_000_000)
        self.qty_spin.setValue(1)
        self.qty_spin.valueChanged.connect(self._recalc)
        form.addRow("Количество (+/−):", self.qty_spin)

        self.comm_spin = QDoubleSpinBox()
        self.comm_spin.setRange(0, 1_000_000)
        self.comm_spin.setDecimals(2)
        self.comm_spin.valueChanged.connect(self._recalc)
        form.addRow("Комиссия:", self.comm_spin)

        total_row = QHBoxLayout()
        self.total_spin = QDoubleSpinBox()
        self.total_spin.setRange(-10_000_000_000, 10_000_000_000)
        self.total_spin.setDecimals(2)
        self.total_spin.valueChanged.connect(self._on_total_changed)
        total_row.addWidget(self.total_spin, 1)
        self.btn_recalc = QPushButton("↺ Авто")
        self.btn_recalc.setMaximumWidth(80)
        self.btn_recalc.clicked.connect(self._force_recalc)
        total_row.addWidget(self.btn_recalc)
        form.addRow("Сумма:", total_row)

        self.total_hint = QLabel("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        form.addRow("", self.total_hint)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(operation['operation_date'], "yyyy-MM-dd")
            if d.isValid():
                self.date_edit.setDate(d)
            self.price_spin.setValue(float(operation['price']))
            self.qty_spin.setValue(int(operation['quantity']))
            self.comm_spin.setValue(float(operation.get('commission') or 0))
            auto = (self.price_spin.value() * self.qty_spin.value()
                    + self.comm_spin.value())
            stored = float(operation.get('total_amount') or 0)
            if abs(stored - auto) > 0.01:
                self._manual_total = True
                self.total_spin.setValue(stored)
                self.total_hint.setText("⚠️ Сумма введена вручную")
                self.total_hint.setStyleSheet(
                    "color: #B45309; font-size: 11px; font-style: italic;")
            else:
                self._recalc()
        else:
            self.date_edit.setDate(QDate.currentDate())
            self._recalc()

    def _recalc(self):
        if self._manual_total:
            return
        auto = self.price_spin.value() * self.qty_spin.value() + self.comm_spin.value()
        self.total_spin.blockSignals(True)
        self.total_spin.setValue(auto)
        self.total_spin.blockSignals(False)

    def _on_total_changed(self, value):
        if self.total_spin.signalsBlocked():
            return
        self._manual_total = True
        self.total_hint.setText("⚠️ Сумма введена вручную")
        self.total_hint.setStyleSheet(
            "color: #B45309; font-size: 11px; font-style: italic;")

    def _force_recalc(self):
        self._manual_total = False
        self.total_hint.setText("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        self._recalc()

    def _ok(self):
        account_id = self.account_combo.currentData()
        settings.set('last_used_account_id', account_id)

        data = {
            'option_id': self.option_id,
            'account_id': account_id,
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'price': self.price_spin.value(),
            'quantity': self.qty_spin.value(),
            'commission': self.comm_spin.value(),
            'total_amount': self.total_spin.value(),
        }
        if self.operation:
            db.update_option_operation(self.operation['id'], data)
        else:
            db.save_option_operation(data)
        self.accept()


# ═════════════════════════ ОПЦИОНЫ ═════════════════════════
class AddFutureOperationDialog(QDialog):
    def __init__(self, future_id: int, operation: dict = None, parent=None):
        super().__init__(parent)
        self.future_id = future_id
        self.operation = operation
        is_edit = bool(operation)
        self._manual_total = False

        self.setWindowTitle("Редактировать операцию" if is_edit
                            else "Добавить операцию по фьючерсу")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)

        # ── Счёт ──
        self.account_combo = QComboBox()
        accounts = db.get_accounts()
        default_acc_id = settings.get('last_used_account_id')
        for a in accounts:
            self.account_combo.addItem(a['name'], a['id'])
        if is_edit and operation.get('account_id'):
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == operation['account_id']:
                    self.account_combo.setCurrentIndex(i)
                    break
        elif default_acc_id:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == default_acc_id:
                    self.account_combo.setCurrentIndex(i)
                    break
        form.addRow("Счёт:", self.account_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(-1_000_000, 1_000_000)
        self.price_spin.setDecimals(4)
        self.price_spin.valueChanged.connect(self._recalc)
        form.addRow("Цена:", self.price_spin)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(-10_000_000, 10_000_000)
        self.qty_spin.setValue(1)
        self.qty_spin.valueChanged.connect(self._recalc)
        form.addRow("Количество (+/−):", self.qty_spin)

        self.comm_spin = QDoubleSpinBox()
        self.comm_spin.setRange(0, 1_000_000)
        self.comm_spin.setDecimals(2)
        self.comm_spin.valueChanged.connect(self._recalc)
        form.addRow("Комиссия:", self.comm_spin)

        total_row = QHBoxLayout()
        self.total_spin = QDoubleSpinBox()
        self.total_spin.setRange(-10_000_000_000, 10_000_000_000)
        self.total_spin.setDecimals(2)
        self.total_spin.valueChanged.connect(self._on_total_changed)
        total_row.addWidget(self.total_spin, 1)
        self.btn_recalc = QPushButton("↺ Авто")
        self.btn_recalc.setMaximumWidth(80)
        self.btn_recalc.clicked.connect(self._force_recalc)
        total_row.addWidget(self.btn_recalc)
        form.addRow("Сумма:", total_row)

        self.total_hint = QLabel("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        form.addRow("", self.total_hint)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(operation['operation_date'], "yyyy-MM-dd")
            if d.isValid():
                self.date_edit.setDate(d)
            self.price_spin.setValue(float(operation['price']))
            self.qty_spin.setValue(int(operation['quantity']))
            self.comm_spin.setValue(float(operation.get('commission') or 0))
            auto = (self.price_spin.value() * self.qty_spin.value()
                    + self.comm_spin.value())
            stored = float(operation.get('total_amount') or 0)
            if abs(stored - auto) > 0.01:
                self._manual_total = True
                self.total_spin.setValue(stored)
                self.total_hint.setText("⚠️ Сумма введена вручную")
                self.total_hint.setStyleSheet(
                    "color: #B45309; font-size: 11px; font-style: italic;")
            else:
                self._recalc()
        else:
            self.date_edit.setDate(QDate.currentDate())
            self._recalc()

    def _recalc(self):
        if self._manual_total:
            return
        auto = self.price_spin.value() * self.qty_spin.value() + self.comm_spin.value()
        self.total_spin.blockSignals(True)
        self.total_spin.setValue(auto)
        self.total_spin.blockSignals(False)

    def _on_total_changed(self, value):
        if self.total_spin.signalsBlocked():
            return
        self._manual_total = True
        self.total_hint.setText("⚠️ Сумма введена вручную")
        self.total_hint.setStyleSheet(
            "color: #B45309; font-size: 11px; font-style: italic;")

    def _force_recalc(self):
        self._manual_total = False
        self.total_hint.setText("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        self._recalc()

    def _ok(self):
        account_id = self.account_combo.currentData()
        settings.set('last_used_account_id', account_id)

        data = {
            'future_id': self.future_id,
            'account_id': account_id,
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'price': self.price_spin.value(),
            'quantity': self.qty_spin.value(),
            'commission': self.comm_spin.value(),
            'total_amount': self.total_spin.value(),
        }
        if self.operation:
            db.update_future_operation(self.operation['id'], data)
        else:
            db.save_future_operation(data)
        self.accept()


class AddOptionOperationDialog(QDialog):
    """Добавление/редактирование операции по опциону."""
    def __init__(self, option_id: int, operation: dict = None, parent=None):
        super().__init__(parent)
        self.option_id = option_id
        self.operation = operation
        is_edit = bool(operation)
        self._manual_total = False

        self.setWindowTitle("Редактировать операцию" if is_edit
                            else "Добавить операцию по опциону")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)

        # ── Счёт ──
        self.account_combo = QComboBox()
        accounts = db.get_accounts()
        default_acc_id = settings.get('last_used_account_id')
        for a in accounts:
            self.account_combo.addItem(a['name'], a['id'])
        if is_edit and operation.get('account_id'):
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == operation['account_id']:
                    self.account_combo.setCurrentIndex(i)
                    break
        elif default_acc_id:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == default_acc_id:
                    self.account_combo.setCurrentIndex(i)
                    break
        form.addRow("Счёт:", self.account_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(-1_000_000, 1_000_000)
        self.price_spin.setDecimals(4)
        self.price_spin.valueChanged.connect(self._recalc)
        form.addRow("Цена:", self.price_spin)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(-10_000_000, 10_000_000)
        self.qty_spin.setValue(1)
        self.qty_spin.valueChanged.connect(self._recalc)
        form.addRow("Количество (+/−):", self.qty_spin)

        self.comm_spin = QDoubleSpinBox()
        self.comm_spin.setRange(0, 1_000_000)
        self.comm_spin.setDecimals(2)
        self.comm_spin.valueChanged.connect(self._recalc)
        form.addRow("Комиссия:", self.comm_spin)

        total_row = QHBoxLayout()
        self.total_spin = QDoubleSpinBox()
        self.total_spin.setRange(-10_000_000_000, 10_000_000_000)
        self.total_spin.setDecimals(2)
        self.total_spin.valueChanged.connect(self._on_total_changed)
        total_row.addWidget(self.total_spin, 1)
        self.btn_recalc = QPushButton("↺ Авто")
        self.btn_recalc.setMaximumWidth(80)
        self.btn_recalc.clicked.connect(self._force_recalc)
        total_row.addWidget(self.btn_recalc)
        form.addRow("Сумма:", total_row)

        self.total_hint = QLabel("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        form.addRow("", self.total_hint)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(operation['operation_date'], "yyyy-MM-dd")
            if d.isValid():
                self.date_edit.setDate(d)
            self.price_spin.setValue(float(operation['price']))
            self.qty_spin.setValue(int(operation['quantity']))
            self.comm_spin.setValue(float(operation.get('commission') or 0))
            auto = (self.price_spin.value() * self.qty_spin.value()
                    + self.comm_spin.value())
            stored = float(operation.get('total_amount') or 0)
            if abs(stored - auto) > 0.01:
                self._manual_total = True
                self.total_spin.setValue(stored)
                self.total_hint.setText("⚠️ Сумма введена вручную")
                self.total_hint.setStyleSheet(
                    "color: #B45309; font-size: 11px; font-style: italic;")
            else:
                self._recalc()
        else:
            self.date_edit.setDate(QDate.currentDate())
            self._recalc()

    def _recalc(self):
        if self._manual_total:
            return
        auto = self.price_spin.value() * self.qty_spin.value() + self.comm_spin.value()
        self.total_spin.blockSignals(True)
        self.total_spin.setValue(auto)
        self.total_spin.blockSignals(False)

    def _on_total_changed(self, value):
        if self.total_spin.signalsBlocked():
            return
        self._manual_total = True
        self.total_hint.setText("⚠️ Сумма введена вручную")
        self.total_hint.setStyleSheet(
            "color: #B45309; font-size: 11px; font-style: italic;")

    def _force_recalc(self):
        self._manual_total = False
        self.total_hint.setText("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        self._recalc()

    def _ok(self):
        account_id = self.account_combo.currentData()
        settings.set('last_used_account_id', account_id)

        data = {
            'option_id': self.option_id,
            'account_id': account_id,
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'price': self.price_spin.value(),
            'quantity': self.qty_spin.value(),
            'commission': self.comm_spin.value(),
            'total_amount': self.total_spin.value(),
        }
        if self.operation:
            db.update_option_operation(self.operation['id'], data)
        else:
            db.save_option_operation(data)
        self.accept()


# ═════════════════════════ ФЬЮЧЕРСЫ ═════════════════════════
class AddFutureDialog(QDialog):
    def __init__(self, future: dict = None, parent=None):
        super().__init__(parent)
        self.future = future or {}
        is_edit = bool(future)
        self.setWindowTitle("Редактировать фьючерс" if is_edit else "Добавить фьючерс")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.base_input = QLineEdit(self.future.get('base_asset', ''))
        self.base_input.setPlaceholderText("CNYRUBF, Si, RTS, ...")
        form.addRow("Базовый актив:", self.base_input)

        exp_row = QHBoxLayout()
        self.is_perpetual = QCheckBox("Вечный")
        self.is_perpetual.setChecked(bool(self.future.get('is_perpetual')))
        self.is_perpetual.stateChanged.connect(self._on_perp)
        exp_row.addWidget(self.is_perpetual)

        self.expiry_edit = QDateEdit()
        self.expiry_edit.setCalendarPopup(True)
        self.expiry_edit.setDate(QDate.currentDate().addMonths(3))
        self.expiry_edit.setDisplayFormat("dd.MM.yyyy")
        exp_row.addWidget(self.expiry_edit, 1)
        form.addRow("Экспирация:", exp_row)

        self.dir_combo = QComboBox()
        self.dir_combo.addItems(["Покупка", "Продажа"])
        self.dir_combo.setCurrentText(self.future.get('direction', 'Покупка'))
        form.addRow("Вид:", self.dir_combo)

        self.name_input = QLineEdit(self.future.get('name') or '')
        self.name_input.setPlaceholderText("(необязательно)")
        form.addRow("Имя:", self.name_input)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            self.expiry_edit.setEnabled(not self.is_perpetual.isChecked())
            if self.future.get('expiry_date'):
                d = QDate.fromString(self.future['expiry_date'], "yyyy-MM-dd")
                if d.isValid():
                    self.expiry_edit.setDate(d)

    def _on_perp(self):
        self.expiry_edit.setEnabled(not self.is_perpetual.isChecked())

    def _ok(self):
        base = self.base_input.text().strip()
        if not base:
            QMessageBox.warning(self, "Ошибка", "Введите базовый актив")
            return
        perp = self.is_perpetual.isChecked()
        data = {
            'base_asset': base,
            'expiry_date': None if perp else self.expiry_edit.date().toString("yyyy-MM-dd"),
            'is_perpetual': 1 if perp else 0,
            'direction': self.dir_combo.currentText(),
            'name': self.name_input.text().strip() or None,
        }
        if self.future.get('id'):
            db.update_future(self.future['id'], data)
        else:
            db.save_future(data)
        self.accept()


class AddFutureOperationDialog(QDialog):
    """Добавление/редактирование операции по фьючерсу."""
    def __init__(self, future_id: int, operation: dict = None, parent=None):
        super().__init__(parent)
        self.future_id = future_id
        self.operation = operation
        is_edit = bool(operation)
        self._manual_total = False

        self.setWindowTitle("Редактировать операцию" if is_edit
                            else "Добавить операцию по фьючерсу")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)

        # ── Счёт ──
        self.account_combo = QComboBox()
        accounts = db.get_accounts()
        default_acc_id = settings.get('last_used_account_id')
        for a in accounts:
            self.account_combo.addItem(a['name'], a['id'])
        if is_edit and operation.get('account_id'):
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == operation['account_id']:
                    self.account_combo.setCurrentIndex(i)
                    break
        elif default_acc_id:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == default_acc_id:
                    self.account_combo.setCurrentIndex(i)
                    break
        form.addRow("Счёт:", self.account_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(-1_000_000, 1_000_000)
        self.price_spin.setDecimals(4)
        self.price_spin.valueChanged.connect(self._recalc)
        form.addRow("Цена:", self.price_spin)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(-10_000_000, 10_000_000)
        self.qty_spin.setValue(1)
        self.qty_spin.valueChanged.connect(self._recalc)
        form.addRow("Количество (+/−):", self.qty_spin)

        self.comm_spin = QDoubleSpinBox()
        self.comm_spin.setRange(0, 1_000_000)
        self.comm_spin.setDecimals(2)
        self.comm_spin.valueChanged.connect(self._recalc)
        form.addRow("Комиссия:", self.comm_spin)

        total_row = QHBoxLayout()
        self.total_spin = QDoubleSpinBox()
        self.total_spin.setRange(-10_000_000_000, 10_000_000_000)
        self.total_spin.setDecimals(2)
        self.total_spin.valueChanged.connect(self._on_total_changed)
        total_row.addWidget(self.total_spin, 1)
        self.btn_recalc = QPushButton("↺ Авто")
        self.btn_recalc.setMaximumWidth(80)
        self.btn_recalc.clicked.connect(self._force_recalc)
        total_row.addWidget(self.btn_recalc)
        form.addRow("Сумма:", total_row)

        self.total_hint = QLabel("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        form.addRow("", self.total_hint)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(operation['operation_date'], "yyyy-MM-dd")
            if d.isValid():
                self.date_edit.setDate(d)
            self.price_spin.setValue(float(operation['price']))
            self.qty_spin.setValue(int(operation['quantity']))
            self.comm_spin.setValue(float(operation.get('commission') or 0))
            auto = (self.price_spin.value() * self.qty_spin.value()
                    + self.comm_spin.value())
            stored = float(operation.get('total_amount') or 0)
            if abs(stored - auto) > 0.01:
                self._manual_total = True
                self.total_spin.setValue(stored)
                self.total_hint.setText("⚠️ Сумма введена вручную")
                self.total_hint.setStyleSheet(
                    "color: #B45309; font-size: 11px; font-style: italic;")
            else:
                self._recalc()
        else:
            self.date_edit.setDate(QDate.currentDate())
            self._recalc()

    def _recalc(self):
        if self._manual_total:
            return
        auto = self.price_spin.value() * self.qty_spin.value() + self.comm_spin.value()
        self.total_spin.blockSignals(True)
        self.total_spin.setValue(auto)
        self.total_spin.blockSignals(False)

    def _on_total_changed(self, value):
        if self.total_spin.signalsBlocked():
            return
        self._manual_total = True
        self.total_hint.setText("⚠️ Сумма введена вручную")
        self.total_hint.setStyleSheet(
            "color: #B45309; font-size: 11px; font-style: italic;")

    def _force_recalc(self):
        self._manual_total = False
        self.total_hint.setText("Сумма считается автоматически")
        self.total_hint.setStyleSheet(
            "color: #64748B; font-size: 11px; font-style: italic;")
        self._recalc()

    def _ok(self):
        account_id = self.account_combo.currentData()
        settings.set('last_used_account_id', account_id)

        data = {
            'future_id': self.future_id,
            'account_id': account_id,
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'price': self.price_spin.value(),
            'quantity': self.qty_spin.value(),
            'commission': self.comm_spin.value(),
            'total_amount': self.total_spin.value(),
        }
        if self.operation:
            db.update_future_operation(self.operation['id'], data)
        else:
            db.save_future_operation(data)
        self.accept()
        
# ═════════════════════════ ФОНДЫ ═════════════════════════
class AddFundDialog(QDialog):
    def __init__(self, fund: dict = None, parent=None):
        super().__init__(parent)
        self.fund = fund
        is_edit = bool(fund)
        self.setWindowTitle("Редактировать фонд" if is_edit else "Добавить фонд")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Введите тикер фонда и нажмите «Загрузить с MOEX».<br>"
            "Например: <b>TMOS</b>, <b>SBMX</b>, <b>AKMB</b>."
        )
        hint.setStyleSheet("color: #64748B; padding-bottom: 8px;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self.ticker_input = QLineEdit()
        self.ticker_input.setPlaceholderText("TMOS")
        form.addRow("Тикер:", self.ticker_input)
        layout.addLayout(form)

        btn_load = QDialogButtonBox()
        btn_load.addButton("📡 Загрузить с MOEX",
                           QDialogButtonBox.ButtonRole.ActionRole)
        btn_load.clicked.connect(self._load)
        layout.addWidget(btn_load)

        self.status = QLabel("")
        self.status.setStyleSheet("color: #64748B; font-style: italic;")
        layout.addWidget(self.status)

        form2 = QFormLayout()
        self.f_name = QLineEdit()
        form2.addRow("Наименование:", self.f_name)
        layout.addLayout(form2)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            self.ticker_input.setText(fund.get('ticker', ''))
            self.ticker_input.setEnabled(False)
            self.f_name.setText(fund.get('name') or '')

    def _load(self):
        ticker = self.ticker_input.text().strip().upper()
        if not ticker:
            QMessageBox.warning(self, "Ошибка", "Введите тикер")
            return
        self.status.setText("⏳ Загрузка с MOEX...")
        self.status.repaint()

        from services.moex_api import MoexAPI
        info = MoexAPI().get_stock_info(ticker)
        if not info:
            self.status.setText("⚠️ Тикер не найден на MOEX. Заполните вручную.")
            return
        self.f_name.setText(info.get('name') or ticker)
        self.status.setText(f"✅ Загружено: {info.get('name')}")

    def _ok(self):
        ticker = self.ticker_input.text().strip().upper()
        if not ticker:
            QMessageBox.warning(self, "Ошибка", "Введите тикер")
            return
        db.save_fund({
            'ticker': ticker,
            'name': self.f_name.text().strip() or ticker,
        })
        self.accept()


class AddFundOperationDialog(QDialog):
    def __init__(self, fund_id: int, operation: dict = None, parent=None):
        super().__init__(parent)
        self.fund_id = fund_id
        self.operation = operation
        is_edit = bool(operation)
        self.setWindowTitle("Редактировать операцию" if is_edit
                            else "Добавить операцию по фонду")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)

        self.account_combo = QComboBox()
        accounts = db.get_accounts()
        default_acc_id = settings.get('last_used_account_id')
        for a in accounts:
            self.account_combo.addItem(a['name'], a['id'])
        if is_edit and operation.get('account_id'):
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == operation['account_id']:
                    self.account_combo.setCurrentIndex(i)
                    break
        elif default_acc_id:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == default_acc_id:
                    self.account_combo.setCurrentIndex(i)
                    break
        form.addRow("Счёт:", self.account_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 1_000_000)
        self.price_spin.setDecimals(4)
        form.addRow("Цена:", self.price_spin)

        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(-10_000_000, 10_000_000)
        self.qty_spin.setValue(1)
        form.addRow("Количество (+/−):", self.qty_spin)

        self.comm_spin = QDoubleSpinBox()
        self.comm_spin.setRange(0, 1_000_000)
        self.comm_spin.setDecimals(2)
        form.addRow("Комиссия:", self.comm_spin)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(operation['operation_date'], "yyyy-MM-dd")
            if d.isValid():
                self.date_edit.setDate(d)
            self.price_spin.setValue(float(operation['price']))
            self.qty_spin.setValue(int(operation['quantity']))
            self.comm_spin.setValue(float(operation.get('commission') or 0))

    def _ok(self):
        account_id = self.account_combo.currentData()
        settings.set('last_used_account_id', account_id)

        data = {
            'fund_id': self.fund_id,
            'account_id': account_id,
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'price': self.price_spin.value(),
            'quantity': self.qty_spin.value(),
            'commission': self.comm_spin.value(),
        }
        if self.operation:
            db.update_fund_operation(self.operation['id'], data)
        else:
            db.save_fund_operation(data)
        self.accept()        
        
# ═════════════════════════ ОПЦИОНЫ ═════════════════════════
class AddOptionDialog(QDialog):
    def __init__(self, option: dict = None, parent=None):
        super().__init__(parent)
        self.option = option or {}
        is_edit = bool(option and option.get('id'))
        self.setWindowTitle("Редактировать опцион" if is_edit
                            else "Добавить опцион")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.base_input = QLineEdit(self.option.get('base_asset', ''))
        self.base_input.setPlaceholderText("Доллар, CNYRUBF, Si, ...")
        form.addRow("Базовый актив:", self.base_input)

        self.type_combo = QComboBox()
        self.type_combo.addItems(["CALL", "PUT"])
        self.type_combo.setCurrentText(self.option.get('option_type', 'CALL'))
        form.addRow("Тип опциона:", self.type_combo)

        self.dir_combo = QComboBox()
        self.dir_combo.addItems(["Покупка", "Продажа"])
        self.dir_combo.setCurrentText(self.option.get('direction', 'Покупка'))
        form.addRow("Вид:", self.dir_combo)

        self.name_input = QLineEdit(self.option.get('name') or '')
        self.name_input.setPlaceholderText("(необязательно)")
        form.addRow("Имя:", self.name_input)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _ok(self):
        base = self.base_input.text().strip()
        if not base:
            QMessageBox.warning(self, "Ошибка", "Введите базовый актив")
            return
        data = {
            'base_asset': base,
            'option_type': self.type_combo.currentText(),
            'direction': self.dir_combo.currentText(),
            'name': self.name_input.text().strip() or None,
        }
        if self.option.get('id'):
            db.update_option(self.option['id'], data)
        else:
            db.save_option(data)
        self.accept()      

# ═════════════════════════ СЧЕТА ═════════════════════════
class AddAccountDialog(QDialog):
    """Диалог создания нового счёта. Только имя."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Добавить счёт")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Название счёта")
        form.addRow("Название:", self.name_input)

        layout.addLayout(form)

        hint = QLabel("Дата создания будет установлена автоматически.")
        hint.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _ok(self):
        name = self.name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Ошибка", "Введите название")
            return
        if db.get_account_by_name(name):
            QMessageBox.warning(self, "Ошибка",
                                f"Счёт «{name}» уже существует")
            return
        db.create_account(name)
        self.accept()


class EditAccountDialog(QDialog):
    """Редактирование счёта: выбор счёта + новое имя + галочка «Скрывать»."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Редактировать счёт")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.acc_combo = QComboBox()
        for a in db.get_accounts(include_hidden=True):
            self.acc_combo.addItem(a['name'], a['id'])
        self.acc_combo.currentIndexChanged.connect(self._on_account_changed)
        form.addRow("Счёт:", self.acc_combo)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Новое название")
        form.addRow("Новое название:", self.name_input)

        self.chk_hidden = QCheckBox("Скрывать в общем списке")
        form.addRow("", self.chk_hidden)

        self.hidden_hint = QLabel("")
        self.hidden_hint.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.hidden_hint.setWordWrap(True)
        form.addRow("", self.hidden_hint)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._on_account_changed()

    def _on_account_changed(self):
        acc_id = self.acc_combo.currentData()
        if acc_id is None:
            return
        acc = db.get_account(acc_id)
        if not acc:
            return
        self.name_input.setText(acc['name'])
        self.chk_hidden.setChecked(bool(acc.get('hidden')))

        # Галочка активна только если на счёте нет активов
        from ui.accounts_page import collect_account_assets
        items = collect_account_assets(acc_id)
        has_assets = bool(items)
        if has_assets:
            self.chk_hidden.setChecked(False)
            self.chk_hidden.setEnabled(False)
            self.hidden_hint.setText(
                f"⚠️ На счёте {len(items)} активов. "
                f"Скрыть счёт можно только когда он пустой.")
        else:
            self.chk_hidden.setEnabled(True)
            self.hidden_hint.setText(
                "Счёт пустой — можно скрыть из общего списка.")

    def _ok(self):
        acc_id = self.acc_combo.currentData()
        if acc_id is None:
            self.reject()
            return
        new_name = self.name_input.text().strip()
        if not new_name:
            QMessageBox.warning(self, "Ошибка", "Введите название")
            return

        # Проверка уникальности имени (если меняем)
        acc = db.get_account(acc_id)
        if new_name != acc['name']:
            existing = db.get_account_by_name(new_name)
            if existing and existing['id'] != acc_id:
                QMessageBox.warning(self, "Ошибка",
                                    f"Счёт «{new_name}» уже существует")
                return

        hidden = 1 if (self.chk_hidden.isEnabled()
                       and self.chk_hidden.isChecked()) else 0
        db.update_account(acc_id, name=new_name, hidden=hidden)
        self.accept()        