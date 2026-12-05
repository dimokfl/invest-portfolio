"""Broker source status and explicit handoff to the token window."""
import sqlite3
from datetime import datetime

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from features.portfolio.cash_source40 import CashLinkError, conflicting_links, load_link
from features.portfolio.companion_broker import open_launcher
from ui.dropdown import BelowComboBox
from ui.account_labels import account_label


def label(text, role=''):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setObjectName(role)
    return widget


def amount(value):
    if value is None:
        return '—'
    return format(value, ',.9f').rstrip('0').rstrip('.').replace(',', '\u00a0').replace('.', ',')


class BrokerSources(QWidget):
    def __init__(self, context, module_root, parent=None):
        super().__init__(parent)
        self.context = context
        self.module_root = module_root
        self.appearance = 'light'
        self.cards = []
        self.routes = {}
        self.previous = {}
        self.process = None
        self.active_account = None
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(500)
        self.poll_timer.timeout.connect(self._poll_launcher)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(11)
        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        heading.addWidget(label('Т-Инвестиции', 'CpSettingsSection'))
        heading.addWidget(label('Только чтение. Токен вводится в защищённом окне.', 'CpConnectionDate'))
        header.addLayout(heading, 1)
        self.reload_button = QPushButton('Перечитать снимки')
        self.reload_button.clicked.connect(self.refresh)
        header.addWidget(self.reload_button)
        layout.addLayout(header)
        self.status = label('', 'Muted')
        self.status.setAccessibleName('Состояние подключения Т-Инвестиций')
        self.status.hide()
        layout.addWidget(self.status)
        for account in context.db.get_accounts():
            card = QFrame()
            card.setObjectName('PortfolioShelf')
            content = QVBoxLayout(card)
            content.setContentsMargins(16, 10, 16, 12)
            content.setSpacing(6)
            top = QHBoxLayout()
            name = account_label(account['name'])
            account_heading = QVBoxLayout()
            account_heading.setSpacing(3)
            account_heading.addWidget(label(name, 'CpConnectionTitle'))
            note = label('', 'CpConnectionDate')
            account_heading.addWidget(note)
            top.addLayout(account_heading, 1)
            if name == 'Облигационный':
                route = BelowComboBox()
                route.setAccessibleName('Маршрут подключения Облигационного счёта')
                route.addItem('Системный маршрут', False)
                route.addItem('Прямо к Т-Банку', True)
                route.setItemData(1, 'Только для запроса к Т-Банку. Банк увидит публичный IP вашего подключения.',
                                  Qt.ItemDataRole.ToolTipRole)
                route.setToolTip('При прямом соединении банк видит публичный IP вашего подключения.')
                self.routes[str(account['id'])] = route
            button = QPushButton('Открыть подключение')
            button.setAccessibleName(f'Открыть подключение к счёту «{name}»')
            if module_root is None:
                button.setToolTip('Для подключения запустите Companion с проверенным модулем Т-Инвестиций.')
            button.clicked.connect(lambda _, key=str(account['id']), title=name: self._open(key, title))
            top.addWidget(button)
            content.addLayout(top)
            if name == 'Облигационный':
                content.addWidget(route, 0, Qt.AlignmentFlag.AlignLeft)
            table = QWidget()
            table.setObjectName('CpConnectionFigures')
            grid = QGridLayout(table)
            grid.setContentsMargins(12, 8, 12, 8)
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(5)
            content.addWidget(table)
            layout.addWidget(card)
            self.cards.append((str(account['id']), note, table, grid, button))
        layout.addWidget(label('Остатки показаны в валютах банка. Свободная сумма для вывода здесь не рассчитана.', 'CpConnectionDate'))
        layout.addStretch()

    def active(self):
        return self.process is not None

    def set_theme(self, theme):
        self.appearance = 'light' if theme.endswith('_light') else 'dark'

    def _links(self):
        links = self.context.settings.get('tinvest_cash_sources40', {})
        return links if isinstance(links, dict) else {}

    def _show_status(self, message):
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def refresh(self):
        links = self._links()
        conflicts = conflicting_links(links)
        now = self.context.clock.now()
        for key, note, table, grid, button in self.cards:
            while grid.count():
                grid.takeAt(0).widget().deleteLater()
            link = links.get(key)
            button.setEnabled(self.module_root is not None and not self.active() and key not in conflicts and bool(link))
            route = self.routes.get(key)
            if route is not None:
                route.setEnabled(button.isEnabled())
            previous_link, previous_rows = self.previous.get(key, (None, ()))
            if not link or key in conflicts:
                self.previous.pop(key, None)
                note.setText('Проверьте привязку источника' if key in conflicts else 'Источник пока не привязан')
                table.hide()
                continue
            retained = False
            try:
                rows = load_link(link, int(key), now, self.context.config.timezone)
                note.setText('Ожидается первый снимок банка')
            except CashLinkError:
                self.previous.pop(key, None)
                note.setText('Проверьте привязку источника')
                button.setEnabled(False)
                if route is not None:
                    route.setEnabled(False)
                table.hide()
                continue
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError, sqlite3.Error):
                rows = ()
                note.setText('Сохранённый источник сейчас недоступен')
            if previous_link == link and previous_rows and (not rows or rows[0].generation < previous_rows[0].generation):
                rows = previous_rows
                retained = True
            if rows:
                self.previous[key] = (link, rows)
            else:
                self.previous.pop(key, None)
            table.setVisible(bool(rows))
            if not rows:
                continue
            date = datetime.fromisoformat(rows[0].day).strftime('%d.%m.%Y, %H:%M')
            qualifier = ' · новый снимок недоступен' if retained else ''
            note.setText(f'Снимок банка · {date}{qualifier}')
            for column, heading in enumerate(('Валюта', 'Остаток банка', 'Блокировки', 'Гарантийное обеспечение')):
                grid.addWidget(label(heading, 'CpConnectionColumn'), 0, column)
                grid.setColumnStretch(column, 1)
            for index, row in enumerate(rows, 1):
                for column, value in enumerate((row.currency, amount(row.reported), amount(row.blocked), amount(row.guarantee))):
                    grid.addWidget(label(value, 'CpConnectionValue'), index, column)
        if not self.cards:
            self._show_status('В портфеле нет счетов.')
        elif self.module_root is None:
            self._show_status('Для нового подключения запустите Companion с проверенным модулем Т-Инвестиций.')

    def _open(self, key, name):
        links = self._links()
        if self.active() or key in conflicting_links(links):
            return
        route = self.routes.get(key)
        direct = route is not None and bool(route.currentData())
        try:
            self.process = open_launcher(self.module_root, name, links.get(key), direct=direct, theme=self.appearance)
        except ValueError as error:
            self._show_status(f'{name} · {error}')
            return
        except OSError:
            self._show_status(f'{name} · Не удалось запустить модуль подключения.')
            return
        self.active_account = (key, name)
        self.poll_timer.start()
        self._show_status(f'{name} · Открывается защищённое окно подключения.')
        self.reload_button.setEnabled(False)
        for route in self.routes.values():
            route.setEnabled(False)
        for _, _, _, _, button in self.cards:
            button.setEnabled(False)

    def _poll_launcher(self):
        code = self.process.poll()
        if code is None:
            return
        self.poll_timer.stop()
        self.process = None
        key, name = self.active_account
        self.active_account = None
        _, previous = self.previous.get(key, (None, ()))
        self.reload_button.setEnabled(True)
        self.refresh()
        _, current = self.previous.get(key, (None, ()))
        if current and (not previous or current[0].generation > previous[0].generation):
            message = 'Загружен новый снимок банка.'
        elif code == 0:
            message = 'Модуль закрыт. Нового снимка пока нет.'
        else:
            message = 'Модуль завершился с ошибкой. Доступен последний сохранённый снимок.'
        self._show_status(f'{name} · {message}')
