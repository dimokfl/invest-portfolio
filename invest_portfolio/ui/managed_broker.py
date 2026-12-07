"""Companion account onboarding and the bank's own saved-data views."""
from datetime import datetime
import sqlite3

from ui.dropdown import BelowComboBox
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QFrame, QHeaderView,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from features.portfolio.cash_balances import money
from features.portfolio.bank_view import futures_terms
from features.portfolio.managed_broker import BrokerSetupError, RefreshProgress
from ui.horizon import TOKENS


OPERATIONS = {
    'BUY': 'Покупка', 'SELL': 'Продажа', 'INPUT': 'Пополнение', 'OUTPUT': 'Вывод',
    'COUPON': 'Купон', 'DIVIDEND': 'Дивиденд', 'BOND_REPAYMENT': 'Погашение облигации',
}


def amount(raw):
    try:
        unit, value = money(raw)
        return f'{value:f} {unit}'
    except (AttributeError, ArithmeticError, ValueError, TypeError):
        return '—'


def snapshot_asset_price(position, future_quotes):
    if position.get('instrumentType') == 'futures':
        quote = future_quotes.get(position.get('instrumentUid'), {})
        points, _ = futures_terms(quote)
        if points is not None and points > 0:
            return f'{points:f} пт'
    return amount(position.get('currentPrice'))


class BrokerTask(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)
    progress = pyqtSignal(object)

    def __init__(self, task, parent):
        super().__init__(parent)
        self.task = task

    def run(self):
        try:
            self.succeeded.emit(self.task(self.progress.emit))
        except BrokerSetupError as error:
            self.failed.emit(str(error))
        except Exception:
            self.failed.emit('Не удалось завершить операцию в Companion. Сохранённые данные доступны.')
        finally:
            self.task = None


class RefreshRow(QFrame):
    def __init__(self, title, state='Ожидает загрузки'):
        super().__init__()
        self.setObjectName('CpRefreshRow')
        self.setMinimumHeight(40)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)
        self.title = QLabel(title)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        layout.addWidget(self.title, 1)
        self.indicator = QProgressBar()
        self.indicator.setRange(0, 0)
        self.indicator.setTextVisible(False)
        self.indicator.setFixedSize(32, 6)
        self.indicator.setAccessibleName(title)
        layout.addWidget(self.indicator)
        self.status = QLabel()
        self.status.setObjectName('CpRefreshState')
        self.status.setWordWrap(True)
        self.status.setFixedWidth(152)
        layout.addWidget(self.status)
        self.set_state(state)

    def set_state(self, text, tone='muted', *, active=False):
        self.status.setText(text)
        self.status.setProperty('tone', tone)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.indicator.setVisible(active)


class RefreshDialog(QDialog):
    retry_requested = pyqtSignal(str)
    account_states = {
        'downloading': ('Загружается…', 'active', True),
        'downloaded': ('Загружено', 'success', False),
        'failed': ('Ошибка загрузки', 'error', False),
    }
    history_states = {
        'history_running': ('Выполняется…', 'active', True),
        'history_done': ('Пересчитано', 'success', False),
        'history_cached': ('По сохранённым котировкам', 'success', False),
        'history_failed': ('Пересчёт не завершён', 'error', False),
        'history_skipped': ('Пропущено', 'muted', False),
    }

    def __init__(self, accounts, theme, parent, *, allow_retry=True):
        super().__init__(parent)
        self.setObjectName('CpUpdateDialog')
        self.setWindowTitle('Обновление счетов')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        heading = QLabel('Загрузка данных из Т-Банка')
        heading.setObjectName('CpRefreshHeading')
        layout.addWidget(heading)
        self.scroll = QScrollArea()
        self.scroll.setObjectName('CpRefreshAccounts')
        self.scroll.setAccessibleName('Статус загрузки по счетам')
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.accounts = None
        self.rows = {}
        self.allow_retry = allow_retry
        self.retry_account = None
        self.set_accounts(accounts)
        layout.addWidget(self.scroll, 1)

        self.history = RefreshRow('Сверка и пересчёт истории', 'После загрузки')
        self.history.setToolTip('Используются сохранённые результаты сверки остатков.')
        layout.addWidget(self.history)
        self.summary = QLabel('Брокер загружает историю по каждому счёту. Это может занять несколько минут.')
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setObjectName('Muted')
        layout.addWidget(self.summary)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setObjectName('CpRefreshOk')
        self.ok_button.setEnabled(False)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        color = TOKENS[theme]
        self.setStyleSheet(
            f'QDialog#CpUpdateDialog, QScrollArea#CpRefreshAccounts, '
            f'QWidget#CpRefreshRows {{background:{color["workspace"]};color:{color["text"]};}}'
            f'QFrame#CpRefreshRow {{background:{color["field"]};'
            f'border:1px solid {color["divider"]};border-radius:9px;}}'
            f'QDialog#CpUpdateDialog QLabel {{background:transparent;color:{color["text"]};}}'
            'QDialog#CpUpdateDialog QLabel#CpRefreshHeading {font-size:18px;font-weight:650;}'
            f'QDialog#CpUpdateDialog QLabel#Muted, QLabel#CpRefreshState[tone="muted"] '
            f'{{color:{color["muted"]};}}'
            f'QDialog#CpUpdateDialog QLabel#CpRefreshState[tone="success"] {{color:{color["positive"]};}}'
            f'QDialog#CpUpdateDialog QLabel#CpRefreshState[tone="error"] {{color:{color["negative"]};}}'
            f'QDialog#CpUpdateDialog QProgressBar {{background:{color["secondary"]};border:none;border-radius:3px;}}'
            f'QDialog#CpUpdateDialog QProgressBar::chunk {{background:{color["accent"]};border-radius:3px;}}'
            f'QPushButton#CpRefreshOk,QPushButton#CpRefreshRetry {{color:{color["selected_text"]};background:{color["selected"]};'
            f'border:1px solid {color["border"]};border-radius:8px;min-width:62px;padding:5px 10px;}}'
            f'QPushButton#CpRefreshOk:hover,QPushButton#CpRefreshOk:focus,QPushButton#CpRefreshRetry:hover,'
            f'QPushButton#CpRefreshRetry:focus {{border-color:{color["accent"]};}}'
            f'QPushButton#CpRefreshOk:disabled,QPushButton#CpRefreshRetry:disabled '
            f'{{color:{color["muted"]};background:{color["secondary"]};}}'
        )

    def set_accounts(self, accounts):
        if self.accounts == accounts:
            return
        self.accounts = accounts
        content = QWidget()
        content.setObjectName('CpRefreshRows')
        rows = QVBoxLayout(content)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(6)
        self.rows = {}
        for key, name in accounts:
            row = RefreshRow(name)
            row.retry = QPushButton('Повторить')
            row.retry.setObjectName('CpRefreshRetry')
            row.retry.setAccessibleName(f'Повторить обновление счёта {name}')
            row.retry.setAutoDefault(False)
            row.retry.clicked.connect(lambda checked=False, account=key: self.retry_requested.emit(account))
            row.retry.hide()
            row.retry.setEnabled(False)
            row.layout().addWidget(row.retry)
            rows.addWidget(row)
            self.rows[key] = row
        rows.addStretch()
        self.scroll.setWidget(content)
        self.scroll.setMinimumHeight(min(220, max(48, len(accounts) * 46)))

    def open_centered(self):
        self.adjustSize()
        self.resize(540, self.height())
        self.open()
        frame = self.frameGeometry()
        frame.moveCenter(self.parentWidget().frameGeometry().center())
        available = self.parentWidget().screen().availableGeometry()
        frame.moveLeft(max(available.left(), min(frame.left(), available.right() - frame.width() + 1)))
        frame.moveTop(max(available.top(), min(frame.top(), available.bottom() - frame.height() + 1)))
        self.move(frame.topLeft())

    def show_progress(self, event):
        if event.stage == 'accounts':
            if self.retry_account is None:
                self.set_accounts(event.accounts)
        elif event.stage in self.account_states and event.account in self.rows:
            text, tone, active = self.account_states[event.stage]
            row = self.rows[event.account]
            row.set_state(text, tone, active=active)
            row.retry.setVisible(self.allow_retry and event.stage == 'failed')
            if active:
                self.scroll.ensureWidgetVisible(row, 0, 6)
        elif event.stage in self.history_states:
            text, tone, active = self.history_states[event.stage]
            self.history.set_state(text, tone, active=active)

    def show_failure(self):
        for account, row in self.rows.items():
            if self.retry_account is not None and account != self.retry_account:
                continue
            tone = row.status.property('tone')
            if tone == 'active':
                row.set_state('Загрузка прервана', 'error')
                row.retry.setVisible(self.allow_retry)
            elif tone == 'muted':
                row.set_state('Загрузка не началась')
        if self.history.status.property('tone') == 'active':
            self.history.set_state('Пересчёт прерван', 'error')
        elif self.history.status.property('tone') == 'muted':
            self.history.set_state('Пропущено')

    def show_legacy_results(self, results):
        for (name, ok), row in zip(results, self.rows.values()):
            if row.title.text() == name:
                text, tone, active = self.account_states['downloaded' if ok else 'failed']
                row.set_state(text, tone, active=active)
        self.history.set_state('Нет сведений о пересчёте')

    def finish(self, message):
        self.retry_account = None
        self.summary.setText(message)
        self.ok_button.setEnabled(True)
        for row in self.rows.values():
            row.retry.setEnabled(not row.retry.isHidden())
        self.ok_button.setFocus()

    def start_retry(self, account):
        self.retry_account = account
        self.ok_button.setEnabled(False)
        for row in self.rows.values():
            row.retry.setEnabled(False)
        row = self.rows[account]
        row.retry.hide()
        row.set_state('Загружается…', 'active', active=True)
        self.scroll.ensureWidgetVisible(row, 0, 6)
        self.history.set_state('После загрузки')
        self.summary.setText(f'Повторное обновление счёта «{row.title.text()}».')

    def reject(self):
        if self.ok_button.isEnabled():
            super().reject()


class ManagedBrokerPanel(QWidget):
    busy_changed = pyqtSignal(bool)
    data_changed = pyqtSignal()
    refresh_completed = pyqtSignal(str)

    def __init__(self, broker, parent=None):
        super().__init__(parent)
        self.broker = broker
        self.task = None
        self.refresh_dialog = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(12)
        bar = QHBoxLayout()
        title = QLabel('Т-Инвестиции')
        title.setObjectName('CpSettingsSection')
        bar.addWidget(title, 1)
        self.add_button = QPushButton('Добавить счёт')
        self.add_button.clicked.connect(self.add_account)
        bar.addWidget(self.add_button)
        self.refresh_button = QPushButton('Обновить все счета')
        self.refresh_button.clicked.connect(lambda: self.refresh())
        bar.addWidget(self.refresh_button)
        layout.addLayout(bar)
        self.status = QLabel('Для каждого счёта нужен токен Т-Банка с правом «Только чтение».')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName('Muted')
        layout.addWidget(self.status)
        self.account = BelowComboBox()
        self.account.setAccessibleName('Подключённый счёт Т-Инвестиций')
        self.account.currentIndexChanged.connect(self.show_snapshot)
        layout.addWidget(self.account)
        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(250)
        self.tables = {}
        for key, label, headers in (
            ('assets', 'Активы', ('Инструмент', 'Класс', 'Количество', 'Цена банка')),
            ('cash', 'Деньги', ('Валюта', 'Остаток', 'Блокировки', 'ГО')),
            ('flows', 'Пополнения и выводы', ('Дата', 'Операция', 'Сумма')),
            ('income', 'Купоны и дивиденды', ('Дата', 'Выплата', 'Сумма')),
            ('operations', 'Операции', ('Дата', 'Операция', 'Сумма')),
        ):
            table = QTableWidget(0, len(headers))
            table.setHorizontalHeaderLabels(headers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            table.verticalHeader().hide()
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            table.setAlternatingRowColors(True)
            self.tables[key] = table
            self.tabs.addTab(table, label)
        layout.addWidget(self.tabs)
        self.snapshot_label = QLabel()
        self.snapshot_label.setObjectName('CpConnectionDate')
        self.snapshot_label.setWordWrap(True)
        layout.addWidget(self.snapshot_label)
        layout.addStretch()
        self.reload_accounts()

    def reload_accounts(self, select=None):
        selected = select or self.account.currentData()
        self.account.blockSignals(True)
        self.account.clear()
        for row in self.broker.accounts():
            self.account.addItem(row['name'], row['id'])
        self.account.setCurrentIndex(max(0, self.account.findData(selected)))
        self.account.blockSignals(False)
        self.account.setVisible(bool(self.account.count()))
        self.tabs.setVisible(bool(self.account.count()))
        self.refresh_button.setEnabled(bool(self.account.count()) and self.task is None)
        self.show_snapshot()

    def add_account(self):
        if self.task is not None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Добавить счёт Т-Инвестиций')
        dialog.setMinimumWidth(470)
        form = QFormLayout(dialog)
        token = QLineEdit()
        token.setMaxLength(4096)
        token.setAcceptDrops(False)
        token.setEchoMode(QLineEdit.EchoMode.Password)
        token.setAccessibleName('Токен Т-Банка')
        form.addRow('Токен только для чтения', token)
        route = BelowComboBox()
        route.addItem('Системный маршрут Windows', False)
        route.addItem('Прямо к Т-Банку', True)
        route.setAccessibleName('Маршрут подключения')
        form.addRow('Маршрут подключения', route)
        explanation = QLabel('При прямом подключении Т-Банк видит публичный IP вашего подключения.')
        explanation.setWordWrap(True)
        explanation.setObjectName('Muted')
        form.addRow(explanation)
        explanation.setVisible(bool(route.currentData()))
        route.currentIndexChanged.connect(lambda _: explanation.setVisible(bool(route.currentData())))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Найти счёт')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if not dialog.exec():
            return
        entered, direct = token.text(), bool(route.currentData())
        token.clear()
        self.status.setText('Проверяем соединение и ищем счёт в Т-Банке…')
        self.run_task(lambda _: self.broker.discover(entered, direct), self.confirm_account)

    def confirm_account(self, draft):
        existing = self.broker.existing(draft)
        if existing and QMessageBox.question(
            self, 'Заменить токен', f'Этот счёт уже подключён как «{existing["name"]}». Заменить его токен?'
        ) != QMessageBox.StandardButton.Yes:
            self.status.setText('Сохранённый токен оставлен без изменений.')
            return
        name, accepted = QInputDialog.getText(
            self, 'Название счёта', f'Т-Банк подтвердил счёт ••••{draft["last4"]}. Название в Companion',
            text=existing['name'] if existing else draft['name'],
        )
        if not accepted:
            self.status.setText('Добавление счёта отменено.')
            return
        try:
            key = self.broker.save(draft, name, replace=bool(existing))
        except BrokerSetupError as error:
            self.status.setText(str(error))
            return
        except (OSError, sqlite3.Error):
            self.status.setText('Companion не смог сохранить привязку в этом профиле.')
            return
        self.reload_accounts(key)
        self.data_changed.emit()
        self.status.setText('Счёт добавлен, токен зашифрован. Нажмите «Обновить все счета».')

    def refresh(self, *, background=False):
        if self.task is None and self.account.count() and self.refresh_dialog is None:
            self.status.setText('Загружаем данные из Т-Банка…')
            structured_refresh = getattr(self.broker, 'refresh_with_progress', None)
            if not background:
                accounts = tuple((self.account.itemData(i), self.account.itemText(i))
                                 for i in range(self.account.count()))
                window = self.window()
                theme = window.property('companionTheme') or 'companion_light'
                self.refresh_dialog = RefreshDialog(accounts, theme, window, allow_retry=structured_refresh is not None)
                self.refresh_dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                self.refresh_dialog.finished.connect(self.clear_refresh_dialog)
                self.refresh_dialog.retry_requested.connect(self.retry_refresh)
                self.refresh_dialog.open_centered()
            if structured_refresh is None:
                self.run_task(self.broker.refresh, self.finish_legacy_refresh, failed=self.fail_refresh)
            else:
                self.run_task(lambda progress: structured_refresh(progress, progress),
                              self.finish_refresh, failed=self.fail_refresh)

    def retry_refresh(self, account_id):
        dialog = self.refresh_dialog
        if self.task is not None or dialog is None or account_id not in dialog.rows:
            return
        if not dialog.rows[account_id].retry.isEnabled():
            return
        dialog.start_retry(account_id)
        self.run_task(lambda progress: self.broker.refresh_with_progress(progress, progress, account_id=account_id),
                      self.finish_refresh, failed=self.fail_refresh)

    def clear_refresh_dialog(self):
        self.refresh_dialog = None

    def finish_legacy_refresh(self, results):
        if self.refresh_dialog is not None:
            self.refresh_dialog.show_legacy_results(results)
        self.finish_refresh(results)

    def finish_refresh(self, results):
        self.show_snapshot()
        successful = sum(ok for _, ok in results)
        failures = ', '.join(name for name, ok in results if not ok)
        retry = self.refresh_dialog.retry_account if self.refresh_dialog is not None else None
        if retry is not None and results:
            name, ok = results[0]
            message = f'Счёт «{name}» обновлён.' if ok else f'Не удалось обновить счёт «{name}».'
        else:
            message = f'Обновлено счетов: {successful} из {len(results)}.'
            if failures:
                message += f' Требуют повторной проверки: {failures}.'
        if diagnosis := getattr(self.broker, 'refresh_failure_status', ''):
            message += f' {diagnosis}'
        if history := getattr(self.broker, 'historical_status', ''):
            message += f' {history}'
        self.status.setText(message)
        self.data_changed.emit()
        self.refresh_completed.emit(message)

    def fail_refresh(self, message):
        self.status.setText(message)
        if self.refresh_dialog is not None:
            self.refresh_dialog.show_failure()
        self.refresh_completed.emit(message)

    def show_task_progress(self, progress):
        if isinstance(progress, RefreshProgress):
            if self.refresh_dialog is not None:
                self.refresh_dialog.show_progress(progress)
        else:
            self.status.setText(progress)

    def run_task(self, task, done, *, failed=None):
        self.task = BrokerTask(task, self)
        self.task.succeeded.connect(done)
        self.task.failed.connect(failed or self.status.setText)
        self.task.progress.connect(self.show_task_progress)
        self.task.finished.connect(self.task_finished)
        self.add_button.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.busy_changed.emit(True)
        self.task.start()

    def task_finished(self):
        self.task.deleteLater()
        self.task = None
        self.add_button.setEnabled(True)
        self.refresh_button.setEnabled(bool(self.account.count()))
        self.busy_changed.emit(False)
        if self.refresh_dialog is not None:
            self.refresh_dialog.finish(self.status.text())

    def show_snapshot(self, *_):
        for table in self.tables.values():
            table.setRowCount(0)
        account = self.account.currentData()
        try:
            snapshot = self.broker.projection(account) if account else None
        except Exception:
            self.snapshot_label.setText('Сохранённый снимок недоступен.')
            return
        if not snapshot:
            self.snapshot_label.setText('Снимок появится после первого обновления.' if account else '')
            return
        fetched = datetime.fromisoformat(snapshot['fetched_at']).astimezone()
        self.snapshot_label.setText(f'Данные Т-Банка от {fetched:%d.%m.%Y, %H:%M}. Полная сверка с отчётом брокера не выполнена.')
        self.fill('assets', [
            (entry.get('ticker') or entry.get('figi') or '—',
             {'bond': 'Облигация', 'share': 'Акция', 'etf': 'Фонд', 'futures': 'Фьючерс',
              'option': 'Опцион', 'currency': 'Валюта'}.get(entry.get('instrumentType'), '—'),
             self.quantity(entry.get('quantity')), snapshot_asset_price(entry, snapshot.get('future_quotes', {})))
            for entry in snapshot['portfolio'].get('positions', ())
        ])
        self.fill('cash', [
            (entry['currency'], amount(entry.get('reported_balance')), amount(entry.get('blocked')),
             amount(entry.get('blocked_guarantee')))
            for entry in snapshot['cash_availability'].get('currencies', ())
        ])
        rows = []
        flows = []
        income = []
        for entry in sorted(snapshot['operations'], key=lambda row: row.get('date', ''), reverse=True):
            kind = entry.get('type', '').removeprefix('OPERATION_TYPE_')
            row = (entry.get('date', '')[:10], OPERATIONS.get(kind, kind.replace('_', ' ').lower()),
                   amount(entry.get('payment')))
            rows.append(row)
            if entry.get('state') == 'OPERATION_STATE_EXECUTED':
                if kind in ('INPUT', 'OUTPUT'):
                    flows.append(row)
                if kind in ('COUPON', 'DIVIDEND'):
                    income.append(row)
        self.fill('flows', flows)
        self.fill('income', income)
        self.fill('operations', rows)

    @staticmethod
    def quantity(raw):
        from decimal import Decimal
        if not isinstance(raw, dict) or 'units' not in raw:
            return '—'
        return f'{Decimal(raw["units"]) + Decimal(raw.get("nano", 0)) / 1_000_000_000:f}'

    def fill(self, key, rows):
        table = self.tables[key]
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, value in enumerate(row):
                table.setItem(index, column, QTableWidgetItem(str(value)))
