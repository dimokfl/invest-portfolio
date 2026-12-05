"""Главное окно приложения — полная версия."""
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QFormLayout,
    QGridLayout,
    QPushButton, QStackedWidget, QLabel, QFrame, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QSplitter,
    QTabWidget, QMessageBox, QCheckBox, QSizePolicy,
    QDialog, QDialogButtonBox, QDateEdit, QComboBox, QDoubleSpinBox,
    QSpinBox, QLineEdit
)
from PyQt6.QtCore import Qt, QDate, QTimer
from PyQt6.QtGui import QColor, QFont
from datetime import datetime

from database import db
from settings import settings
from ui.styles import get_theme
from services.market_refresh_worker import MarketRefreshWorker

def _t():
    return get_theme(settings.get('theme', 'classic'))


# ══════════════════════════════════════════════════════════
#   ПАЛИТРА
# ══════════════════════════════════════════════════════════
COLOR_POS = '#10B981'
BG_POS = '#ECFDF5'
COLOR_NEG = '#EF4444'
BG_NEG = '#FEF2F2'
COLOR_MUTED = '#94A3B8'
BG_ARCHIVE = '#F1F5F9'
TXT_ARCHIVE = '#94A3B8'
BG_LONG = '#DBEAFE'
TXT_LONG = '#1E40AF'
BG_SHORT = '#FEF3C7'
TXT_SHORT = '#92400E'


# ══════════════════════════════════════════════════════════
#   УТИЛИТЫ
# ══════════════════════════════════════════════════════════
def _setup_table(table, columns, table_key=None):
    """columns — список (заголовок, ширина)."""
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels([c[0] for c in columns])
    for i, (_, w) in enumerate(columns):
        table.setColumnWidth(i, w)

    h = table.horizontalHeader()
    h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    h.setStretchLastSection(False)
    h.setMinimumSectionSize(50)
    h.setCascadingSectionResizes(False)
    h.setSectionsMovable(False)
    h.setHighlightSections(True)
    h.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)

    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setSortingEnabled(False)
    table.verticalHeader().setVisible(False)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.TextElideMode.ElideRight)

    table._resizing = False
    h.sectionResized.connect(
        lambda idx, old, new, t=table: _on_column_resized(t, idx, old, new))

    # ── Сохранение ширин ──
    if table_key is None:
        table_key = table.objectName() or 'default'
    table.setObjectName(table_key)
    _bind_column_width_save(table, table_key)
    
def _bind_column_width_save(table, table_key: str):
    """Привязывает сохранение ширины столбца в settings.json
    при ручном изменении пользователем."""
    header = table.horizontalHeader()

    def _on_section_resized(index, old_size, new_size):
        # Не сохраняем, если это программное изменение
        if getattr(table, '_resizing', False):
            return
        # Не сохраняем при автоподгонке
        try:
            if settings.get('auto_column_width', True):
                return
        except Exception:
            return
        item = table.horizontalHeaderItem(index)
        if item:
            settings.set_column_width(table_key, item.text(), new_size)

    header.sectionResized.connect(_on_section_resized)


def _restore_column_widths(table):
    """Восстанавливает сохранённые ширины столбцов."""
    if table is None:
        return
    table_key = table.objectName()
    if not table_key:
        return
    saved = settings.get_column_widths(table_key)
    if not saved:
        return

    # Ставим флаг — не сохранять во время восстановления
    old_flag = getattr(table, '_resizing', False)
    table._resizing = True
    try:
        for i in range(table.columnCount()):
            item = table.horizontalHeaderItem(i)
            if not item:
                continue
            w = saved.get(item.text())
            if w and w > 0:
                table.setColumnWidth(i, w)
    finally:
        table._resizing = old_flag
        
        
def _center_all_cells(table, skip_columns=None):
    """
    Центрирует все ячейки таблицы, кроме столбцов из skip_columns.
    Работает с уже заполненной таблицей.
    """
    skip = set(skip_columns or [])
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            if c in skip:
                continue
            it = table.item(r, c)
            if it:
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)        
        
def _on_column_resized(table, index, old_size, new_size):
    """
    Режим «правая фиксация»: изменение ширины столбца компенсируется
    соседом справа, правая граница таблицы остаётся на месте.
    """
    try:
        mode = settings.get('column_resize_mode', 'accordion')
    except Exception:
        return
    if mode != 'right_fixed':
        return
    if getattr(table, '_resizing', False):
        return

    delta = new_size - old_size
    if delta == 0:
        return

    header = table.horizontalHeader()
    min_width = max(header.minimumSectionSize(), 50)

    # Ищем следующий ВИДИМЫЙ столбец справа
    next_idx = index + 1
    while next_idx < table.columnCount() and table.isColumnHidden(next_idx):
        next_idx += 1
    if next_idx >= table.columnCount():
        return

    cur_next = table.columnWidth(next_idx)

    table._resizing = True
    try:
        if delta > 0:
            # Тянем вправо: сжимаем соседа
            actual = min(delta, cur_next - min_width)
            if actual < 0:
                actual = 0
            if actual < delta:
                # Места не хватило — откатываем часть своей ширины
                table.setColumnWidth(index, old_size + actual)
            table.setColumnWidth(next_idx, cur_next - actual)
        else:
            # Тянем влево: расширяем соседа
            table.setColumnWidth(next_idx, cur_next - delta)
    finally:
        table._resizing = False

def _auto_size_columns(table):
    """Автоподгонка ширины, если включена в настройках."""
    if not settings.get('auto_column_width', True):
        return
    table.resizeColumnsToContents()
    for i in range(table.columnCount()):
        if table.columnWidth(i) < 40:
            table.setColumnWidth(i, 40)


def _fmt(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:,.{decimals}f}".replace(',', ' ')
    
def _fmt_date(value) -> str:
    """ISO (yyyy-MM-dd) → дд.мм.гггг. Пустое → пусто."""
    if not value:
        return ''
    s = str(value)[:10]
    if len(s) != 10 or s[4] != '-' or s[7] != '-':
        return s
    y, m, d = s.split('-')
    return f"{d}.{m}.{y}"
    
def _darken(hex_color: str, factor: float = 0.65) -> str:
    """Затемняет HEX-цвет (factor 0..1). Для текста на светлом фоне."""
    if not hex_color or not hex_color.startswith('#'):
        return '#475569'
    h = hex_color.lstrip('#')
    if len(h) != 6:
        return '#475569'
    try:
        r = int(h[0:2], 16)
        g = int(h[2:4], 16)
        b = int(h[4:6], 16)
    except ValueError:
        return '#475569'
    r = int(r * factor)
    g = int(g * factor)
    b = int(b * factor)
    return f"#{r:02X}{g:02X}{b:02X}"

def _fmt_signed(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:+,.{decimals}f}".replace(',', ' ')
    
class _NumItem(QTableWidgetItem):
    """Ячейка с числом, которая сортируется как число, а не текст."""
    def __init__(self, text: str, num: int):
        super().__init__(text)
        self._num = num
        self.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

    def __lt__(self, other):
        if isinstance(other, _NumItem):
            return self._num < other._num
        return super().__lt__(other)   


def _num_cell(idx: int, use_zeros: bool = None) -> QTableWidgetItem:
    if use_zeros is None:
        use_zeros = settings.get('show_row_numbers_with_zeros', True)
    text = f"{idx:02d}" if use_zeros else str(idx)
    return _NumItem(text, idx)


def _center_item(text) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    return it


def _make_delta(rub, pct):
    if rub is None or pct is None:
        return QTableWidgetItem('—'), QTableWidgetItem('—')
    it1 = QTableWidgetItem(_fmt_signed(rub))
    it2 = QTableWidgetItem(f"{pct:+.2f}%")
    for it in (it1, it2):
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if rub > 0:
        c, bg = QColor(COLOR_POS), QColor(BG_POS)
    elif rub < 0:
        c, bg = QColor(COLOR_NEG), QColor(BG_NEG)
    else:
        c, bg = QColor(COLOR_MUTED), None
    for it in (it1, it2):
        it.setForeground(c)
        if bg:
            it.setBackground(bg)
        f = it.font(); f.setBold(True); it.setFont(f)
    return it1, it2


# ══════════════════════════════════════════════════════════
#   САЙДБАР
# ══════════════════════════════════════════════════════════
class SidebarButton(QPushButton):
    def __init__(self, text, icon='', submenu=False):
        super().__init__(f"  {icon}   {text}" if icon else f"  {text}")
        self.setObjectName("SidebarSubButton" if submenu else "SidebarButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)


# ══════════════════════════════════════════════════════════
#   ГЛАВНОЕ ОКНО
# ══════════════════════════════════════════════════════════
class MainWindow(QMainWindow):
    def _show_market_status(self, text):
        self.market_refresh_status.setText(text)
        def stamp(value):
            try:
                return datetime.fromisoformat(value).astimezone().strftime('%d.%m.%Y %H:%M:%S')
            except (TypeError, ValueError):
                return 'нет подтверждённого обновления'
        details = [
            'Последняя попытка: ' + stamp(settings.get('last_market_refresh_attempt_at')),
            'Последнее полное обновление: ' + stamp(settings.get('last_market_refresh_success_at')),
            'Последнее частичное обновление: ' + stamp(settings.get('last_market_refresh_partial_at')),
            'При ошибке сохранённые цены и их даты не изменяются.',
        ]
        remaining = self._market_retry_timer.remainingTime()
        if remaining >= 0:
            details.append(f'Повторная попытка примерно через {max(1, (remaining + 999) // 1000)} с.')
        self.market_refresh_status.setToolTip('\n'.join(details))

    def _schedule_market_retry(self):
        interval = int(settings.get('auto_refresh_interval_min', 60) or 0)
        if (interval <= 0 or self._close_when_refresh_finishes
                or not settings.get('auto_refresh_on_startup', True)
                or not settings.get('enable_moex', True)):
            return
        maximum = max(30, min(900, interval * 60))
        delay = min(maximum, 30 * 2 ** min(self._market_refresh_failures - 1, 10))
        self._market_retry_timer.start(int(delay * 1000))
        self._show_market_status(self.market_refresh_status.text())

    def __init__(self, context=None):
        super().__init__()
        if context is None:
            from runtime.bootstrap import get_context
            context = get_context()
        self.context = context
        self.setWindowTitle("Инвестиционный портфель")
        self.resize(1500, 900)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Сайдбар ──
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        logo = QLabel("💼 InvestFolio")
        logo.setObjectName("SidebarLogo")
        sl.addWidget(logo)

        self.nav_buttons = []
        nav_items = [
            ("Счета", "💼", False),
            ("Облигации", "📊", True),
            ("Акции", "📈", True),
            ("Фонды", "🏦", True),
            ("Опционы", "🎯", True),
            ("Фьючерсы", "📅", True),
            ("Месячная доходность", "💰", False),
            ("Общая доходность", "🗓", False),
            ("Отчёт", "🥧", False),
            ("Денежные операции", "💵", False),
            ("Настройки", "⚙️", False),
        ]
        for name, icon, submenu in nav_items:
            btn = SidebarButton(name, icon, submenu)
            btn.clicked.connect(self._make_handler(len(self.nav_buttons)))
            sl.addWidget(btn)
            self.nav_buttons.append(btn)
        sl.addStretch()
        v = QLabel("  v1.0.0")
        v.setStyleSheet("color: #475569; padding: 10px 20px; font-size: 11px;")
        sl.addWidget(v)
        layout.addWidget(sidebar)

        # ── Правая часть ──
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        # Топбар
        self.topbar = QFrame()
        self.topbar.setObjectName("Topbar")
        tl = QHBoxLayout(self.topbar)
        tl.setContentsMargins(20, 6, 20, 6)
        tl.setSpacing(10)

        self.topbar_title = QLabel("ПОРТФЕЛЬ")
        self.topbar_title.setObjectName("TopbarTitle")
        tl.addWidget(self.topbar_title)
        self.market_refresh_status = QLabel("Автообновление цен…")
        self.market_refresh_status.setObjectName("TopbarLabel")
        tl.addWidget(self.market_refresh_status)
        tl.addStretch()

        accounts_config = {
            'Облигации': ['invest', 'buy', 'cur', 'trade', 'coupon'],
            'Акции':     ['invest', 'buy', 'cur', 'trade', 'dividend'],
            'ИИС':       ['invest', 'buy', 'cur', 'trade', 'coupon'],
        }
        row_labels = {
            'invest':   'Денежные поступления:',
            'buy':      'Закупочная стоимость / ФР:',
            'cur':      'Текущая стоимость / ФР:',
            'trade':    'Фин. результат от операций:',
            'coupon':   'Купонная доходность:',
            'dividend': 'Дивидендная доходность:',
        }

        self.balance_cards = []
        self.balance_labels = {}
        for account, fields in accounts_config.items():
            card = QFrame()
            card.setObjectName("TopbarCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 6, 12, 6)
            cl.setSpacing(1)

            hdr = QLabel(account)
            hdr.setObjectName("TopbarHeader")
            cl.addWidget(hdr)

            labels = {}
            for field in fields:
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(6)
                lbl = QLabel(row_labels[field])
                lbl.setObjectName("TopbarLabel")
                val = QLabel("—")
                val.setObjectName("TopbarValue")
                row.addWidget(lbl)
                row.addStretch()
                row.addWidget(val)
                cl.addLayout(row)
                labels[field] = {'label': lbl, 'value': val}

            tl.addWidget(card)
            self.balance_cards.append(card)
            self.balance_labels[account] = labels

        rl.addWidget(self.topbar)

        # ── Стек ──
        self.stack = QStackedWidget()
        rl.addWidget(self.stack, 1)

        from ui.settings_tab import SettingsTab
        from ui.report_page import ReportPage
        from ui.accounts_page import AccountsPage
        self.pages = [
            AccountsPage(),
            BondsPage(),
            StocksPage(),
            FundsPage(),
            OptionsPage(),
            FuturesPage(),
            MonthlyIncomePage(),
            CalendarPage(),
            ReportPage(),
            CashPage(),
            SettingsTab(),
        ]
        for p in self.pages:
            self.stack.addWidget(p)
        layout.addWidget(right, 1)

        self.nav_buttons[0].setChecked(True)
        self.stack.setCurrentIndex(0)

        self.apply_fonts()
        self.apply_column_widths()
        self.refresh_balances()
        self._market_refresh_worker = None
        self._close_when_refresh_finishes = False
        self._market_refresh_failures = 0
        self._market_retry_timer = QTimer(self)
        self._market_retry_timer.setSingleShot(True)
        self._market_retry_timer.timeout.connect(self._start_market_refresh)
        self._market_refresh_timer = QTimer(self)
        self._market_refresh_timer.timeout.connect(self._start_market_refresh)
        settings.changed.connect(self._on_auto_refresh_setting_changed)
        self._configure_auto_refresh(run_now=True)

    def _configure_auto_refresh(self, run_now=False):
        self._market_refresh_timer.stop()
        self._market_retry_timer.stop()
        enabled = (settings.get('auto_refresh_on_startup', True)
                   and settings.get('enable_moex', True))
        if not enabled:
            worker = self._market_refresh_worker
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
            self._show_market_status('Автообновление выключено · сохранённые цены')
            return
        interval = int(settings.get('auto_refresh_interval_min', 60) or 0)
        if interval > 0:
            self._market_refresh_timer.start(interval * 60 * 1000)
        self._show_market_status('Цены: сохранённые данные')
        if run_now:
            self._market_refresh_failures = 0
            QTimer.singleShot(0, self._start_market_refresh)

    def _on_auto_refresh_setting_changed(self, key, value):
        if key not in ('auto_refresh_on_startup', 'auto_refresh_interval_min',
                       'enable_moex'):
            return
        run_now = (key in ('auto_refresh_on_startup', 'enable_moex')
                   and bool(value))
        self._configure_auto_refresh(run_now=run_now)

    def _start_market_refresh(self):
        if getattr(self, '_profile_operation_active', False):
            self._profile_refresh_pending = True
            return
        self._market_retry_timer.stop()
        if (self._close_when_refresh_finishes
                or not settings.get('auto_refresh_on_startup', True)
                or not settings.get('enable_moex', True)):
            return
        # Retain ownership until the queued finished handler releases it.
        # A stopped thread may still have result/finished signals pending.
        if self._market_refresh_worker is not None:
            return
        self._show_market_status('Обновляю цены…')
        worker = MarketRefreshWorker(self, service=self.context.provider_factory.market_service())
        self._market_refresh_worker = worker
        worker.result_ready.connect(self._on_market_refresh_result)
        worker.finished.connect(self._on_market_refresh_thread_finished)
        worker.start()

    def _on_market_refresh_result(self, result):
        completed = result.get('completed_at')
        if completed:
            settings.set('last_market_refresh_attempt_at', completed)
        updated = int(result.get('updated', 0))
        failed = int(result.get('failed', 0))
        total = int(result.get('total', 0))
        unavailable = bool(result.get('network_health'))
        if updated and failed and completed:
            settings.set('last_market_refresh_partial_at', completed)
        if result.get('cancelled'):
            self._show_market_status('Обновление остановлено · цены сохранены')
        elif failed:
            if updated:
                text = f'Обновлено {updated} из {total} · остальные цены сохранены'
            elif unavailable:
                text = 'Источник недоступен · сохранённые цены'
            else:
                text = 'Новых котировок нет · сохранённые цены'
            self._show_market_status(text)
            # Missing quotes for an individual instrument do not hammer a healthy host.
            if unavailable:
                self._market_refresh_failures += 1
                self._schedule_market_retry()
        elif total == 0:
            self._market_refresh_failures = 0
            self._show_market_status('Нет активов для обновления')
        else:
            self._market_refresh_failures = 0
            if completed:
                settings.set('last_market_refresh_success_at', completed)
            self._show_market_status(f'Цены обновлены: {updated}')
        if updated:
            page = self.stack.currentWidget()
            if hasattr(page, 'refresh'):
                page.refresh()
            self.refresh_balances()

    def _on_market_refresh_thread_finished(self):
        worker = self._market_refresh_worker
        self._market_refresh_worker = None
        if worker is not None:
            worker.deleteLater()
        if self._close_when_refresh_finishes:
            self._close_when_refresh_finishes = False
            self.close()

    def closeEvent(self, event):
        if getattr(self, '_profile_operation_active', False):
            event.ignore()
            return
        self._market_refresh_timer.stop()
        self._market_retry_timer.stop()
        worker = self._market_refresh_worker
        if worker is not None and worker.isRunning():
            self._close_when_refresh_finishes = True
            worker.requestInterruption()
            self.setEnabled(False)
            self._show_market_status('Завершаю текущий запрос…')
            event.ignore()
            return
        event.accept()

    def _make_handler(self, index):
        def handler():
            for i, b in enumerate(self.nav_buttons):
                b.setChecked(i == index)
            self.stack.setCurrentIndex(index)
            p = self.stack.widget(index)
            if hasattr(p, 'refresh'):
                p.refresh()
            # Пересобираем QSS — Qt применяет стили к только что
            # показанной странице
            self.apply_fonts()
            self.refresh_balances()
        return handler

    def refresh_balances(self):
        """
        Топбар: 3 карточки (Облигации / Акции / ИИС).
        Счёт берётся из операций, а не из бумаги.
        """
        # ── 1. Денежные поступления ──
        balances = db.get_cash_balance()
        cash_osn = balances.get('Основной', 0)
        cash_akc = balances.get('Акционный', 0)
        cash_iis = balances.get('ИИС', 0)

        # ── 2. Облигации: группируем по счетам через pos['accounts'] ──
        bonds_osn_buy = 0.0
        bonds_osn_cur = 0.0
        bonds_osn_trade = 0.0
        bonds_iis_buy = 0.0
        bonds_iis_cur = 0.0
        bonds_iis_trade = 0.0

        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            current_price = (b.get('current_price_rub')
                             or b.get('manual_price_rub') or 0)

            for acc in pos.get('accounts', []):
                qty = acc['qty']
                avg = acc['avg_price'] or 0
                name = acc['account_name']

                if name == 'ИИС':
                    bonds_iis_trade += acc['total_result']
                    if qty > 0:
                        bonds_iis_buy += avg * qty
                        bonds_iis_cur += current_price * qty
                else:
                    # Основной (или любой другой не-ИИС)
                    bonds_osn_trade += acc['total_result']
                    if qty > 0:
                        bonds_osn_buy += avg * qty
                        bonds_osn_cur += current_price * qty

        # ── 3. Акции: все на любом счёте идут в карточку «Акции» ──
        stocks_buy = 0.0
        stocks_cur = 0.0
        stocks_trade = 0.0
        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            current_price = (s.get('current_price')
                             or s.get('manual_price') or 0)
            for acc in pos.get('accounts', []):
                qty = acc['qty']
                avg = acc['avg_price'] or 0
                stocks_trade += acc['total_result']
                if qty > 0:
                    stocks_buy += avg * qty
                    stocks_cur += current_price * qty

        # ── 4. Купоны и дивиденды ──
        all_payments = db.get_all_payments()
        coupon_osn_after = coupon_osn_before = 0.0
        coupon_iis_after = coupon_iis_before = 0.0
        div_after = div_before = 0.0

        for p in all_payments:
            if p['payment_type'] == 'Купон' and p['asset_type'] == 'bond':
                # Счёт купона хранится в поле account ('ОСН'/'ИИС')
                acc_field = (p.get('account') or '').upper()
                if 'ИИС' in acc_field:
                    coupon_iis_after += p['amount_after_tax']
                    coupon_iis_before += p['amount']
                else:
                    coupon_osn_after += p['amount_after_tax']
                    coupon_osn_before += p['amount']
            elif p['payment_type'] == 'Дивидент':
                div_after += p['amount_after_tax']
                div_before += p['amount']

        # ── 5. Форматирование ──
        def _fr(value):
            c = COLOR_POS if value >= 0 else COLOR_NEG
            return f"<span style='color:{c}'>{_fmt_signed(value)} ₽</span>"

        data = {
            'Облигации': {
                'invest': f"{_fmt(cash_osn)} ₽",
                'buy': (f"{_fmt(bonds_osn_buy)} ₽ / "
                        f"{_fr(bonds_osn_buy - cash_osn)}"),
                'cur': (f"{_fmt(bonds_osn_cur)} ₽ / "
                        f"{_fr(bonds_osn_cur - cash_osn)}"),
                'trade': _fr(bonds_osn_trade),
                'coupon': (f"<span style='color:{COLOR_POS}'>"
                           f"{_fmt(coupon_osn_after)} ₽</span> / "
                           f"{_fmt(coupon_osn_before)} ₽"),
                'dividend': "",
            },
            'Акции': {
                'invest': f"{_fmt(cash_akc)} ₽",
                'buy': (f"{_fmt(stocks_buy)} ₽ / "
                        f"{_fr(stocks_buy - cash_akc)}"),
                'cur': (f"{_fmt(stocks_cur)} ₽ / "
                        f"{_fr(stocks_cur - cash_akc)}"),
                'trade': _fr(stocks_trade),
                'coupon': "",
                'dividend': (f"<span style='color:{COLOR_POS}'>"
                             f"{_fmt(div_after)} ₽</span> / "
                             f"{_fmt(div_before)} ₽"),
            },
            'ИИС': {
                'invest': f"{_fmt(cash_iis)} ₽",
                'buy': (f"{_fmt(bonds_iis_buy)} ₽ / "
                        f"{_fr(bonds_iis_buy - cash_iis)}"),
                'cur': (f"{_fmt(bonds_iis_cur)} ₽ / "
                        f"{_fr(bonds_iis_cur - cash_iis)}"),
                'trade': _fr(bonds_iis_trade),
                'coupon': (f"<span style='color:{COLOR_POS}'>"
                           f"{_fmt(coupon_iis_after)} ₽</span> / "
                           f"{_fmt(coupon_iis_before)} ₽"),
                'dividend': "",
            },
        }

        for account in ['Облигации', 'Акции', 'ИИС']:
            labels = self.balance_labels[account]
            d = data[account]
            for field, w in labels.items():
                if field in d and d[field]:
                    w['value'].setText(d[field])

    def apply_fonts(self):
        """Пересобирает QSS со всеми 7 размерами шрифтов."""
        header_size = settings.get('font_header_size', 10)
        value_size = settings.get('font_value_size', 11)
        info_size = settings.get('font_info_size', 11)
        topbar_size = settings.get('font_topbar_size', 10)
        sidebar_size = settings.get('font_sidebar_size', 12)
        result_size = settings.get('font_result_size', 11)
        button_size = settings.get('font_button_size', 11)
        family = settings.get('font_family', 'Segoe UI')

        from PyQt6.QtWidgets import QApplication
        from ui.styles import build_qss
        app = QApplication.instance()
        if app:
            app.setStyleSheet(build_qss(
                theme_name=settings.get('theme', 'classic'),
                header_size=header_size,
                value_size=value_size,
                info_size=info_size,
                topbar_size=topbar_size,
                sidebar_size=sidebar_size,
                result_size=result_size,
                button_size=button_size,
                family=family,
            ))

        # Таблицы — шрифт на данные
        f_val = QFont(family, value_size)
        for table in self.findChildren(QTableWidget):
            table.setFont(f_val)
            th = table.horizontalHeader()
            th.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)

        # Топбар (блок 4) — цвета уже в QSS,
        # здесь только пересобираем QSS, чтобы обновились размеры шрифтов
        # (это уже сделано выше, через app.setStyleSheet)

        # Правые панели и счётчики
        if hasattr(self, 'pages'):
            for page in self.pages:
                # Блок 7 — правый блок с доп. информацией
                if hasattr(page, 'detail_title'):
                    page.detail_title.setStyleSheet(
                        f"color: #64748B; font-size: {info_size}px;"
                        f" font-weight: 700; letter-spacing: 1px;"
                        f" padding: 0; background: transparent;")
                if hasattr(page, 'detail_subtitle'):
                    page.detail_subtitle.setStyleSheet(
                        f"color: #64748B; font-size: {info_size}px;"
                        f" background: transparent;")
                # Блок 3 — правый блок с результатом (счётчик)
                if hasattr(page, 'counter_label'):
                    page.counter_label.setStyleSheet(
                        f"font-size: {result_size}px; color: #475569;"
                        f" padding: 0 8px; background: transparent;")

    def apply_column_widths(self):
        for table in self.findChildren(QTableWidget):
            _auto_size_columns(table)

    def apply_column_visibility(self):
        for page in self.pages:
            if isinstance(page, BondsPage):
                if hasattr(page, '_apply_column_visibility'):
                    page._apply_column_visibility()
            elif isinstance(page, StocksPage):
                if hasattr(page, '_apply_column_visibility'):
                    page._apply_column_visibility()


# ══════════════════════════════════════════════════════════
#   ЗАГЛУШКА
# ══════════════════════════════════════════════════════════
class PlaceholderPage(QWidget):
    def __init__(self, title, subtitle):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        t = QLabel(title.upper())
        t.setObjectName("PageTitle")
        layout.addWidget(t)
        s = QLabel(subtitle)
        s.setStyleSheet("color: #64748B; font-size: 14px; padding: 20px 0;")
        layout.addWidget(s)
        layout.addStretch()


# ══════════════════════════════════════════════════════════
#   ОБЛИГАЦИИ
# ══════════════════════════════════════════════════════════
class BondsPage(QWidget):
    COLUMNS = [
        ("№",              45,  'num'),
        ("Наименование",  200,  'name'),
        ("Тикер",         130,  'ticker'),
        ("Дата выпуска",  100,  'issue_date'),
        ("Дата погашения",100,  'maturity_date'),
        ("Осталось лет",   95,  'years_left'),
        ("Счёт",           55,  'account'),
        ("Аморт.",         90,  'amortization'),
        ("Оферта",        120,  'offer'),
        ("Тип купона",     80,  'coupon_type'),
        ("Тип",            65,  'bond_type'),
        ("Рейтинг",        75,  'rating'),
        ("Валюта",         65,  'currency'),
        ("Купон ₽",        85,  'coupon_rub'),
        ("Купон %",        80,  'coupon_pct'),
        ("Цена ср.",       95,  'price_avg'),
        ("Цена тек.",      95,  'price_current'),
        ("Сумма закупки", 120,  'sum_buy'),
        ("Доля",           70,  'share'),
        ("Сумма текущая", 120,  'sum_current'),
        ("Δ ₽",           110,  'delta_rub'),
        ("Δ %",            75,  'delta_pct'),
        ("Источник",       70,  'source'),
        ("Рег.номер",      90,  'reg_number'),
        ("Номинал",        80,  'nominal'),
    ]

    def __init__(self):
        super().__init__()
        self.current_bond_id = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        # ── Внешний вертикальный контейнер (центрирует по вертикали) ──
        outer_bar = QVBoxLayout()
        outer_bar.setContentsMargins(0, 0, 0, 0)
        outer_bar.setSpacing(0)
        outer_bar.addStretch()

        bar = QHBoxLayout()
        t = QLabel("ОБЛИГАЦИИ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addSpacing(12)

        b1 = QPushButton("+ Добавить"); b1.setObjectName("Primary")
        b1.clicked.connect(self.add_bond); bar.addWidget(b1)

        self.btn_edit_bond = QPushButton("✎ Редактировать")
        self.btn_edit_bond.clicked.connect(self.edit_bond)
        self.btn_edit_bond.setEnabled(False)
        bar.addWidget(self.btn_edit_bond)

        self.btn_del_bond = QPushButton("🗑 Удалить")
        self.btn_del_bond.clicked.connect(self.delete_bond)
        self.btn_del_bond.setEnabled(False)
        bar.addWidget(self.btn_del_bond)

        b2 = QPushButton("🔄 Обновить цены"); b2.clicked.connect(self.refresh_prices)
        bar.addWidget(b2)
        b3 = QPushButton("✎ Ручная цена"); b3.clicked.connect(self.manual_price)
        bar.addWidget(b3)

        self.btn_extra = QPushButton("📊 Обновить доп. данные")
        self.btn_extra.clicked.connect(self.refresh_extra_data)
        bar.addWidget(self.btn_extra)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        # Галочка
        bar.addSpacing(16)
        self.chk_arch = QCheckBox("Показывать архивные")
        self.chk_arch.setChecked(settings.get('bonds_show_archived', False))
        self.chk_arch.stateChanged.connect(self._on_arch_changed)
        # Галочка — в отдельной обёртке для вертикального центрирования
        chk_wrap = QWidget()
        chk_wrap_layout = QVBoxLayout(chk_wrap)
        chk_wrap_layout.setContentsMargins(0, 0, 0, 0)
        chk_wrap_layout.addStretch()
        chk_wrap_layout.addWidget(self.chk_arch)
        chk_wrap_layout.addStretch()
        bar.addWidget(chk_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        bar.addStretch()

        # Статистика справа
        info_size = settings.get('font_info_size', 11)
        lbl_style = f"color: #64748B; font-size: {info_size}px;"
        val_style = f"color: #64748B; font-size: {info_size}px;"

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        grid.setContentsMargins(0, 0, 0, 0)

        l1 = QLabel("В архиве:"); l1.setStyleSheet(lbl_style)
        grid.addWidget(l1, 0, 0)
        l2 = QLabel("В портфеле:"); l2.setStyleSheet(lbl_style)
        grid.addWidget(l2, 1, 0)

        self.lbl_arch_val = QLabel("—"); self.lbl_arch_val.setStyleSheet(val_style)
        grid.addWidget(self.lbl_arch_val, 0, 1)
        self.lbl_port_val = QLabel("—"); self.lbl_port_val.setStyleSheet(val_style)
        grid.addWidget(self.lbl_port_val, 1, 1)

        spacer = QLabel(""); spacer.setFixedWidth(30)
        grid.addWidget(spacer, 0, 2, 2, 1)   # на 2 строки

        l3 = QLabel("Общий фин. результат:"); l3.setStyleSheet(lbl_style)
        grid.addWidget(l3, 0, 3, 2, 1, Qt.AlignmentFlag.AlignVCenter)   # на 2 строки, по центру
        self.lbl_fin_val = QLabel("—"); self.lbl_fin_val.setStyleSheet(val_style)
        grid.addWidget(self.lbl_fin_val, 0, 4, 2, 1, Qt.AlignmentFlag.AlignVCenter)

        grid_wrap = QWidget()
        grid_wrap.setLayout(grid)
        bar.addWidget(grid_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        # Собираем всю строку в вертикальный контейнер
        outer_bar.addLayout(bar)
        outer_bar.addStretch()

        layout.addLayout(outer_bar)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget()
        _setup_table(self.table, [(c[0], c[1]) for c in self.COLUMNS],
                     table_key='bonds_main')

        # «Номинал» — визуально ставим на позицию 12 (перед «Валюта»)
        _nominal_idx = len(self.COLUMNS) - 1
        self.table.horizontalHeader().moveSection(_nominal_idx, 12)
        self.table.setSortingEnabled(False)            # ← отключаем Qt-сортировку
        self._sort_key = None                          # ключ текущей сортировки
        self._sort_asc = True
        self.table.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self._apply_column_visibility()
        self.table.itemSelectionChanged.connect(self.on_select)
        splitter.addWidget(self.table)

        right = QWidget()
        rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
        self.detail_title = QLabel("ВЫБЕРИТЕ ОБЛИГАЦИЮ")
        self.detail_title.setObjectName("PageTitle")
        rl.addWidget(self.detail_title)
        self.detail_subtitle = QLabel("")
        self.detail_subtitle.setStyleSheet(
            f"color: #64748B; font-size: {settings.get('font_info_size')}px;")
        self.detail_subtitle.setWordWrap(True)
        rl.addWidget(self.detail_subtitle)

        tabs = QTabWidget(); tabs.setDocumentMode(True)

        # ── Вкладка «Операции» ──
        ops_widget = QWidget()
        ow_layout = QVBoxLayout(ops_widget)
        ow_layout.setContentsMargins(0, 0, 0, 0)
        ow_layout.setSpacing(4)

        ops_bar = QHBoxLayout()
        self.btn_add_op = QPushButton("+ Добавить операцию")
        self.btn_add_op.setObjectName("Primary")
        self.btn_add_op.clicked.connect(self.add_operation)
        self.btn_add_op.setEnabled(False)
        ops_bar.addWidget(self.btn_add_op)

        self.btn_edit_op = QPushButton("✎ Редактировать")
        self.btn_edit_op.clicked.connect(self.edit_operation)
        self.btn_edit_op.setEnabled(False)
        ops_bar.addWidget(self.btn_edit_op)

        self.btn_del_op = QPushButton("🗑 Удалить")
        self.btn_del_op.clicked.connect(self.delete_operation)
        self.btn_del_op.setEnabled(False)
        ops_bar.addWidget(self.btn_del_op)
        ops_bar.addStretch()
        ow_layout.addLayout(ops_bar)

        self.ops_table = QTableWidget()
        self.ops_table.setColumnCount(6)
        self.ops_table.setHorizontalHeaderLabels(
            ["Дата", "Цена", "Кол-во", "НКД", "Комиссия", "Сумма"])
        self.ops_table.horizontalHeader().setStretchLastSection(True)
        self.ops_table.verticalHeader().setVisible(False)
        self.ops_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ops_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ops_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ops_table.itemSelectionChanged.connect(self._on_bond_op_selected)
        ow_layout.addWidget(self.ops_table, 1)

        tabs.addTab(ops_widget, "Операции")

        # ── Вкладка «Купоны» ──
        self.coupons_table = QTableWidget()
        self.coupons_table.setColumnCount(3)
        self.coupons_table.setHorizontalHeaderLabels(["Дата", "Без налога", "С налогом"])
        self.coupons_table.horizontalHeader().setStretchLastSection(True)
        self.coupons_table.verticalHeader().setVisible(False)
        self.coupons_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tabs.addTab(self.coupons_table, "Выплаченные купоны")
        
        self.ops_table.setObjectName('bonds_ops')
        self.coupons_table.setObjectName('bonds_coupons')
        _bind_column_width_save(self.ops_table, 'bonds_ops')
        _bind_column_width_save(self.coupons_table, 'bonds_coupons')        

        rl.addWidget(tabs, 1)
        splitter.addWidget(right)
        splitter.setSizes([1100, 500])
        layout.addWidget(splitter, 1)
        self.refresh()

    @staticmethod
    def _bond_type_full(short):
        return {'Корп': 'Корпоративная', 'Муниц': 'Муниципальная',
                'Гос': 'Государственная'}.get(short or '', short or '')

    @staticmethod
    def _coupon_type_full(short):
        return {'Фикс': 'Фиксированный', 'Флоат': 'Плавающий'}.get(short or '', short or '')

    @staticmethod
    def _years_left(maturity_date):
        if not maturity_date:
            return '—'
        try:
            from datetime import date, datetime
            mat = datetime.fromisoformat(maturity_date[:10]).date()
            days = (mat - date.today()).days
            if days < 0:
                return 'закрыта'
            years = round(days / 365, 1)
            y = int(years)
            ld, l2 = y % 10, y % 100
            if l2 in (11, 12, 13, 14): suf = 'лет'
            elif ld == 1: suf = 'год'
            elif ld in (2, 3, 4): suf = 'года'
            else: suf = 'лет'
            return f"{years} {suf}"
        except Exception:
            return '—'

    def _apply_column_visibility(self):
        for idx, (_, _, key) in enumerate(self.COLUMNS):
            visible = settings.is_bond_column_visible(key)
            self.table.setColumnHidden(idx, not visible)
            
    def _build_bond_history_table(self, accounts):
        """
        История операций по облигации с блоками по счетам.
        Каждый счёт — свой цвет фона для заголовков блоков.
        Блоки и счета — свежие сверху, внутри блока — хронология.
        """
        rows = []

        def _acc_last_date(a):
            if not a.get('blocks'):
                return ''
            last = a['blocks'][-1]
            return last.get('end_date') or last.get('start_date') or ''

        # Свежие счета сверху
        accounts_sorted = sorted(accounts, key=_acc_last_date, reverse=True)
        for acc in accounts_sorted:
            # Разделитель счёта
            rows.append(('account_header', acc))

            for blk in reversed(acc['blocks']):
                close_indices = []
                for idx, op in enumerate(blk['operations']):
                    is_close = (
                        (blk['side'] == 'long' and op['quantity'] < 0) or
                        (blk['side'] == 'short' and op['quantity'] > 0))
                    if is_close:
                        close_indices.append(idx)

                irs = blk['interim_results']
                single_close = (len(close_indices) == 1 and len(irs) == 1)

                ir_by_op_idx = {}
                for k, close_idx in enumerate(close_indices):
                    if k < len(irs):
                        ir_by_op_idx[close_idx] = irs[k]

                block_invested = 0.0
                for op in blk['operations']:
                    if op['quantity'] > 0:
                        block_invested += op['price'] * op['quantity']

                rows.append(('header', blk, acc))

                for idx, op in enumerate(blk['operations']):
                    rows.append(('op', op))
                    if idx in ir_by_op_idx and not single_close:
                        rows.append(('interim', ir_by_op_idx[idx]))

                if blk.get('result') is not None:
                    if single_close and irs:
                        rows.append(('total_single', blk, irs[0], block_invested))
                    else:
                        rows.append(('total', blk, block_invested))
                elif blk['interim_results']:
                    inter_sum = sum(ir['result'] for ir in blk['interim_results'])
                    rows.append(('subtotal', blk, inter_sum, block_invested))

        self.ops_table.setRowCount(len(rows))
        self.ops_table.clearSpans()

        N_COLS = 6

        for i, item in enumerate(rows):
            kind = item[0]

            if kind == 'account_header':
                acc = item[1]
                color = acc.get('color') or '#F1F5F9'
                text_color = _darken(color, 0.55)
                total_str = _fmt_signed(acc['total_result'])
                text = (f"━━━ Счёт: {acc['account_name']}  ·  "
                        f"Остаток: {acc['qty']} шт.  ·  "
                        f"Результат: {total_str} ₽ ━━━")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setBackground(QColor(color))
                it.setForeground(QColor(text_color))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)

            elif kind == 'header':
                blk, acc = item[1], item[2]
                d1 = _fmt_date(blk['start_date'])
                d2 = _fmt_date(blk['end_date']) if blk['end_date'] else '—'
                status = '🔒 Закрыт' if not blk['is_active'] else '🟢 Активен'
                side_icon = '📉' if blk['side'] == 'short' else '📈'
                text = f"{side_icon} Блок от {d1} → {d2}  ·  {status}"

                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                color = acc.get('color') or '#F1F5F9'
                it.setBackground(QColor(color))
                it.setForeground(QColor(_darken(color, 0.5)))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)

            elif kind == 'op':
                op = item[1]
                q = op['quantity']
                sign = '+' if q > 0 else ''
                date_item = QTableWidgetItem(_fmt_date(op['operation_date']))
                date_item.setData(Qt.ItemDataRole.UserRole, op['id'])
                self.ops_table.setItem(i, 0, date_item)
                self.ops_table.setItem(i, 1,
                    QTableWidgetItem(_fmt(op['price'])))
                self.ops_table.setItem(i, 2, _center_item(f"{sign}{q}"))
                self.ops_table.setItem(i, 3,
                    QTableWidgetItem(_fmt(op.get('nkd') or 0)))
                self.ops_table.setItem(i, 4,
                    QTableWidgetItem(_fmt(op.get('commission') or 0)))
                self.ops_table.setItem(i, 5,
                    QTableWidgetItem(_fmt(op['total_amount'])))

            elif kind == 'interim':
                ir = item[1]
                invested_part = (ir.get('avg_price') or 0) * ir['qty']
                pct = (ir['result'] / invested_part * 100) if invested_part else 0
                text = (f"Промежуточный результат: "
                        f"{_fmt_signed(ir['result'])} ₽  "
                        f"({pct:+.2f}%)  "
                        f"[{ir['qty']} шт. @ {_fmt(ir['price'])}]")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if ir['result'] > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                elif ir['result'] < 0:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                else:
                    it.setForeground(QColor(COLOR_MUTED))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)

            elif kind == 'total':
                blk, invested = item[1], item[2]
                pct = (blk['result'] / invested * 100) if invested else 0
                text = (f"ИТОГ БЛОКА от {_fmt_date(blk['start_date'])}: "
                        f"{_fmt_signed(blk['result'])} ₽  ({pct:+.2f}%)")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if blk['result'] > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                else:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)

            elif kind == 'total_single':
                blk, ir, invested = item[1], item[2], item[3]
                result = blk['result']
                pct = (result / invested * 100) if invested else 0
                qty_sold = ir['qty']
                price_sold = ir['price']
                avg_buy = ir.get('avg_price') or 0
                side_word = 'Продано' if blk['side'] == 'long' else 'Куплено'
                text = (f"ИТОГ БЛОКА от {_fmt_date(blk['start_date'])}: "
                        f"{_fmt_signed(result)} ₽  ({pct:+.2f}%)  —  "
                        f"{side_word} {qty_sold} шт. по {_fmt(price_sold)} ₽, "
                        f"средняя закупка {_fmt(avg_buy)} ₽")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if result > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                else:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)

            elif kind == 'subtotal':
                blk, subtotal, invested = item[1], item[2], item[3]
                pct = (subtotal / invested * 100) if invested else 0
                text = (f"Текущий блок от {_fmt_date(blk['start_date'])} "
                        f"(не закрыт): {_fmt_signed(subtotal)} ₽  ({pct:+.2f}%)")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if subtotal > 0:
                    it.setForeground(QColor(COLOR_POS))
                elif subtotal < 0:
                    it.setForeground(QColor(COLOR_NEG))
                f = it.font(); f.setItalic(True); it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)
            
    def _update_extra_button_state(self):
        """Видимость/активность кнопки «Обновить доп. данные»."""
        if not hasattr(self, 'btn_extra'):
            return
        show = settings.get('bonds_show_extra_button', True)
        self.btn_extra.setVisible(show)
        if not show:
            return
        active = any([
            settings.get('bonds_extra_coupons', True),
            settings.get('bonds_extra_offers', True),
            settings.get('bonds_extra_amortizations', True),
        ])
        self.btn_extra.setEnabled(active)

    def refresh_extra_data(self):
        """Обновляет то, что выбрано в настройках."""
        from services.market_data import MarketDataService
        svc = MarketDataService()
        results = []
        try:
            if settings.get('bonds_extra_coupons', True):
                r = svc.refresh_all_bond_coupons()
                results.append(f"Купоны: {r['updated']}")
            if settings.get('bonds_extra_offers', True):
                r = svc.refresh_all_bond_offers()
                results.append(f"Оферты: {r['updated']}")
            if settings.get('bonds_extra_amortizations', True):
                r = svc.refresh_all_bond_amortizations()
                results.append(f"Амортизации: {r['updated']}")
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e))
            return
        self.refresh()
        QMessageBox.information(self, "Обновление",
                                "Обновлено:\n" + "\n".join(results))
                                
    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(
                self.table, self, "Облигации",
                ops_table=self.ops_table):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")                                
            
    def _on_header_clicked(self, index):
        """Сортировка по клику. Столбец № (индекс 0) не сортируется."""
        if index == 0:
            return
        key = self.COLUMNS[index][2]
        if self._sort_key == key:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_key = key
            self._sort_asc = True
        self.refresh()

    def _sort_value(self, b, pos, key):
        """Значение для сортировки по ключу столбца."""
        cur = b.get('current_price_rub') or b.get('manual_price_rub')
        avg = pos['avg_price']; qty = pos['qty']
        mapping = {
            'name':          lambda: (b.get('name') or b.get('ticker') or '').lower(),
            'ticker':        lambda: (b.get('ticker') or '').lower(),
            'issue_date':    lambda: b.get('issue_date') or '',
            'maturity_date': lambda: b.get('maturity_date') or '',
            'years_left':    lambda: b.get('maturity_date') or '',
            'account':       lambda: b.get('account') or '',
            'amortization':  lambda: 1 if b.get('amortization') else 0,
            'offer':         lambda: b.get('offer_date') or '',
            'coupon_type':   lambda: b.get('coupon_type') or '',
            'bond_type':     lambda: b.get('bond_type') or '',
            'rating':        lambda: b.get('rating') or '',
            'currency':      lambda: b.get('currency_type') or '',
            'coupon_rub':    lambda: b.get('coupon_rub') or 0,
            'coupon_pct':    lambda: str(b.get('coupon_percent') or ''),
            'price_avg':     lambda: avg if avg is not None else 0,
            'price_current': lambda: cur if cur is not None else 0,
            'sum_buy':       lambda: (avg * qty) if (avg is not None and qty > 0) else 0,
            'share':         lambda: (avg * qty) if (avg is not None and qty > 0) else 0,
            'sum_current':   lambda: (cur * qty) if (cur is not None and qty > 0) else 0,
            'delta_rub':     lambda: ((cur - avg) * qty) if (avg and cur and qty > 0) else 0,
            'delta_pct':     lambda: ((cur - avg) / avg * 100) if (avg and cur and avg > 0) else 0,
            'source':        lambda: b.get('price_source') or '',
            'reg_number':    lambda: b.get('registration_number') or 0,
            'nominal':       lambda: (b.get('nominal_currency')
                                       or b.get('nominal_rub') or 0),            
        }
        fn = mapping.get(key)
        return fn() if fn else 0

    def _renumber(self, *_):
        """Перенумерация 1..N по порядку отображения."""
        use_zeros = settings.get('show_row_numbers_with_zeros', True)
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            if it:
                text = f"{i+1:02d}" if use_zeros else str(i+1)
                it.setText(text)
                if isinstance(it, _NumItem):
                    it._num = i + 1  
                    
    def _on_arch_changed(self):
        settings.set('bonds_show_archived', self.chk_arch.isChecked())
        self.refresh() 

    def _update_sort_indicator(self):
        """Обновляет заголовки с явной стрелкой сортировки."""
        headers = []
        for col in self.COLUMNS:
            name = col[0]
            key = col[2]
            if self._sort_key == key:
                arrow = " ▲" if self._sort_asc else " ▼"
                name = name + arrow
            headers.append(name)
        self.table.setHorizontalHeaderLabels(headers)        

    def refresh(self):
        self._apply_column_visibility()
        bonds = db.get_bonds()
        rows = []
        for b in bonds:
            pos = db.get_bond_position(b['id'])
            if pos['is_archived'] and not b.get('is_archived'):
                db.set_bond_archived(b['id'], True)
            rows.append((b, pos))

        if not self.chk_arch.isChecked():
            rows = [r for r in rows if not r[1]['is_archived']]

        # ── Общая сумма закупки облигаций (для доли) ──
        total_portfolio = 0.0
        for _b in db.get_bonds():
            _pos = db.get_bond_position(_b['id'])
            if _pos['qty'] > 0:
                total_portfolio += (_pos['avg_price'] or 0) * _pos['qty']

        # Пользовательская сортировка
        if self._sort_key:
            rows.sort(
                key=lambda x: self._sort_value(x[0], x[1], self._sort_key),
                reverse=not self._sort_asc)

        self.table.setRowCount(len(rows))
        distinct = settings.get('floater_distinct_font', False)

        for row, (b, pos) in enumerate(rows):
            avg = pos['avg_price']; qty = pos['qty']
            cur = b.get('current_price_rub') or b.get('manual_price_rub')

            self.table.setItem(row, 0, _num_cell(row + 1))

            ni = QTableWidgetItem(b['name'] or b['ticker'])
            ni.setData(Qt.ItemDataRole.UserRole, b['id'])
            self.table.setItem(row, 1, ni)
            self.table.setItem(row, 2, QTableWidgetItem(b['ticker']))
            self.table.setItem(row, 3, _center_item(_fmt_date(b.get('issue_date'))))
            self.table.setItem(row, 4, _center_item(_fmt_date(b.get('maturity_date'))))
            self.table.setItem(row, 5, _center_item(self._years_left(b.get('maturity_date'))))
            self.table.setItem(row, 6, _center_item(b.get('account', 'ОСН')))

            # ── Амортизация ──
            if b.get('amortization'):
                am_date = _fmt_date(b.get('amortization_date'))
                text = am_date if am_date else "Да"
                am_item = _center_item(text)
                f = am_item.font(); f.setBold(True); am_item.setFont(f)
            else:
                am_item = _center_item('Нет')
            self.table.setItem(row, 7, am_item)

            # ── Оферта ──
            if b.get('offer'):
                offer_date = _fmt_date(b.get('offer_date'))
                text = offer_date if offer_date else "Да"

                offer_item = _center_item(text)
                f = offer_item.font(); f.setBold(True); offer_item.setFont(f)
            else:
                offer_item = _center_item('Нет')
            self.table.setItem(row, 8, offer_item)

            ct_item = _center_item(b.get('coupon_type', 'Фикс'))
            if distinct and b.get('coupon_type') == 'Флоат':
                f = ct_item.font(); f.setItalic(True); f.setBold(True)
                ct_item.setFont(f)
            self.table.setItem(row, 9, ct_item)

            self.table.setItem(row, 10, _center_item(b.get('bond_type', 'Корп')))
            self.table.setItem(row, 11, _center_item(b.get('rating') or ''))

            curr_item = _center_item(b.get('currency_type', 'RUB'))
            if b.get('currency_type') and b['currency_type'] != 'RUB':
                f = curr_item.font(); f.setBold(True); curr_item.setFont(f)
            self.table.setItem(row, 12, curr_item)

            coupon_rub = b.get('coupon_rub')
            if coupon_rub:
                it = QTableWidgetItem(_fmt(coupon_rub))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 13, it)
            else:
                self.table.setItem(row, 13, _center_item('—'))

            cp = b.get('coupon_percent') or ''
            if cp and '%' not in str(cp):
                cp = f"{cp}%"
            self.table.setItem(row, 14, _center_item(cp))

            if avg is not None and qty > 0:
                it = QTableWidgetItem(_fmt(avg))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 15, it)
            else:
                self.table.setItem(row, 15, _center_item('—'))

            if cur is not None:
                it = QTableWidgetItem(_fmt(cur))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 16, it)
            else:
                self.table.setItem(row, 16, _center_item('—'))

            # Сумма закупки
            sum_buy = (avg * qty) if (avg is not None and qty > 0) else None
            if sum_buy is not None:
                it = QTableWidgetItem(_fmt(sum_buy))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 17, it)
            else:
                self.table.setItem(row, 17, _center_item('—'))

            # Доля
            if sum_buy is not None and total_portfolio > 0:
                share = sum_buy / total_portfolio * 100
                it = QTableWidgetItem(f"{share:.2f}%")
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 18, it)

            # Сумма текущая
            sum_cur = (cur * qty) if (cur is not None and qty > 0) else None
            if sum_cur is not None:
                it = QTableWidgetItem(_fmt(sum_cur))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 19, it)
            else:
                self.table.setItem(row, 19, _center_item('—'))

            if sum_buy is not None and sum_cur is not None and sum_buy != 0:
                dr = sum_cur - sum_buy
                dp = dr / sum_buy * 100
                it1, it2 = _make_delta(dr, dp)
            else:
                it1, it2 = _make_delta(None, None)
            self.table.setItem(row, 20, it1)
            self.table.setItem(row, 21, it2)

            src = b.get('price_source') or ''
            si = QTableWidgetItem(src)
            si.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if src == 'MANUAL':
                si.setForeground(QColor('#F59E0B'))
            elif src == 'MOEX':
                si.setForeground(QColor('#2563EB'))
            self.table.setItem(row, 22, si)

            reg_num = b.get('registration_number')
            if reg_num:
                self.table.setItem(row, 23, _NumItem(str(reg_num), reg_num))
            else:
                self.table.setItem(row, 23, _center_item('—'))
            # Номинал
            nom_val = b.get('nominal_currency') or b.get('nominal_rub')
            if nom_val:
                it = QTableWidgetItem(_fmt(nom_val, 0))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 24, it)
            else:
                self.table.setItem(row, 24, _center_item('—'))                

            if pos['is_archived']:
                for c in range(len(self.COLUMNS)):
                    it = self.table.item(row, c)
                    if it:
                        it.setForeground(QColor(TXT_ARCHIVE))
                        it.setBackground(QColor(BG_ARCHIVE))

        # ── Считаем статистику по счетам ──
        arch_by_acc = {}   # счёт → сколько позиций в архиве
        port_by_acc = {}   # счёт → сколько активных позиций
        trade_total = 0.0

        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            for acc in pos.get('accounts', []):
                name = acc['account_name']
                qty = acc['qty']
                if qty == 0:
                    arch_by_acc[name] = arch_by_acc.get(name, 0) + 1
                else:
                    port_by_acc[name] = port_by_acc.get(name, 0) + 1
                trade_total += acc['total_result']

        def _fmt_accs(d):
            if not d:
                return "—"
            items = sorted(d.items(), key=lambda x: -x[1])
            top = items[:3]
            rest = items[3:]
            parts = [f"{name} — {cnt}" for name, cnt in top]
            if rest:
                rest_sum = sum(c for _, c in rest)
                parts.append(f"Прочие — {rest_sum}")
            return " / ".join(parts)

        arch_str = _fmt_accs(arch_by_acc)
        port_str = _fmt_accs(port_by_acc)
        c = COLOR_POS if trade_total >= 0 else COLOR_NEG
        info_size = settings.get('font_info_size', 11)

        self.lbl_arch_val.setText(arch_str)
        self.lbl_port_val.setText(port_str)
        self.lbl_fin_val.setText(_fmt_signed(trade_total) + " ₽")
        self.lbl_fin_val.setStyleSheet(
            f"color: {c}; font-size: {info_size}px; font-weight: 600;")
        # Стрелка в заголовке + визуальная метка
        idx = next((i for i, col in enumerate(self.COLUMNS)
                    if col[2] == self._sort_key), -1)
        if idx >= 0:
            self.table.horizontalHeader().setSortIndicator(
                idx, Qt.SortOrder.AscendingOrder if self._sort_asc
                else Qt.SortOrder.DescendingOrder)
        self._update_sort_indicator()
        self._renumber()
        _auto_size_columns(self.table)
        _center_all_cells(self.table, skip_columns=[1])
        _restore_column_widths(self.table)
        self._update_extra_button_state()

    def add_bond(self):
        from ui.dialogs import AddBondDialog
        if AddBondDialog(parent=self).exec():
            self.refresh()

    def edit_bond(self):
        if not self.current_bond_id: return
        b = db.get_bond(self.current_bond_id)
        if not b: return
        from ui.dialogs import AddBondDialog
        if AddBondDialog(bond=b, parent=self).exec():
            self.refresh()
            self.on_select()

    def delete_bond(self):
        if not self.current_bond_id: return
        b = db.get_bond(self.current_bond_id)
        name = b['name'] if b else '?'
        if QMessageBox.question(
            self, "Удалить",
            f"Удалить облигацию «{name}» и все её операции?\n"
            f"Это действие нельзя отменить."
        ) == QMessageBox.StandardButton.Yes:
            db.delete_bond(self.current_bond_id)
            self.current_bond_id = None
            self.detail_title.setText("ВЫБЕРИТЕ ОБЛИГАЦИЮ")
            self.detail_subtitle.setText("")
            self.ops_table.setRowCount(0)
            self.coupons_table.setRowCount(0)
            self.btn_edit_bond.setEnabled(False)
            self.btn_del_bond.setEnabled(False)
            self.btn_add_op.setEnabled(False)
            self.btn_edit_op.setEnabled(False)
            self.btn_del_op.setEnabled(False)
            self.refresh()

    def refresh_prices(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_bonds()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e)); return
        self.refresh()
        msg = f"Обновлено: {r['updated']}"
        if r['failed']:
            msg += f"\n\nНе найдено ({len(r['failed'])}):\n{', '.join(r['failed'][:10])}"
        QMessageBox.information(self, "Цены обновлены", msg)

    def manual_price(self):
        if not self.current_bond_id:
            QMessageBox.warning(self, "Внимание", "Выберите облигацию"); return
        from ui.dialogs import ManualBondPriceDialog
        if ManualBondPriceDialog(self.current_bond_id, self).exec():
            self.refresh()

    def refresh_coupons(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_bond_coupons()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e)); return
        self.refresh()
        QMessageBox.information(self, "Купоны", f"Обновлено: {r['updated']}")

    def refresh_offers(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_bond_offers()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e)); return
        self.refresh()
        QMessageBox.information(self, "Оферты", f"Обновлено: {r['updated']}")

    def refresh_amortizations(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_bond_amortizations()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e)); return
        self.refresh()
        QMessageBox.information(self, "Амортизации", f"Обновлено: {r['updated']}")

    def _on_bond_op_selected(self):
        op_id = self._get_selected_op_id()
        self.btn_edit_op.setEnabled(op_id is not None)
        self.btn_del_op.setEnabled(op_id is not None)

    def _get_selected_op_id(self):
        items = self.ops_table.selectedItems()
        if not items: return None
        row = items[0].row()
        it = self.ops_table.item(row, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def add_operation(self):
        if not self.current_bond_id: return
        from ui.dialogs import AddBondOperationDialog
        if AddBondOperationDialog(self.current_bond_id, parent=self).exec():
            self.on_select(); self.refresh()

    def edit_operation(self):
        op_id = self._get_selected_op_id()
        if not op_id: return
        op = db.get_bond_operation(op_id)
        if not op: return
        from ui.dialogs import AddBondOperationDialog
        if AddBondOperationDialog(self.current_bond_id, operation=op, parent=self).exec():
            self.on_select(); self.refresh()

    def delete_operation(self):
        op_id = self._get_selected_op_id()
        if not op_id: return
        if QMessageBox.question(self, "Удалить", "Удалить эту операцию?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_bond_operation(op_id)
            self.on_select(); self.refresh()
            
    def on_select(self):
        items = self.table.selectedItems()
        if not items: return
        row = items[0].row()
        bid = self.table.item(row, 1).data(Qt.ItemDataRole.UserRole)
        self.current_bond_id = bid
        b = db.get_bond(bid)
        if not b: return

        pos = db.get_bond_position(bid)
        status = 'Закрыта' if pos['is_archived'] else 'Активна'
        c = COLOR_POS if pos['total_result'] >= 0 else COLOR_NEG

        coupons = db.get_payments('bond', bid)
        coupon_count = len(coupons)
        coupon_sum_before = sum(p['amount'] for p in coupons)
        coupon_sum_after = sum(p['amount_after_tax'] for p in coupons)
        total_with_coupons = pos['total_result'] + coupon_sum_after
        c2 = COLOR_POS if total_with_coupons >= 0 else COLOR_NEG

        self.detail_title.setText((b['name'] or b['ticker']).upper())
        self.detail_subtitle.setText(
            f"<b>Статус облигации:</b> {status}<br>"
            f"<b>Тип облигации:</b> {self._bond_type_full(b['bond_type'])}<br>"
            f"<b>Тип купона:</b> {self._coupon_type_full(b['coupon_type'])}<br>"
            f"<b>Валюта:</b> {b.get('currency_type', 'RUB')}<br>"
            f"<b>Остаток:</b> {pos['qty']}<br>"
            f"<b>Торговый результат:</b> "
            f"<span style='color:{c}'>{_fmt_signed(pos['total_result'])} ₽</span><br>"
            f"<b>Торговый результат с учётом купонов:</b> "
            f"<span style='color:{c2}'>{_fmt_signed(total_with_coupons)} ₽</span><br>"
            f"<b>Купонных выплат:</b> {coupon_count}<br>"
            f"<b>Сумма полученных купонов:</b> "
            f"{_fmt(coupon_sum_before)} ₽ / "
            f"<span style='color:{COLOR_POS}'>{_fmt(coupon_sum_after)} ₽</span>"
        )

        # История с блоками (по счетам)
        self._build_bond_history_table(pos.get('accounts', []))

        coupons_data = db.get_payments('bond', bid)
        self.coupons_table.setRowCount(len(coupons_data))
        for i, c in enumerate(coupons_data):
            self.coupons_table.setItem(
                i, 0, QTableWidgetItem(_fmt_date(c['payment_date'])))
            self.coupons_table.setItem(i, 1, QTableWidgetItem(_fmt(c['amount'])))
            self.coupons_table.setItem(i, 2, QTableWidgetItem(_fmt(c['amount_after_tax'])))

        self.btn_edit_bond.setEnabled(True)
        self.btn_del_bond.setEnabled(True)
        self.btn_add_op.setEnabled(True)

        # Автовыделение первой операции
        self.ops_table.clearSelection()
        if self.ops_table.rowCount() > 0:
            self.ops_table.selectRow(0)
        self._on_bond_op_selected()

        _auto_size_columns(self.ops_table)
        _auto_size_columns(self.coupons_table)
        _center_all_cells(self.ops_table)
        _center_all_cells(self.coupons_table)
        _restore_column_widths(self.ops_table)
        _restore_column_widths(self.coupons_table)


# ══════════════════════════════════════════════════════════
#   АКЦИИ
# ══════════════════════════════════════════════════════════
class StocksPage(QWidget):
    COLUMNS = [
        ("№",              45,  'num'),
        ("Наименование",  220,  'name'),
        ("Тикер",          90,  'ticker'),
        ("Цена ср.",       95,  'price_avg'),
        ("Цена тек.",      95,  'price_current'),
        ("Сумма закупки", 120,  'sum_buy'),
        ("Доля",           70,  'share'),
        ("Сумма текущая", 120,  'sum_current'),
        ("Δ ₽",           110,  'delta_rub'),
        ("Δ %",            75,  'delta_pct'),
        ("Остаток",        70,  'qty'),
        ("Результат",     130,  'total_result'),
        ("Дивиденды",      80,  'dividends'),
        ("Источник",       70,  'source'),
    ]

    def __init__(self):
        super().__init__()
        self.current_stock_id = None
        self.show_archived = False
        self.include_dividends = False
        self._sort_key = None
        self._sort_asc = True
        
        self.show_archived = settings.get('stocks_show_archived', False)
        self.include_dividends = settings.get('stocks_include_dividends', False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        # ── Внешний вертикальный контейнер (центрирует по вертикали) ──
        outer_bar = QVBoxLayout()
        outer_bar.setContentsMargins(0, 0, 0, 0)
        outer_bar.setSpacing(0)
        outer_bar.addStretch()

        bar = QHBoxLayout()
        t = QLabel("АКЦИИ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addSpacing(12)

        b1 = QPushButton("+ Добавить"); b1.setObjectName("Primary")
        b1.clicked.connect(self.add_stock); bar.addWidget(b1)

        self.btn_edit_stock = QPushButton("✎ Редактировать")
        self.btn_edit_stock.clicked.connect(self.edit_stock)
        self.btn_edit_stock.setEnabled(False)
        bar.addWidget(self.btn_edit_stock)

        self.btn_del_stock = QPushButton("🗑 Удалить")
        self.btn_del_stock.clicked.connect(self.delete_stock)
        self.btn_del_stock.setEnabled(False)
        bar.addWidget(self.btn_del_stock)

        b2 = QPushButton("🔄 Обновить цены"); b2.clicked.connect(self.refresh_prices)
        bar.addWidget(b2)
        b3 = QPushButton("✎ Ручная цена"); b3.clicked.connect(self.manual_price)
        bar.addWidget(b3)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        # Две галочки вертикально
        bar.addSpacing(16)
        chks = QVBoxLayout()
        chks.setSpacing(2)

        self.chk_arch = QCheckBox("Показывать архивные")
        self.chk_arch.setChecked(settings.get('stocks_show_archived', False))
        self.chk_arch.stateChanged.connect(self._on_filters_changed)
        chks.addWidget(self.chk_arch)

        self.chk_div = QCheckBox("Результат с дивидендами")
        self.chk_div.setChecked(settings.get('stocks_include_dividends', False))
        self.chk_div.stateChanged.connect(self._on_filters_changed)
        chks.addWidget(self.chk_div)

        chks_wrap = QWidget()
        chks_wrap.setLayout(chks)
        bar.addWidget(chks_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        bar.addStretch()

        # Статистика справа (3 строки × 4 колонки)
        info_size = settings.get('font_info_size', 11)
        lbl_style = f"color: #64748B; font-size: {info_size}px;"
        val_style = f"color: #64748B; font-size: {info_size}px;"

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        grid.setContentsMargins(0, 0, 0, 0)

        # ── Левая часть: 2 строки внутри обёртки, растянутой на 3 строки ──
        left_w = QWidget()
        lw = QVBoxLayout(left_w)
        lw.setContentsMargins(0, 0, 0, 0)
        lw.setSpacing(2)
        lw.addStretch()
        l1 = QLabel("В архиве:"); l1.setStyleSheet(lbl_style)
        lw.addWidget(l1)
        l2 = QLabel("В портфеле:"); l2.setStyleSheet(lbl_style)
        lw.addWidget(l2)
        lw.addStretch()

        vals_w = QWidget()
        vw = QVBoxLayout(vals_w)
        vw.setContentsMargins(0, 0, 0, 0)
        vw.setSpacing(2)
        vw.addStretch()
        self.lbl_arch_val = QLabel("—"); self.lbl_arch_val.setStyleSheet(val_style)
        vw.addWidget(self.lbl_arch_val)
        self.lbl_port_val = QLabel("—"); self.lbl_port_val.setStyleSheet(val_style)
        vw.addWidget(self.lbl_port_val)
        vw.addStretch()

        grid.addWidget(left_w, 0, 0, 3, 1)   # левый лейбл — на 3 строки
        grid.addWidget(vals_w, 0, 1, 3, 1)   # левое значение — на 3 строки

        spacer = QLabel(""); spacer.setFixedWidth(30)
        grid.addWidget(spacer, 0, 2, 3, 1)   # spacer — на 3 строки

        # ── Правая часть: 3 строки ──
        l3 = QLabel("Результат торговли:"); l3.setStyleSheet(lbl_style)
        grid.addWidget(l3, 0, 3)
        self.lbl_trade_val = QLabel("—"); self.lbl_trade_val.setStyleSheet(val_style)
        grid.addWidget(self.lbl_trade_val, 0, 4)

        l4 = QLabel("Дивиденды:"); l4.setStyleSheet(lbl_style)
        grid.addWidget(l4, 1, 3)
        self.lbl_div_val = QLabel("—"); self.lbl_div_val.setStyleSheet(val_style)
        grid.addWidget(self.lbl_div_val, 1, 4)

        l5 = QLabel("Общий фин. результат:"); l5.setStyleSheet(lbl_style)
        grid.addWidget(l5, 2, 3)
        self.lbl_fin_val = QLabel("—"); self.lbl_fin_val.setStyleSheet(val_style)
        grid.addWidget(self.lbl_fin_val, 2, 4)

        grid_wrap = QWidget()
        grid_wrap.setLayout(grid)
        bar.addWidget(grid_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        outer_bar.addLayout(bar)
        outer_bar.addStretch()

        layout.addLayout(outer_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget()
        _setup_table(self.table, [(c[0], c[1]) for c in self.COLUMNS],
                     table_key='stocks_main')
        self._apply_column_visibility()
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self.table.itemSelectionChanged.connect(self.on_select)
        splitter.addWidget(self.table)

        right = QWidget()
        rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
        self.detail_title = QLabel("ВЫБЕРИТЕ АКЦИЮ"); self.detail_title.setObjectName("PageTitle")
        rl.addWidget(self.detail_title)
        self.detail_subtitle = QLabel("")
        self.detail_subtitle.setStyleSheet(
            f"color: #64748B; font-size: {settings.get('font_info_size')}px;")
        self.detail_subtitle.setWordWrap(True)
        rl.addWidget(self.detail_subtitle)

        tabs = QTabWidget(); tabs.setDocumentMode(True)

        ops_widget = QWidget()
        ow_layout = QVBoxLayout(ops_widget)
        ow_layout.setContentsMargins(0, 0, 0, 0)
        ow_layout.setSpacing(4)

        ops_bar = QHBoxLayout()
        self.btn_add_op = QPushButton("+ Добавить операцию")
        self.btn_add_op.setObjectName("Primary")
        self.btn_add_op.clicked.connect(self.add_operation)
        self.btn_add_op.setEnabled(False)
        ops_bar.addWidget(self.btn_add_op)

        self.btn_edit_op = QPushButton("✎ Редактировать")
        self.btn_edit_op.clicked.connect(self.edit_operation)
        self.btn_edit_op.setEnabled(False)
        ops_bar.addWidget(self.btn_edit_op)

        self.btn_del_op = QPushButton("🗑 Удалить")
        self.btn_del_op.clicked.connect(self.delete_operation)
        self.btn_del_op.setEnabled(False)
        ops_bar.addWidget(self.btn_del_op)
        ops_bar.addStretch()
        ow_layout.addLayout(ops_bar)

        self.history_table = QTableWidget()
        self.history_table.setColumnCount(5)
        self.history_table.setHorizontalHeaderLabels(
            ["Дата", "Операция", "Цена", "Кол-во", "Сумма"])
        self.history_table.horizontalHeader().setStretchLastSection(True)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setAlternatingRowColors(False)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.itemSelectionChanged.connect(self._on_stock_op_selected)
        ow_layout.addWidget(self.history_table, 1)
        tabs.addTab(ops_widget, "Торговые операции")

        self.div_table = QTableWidget()
        self.div_table.setColumnCount(3)
        self.div_table.setHorizontalHeaderLabels(["Дата", "Без налога", "С налогом"])
        self.div_table.horizontalHeader().setStretchLastSection(True)
        self.div_table.verticalHeader().setVisible(False)
        self.div_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tabs.addTab(self.div_table, "Выплаченные дивиденды")
        
        self.history_table.setObjectName('stocks_history')
        self.div_table.setObjectName('stocks_div')
        _bind_column_width_save(self.history_table, 'stocks_history')
        _bind_column_width_save(self.div_table, 'stocks_div')        

        rl.addWidget(tabs, 1)
        splitter.addWidget(right)
        splitter.setSizes([850, 650])
        layout.addWidget(splitter, 1)
        self.refresh()

    def _on_filters_changed(self):
        self.show_archived = self.chk_arch.isChecked()
        self.include_dividends = self.chk_div.isChecked()
        settings.set('stocks_show_archived', self.show_archived)
        settings.set('stocks_include_dividends', self.include_dividends)
        self.refresh()

    def _on_header_clicked(self, index):
        if index == 0:
            return
        key = self.COLUMNS[index][2]
        if self._sort_key == key:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_key = key
            self._sort_asc = True
        self.refresh()
        
    def _apply_column_visibility(self):
        for idx, (_, _, key) in enumerate(self.COLUMNS):
            visible = settings.is_stock_column_visible(key)
            self.table.setColumnHidden(idx, not visible)

    def _sort_value(self, s, pos, key):
        cur = s.get('current_price') or s.get('manual_price')
        avg = pos['avg_price']; qty = pos['qty']
        side = pos.get('side')
        mapping = {
            'name':          lambda: (s.get('name') or s.get('ticker') or '').lower(),
            'ticker':        lambda: (s.get('ticker') or '').lower(),
            'price_avg':     lambda: avg if avg is not None else 0,
            'price_current': lambda: cur if cur is not None else 0,
            'sum_buy':       lambda: (avg * qty) if (avg and qty) else 0,
            'share':         lambda: (avg * qty) if (avg and qty) else 0,
            'sum_current':   lambda: (cur * qty) if (cur and qty) else 0,
            'delta_rub':     lambda: (((avg - cur) if side == 'short' else (cur - avg)) * qty)
                                       if (avg and cur and qty) else 0,
            'delta_pct':     lambda: (((avg - cur) / avg * 100) if side == 'short'
                                       else ((cur - avg) / avg * 100))
                                       if (avg and cur and avg > 0) else 0,
            'qty':           lambda: qty,
            'total_result':  lambda: pos.get('display_result', 0),
            'dividends':     lambda: 1 if s.get('has_dividends') else 0,
            'source':        lambda: s.get('price_source') or '',
        }
        fn = mapping.get(key)
        return fn() if fn else 0

    def _renumber(self):
        use_zeros = settings.get('show_row_numbers_with_zeros', True)
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            if it:
                text = f"{i+1:02d}" if use_zeros else str(i+1)
                it.setText(text)
                if isinstance(it, _NumItem):
                    it._num = i + 1
                    
    def _update_sort_indicator(self):
        headers = []
        for col in self.COLUMNS:
            name = col[0]
            key = col[2]
            if self._sort_key == key:
                arrow = " ▲" if self._sort_asc else " ▼"
                name = name + arrow
            headers.append(name)
        self.table.setHorizontalHeaderLabels(headers)                   

    def refresh(self):
        self._apply_column_visibility()
        stocks = db.get_stocks()
        rows = []
        for s in stocks:
            pos = db.get_stock_position(s['id'])
            if bool(s.get('is_archived')) != pos['is_archived']:
                db.set_stock_archived(s['id'], pos['is_archived'])
            rows.append((s, pos))
        if not self.show_archived:
            rows = [r for r in rows if not r[1]['is_archived']]

        # ── Общая сумма закупки акций (для доли) ──
        total_portfolio = 0.0
        for _s in db.get_stocks():
            _pos = db.get_stock_position(_s['id'])
            if _pos['qty'] > 0:
                total_portfolio += (_pos['avg_price'] or 0) * _pos['qty']

        # Считаем display_result
        for s, pos in rows:
            divs = db.get_payments('stock', s['id'])
            div_sum = sum(d['amount_after_tax'] for d in divs)
            pos['div_sum'] = div_sum
            pos['display_result'] = pos['total_result'] + (
                div_sum if self.include_dividends else 0)

        if self._sort_key:
            rows.sort(
                key=lambda x: self._sort_value(x[0], x[1], self._sort_key),
                reverse=not self._sort_asc)

        self.table.setRowCount(len(rows))

        for row, (s, pos) in enumerate(rows):
            avg = pos['avg_price']; qty = pos['qty']
            cur = s.get('current_price') or s.get('manual_price')
            side = pos.get('side')

            self.table.setItem(row, 0, _num_cell(row + 1))

            ni = QTableWidgetItem(s['name'] or s['ticker'])
            ni.setData(Qt.ItemDataRole.UserRole, s['id'])
            self.table.setItem(row, 1, ni)
            self.table.setItem(row, 2, QTableWidgetItem(s['ticker']))

            if avg is not None and qty != 0:
                it = QTableWidgetItem(_fmt(avg))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 3, it)
            else:
                self.table.setItem(row, 3, _center_item('—'))

            if cur is not None:
                it = QTableWidgetItem(_fmt(cur))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 4, it)
            else:
                self.table.setItem(row, 4, _center_item('—'))

            sum_buy = (avg * qty) if (avg is not None and qty != 0) else None
            if sum_buy is not None:
                it = QTableWidgetItem(_fmt(sum_buy))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 5, it)
            else:
                self.table.setItem(row, 5, _center_item('—'))

            # Доля
            # Доля
            if sum_buy is not None and total_portfolio > 0:
                share = sum_buy / total_portfolio * 100
                it = QTableWidgetItem(f"{share:.2f}%")
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 6, it)
            else:
                self.table.setItem(row, 6, _center_item('—'))

            sum_cur = (cur * qty) if (cur is not None and qty != 0) else None
            if sum_cur is not None:
                it = QTableWidgetItem(_fmt(sum_cur))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 7, it)
            else:
                self.table.setItem(row, 7, _center_item('—'))

            if sum_buy is not None and sum_cur is not None and sum_buy != 0:
                if side == 'short':
                    dr = sum_buy - sum_cur
                else:
                    dr = sum_cur - sum_buy
                dp = dr / sum_buy * 100
                it1, it2 = _make_delta(dr, dp)
            else:
                it1, it2 = _make_delta(None, None)
            self.table.setItem(row, 8, it1)
            self.table.setItem(row, 9, it2)

            qi = QTableWidgetItem(str(qty))
            qi.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 10, qi)

            disp = pos.get('display_result', pos['total_result'])
            ri = QTableWidgetItem(_fmt_signed(disp))
            ri.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if disp > 0:
                ri.setForeground(QColor(COLOR_POS))
                ri.setBackground(QColor(BG_POS))
            elif disp < 0:
                ri.setForeground(QColor(COLOR_NEG))
                ri.setBackground(QColor(BG_NEG))
            else:
                ri.setForeground(QColor(COLOR_MUTED))
            f = ri.font(); f.setBold(True); ri.setFont(f)
            self.table.setItem(row, 11, ri)

            self.table.setItem(row, 12, _center_item('Да' if s['has_dividends'] else 'Нет'))

            src = s.get('price_source') or ''
            si = QTableWidgetItem(src)
            si.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if src == 'MANUAL':
                si.setForeground(QColor('#F59E0B'))
            elif src == 'MOEX':
                si.setForeground(QColor('#2563EB'))
            self.table.setItem(row, 13, si)

            if pos['is_archived']:
                for c in range(len(self.COLUMNS)):
                    it = self.table.item(row, c)
                    if it:
                        it.setForeground(QColor(TXT_ARCHIVE))
                        it.setBackground(QColor(BG_ARCHIVE))
                        f = it.font(); f.setItalic(True); it.setFont(f)

        # ── Считаем статистику по счетам ──
        arch_by_acc = {}
        port_by_acc = {}
        trade_total = 0.0
        div_total = 0.0

        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            for acc in pos.get('accounts', []):
                name = acc['account_name']
                qty = acc['qty']
                if qty == 0:
                    arch_by_acc[name] = arch_by_acc.get(name, 0) + 1
                else:
                    port_by_acc[name] = port_by_acc.get(name, 0) + 1
                trade_total += acc['total_result']
            divs = db.get_payments('stock', s['id'])
            div_total += sum(d['amount_after_tax'] for d in divs)

        financial = trade_total + div_total

        def _fmt_accs(d):
            if not d:
                return "—"
            items = sorted(d.items(), key=lambda x: -x[1])
            top = items[:3]
            rest = items[3:]
            parts = [f"{name} — {cnt}" for name, cnt in top]
            if rest:
                rest_sum = sum(c for _, c in rest)
                parts.append(f"Прочие — {rest_sum}")
            return " / ".join(parts)

        c1 = COLOR_POS if trade_total >= 0 else COLOR_NEG
        c2 = COLOR_POS if div_total >= 0 else COLOR_NEG
        c3 = COLOR_POS if financial >= 0 else COLOR_NEG
        info_size = settings.get('font_info_size', 11)
        vstyle = f"font-size: {info_size}px; font-weight: 600;"

        self.lbl_arch_val.setText(_fmt_accs(arch_by_acc))
        self.lbl_port_val.setText(_fmt_accs(port_by_acc))

        self.lbl_trade_val.setText(_fmt_signed(trade_total) + " ₽")
        self.lbl_trade_val.setStyleSheet(f"color: {c1}; {vstyle}")

        self.lbl_div_val.setText(_fmt_signed(div_total) + " ₽")
        self.lbl_div_val.setStyleSheet(f"color: {c2}; {vstyle}")

        self.lbl_fin_val.setText(_fmt_signed(financial) + " ₽")
        self.lbl_fin_val.setStyleSheet(f"color: {c3}; {vstyle}")

        idx = next((i for i, col in enumerate(self.COLUMNS)
                    if col[2] == self._sort_key), -1)
        if idx >= 0:
            self.table.horizontalHeader().setSortIndicator(
                idx, Qt.SortOrder.AscendingOrder if self._sort_asc
                else Qt.SortOrder.DescendingOrder)
        self._renumber()
        _auto_size_columns(self.table)
        _center_all_cells(self.table, skip_columns=[1])
        _restore_column_widths(self.table)

    def add_stock(self):
        from ui.dialogs import AddStockDialog
        if AddStockDialog(parent=self).exec():
            self.refresh()

    def edit_stock(self):
        if not self.current_stock_id: return
        s = db.get_stock(self.current_stock_id)
        if not s: return
        from ui.dialogs import AddStockDialog
        if AddStockDialog(stock=s, parent=self).exec():
            self.refresh(); self.on_select()

    def delete_stock(self):
        if not self.current_stock_id: return
        s = db.get_stock(self.current_stock_id)
        name = s['name'] if s else '?'
        if QMessageBox.question(
            self, "Удалить",
            f"Удалить акцию «{name}» и все её операции?\n"
            f"Это действие нельзя отменить."
        ) == QMessageBox.StandardButton.Yes:
            db.delete_stock(self.current_stock_id)
            self.current_stock_id = None
            self.detail_title.setText("ВЫБЕРИТЕ АКЦИЮ")
            self.detail_subtitle.setText("")
            self.history_table.setRowCount(0)
            self.div_table.setRowCount(0)
            self.btn_edit_stock.setEnabled(False)
            self.btn_del_stock.setEnabled(False)
            self.btn_add_op.setEnabled(False)
            self.btn_edit_op.setEnabled(False)
            self.btn_del_op.setEnabled(False)
            self.refresh()

    def refresh_prices(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_stocks()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e)); return
        self.refresh()
        msg = f"Обновлено: {r['updated']}"
        if r['failed']:
            msg += f"\n\nНе найдено ({len(r['failed'])}):\n{', '.join(r['failed'][:15])}"
        QMessageBox.information(self, "Цены обновлены", msg)
        
    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(
                self.table, self, "Акции",
                ops_table=self.history_table):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")        

    def manual_price(self):
        if not self.current_stock_id:
            QMessageBox.warning(self, "Внимание", "Выберите акцию"); return
        from ui.dialogs import ManualStockPriceDialog
        if ManualStockPriceDialog(self.current_stock_id, self).exec():
            self.refresh()

    def _on_stock_op_selected(self):
        op_id = self._get_selected_op_id()
        self.btn_edit_op.setEnabled(op_id is not None)
        self.btn_del_op.setEnabled(op_id is not None)

    def _get_selected_op_id(self):
        items = self.history_table.selectedItems()
        if not items: return None
        row = items[0].row()
        it = self.history_table.item(row, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def add_operation(self):
        if not self.current_stock_id: return
        from ui.dialogs import AddStockOperationDialog
        if AddStockOperationDialog(self.current_stock_id, parent=self).exec():
            self.on_select(); self.refresh()

    def edit_operation(self):
        op_id = self._get_selected_op_id()
        if not op_id: return
        op = db.get_stock_operation(op_id)
        if not op: return
        from ui.dialogs import AddStockOperationDialog
        if AddStockOperationDialog(self.current_stock_id, operation=op, parent=self).exec():
            self.on_select(); self.refresh()

    def delete_operation(self):
        op_id = self._get_selected_op_id()
        if not op_id: return
        if QMessageBox.question(self, "Удалить", "Удалить эту операцию?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_stock_operation(op_id)
            self.on_select(); self.refresh()

    def on_select(self):
        items = self.table.selectedItems()
        if not items: return
        row = items[0].row()
        sid = self.table.item(row, 1).data(Qt.ItemDataRole.UserRole)
        self.current_stock_id = sid
        s = db.get_stock(sid)
        if not s: return

        pos = db.get_stock_position(sid)
        divs = db.get_payments('stock', sid)
        div_sum = sum(d['amount_after_tax'] for d in divs)
        total = pos['total_result']
        financial = total + div_sum
        status = 'Закрыта' if pos['is_archived'] else 'Активна'
        side = pos.get('side')
        side_str = ''
        if side == 'long': side_str = '  📈 ЛОНГ'
        elif side == 'short': side_str = '  📉 ШОРТ'

        self.detail_title.setText((s['name'] or s['ticker']).upper())
        c = COLOR_POS if total >= 0 else COLOR_NEG
        c2 = COLOR_POS if div_sum >= 0 else COLOR_NEG
        c3 = COLOR_POS if financial >= 0 else COLOR_NEG
        self.detail_subtitle.setText(
            f"<b>Статус:</b> {status}{side_str}<br>"
            f"<b>Остаток:</b> {pos['qty']} шт.<br>"
            f"<b>Результат торговли:</b> "
            f"<span style='color:{c}'>{_fmt_signed(total)} ₽</span><br>"
            f"<b>Дивиденды:</b> "
            f"<span style='color:{c2}'>{_fmt_signed(div_sum)} ₽</span><br>"
            f"<b>Финансовый результат:</b> "
            f"<span style='color:{c3}'>{_fmt_signed(financial)} ₽</span>")

        self._build_history_table(pos.get('accounts', []))

        self.div_table.setRowCount(len(divs))
        for i, d in enumerate(divs):
            self.div_table.setItem(
                i, 0, QTableWidgetItem(_fmt_date(d['payment_date'])))
            self.div_table.setItem(i, 1, QTableWidgetItem(_fmt(d['amount'])))
            self.div_table.setItem(i, 2, QTableWidgetItem(_fmt(d['amount_after_tax'])))

        self.btn_edit_stock.setEnabled(True)
        self.btn_del_stock.setEnabled(True)
        self.btn_add_op.setEnabled(True)

        self.history_table.clearSelection()
        for r in range(self.history_table.rowCount()):
            it = self.history_table.item(r, 0)
            if it and it.data(Qt.ItemDataRole.UserRole) is not None:
                self.history_table.selectRow(r)
                break
        self._on_stock_op_selected()

        _auto_size_columns(self.history_table)
        _auto_size_columns(self.div_table)
        _center_all_cells(self.history_table)
        _center_all_cells(self.div_table)
        _restore_column_widths(self.history_table)
        _restore_column_widths(self.div_table)
        
    def _build_history_table(self, accounts):
        """
        История блоков по счетам. Каждый счёт — свой цвет.
        Итог блока с расшифровкой при единственном закрытии.
        """
        rows = []

        def _acc_last_date(a):
            if not a.get('blocks'):
                return ''
            last = a['blocks'][-1]
            return last.get('end_date') or last.get('start_date') or ''

        # Свежие счета сверху
        accounts_sorted = sorted(accounts, key=_acc_last_date, reverse=True)
        for acc in accounts_sorted:
            rows.append(('account_header', acc))
            # Свежие блоки сверху, внутри блока — хронология
            for blk in reversed(acc['blocks']):
                close_indices = []
                for idx, op in enumerate(blk['operations']):
                    is_close = (
                        (blk['side'] == 'long' and op['quantity'] < 0) or
                        (blk['side'] == 'short' and op['quantity'] > 0))
                    if is_close:
                        close_indices.append(idx)

                irs = blk['interim_results']
                single_close = (len(close_indices) == 1 and len(irs) == 1)

                ir_by_op_idx = {}
                for k, close_idx in enumerate(close_indices):
                    if k < len(irs):
                        ir_by_op_idx[close_idx] = irs[k]

                block_invested = 0.0
                for op in blk['operations']:
                    if op['quantity'] > 0:
                        block_invested += op['price'] * op['quantity']

                rows.append(('header', blk, acc))

                for idx, op in enumerate(blk['operations']):
                    rows.append(('op', op))
                    if idx in ir_by_op_idx and not single_close:
                        rows.append(('interim', ir_by_op_idx[idx]))

                if blk.get('result') is not None:
                    if single_close and irs:
                        rows.append(('total_single', blk, irs[0], block_invested))
                    else:
                        rows.append(('total', blk, block_invested))
                elif blk['interim_results']:
                    inter_sum = sum(ir['result'] for ir in blk['interim_results'])
                    rows.append(('subtotal', blk, inter_sum, block_invested))

        self.history_table.setRowCount(len(rows))
        self.history_table.clearSpans()

        for i, item in enumerate(rows):
            kind = item[0]

            if kind == 'account_header':
                acc = item[1]
                color = acc.get('color') or '#F1F5F9'
                text_color = _darken(color, 0.55)
                total_str = _fmt_signed(acc['total_result'])
                text = (f"━━━ Счёт: {acc['account_name']}  ·  "
                        f"Остаток: {acc['qty']} шт.  ·  "
                        f"Результат: {total_str} ₽ ━━━")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setBackground(QColor(color))
                it.setForeground(QColor(text_color))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)

            elif kind == 'header':
                blk, acc = item[1], item[2]
                d1 = _fmt_date(blk['start_date'])
                d2 = _fmt_date(blk['end_date']) if blk['end_date'] else '—'
                status = '🔒 Закрыт' if not blk['is_active'] else '🟢 Активен'
                side_icon = '📉 ШОРТ' if blk['side'] == 'short' else '📈 ЛОНГ'
                text = f"{side_icon}  ·  Блок от {d1} → {d2}  ·  {status}"

                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                color = acc.get('color') or '#F1F5F9'
                it.setBackground(QColor(color))
                it.setForeground(QColor(_darken(color, 0.5)))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)

            elif kind == 'op':
                op = item[1]
                q = op['quantity']
                sign = '+' if q > 0 else ''
                date_item = QTableWidgetItem(_fmt_date(op['operation_date']))
                date_item.setData(Qt.ItemDataRole.UserRole, op['id'])
                self.history_table.setItem(i, 0, date_item)
                self.history_table.setItem(i, 1,
                    QTableWidgetItem('Покупка' if q > 0 else 'Продажа'))
                self.history_table.setItem(i, 2, QTableWidgetItem(_fmt(op['price'])))
                self.history_table.setItem(i, 3, _center_item(f"{sign}{q}"))
                self.history_table.setItem(i, 4, QTableWidgetItem(_fmt(op['total_amount'])))

            elif kind == 'interim':
                ir = item[1]
                invested_part = (ir.get('avg_price') or 0) * ir['qty']
                pct = (ir['result'] / invested_part * 100) if invested_part else 0
                text = (f"Промежуточный результат: "
                        f"{_fmt_signed(ir['result'])} ₽  ({pct:+.2f}%)  "
                        f"[{ir['qty']} шт. @ {_fmt(ir['price'])}]")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if ir['result'] > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                elif ir['result'] < 0:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                else:
                    it.setForeground(QColor(COLOR_MUTED))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)

            elif kind == 'total':
                blk, invested = item[1], item[2]
                pct = (blk['result'] / invested * 100) if invested else 0
                text = (f"ИТОГ БЛОКА от {_fmt_date(blk['start_date'])}: "
                        f"{_fmt_signed(blk['result'])} ₽  ({pct:+.2f}%)")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if blk['result'] > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                else:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)

            elif kind == 'total_single':
                blk, ir, invested = item[1], item[2], item[3]
                result = blk['result']
                pct = (result / invested * 100) if invested else 0
                qty_sold = ir['qty']
                price_sold = ir['price']
                avg_buy = ir.get('avg_price') or 0
                side_word = 'Продано' if blk['side'] == 'long' else 'Куплено'
                text = (f"ИТОГ БЛОКА от {_fmt_date(blk['start_date'])}: "
                        f"{_fmt_signed(result)} ₽  ({pct:+.2f}%)  —  "
                        f"{side_word} {qty_sold} шт. по {_fmt(price_sold)} ₽, "
                        f"средняя закупка {_fmt(avg_buy)} ₽")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if result > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                else:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)

            elif kind == 'subtotal':
                blk, subtotal, invested = item[1], item[2], item[3]
                pct = (subtotal / invested * 100) if invested else 0
                text = (f"Текущий блок от {_fmt_date(blk['start_date'])} "
                        f"(не закрыт): {_fmt_signed(subtotal)} ₽  ({pct:+.2f}%)")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if subtotal > 0:
                    it.setForeground(QColor(COLOR_POS))
                elif subtotal < 0:
                    it.setForeground(QColor(COLOR_NEG))
                f = it.font(); f.setItalic(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)

# ══════════════════════════════════════════════════════════
#   ФОНДЫ
# ══════════════════════════════════════════════════════════
class FundsPage(QWidget):
    COLUMNS = [
        ("№",              45,  'num'),
        ("Наименование",  220,  'name'),
        ("Тикер",          90,  'ticker'),
        ("Цена ср.",       95,  'price_avg'),
        ("Цена тек.",      95,  'price_current'),
        ("Сумма закупки", 120,  'sum_buy'),
        ("Сумма текущая", 120,  'sum_current'),
        ("Δ ₽",           110,  'delta_rub'),
        ("Δ %",            75,  'delta_pct'),
        ("Остаток",        70,  'qty'),
        ("Результат",     130,  'total_result'),
        ("Источник",       70,  'source'),
    ]

    def __init__(self):
        super().__init__()
        self.current_fund_id = None
        self.show_archived = settings.get('funds_show_archived', False)
        self._sort_key = None
        self._sort_asc = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        outer_bar = QVBoxLayout()
        outer_bar.setContentsMargins(0, 0, 0, 0)
        outer_bar.setSpacing(0)
        outer_bar.addStretch()

        bar = QHBoxLayout()
        t = QLabel("ФОНДЫ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addSpacing(12)

        b1 = QPushButton("+ Добавить"); b1.setObjectName("Primary")
        b1.clicked.connect(self.add_fund); bar.addWidget(b1)

        self.btn_edit_fund = QPushButton("✎ Редактировать")
        self.btn_edit_fund.clicked.connect(self.edit_fund)
        self.btn_edit_fund.setEnabled(False)
        bar.addWidget(self.btn_edit_fund)

        self.btn_del_fund = QPushButton("🗑 Удалить")
        self.btn_del_fund.clicked.connect(self.delete_fund)
        self.btn_del_fund.setEnabled(False)
        bar.addWidget(self.btn_del_fund)

        b2 = QPushButton("🔄 Обновить цены")
        b2.clicked.connect(self.refresh_prices)
        bar.addWidget(b2)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        bar.addSpacing(16)
        self.chk_arch = QCheckBox("Показывать архивные")
        self.chk_arch.setChecked(self.show_archived)
        self.chk_arch.stateChanged.connect(self._on_filters_changed)
        chks_wrap = QWidget()
        chks_layout = QVBoxLayout(chks_wrap)
        chks_layout.setContentsMargins(0, 0, 0, 0)
        chks_layout.addStretch()
        chks_layout.addWidget(self.chk_arch)
        chks_layout.addStretch()
        bar.addWidget(chks_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        bar.addStretch()

        info_size = settings.get('font_info_size', 11)
        lbl_style = f"color: #64748B; font-size: {info_size}px;"
        val_style = f"color: #64748B; font-size: {info_size}px;"

        grid = QGridLayout()
        grid.setHorizontalSpacing(10); grid.setVerticalSpacing(2)
        grid.setContentsMargins(0, 0, 0, 0)

        left_w = QWidget()
        lw = QVBoxLayout(left_w)
        lw.setContentsMargins(0, 0, 0, 0); lw.setSpacing(2)
        lw.addStretch()
        l1 = QLabel("В архиве:"); l1.setStyleSheet(lbl_style); lw.addWidget(l1)
        l2 = QLabel("В портфеле:"); l2.setStyleSheet(lbl_style); lw.addWidget(l2)
        lw.addStretch()

        vals_w = QWidget()
        vw = QVBoxLayout(vals_w)
        vw.setContentsMargins(0, 0, 0, 0); vw.setSpacing(2)
        vw.addStretch()
        self.lbl_arch_val = QLabel("—"); self.lbl_arch_val.setStyleSheet(val_style)
        vw.addWidget(self.lbl_arch_val)
        self.lbl_port_val = QLabel("—"); self.lbl_port_val.setStyleSheet(val_style)
        vw.addWidget(self.lbl_port_val)
        vw.addStretch()

        grid.addWidget(left_w, 0, 0, 3, 1)
        grid.addWidget(vals_w, 0, 1, 3, 1)

        spacer = QLabel(""); spacer.setFixedWidth(30)
        grid.addWidget(spacer, 0, 2, 3, 1)

        l3 = QLabel("Результат торговли:"); l3.setStyleSheet(lbl_style)
        grid.addWidget(l3, 0, 3)
        self.lbl_trade_val = QLabel("—"); self.lbl_trade_val.setStyleSheet(val_style)
        grid.addWidget(self.lbl_trade_val, 0, 4)

        grid_wrap = QWidget()
        grid_wrap.setLayout(grid)
        bar.addWidget(grid_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        outer_bar.addLayout(bar)
        outer_bar.addStretch()
        layout.addLayout(outer_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget()
        _setup_table(self.table, [(c[0], c[1]) for c in self.COLUMNS],
                     table_key='funds_main')
        self._apply_column_visibility()
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self.table.itemSelectionChanged.connect(self.on_select)
        splitter.addWidget(self.table)

        right = QWidget()
        rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
        self.detail_title = QLabel("ВЫБЕРИТЕ ФОНД")
        self.detail_title.setObjectName("PageTitle")
        rl.addWidget(self.detail_title)
        self.detail_subtitle = QLabel("")
        self.detail_subtitle.setStyleSheet(
            f"color: #64748B; font-size: {settings.get('font_info_size')}px;")
        self.detail_subtitle.setWordWrap(True)
        rl.addWidget(self.detail_subtitle)

        ops_bar = QHBoxLayout()
        self.btn_add_op = QPushButton("+ Добавить операцию")
        self.btn_add_op.setObjectName("Primary")
        self.btn_add_op.clicked.connect(self.add_operation)
        self.btn_add_op.setEnabled(False)
        ops_bar.addWidget(self.btn_add_op)

        self.btn_edit_op = QPushButton("✎ Редактировать")
        self.btn_edit_op.clicked.connect(self.edit_operation)
        self.btn_edit_op.setEnabled(False)
        ops_bar.addWidget(self.btn_edit_op)

        self.btn_del_op = QPushButton("🗑 Удалить")
        self.btn_del_op.clicked.connect(self.delete_operation)
        self.btn_del_op.setEnabled(False)
        ops_bar.addWidget(self.btn_del_op)
        ops_bar.addStretch()
        rl.addLayout(ops_bar)

        self.history_table = QTableWidget()
        self.history_table.setColumnCount(5)
        self.history_table.setHorizontalHeaderLabels(
            ["Дата", "Операция", "Цена", "Кол-во", "Сумма"])
        self.history_table.horizontalHeader().setStretchLastSection(True)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setAlternatingRowColors(False)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.itemSelectionChanged.connect(self._on_op_selected)
        rl.addWidget(self.history_table, 1)

        self.history_table.setObjectName('funds_history')
        _bind_column_width_save(self.history_table, 'funds_history')

        splitter.addWidget(right)
        splitter.setSizes([850, 650])
        layout.addWidget(splitter, 1)
        self.refresh()

    # ── Фильтры, сортировка, видимость ──
    def _on_filters_changed(self):
        self.show_archived = self.chk_arch.isChecked()
        settings.set('funds_show_archived', self.show_archived)
        self.refresh()

    def _on_header_clicked(self, index):
        if index == 0:
            return
        key = self.COLUMNS[index][2]
        if self._sort_key == key:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_key = key
            self._sort_asc = True
        self.refresh()

    def _apply_column_visibility(self):
        for idx, (_, _, key) in enumerate(self.COLUMNS):
            visible = settings.is_fund_column_visible(key)
            self.table.setColumnHidden(idx, not visible)

    def _sort_value(self, s, pos, key):
        cur = s.get('current_price')
        avg = pos['avg_price']; qty = pos['qty']
        side = pos.get('side')
        mapping = {
            'name':          lambda: (s.get('name') or s.get('ticker') or '').lower(),
            'ticker':        lambda: (s.get('ticker') or '').lower(),
            'price_avg':     lambda: avg if avg is not None else 0,
            'price_current': lambda: cur if cur is not None else 0,
            'sum_buy':       lambda: (avg * qty) if (avg and qty) else 0,
            'share':         lambda: (avg * qty) if (avg and qty) else 0,
            'sum_current':   lambda: (cur * qty) if (cur and qty) else 0,
            'delta_rub':     lambda: (((avg - cur) if side == 'short' else (cur - avg)) * qty)
                                       if (avg and cur and qty) else 0,
            'delta_pct':     lambda: (((avg - cur) / avg * 100) if side == 'short'
                                       else ((cur - avg) / avg * 100))
                                       if (avg and cur and avg > 0) else 0,
            'qty':           lambda: qty,
            'total_result':  lambda: pos['total_result'],
            'source':        lambda: s.get('price_source') or '',
        }
        fn = mapping.get(key)
        return fn() if fn else 0

    def _renumber(self):
        use_zeros = settings.get('show_row_numbers_with_zeros', True)
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            if it:
                text = f"{i+1:02d}" if use_zeros else str(i+1)
                it.setText(text)
                if isinstance(it, _NumItem):
                    it._num = i + 1

    def refresh(self):
        self._apply_column_visibility()
        funds = db.get_funds()
        rows = []
        for s in funds:
            pos = db.get_fund_position(s['id'])
            if bool(s.get('is_archived')) != pos['is_archived']:
                db.set_fund_archived(s['id'], pos['is_archived'])
            rows.append((s, pos))
        if not self.show_archived:
            rows = [r for r in rows if not r[1]['is_archived']]

        total_portfolio = 0.0
        for _s in db.get_funds():
            _pos = db.get_fund_position(_s['id'])
            if _pos['qty'] > 0:
                total_portfolio += (_pos['avg_price'] or 0) * _pos['qty']

        if self._sort_key:
            rows.sort(
                key=lambda x: self._sort_value(x[0], x[1], self._sort_key),
                reverse=not self._sort_asc)

        self.table.setRowCount(len(rows))
        for row, (s, pos) in enumerate(rows):
            avg = pos['avg_price']; qty = pos['qty']
            cur = s.get('current_price')
            side = pos.get('side')

            self.table.setItem(row, 0, _num_cell(row + 1))
            ni = QTableWidgetItem(s['name'] or s['ticker'])
            ni.setData(Qt.ItemDataRole.UserRole, s['id'])
            self.table.setItem(row, 1, ni)
            self.table.setItem(row, 2, QTableWidgetItem(s['ticker']))

            if avg is not None and qty != 0:
                it = QTableWidgetItem(_fmt(avg))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 3, it)
            else:
                self.table.setItem(row, 3, _center_item('—'))

            if cur is not None:
                it = QTableWidgetItem(_fmt(cur))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 4, it)
            else:
                self.table.setItem(row, 4, _center_item('—'))

            sum_buy = (avg * qty) if (avg is not None and qty != 0) else None
            if sum_buy is not None:
                it = QTableWidgetItem(_fmt(sum_buy))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 5, it)
            else:
                self.table.setItem(row, 5, _center_item('—'))

            sum_cur = (cur * qty) if (cur is not None and qty != 0) else None
            if sum_cur is not None:
                it = QTableWidgetItem(_fmt(sum_cur))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, 7, it)
            else:
                self.table.setItem(row, 7, _center_item('—'))

            if sum_buy is not None and sum_cur is not None and sum_buy != 0:
                dr = sum_buy - sum_cur if side == 'short' else sum_cur - sum_buy
                dp = dr / sum_buy * 100
                it1, it2 = _make_delta(dr, dp)
            else:
                it1, it2 = _make_delta(None, None)
            self.table.setItem(row, 8, it1)
            self.table.setItem(row, 9, it2)

            qi = QTableWidgetItem(str(qty))
            qi.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 10, qi)

            disp = pos['total_result']
            ri = QTableWidgetItem(_fmt_signed(disp))
            ri.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if disp > 0:
                ri.setForeground(QColor(COLOR_POS)); ri.setBackground(QColor(BG_POS))
            elif disp < 0:
                ri.setForeground(QColor(COLOR_NEG)); ri.setBackground(QColor(BG_NEG))
            else:
                ri.setForeground(QColor(COLOR_MUTED))
            f = ri.font(); f.setBold(True); ri.setFont(f)
            self.table.setItem(row, 11, ri)

            src = s.get('price_source') or ''
            si = QTableWidgetItem(src)
            si.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if src == 'MANUAL': si.setForeground(QColor('#F59E0B'))
            elif src == 'MOEX': si.setForeground(QColor('#2563EB'))
            self.table.setItem(row, 12, si)

            if pos['is_archived']:
                for c in range(len(self.COLUMNS)):
                    it = self.table.item(row, c)
                    if it:
                        it.setForeground(QColor(TXT_ARCHIVE))
                        it.setBackground(QColor(BG_ARCHIVE))
                        f = it.font(); f.setItalic(True); it.setFont(f)

        # ── Статистика ──
        arch_by_acc = {}; port_by_acc = {}; trade_total = 0.0
        for s in db.get_funds():
            pos = db.get_fund_position(s['id'])
            for acc in pos.get('accounts', []):
                name = acc['account_name']; qty = acc['qty']
                if qty == 0: arch_by_acc[name] = arch_by_acc.get(name, 0) + 1
                else: port_by_acc[name] = port_by_acc.get(name, 0) + 1
                trade_total += acc['total_result']

        def _fmt_accs(d):
            if not d: return "—"
            items = sorted(d.items(), key=lambda x: -x[1])
            top = items[:3]; rest = items[3:]
            parts = [f"{name} — {cnt}" for name, cnt in top]
            if rest:
                rest_sum = sum(c for _, c in rest)
                parts.append(f"Прочие — {rest_sum}")
            return " / ".join(parts)

        c1 = COLOR_POS if trade_total >= 0 else COLOR_NEG
        info_size = settings.get('font_info_size', 11)
        vstyle = f"font-size: {info_size}px; font-weight: 600;"

        self.lbl_arch_val.setText(_fmt_accs(arch_by_acc))
        self.lbl_port_val.setText(_fmt_accs(port_by_acc))
        self.lbl_trade_val.setText(_fmt_signed(trade_total) + " ₽")
        self.lbl_trade_val.setStyleSheet(f"color: {c1}; {vstyle}")

        _auto_size_columns(self.table)
        _center_all_cells(self.table, skip_columns=[1])
        _restore_column_widths(self.table)

    # ── Кнопки верхней панели ──
    def add_fund(self):
        from ui.dialogs import AddFundDialog
        if AddFundDialog(parent=self).exec():
            self.refresh()

    def edit_fund(self):
        if not self.current_fund_id: return
        s = db.get_fund(self.current_fund_id)
        if not s: return
        from ui.dialogs import AddFundDialog
        if AddFundDialog(fund=s, parent=self).exec():
            self.refresh(); self.on_select()

    def delete_fund(self):
        if not self.current_fund_id: return
        s = db.get_fund(self.current_fund_id)
        name = s['name'] if s else '?'
        if QMessageBox.question(
            self, "Удалить",
            f"Удалить фонд «{name}» и все его операции?\n"
            f"Это действие нельзя отменить."
        ) == QMessageBox.StandardButton.Yes:
            db.delete_fund(self.current_fund_id)
            self.current_fund_id = None
            self.detail_title.setText("ВЫБЕРИТЕ ФОНД")
            self.detail_subtitle.setText("")
            self.history_table.setRowCount(0)
            self.btn_edit_fund.setEnabled(False)
            self.btn_del_fund.setEnabled(False)
            self.btn_add_op.setEnabled(False)
            self.btn_edit_op.setEnabled(False)
            self.btn_del_op.setEnabled(False)
            self.refresh()

    def refresh_prices(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_funds()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e)); return
        self.refresh()
        msg = f"Обновлено: {r['updated']}"
        if r['failed']:
            msg += f"\n\nНе найдено ({len(r['failed'])}):\n{', '.join(r['failed'][:15])}"
        QMessageBox.information(self, "Цены обновлены", msg)
        
    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(
                self.table, self, "Фонды",
                ops_table=self.history_table):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")        

    # ── Операции ──
    def _on_op_selected(self):
        op_id = self._get_selected_op_id()
        self.btn_edit_op.setEnabled(op_id is not None)
        self.btn_del_op.setEnabled(op_id is not None)

    def _get_selected_op_id(self):
        items = self.history_table.selectedItems()
        if not items: return None
        row = items[0].row()
        it = self.history_table.item(row, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def add_operation(self):
        if not self.current_fund_id: return
        from ui.dialogs import AddFundOperationDialog
        if AddFundOperationDialog(self.current_fund_id, parent=self).exec():
            self.on_select(); self.refresh()

    def edit_operation(self):
        op_id = self._get_selected_op_id()
        if not op_id: return
        op = db.get_fund_operation(op_id)
        if not op: return
        from ui.dialogs import AddFundOperationDialog
        if AddFundOperationDialog(self.current_fund_id, operation=op, parent=self).exec():
            self.on_select(); self.refresh()

    def delete_operation(self):
        op_id = self._get_selected_op_id()
        if not op_id: return
        if QMessageBox.question(self, "Удалить", "Удалить эту операцию?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_fund_operation(op_id)
            self.on_select(); self.refresh()

    def on_select(self):
        items = self.table.selectedItems()
        if not items: return
        row = items[0].row()
        sid = self.table.item(row, 1).data(Qt.ItemDataRole.UserRole)
        self.current_fund_id = sid
        s = db.get_fund(sid)
        if not s: return

        pos = db.get_fund_position(sid)
        total = pos['total_result']
        status = 'Закрыт' if pos['is_archived'] else 'Активен'
        side = pos.get('side')
        side_str = ''
        if side == 'long': side_str = '  📈 ЛОНГ'
        elif side == 'short': side_str = '  📉 ШОРТ'

        self.detail_title.setText((s['name'] or s['ticker']).upper())
        c = COLOR_POS if total >= 0 else COLOR_NEG
        self.detail_subtitle.setText(
            f"<b>Статус:</b> {status}{side_str}<br>"
            f"<b>Остаток:</b> {pos['qty']} шт.<br>"
            f"<b>Результат торговли:</b> "
            f"<span style='color:{c}'>{_fmt_signed(total)} ₽</span>")

        self._build_history_table(pos.get('accounts', []))

        self.btn_edit_fund.setEnabled(True)
        self.btn_del_fund.setEnabled(True)
        self.btn_add_op.setEnabled(True)

        self.history_table.clearSelection()
        for r in range(self.history_table.rowCount()):
            it = self.history_table.item(r, 0)
            if it and it.data(Qt.ItemDataRole.UserRole) is not None:
                self.history_table.selectRow(r)
                break
        self._on_op_selected()

        _auto_size_columns(self.history_table)
        _center_all_cells(self.history_table)
        _restore_column_widths(self.history_table)

    def _build_history_table(self, accounts):
        """История блоков по счетам — копия из StocksPage."""
        rows = []

        def _acc_last_date(a):
            if not a.get('blocks'):
                return ''
            last = a['blocks'][-1]
            return last.get('end_date') or last.get('start_date') or ''

        # Свежие счета сверху
        accounts_sorted = sorted(accounts, key=_acc_last_date, reverse=True)
        for acc in accounts_sorted:
            rows.append(('account_header', acc))
            # Свежие блоки сверху, внутри блока — хронология
            for blk in reversed(acc['blocks']):
                close_indices = []
                for idx, op in enumerate(blk['operations']):
                    is_close = (
                        (blk['side'] == 'long' and op['quantity'] < 0) or
                        (blk['side'] == 'short' and op['quantity'] > 0))
                    if is_close:
                        close_indices.append(idx)
                irs = blk['interim_results']
                single_close = (len(close_indices) == 1 and len(irs) == 1)
                ir_by_op_idx = {}
                for k, close_idx in enumerate(close_indices):
                    if k < len(irs):
                        ir_by_op_idx[close_idx] = irs[k]
                block_invested = 0.0
                for op in blk['operations']:
                    if op['quantity'] > 0:
                        block_invested += op['price'] * op['quantity']
                rows.append(('header', blk, acc))
                for idx, op in enumerate(blk['operations']):
                    rows.append(('op', op))
                    if idx in ir_by_op_idx and not single_close:
                        rows.append(('interim', ir_by_op_idx[idx]))
                if blk.get('result') is not None:
                    if single_close and irs:
                        rows.append(('total_single', blk, irs[0], block_invested))
                    else:
                        rows.append(('total', blk, block_invested))
                elif blk['interim_results']:
                    inter_sum = sum(ir['result'] for ir in blk['interim_results'])
                    rows.append(('subtotal', blk, inter_sum, block_invested))

        self.history_table.setRowCount(len(rows))
        self.history_table.clearSpans()

        for i, item in enumerate(rows):
            kind = item[0]
            if kind == 'account_header':
                acc = item[1]
                color = acc.get('color') or '#F1F5F9'
                text_color = _darken(color, 0.55)
                total_str = _fmt_signed(acc['total_result'])
                text = (f"━━━ Счёт: {acc['account_name']}  ·  "
                        f"Остаток: {acc['qty']} шт.  ·  "
                        f"Результат: {total_str} ₽ ━━━")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setBackground(QColor(color))
                it.setForeground(QColor(text_color))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)
            elif kind == 'header':
                blk, acc = item[1], item[2]
                d1 = _fmt_date(blk['start_date'])
                d2 = _fmt_date(blk['end_date']) if blk['end_date'] else '—'
                status = '🔒 Закрыт' if not blk['is_active'] else '🟢 Активен'
                side_icon = '📉 ШОРТ' if blk['side'] == 'short' else '📈 ЛОНГ'
                text = f"{side_icon}  ·  Блок от {d1} → {d2}  ·  {status}"
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                color = acc.get('color') or '#F1F5F9'
                it.setBackground(QColor(color))
                it.setForeground(QColor(_darken(color, 0.5)))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)
            elif kind == 'op':
                op = item[1]
                q = op['quantity']
                sign = '+' if q > 0 else ''
                date_item = QTableWidgetItem(_fmt_date(op['operation_date']))
                date_item.setData(Qt.ItemDataRole.UserRole, op['id'])
                self.history_table.setItem(i, 0, date_item)
                self.history_table.setItem(i, 1,
                    QTableWidgetItem('Покупка' if q > 0 else 'Продажа'))
                self.history_table.setItem(i, 2, QTableWidgetItem(_fmt(op['price'])))
                self.history_table.setItem(i, 3, _center_item(f"{sign}{q}"))
                self.history_table.setItem(i, 4, QTableWidgetItem(_fmt(op['total_amount'])))
            elif kind == 'interim':
                ir = item[1]
                invested_part = (ir.get('avg_price') or 0) * ir['qty']
                pct = (ir['result'] / invested_part * 100) if invested_part else 0
                text = (f"Промежуточный результат: "
                        f"{_fmt_signed(ir['result'])} ₽  ({pct:+.2f}%)  "
                        f"[{ir['qty']} шт. @ {_fmt(ir['price'])}]")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if ir['result'] > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                elif ir['result'] < 0:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                else:
                    it.setForeground(QColor(COLOR_MUTED))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)
            elif kind == 'total':
                blk, invested = item[1], item[2]
                pct = (blk['result'] / invested * 100) if invested else 0
                text = (f"ИТОГ БЛОКА от {_fmt_date(blk['start_date'])}: "
                        f"{_fmt_signed(blk['result'])} ₽  ({pct:+.2f}%)")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if blk['result'] > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                else:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)
            elif kind == 'total_single':
                blk, ir, invested = item[1], item[2], item[3]
                result = blk['result']
                pct = (result / invested * 100) if invested else 0
                qty_sold = ir['qty']; price_sold = ir['price']
                avg_buy = ir.get('avg_price') or 0
                side_word = 'Продано' if blk['side'] == 'long' else 'Куплено'
                text = (f"ИТОГ БЛОКА от {_fmt_date(blk['start_date'])}: "
                        f"{_fmt_signed(result)} ₽  ({pct:+.2f}%)  —  "
                        f"{side_word} {qty_sold} шт. по {_fmt(price_sold)} ₽, "
                        f"средняя закупка {_fmt(avg_buy)} ₽")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if result > 0:
                    it.setForeground(QColor(COLOR_POS)); it.setBackground(QColor(BG_POS))
                else:
                    it.setForeground(QColor(COLOR_NEG)); it.setBackground(QColor(BG_NEG))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)
            elif kind == 'subtotal':
                blk, subtotal, invested = item[1], item[2], item[3]
                pct = (subtotal / invested * 100) if invested else 0
                text = (f"Текущий блок от {_fmt_date(blk['start_date'])} "
                        f"(не закрыт): {_fmt_signed(subtotal)} ₽  ({pct:+.2f}%)")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if subtotal > 0: it.setForeground(QColor(COLOR_POS))
                elif subtotal < 0: it.setForeground(QColor(COLOR_NEG))
                f = it.font(); f.setItalic(True); it.setFont(f)
                self.history_table.setItem(i, 0, it)
                self.history_table.setSpan(i, 0, 1, 5)


# ══════════════════════════════════════════════════════════
#   ОПЦИОНЫ
# ══════════════════════════════════════════════════════════
class OptionsPage(QWidget):
    COLUMNS = [
        ("№",              45,  'num'),
        ("Базовый актив", 220,  'base_asset'),
        ("Тип",            80,  'option_type'),
        ("Вид",           100,  'direction'),
        ("Остаток",        80,  'qty'),
        ("Результат",     130,  'result'),
        ("Статус",         90,  'status'),
    ]

    def __init__(self):
        super().__init__()
        self.current_id = None
        self.current_op_id = None
        self.counter_label = QLabel("")
        self.counter_label.setTextFormat(Qt.TextFormat.RichText)
        self.counter_label.setStyleSheet(
            f"font-size: {settings.get('font_info_size', 11)}px;"
            f" color: #475569; background: transparent; border: none;")
        self._sort_key = None
        self._sort_asc = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        t = QLabel("ОПЦИОНЫ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        self.btn_add = QPushButton("+ Добавить опцион"); self.btn_add.setObjectName("Primary")
        self.btn_add.clicked.connect(self.add_option); bar.addWidget(self.btn_add)
        self.btn_edit = QPushButton("✎ Редактировать опцион")
        self.btn_edit.clicked.connect(self.edit_option); self.btn_edit.setEnabled(False)
        bar.addWidget(self.btn_edit)
        self.btn_del = QPushButton("🗑 Удалить опцион")
        self.btn_del.clicked.connect(self.delete_option); self.btn_del.setEnabled(False)
        bar.addWidget(self.btn_del)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        bar.addSpacing(16)
        self.chk_arch = QCheckBox("Показывать архивные")
        self.chk_arch.setChecked(settings.get('options_show_archived', False))
        self.chk_arch.stateChanged.connect(self._on_arch_changed)
        bar.addWidget(self.chk_arch)
        bar.addStretch()

        layout.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget()
        _setup_table(self.table, [(c[0], c[1]) for c in self.COLUMNS],
                     table_key='options_main')
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self.table.itemSelectionChanged.connect(self._on_option_selected)
        splitter.addWidget(self.table)

        right = QWidget()
        rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
        self.detail_title = QLabel("ВЫБЕРИТЕ ОПЦИОН"); self.detail_title.setObjectName("PageTitle")
        rl.addWidget(self.detail_title)
        self.detail_subtitle = QLabel("")
        self.detail_subtitle.setStyleSheet(
            f"color: #64748B; font-size: {settings.get('font_info_size')}px;")
        self.detail_subtitle.setWordWrap(True)
        rl.addWidget(self.detail_subtitle)

        ops_bar = QHBoxLayout()
        self.btn_add_op = QPushButton("+ Добавить операцию")
        self.btn_add_op.clicked.connect(self.add_operation); self.btn_add_op.setEnabled(False)
        ops_bar.addWidget(self.btn_add_op)
        self.btn_edit_op = QPushButton("✎ Редактировать")
        self.btn_edit_op.clicked.connect(self.edit_operation); self.btn_edit_op.setEnabled(False)
        ops_bar.addWidget(self.btn_edit_op)
        self.btn_del_op = QPushButton("🗑 Удалить")
        self.btn_del_op.clicked.connect(self.delete_operation); self.btn_del_op.setEnabled(False)
        ops_bar.addWidget(self.btn_del_op)
        ops_bar.addStretch()
        rl.addLayout(ops_bar)

        self.ops_table = QTableWidget()
        self.ops_table.setColumnCount(5)
        self.ops_table.setHorizontalHeaderLabels(
            ["Дата", "Цена", "Кол-во", "Комиссия", "Сумма"])
        self.ops_table.horizontalHeader().setStretchLastSection(True)
        self.ops_table.verticalHeader().setVisible(False)
        self.ops_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ops_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ops_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ops_table.itemSelectionChanged.connect(self._on_op_selected)
        rl.addWidget(self.ops_table, 1)
        
        self.ops_table.setObjectName('options_ops')
        _bind_column_width_save(self.ops_table, 'options_ops')        

        splitter.addWidget(right); splitter.setSizes([850, 650])
        layout.addWidget(splitter, 1)
        self.refresh()

    def _on_header_clicked(self, index):
        if index == 0:
            return
        key = self.COLUMNS[index][2]
        if self._sort_key == key:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_key = key
            self._sort_asc = True
        self.refresh()
        
    def _update_sort_indicator(self):
        headers = []
        for col in self.COLUMNS:
            name = col[0]
            key = col[2]
            if self._sort_key == key:
                arrow = " ▲" if self._sort_asc else " ▼"
                name = name + arrow
            headers.append(name)
        self.table.setHorizontalHeaderLabels(headers)        
        
    def _on_arch_changed(self):
        settings.set('options_show_archived', self.chk_arch.isChecked())
        self.refresh() 

    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(
                self.table, self, "Опционы",
                ops_table=self.ops_table):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")        

    def _sort_value(self, o, pos, key):
        mapping = {
            'base_asset':  lambda: (o.get('base_asset') or '').lower(),
            'option_type': lambda: o.get('option_type') or '',
            'direction':   lambda: o.get('direction') or '',
            'qty':         lambda: pos['qty'],
            'result':      lambda: pos['total_result'],
            'status':      lambda: 1 if pos['is_archived'] else 0,
        }
        fn = mapping.get(key)
        return fn() if fn else 0

    def _renumber(self):
        use_zeros = settings.get('show_row_numbers_with_zeros', True)
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            if it:
                text = f"{i+1:02d}" if use_zeros else str(i+1)
                it.setText(text)
                if isinstance(it, _NumItem):
                    it._num = i + 1

    def refresh(self):
        opts = db.get_options()
        rows = []
        for o in opts:
            pos = db.get_option_position(o['id'])
            arch = pos['is_archived']
            if bool(o.get('is_archived')) != arch:
                db.set_option_archived(o['id'], arch)
            rows.append((o, pos))
        if not self.chk_arch.isChecked():
            rows = [r for r in rows if not r[1]['is_archived']]

        if self._sort_key:
            rows.sort(
                key=lambda x: self._sort_value(x[0], x[1], self._sort_key),
                reverse=not self._sort_asc)

        self.table.setRowCount(len(rows))
        for row, (o, pos) in enumerate(rows):
            self.table.setItem(row, 0, _num_cell(row + 1))
            ni = QTableWidgetItem(o['base_asset'] or '')
            ni.setData(Qt.ItemDataRole.UserRole, o['id'])
            self.table.setItem(row, 1, ni)
            self.table.setItem(row, 2, _center_item(o['option_type']))
            self.table.setItem(row, 3, _center_item(o.get('direction', 'Покупка')))
            self.table.setItem(row, 4, _center_item(str(pos['qty'])))

            res = pos['total_result']
            ri = QTableWidgetItem(_fmt_signed(res))
            ri.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if res > 0:
                ri.setForeground(QColor(COLOR_POS)); ri.setBackground(QColor(BG_POS))
            elif res < 0:
                ri.setForeground(QColor(COLOR_NEG)); ri.setBackground(QColor(BG_NEG))
            f = ri.font(); f.setBold(True); ri.setFont(f)
            self.table.setItem(row, 5, ri)

            self.table.setItem(row, 6, _center_item(
                'Закрыт' if pos['is_archived'] else 'Активен'))

            if pos['is_archived']:
                for c in range(len(self.COLUMNS)):
                    it = self.table.item(row, c)
                    if it:
                        it.setForeground(QColor(TXT_ARCHIVE))
                        it.setBackground(QColor(BG_ARCHIVE))

        # ── Считаем статистику ──
        arch = 0
        port = 0
        trade_total = 0.0
        for o in db.get_options():
            pos = db.get_option_position(o['id'])
            if pos['is_archived']:
                arch += 1
            else:
                port += 1
            trade_total += pos['total_result']

        c = COLOR_POS if trade_total >= 0 else COLOR_NEG
        self.counter_label.setText(
            f"<b>В архиве:</b> {arch}  |  "
            f"<b>В портфеле:</b> {port}  |  "
            f"<b>Общий фин. результат:</b> "
            f"<span style='color:{c}'>{_fmt_signed(trade_total)} ₽</span>"
        )

        idx = next((i for i, col in enumerate(self.COLUMNS)
                    if col[2] == self._sort_key), -1)
        if idx >= 0:
            self.table.horizontalHeader().setSortIndicator(
                idx, Qt.SortOrder.AscendingOrder if self._sort_asc
                else Qt.SortOrder.DescendingOrder)
        self._renumber()
        _auto_size_columns(self.table)
        _center_all_cells(self.table, skip_columns=[1])   # 1 = Базовый актив

    def _clear_right_panel(self):
        self.current_id = None; self.current_op_id = None
        self.detail_title.setText("ВЫБЕРИТЕ ОПЦИОН")
        self.detail_subtitle.setText("")
        self.ops_table.setRowCount(0)
        self.btn_edit.setEnabled(False); self.btn_del.setEnabled(False)
        self.btn_add_op.setEnabled(False); self.btn_edit_op.setEnabled(False)
        self.btn_del_op.setEnabled(False)

    def _on_option_selected(self):
        items = self.table.selectedItems()
        if not items:
            self._clear_right_panel(); return
        row = items[0].row()
        oid = self.table.item(row, 1).data(Qt.ItemDataRole.UserRole)
        self.current_id = oid; self.current_op_id = None
        o = db.get_option(oid)
        if not o: return
        self.btn_edit.setEnabled(True); self.btn_del.setEnabled(True)
        self.btn_add_op.setEnabled(True)
        self.btn_edit_op.setEnabled(False); self.btn_del_op.setEnabled(False)
        pos = db.get_option_position(oid)
        c = COLOR_POS if pos['total_result'] >= 0 else COLOR_NEG
        self.detail_title.setText(f"{o['base_asset']} {o['option_type']}".upper())
        self.detail_subtitle.setText(
            f"<b>Базовый актив:</b> {o['base_asset']}<br>"
            f"<b>Тип:</b> {o['option_type']}<br>"
            f"<b>Вид:</b> {o.get('direction', 'Покупка')}<br>"
            f"<b>Остаток:</b> {pos['qty']}<br>"
            f"<b>Результат:</b> "
            f"<span style='color:{c}'>{_fmt_signed(pos['total_result'])} ₽</span>")
        self._reload_ops(oid)

    def _reload_ops(self, oid):
        """Загружает операции по опциону, разделённые по счетам."""
        ops = db.get_option_operations(oid)
        accounts_map = {a['id']: a for a in db.get_accounts()}

        from collections import defaultdict as _dd
        by_acc = _dd(list)
        for op in ops:
            by_acc[op.get('account_id')].append(op)

        rows = []
        for acc_id in sorted(by_acc.keys(), key=lambda x: x or 0):
            acc_ops = sorted(by_acc[acc_id], key=lambda o: o['operation_date'])
            info = accounts_map.get(acc_id, {})
            acc_name = info.get('name') or f"Счёт #{acc_id}"
            acc_color = info.get('color') or '#F1F5F9'

            rows.append(('account_header', acc_id, acc_name, acc_color))
            for op in acc_ops:
                rows.append(('op', op))

        self.ops_table.setRowCount(len(rows))
        self.ops_table.clearSpans()

        N_COLS = 5

        for i, item in enumerate(rows):
            kind = item[0]

            if kind == 'account_header':
                _, acc_id, acc_name, acc_color = item
                pos_by_acc = None
                try:
                    p = db.get_option_position(self.current_id)
                    for a in p.get('accounts', []):
                        if a['account_id'] == acc_id:
                            pos_by_acc = a
                            break
                except Exception:
                    pass

                if pos_by_acc:
                    qty_str = f"Остаток: {pos_by_acc['qty']}"
                    res_str = f"Результат: {_fmt_signed(pos_by_acc['total_result'])} ₽"
                else:
                    qty_str = ""
                    res_str = ""

                text = f"━━━ Счёт: {acc_name}"
                if qty_str:
                    text += f"  ·  {qty_str}"
                if res_str:
                    text += f"  ·  {res_str}"
                text += " ━━━"

                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setBackground(QColor(acc_color))
                it.setForeground(QColor(_darken(acc_color, 0.55)))
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)

            elif kind == 'op':
                op = item[1]
                date_item = QTableWidgetItem(_fmt_date(op['operation_date']))
                date_item.setData(Qt.ItemDataRole.UserRole, op['id'])
                self.ops_table.setItem(i, 0, date_item)
                self.ops_table.setItem(i, 1, QTableWidgetItem(_fmt(op['price'], 4)))
                self.ops_table.setItem(i, 2, _center_item(op['quantity']))
                self.ops_table.setItem(i, 3, QTableWidgetItem(_fmt(op['commission'])))
                self.ops_table.setItem(i, 4, QTableWidgetItem(_fmt(op['total_amount'])))

        self.ops_table.clearSelection()
        if self.ops_table.rowCount() > 0:
            for r in range(self.ops_table.rowCount()):
                it = self.ops_table.item(r, 0)
                if it and it.data(Qt.ItemDataRole.UserRole) is not None:
                    self.ops_table.selectRow(r)
                    break
        self._on_op_selected()
        _auto_size_columns(self.ops_table)
        _center_all_cells(self.ops_table)

    def _on_op_selected(self):
        items = self.ops_table.selectedItems()
        if items and self.current_id:
            row = items[0].row()
            op_id = self.ops_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            self.current_op_id = op_id
            self.btn_edit_op.setEnabled(True); self.btn_del_op.setEnabled(True)
        else:
            self.current_op_id = None
            self.btn_edit_op.setEnabled(False); self.btn_del_op.setEnabled(False)

    def add_option(self):
        from ui.dialogs import AddOptionDialog
        if AddOptionDialog(parent=self).exec(): self.refresh()

    def edit_option(self):
        if not self.current_id: return
        o = db.get_option(self.current_id)
        from ui.dialogs import AddOptionDialog
        if AddOptionDialog(option=o, parent=self).exec(): self.refresh()

    def delete_option(self):
        if not self.current_id: return
        if QMessageBox.question(self, "Удалить",
            "Удалить опцион и все его операции?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_option(self.current_id)
            self._clear_right_panel(); self.refresh()

    def add_operation(self):
        if not self.current_id: return
        from ui.dialogs import AddOptionOperationDialog
        if AddOptionOperationDialog(self.current_id, parent=self).exec():
            self._reload_ops(self.current_id); self.refresh()

    def edit_operation(self):
        if not self.current_op_id: return
        op = db.get_option_operation(self.current_op_id)
        if not op: return
        from ui.dialogs import AddOptionOperationDialog
        if AddOptionOperationDialog(self.current_id, operation=op, parent=self).exec():
            self._reload_ops(self.current_id); self.refresh()

    def delete_operation(self):
        if not self.current_op_id: return
        if QMessageBox.question(self, "Удалить", "Удалить эту операцию?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_option_operation(self.current_op_id)
            self.current_op_id = None
            self._reload_ops(self.current_id); self.refresh()


# ══════════════════════════════════════════════════════════
#   ФЬЮЧЕРСЫ
# ══════════════════════════════════════════════════════════
class FuturesPage(QWidget):
    COLUMNS = [
        ("№",              45,  'num'),
        ("Базовый актив", 220,  'base_asset'),
        ("Экспирация",    120,  'expiry'),
        ("Вид",           100,  'direction'),
        ("Остаток",        80,  'qty'),
        ("Результат",     130,  'result'),
        ("Статус",         90,  'status'),
    ]

    def __init__(self):
        super().__init__()
        self.current_id = None
        self.current_op_id = None
        self.counter_label = QLabel("")
        self.counter_label.setTextFormat(Qt.TextFormat.RichText)
        self.counter_label.setStyleSheet(
            f"font-size: {settings.get('font_info_size', 11)}px;"
            f" color: #475569; background: transparent; border: none;")
        self._sort_key = None
        self._sort_asc = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        t = QLabel("ФЬЮЧЕРСЫ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        self.btn_add = QPushButton("+ Добавить фьючерс"); self.btn_add.setObjectName("Primary")
        self.btn_add.clicked.connect(self.add_future); bar.addWidget(self.btn_add)
        self.btn_edit = QPushButton("✎ Редактировать фьючерс")
        self.btn_edit.clicked.connect(self.edit_future); self.btn_edit.setEnabled(False)
        bar.addWidget(self.btn_edit)
        self.btn_del = QPushButton("🗑 Удалить фьючерс")
        self.btn_del.clicked.connect(self.delete_future); self.btn_del.setEnabled(False)
        bar.addWidget(self.btn_del)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        bar.addSpacing(16)
        self.chk_arch = QCheckBox("Показывать архивные")
        self.chk_arch.setChecked(settings.get('futures_show_archived', False))
        self.chk_arch.stateChanged.connect(self._on_arch_changed)
        bar.addWidget(self.chk_arch)
        self.counter_label = QLabel("")
        self.counter_label.setStyleSheet(
            f"font-size: {settings.get('font_info_size', 11)}px;"
            f" color: #475569; padding: 0 8px;"
            f" background: transparent; border: none;")
        self.counter_label.setTextFormat(Qt.TextFormat.RichText)
        bar.addWidget(self.counter_label)
        bar.addStretch()
        self.counter_label = QLabel("")
        self.counter_label.setStyleSheet(
            f"font-size: {settings.get('font_info_size', 11)}px;"
            f" color: #475569; padding: 0 8px;")
        self.counter_label.setTextFormat(Qt.TextFormat.RichText)
        bar.addWidget(self.counter_label)
        layout.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget()
        _setup_table(self.table, [(c[0], c[1]) for c in self.COLUMNS],
                     table_key='futures_main')
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self.table.itemSelectionChanged.connect(self._on_future_selected)
        splitter.addWidget(self.table)

        right = QWidget()
        rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
        self.detail_title = QLabel("ВЫБЕРИТЕ ФЬЮЧЕРС"); self.detail_title.setObjectName("PageTitle")
        rl.addWidget(self.detail_title)
        self.detail_subtitle = QLabel("")
        self.detail_subtitle.setStyleSheet(
            f"color: #64748B; font-size: {settings.get('font_info_size')}px;")
        self.detail_subtitle.setWordWrap(True)
        rl.addWidget(self.detail_subtitle)

        ops_bar = QHBoxLayout()
        self.btn_add_op = QPushButton("+ Добавить операцию")
        self.btn_add_op.clicked.connect(self.add_operation); self.btn_add_op.setEnabled(False)
        ops_bar.addWidget(self.btn_add_op)
        self.btn_edit_op = QPushButton("✎ Редактировать")
        self.btn_edit_op.clicked.connect(self.edit_operation); self.btn_edit_op.setEnabled(False)
        ops_bar.addWidget(self.btn_edit_op)
        self.btn_del_op = QPushButton("🗑 Удалить")
        self.btn_del_op.clicked.connect(self.delete_operation); self.btn_del_op.setEnabled(False)
        ops_bar.addWidget(self.btn_del_op)
        ops_bar.addStretch()
        rl.addLayout(ops_bar)

        self.ops_table = QTableWidget()
        self.ops_table.setColumnCount(5)
        self.ops_table.setHorizontalHeaderLabels(
            ["Дата", "Цена", "Кол-во", "Комиссия", "Сумма"])
        self.ops_table.horizontalHeader().setStretchLastSection(True)
        self.ops_table.verticalHeader().setVisible(False)
        self.ops_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ops_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ops_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ops_table.itemSelectionChanged.connect(self._on_op_selected)
        rl.addWidget(self.ops_table, 1)
        
        self.ops_table.setObjectName('futures_ops')
        _bind_column_width_save(self.ops_table, 'futures_ops')        

        splitter.addWidget(right); splitter.setSizes([850, 650])
        layout.addWidget(splitter, 1)
        self.refresh()

    def _on_header_clicked(self, index):
        if index == 0:
            return
        key = self.COLUMNS[index][2]
        if self._sort_key == key:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_key = key
            self._sort_asc = True
        self.refresh()
        
    def _update_sort_indicator(self):
        headers = []
        for col in self.COLUMNS:
            name = col[0]
            key = col[2]
            if self._sort_key == key:
                arrow = " ▲" if self._sort_asc else " ▼"
                name = name + arrow
            headers.append(name)
        self.table.setHorizontalHeaderLabels(headers)        

    def _sort_value(self, f, pos, key):
        mapping = {
            'base_asset': lambda: (f.get('base_asset') or '').lower(),
            'expiry':     lambda: ('9999-12-31' if f.get('is_perpetual')
                                   else (f.get('expiry_date') or '9999-12-31')),
            'direction':  lambda: f.get('direction') or '',
            'qty':        lambda: pos['qty'],
            'result':     lambda: pos['total_result'],
            'status':     lambda: 1 if pos['is_archived'] else 0,
        }
        fn = mapping.get(key)
        return fn() if fn else 0

    def _renumber(self):
        use_zeros = settings.get('show_row_numbers_with_zeros', True)
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            if it:
                text = f"{i+1:02d}" if use_zeros else str(i+1)
                it.setText(text)
                if isinstance(it, _NumItem):
                    it._num = i + 1
                    
    def _on_arch_changed(self):
        settings.set('futures_show_archived', self.chk_arch.isChecked())
        self.refresh()                    

    def refresh(self):
        futs = db.get_futures()
        rows = []
        for f in futs:
            pos = db.get_future_position(f['id'])
            arch = pos['is_archived']
            if bool(f.get('is_archived')) != arch:
                db.set_future_archived(f['id'], arch)
            rows.append((f, pos))
        if not self.chk_arch.isChecked():
            rows = [r for r in rows if not r[1]['is_archived']]

        if self._sort_key:
            rows.sort(
                key=lambda x: self._sort_value(x[0], x[1], self._sort_key),
                reverse=not self._sort_asc)

        self.table.setRowCount(len(rows))
        for row, (f, pos) in enumerate(rows):
            self.table.setItem(row, 0, _num_cell(row + 1))
            ni = QTableWidgetItem(f['base_asset'] or '')
            ni.setData(Qt.ItemDataRole.UserRole, f['id'])
            self.table.setItem(row, 1, ni)

            if f.get('is_perpetual'):
                exp_text = 'Вечный'
            else:
                exp_text = _fmt_date(f.get('expiry_date'))
            self.table.setItem(row, 2, _center_item(exp_text))
            self.table.setItem(row, 3, _center_item(f.get('direction', 'Покупка')))
            self.table.setItem(row, 4, _center_item(str(pos['qty'])))

            res = pos['total_result']
            ri = QTableWidgetItem(_fmt_signed(res))
            ri.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if res > 0:
                ri.setForeground(QColor(COLOR_POS)); ri.setBackground(QColor(BG_POS))
            elif res < 0:
                ri.setForeground(QColor(COLOR_NEG)); ri.setBackground(QColor(BG_NEG))
            f2 = ri.font(); f2.setBold(True); ri.setFont(f2)
            self.table.setItem(row, 5, ri)

            self.table.setItem(row, 6, _center_item('Закрыт' if pos['is_archived'] else 'Активен'))

            if pos['is_archived']:
                for c in range(len(self.COLUMNS)):
                    it = self.table.item(row, c)
                    if it:
                        it.setForeground(QColor(TXT_ARCHIVE))
                        it.setBackground(QColor(BG_ARCHIVE))

        # ── Считаем статистику ──
        arch = 0
        port = 0
        trade_total = 0.0
        for f in db.get_futures():
            pos = db.get_future_position(f['id'])
            if pos['is_archived']:
                arch += 1
            else:
                port += 1
            trade_total += pos['total_result']

        c = COLOR_POS if trade_total >= 0 else COLOR_NEG
        self.counter_label.setText(
            f"<b>В архиве:</b> {arch}  |  "
            f"<b>В портфеле:</b> {port}  |  "
            f"<b>Общий фин. результат:</b> "
            f"<span style='color:{c}'>{_fmt_signed(trade_total)} ₽</span>"
        )

        idx = next((i for i, col in enumerate(self.COLUMNS)
                    if col[2] == self._sort_key), -1)
        if idx >= 0:
            self.table.horizontalHeader().setSortIndicator(
                idx, Qt.SortOrder.AscendingOrder if self._sort_asc
                else Qt.SortOrder.DescendingOrder)
        self.table.setSortingEnabled(True)
        _auto_size_columns(self.table)
        _center_all_cells(self.table, skip_columns=[3])
        _restore_column_widths(self.table)

    def _clear_right_panel(self):
        self.current_id = None; self.current_op_id = None
        self.detail_title.setText("ВЫБЕРИТЕ ФЬЮЧЕРС")
        self.detail_subtitle.setText("")
        self.ops_table.setRowCount(0)
        self.btn_edit.setEnabled(False); self.btn_del.setEnabled(False)
        self.btn_add_op.setEnabled(False); self.btn_edit_op.setEnabled(False)
        self.btn_del_op.setEnabled(False)

    def _on_future_selected(self):
        items = self.table.selectedItems()
        if not items:
            self._clear_right_panel(); return
        row = items[0].row()
        fid = self.table.item(row, 1).data(Qt.ItemDataRole.UserRole)
        self.current_id = fid; self.current_op_id = None
        f = db.get_future(fid)
        if not f: return
        self.btn_edit.setEnabled(True); self.btn_del.setEnabled(True)
        self.btn_add_op.setEnabled(True)
        self.btn_edit_op.setEnabled(False); self.btn_del_op.setEnabled(False)
        pos = db.get_future_position(fid)
        c = COLOR_POS if pos['total_result'] >= 0 else COLOR_NEG
        exp_text = ('Вечный' if f.get('is_perpetual')
                    else _fmt_date(f.get('expiry_date')) or '—')
        self.detail_title.setText((f['base_asset'] or '').upper())
        self.detail_subtitle.setText(
            f"<b>Базовый актив:</b> {f['base_asset']}<br>"
            f"<b>Экспирация:</b> {exp_text}<br>"
            f"<b>Вид:</b> {f.get('direction', 'Покупка')}<br>"
            f"<b>Остаток:</b> {pos['qty']}<br>"
            f"<b>Результат:</b> "
            f"<span style='color:{c}'>{_fmt_signed(pos['total_result'])} ₽</span>")
        self._reload_ops(fid)

    def _reload_ops(self, fid):
        """Загружает операции по фьючерсу, разделённые по счетам."""
        ops = db.get_future_operations(fid)
        accounts_map = {a['id']: a for a in db.get_accounts()}

        from collections import defaultdict as _dd
        by_acc = _dd(list)
        for op in ops:
            by_acc[op.get('account_id')].append(op)

        rows = []
        for acc_id in sorted(by_acc.keys(), key=lambda x: x or 0):
            acc_ops = sorted(by_acc[acc_id], key=lambda o: o['operation_date'])
            info = accounts_map.get(acc_id, {})
            acc_name = info.get('name') or f"Счёт #{acc_id}"
            acc_color = info.get('color') or '#F1F5F9'

            rows.append(('account_header', acc_id, acc_name, acc_color))
            for op in acc_ops:
                rows.append(('op', op))

        self.ops_table.setRowCount(len(rows))
        self.ops_table.clearSpans()

        N_COLS = 5

        for i, item in enumerate(rows):
            kind = item[0]

            if kind == 'account_header':
                _, acc_id, acc_name, acc_color = item
                pos_by_acc = None
                try:
                    p = db.get_future_position(self.current_id)
                    for a in p.get('accounts', []):
                        if a['account_id'] == acc_id:
                            pos_by_acc = a
                            break
                except Exception:
                    pass

                if pos_by_acc:
                    qty_str = f"Остаток: {pos_by_acc['qty']}"
                    res_str = f"Результат: {_fmt_signed(pos_by_acc['total_result'])} ₽"
                else:
                    qty_str = ""
                    res_str = ""

                text = f"━━━ Счёт: {acc_name}"
                if qty_str:
                    text += f"  ·  {qty_str}"
                if res_str:
                    text += f"  ·  {res_str}"
                text += " ━━━"

                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setBackground(QColor(acc_color))
                it.setForeground(QColor(_darken(acc_color, 0.55)))
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                self.ops_table.setItem(i, 0, it)
                self.ops_table.setSpan(i, 0, 1, N_COLS)

            elif kind == 'op':
                op = item[1]
                date_item = QTableWidgetItem(_fmt_date(op['operation_date']))
                date_item.setData(Qt.ItemDataRole.UserRole, op['id'])
                self.ops_table.setItem(i, 0, date_item)
                self.ops_table.setItem(i, 1, QTableWidgetItem(_fmt(op['price'], 4)))
                self.ops_table.setItem(i, 2, _center_item(op['quantity']))
                self.ops_table.setItem(i, 3, QTableWidgetItem(_fmt(op['commission'])))
                self.ops_table.setItem(i, 4, QTableWidgetItem(_fmt(op['total_amount'])))

        self.ops_table.clearSelection()
        for r in range(self.ops_table.rowCount()):
            it = self.ops_table.item(r, 0)
            if it and it.data(Qt.ItemDataRole.UserRole) is not None:
                self.ops_table.selectRow(r)
                break
        self._on_op_selected()
        _auto_size_columns(self.ops_table)
        _center_all_cells(self.ops_table)

    def _on_op_selected(self):
        items = self.ops_table.selectedItems()
        if items and self.current_id:
            row = items[0].row()
            op_id = self.ops_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            self.current_op_id = op_id
            self.btn_edit_op.setEnabled(True); self.btn_del_op.setEnabled(True)
        else:
            self.current_op_id = None
            self.btn_edit_op.setEnabled(False); self.btn_del_op.setEnabled(False)

    def add_future(self):
        from ui.dialogs import AddFutureDialog
        if AddFutureDialog(parent=self).exec(): self.refresh()

    def edit_future(self):
        if not self.current_id: return
        f = db.get_future(self.current_id)
        from ui.dialogs import AddFutureDialog
        if AddFutureDialog(future=f, parent=self).exec(): self.refresh()

    def delete_future(self):
        if not self.current_id: return
        if QMessageBox.question(self, "Удалить",
            "Удалить фьючерс и все его операции?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_future(self.current_id)
            self._clear_right_panel(); self.refresh()
            
    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(
                self.table, self, "Фьючерсы",
                ops_table=self.ops_table):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")            

    def add_operation(self):
        if not self.current_id: return
        from ui.dialogs import AddFutureOperationDialog
        if AddFutureOperationDialog(self.current_id, parent=self).exec():
            self._reload_ops(self.current_id); self.refresh()

    def edit_operation(self):
        if not self.current_op_id: return
        op = db.get_future_operation(self.current_op_id)
        if not op: return
        from ui.dialogs import AddFutureOperationDialog
        if AddFutureOperationDialog(self.current_id, operation=op, parent=self).exec():
            self._reload_ops(self.current_id); self.refresh()

    def delete_operation(self):
        if not self.current_op_id: return
        if QMessageBox.question(self, "Удалить", "Удалить эту операцию?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_future_operation(self.current_op_id)
            self.current_op_id = None
            self._reload_ops(self.current_id); self.refresh()


# ══════════════════════════════════════════════════════════
#   МЕСЯЧНАЯ ДОХОДНОСТЬ
# ══════════════════════════════════════════════════════════
class MonthlyIncomePage(QWidget):
    COLUMNS = [
        ("№", 45), ("Дата", 110), ("Тип выплаты", 110),
        ("Эмитент", 300), ("Без налога", 120), ("С налогом", 120),
    ]

    def __init__(self):
        super().__init__()
        self.current_payment_id = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        t = QLabel("МЕСЯЧНАЯ ДОХОДНОСТЬ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addSpacing(12)
        bar.addWidget(QLabel("Период:"))
        self.period_combo = QComboBox()
        self.period_combo.addItems(["Все", "Год", "Месяц", "Произвольный"])
        self.period_combo.currentTextChanged.connect(self._on_period_change)
        bar.addWidget(self.period_combo)

        self.year_combo = QComboBox()
        for y in range(2020, 2035):
            self.year_combo.addItem(str(y))
        self.year_combo.setCurrentText("2026")
        self.year_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.year_combo)

        self.month_combo = QComboBox()
        self.month_combo.addItems([
            "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
            "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"])
        from datetime import date as _d
        self.month_combo.setCurrentIndex(_d.today().month - 1)
        self.month_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.month_combo)

        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("dd.MM.yyyy")
        self.date_from.setDate(QDate.currentDate().addMonths(-6))
        self.date_from.dateChanged.connect(self.refresh)
        bar.addWidget(self.date_from)

        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("dd.MM.yyyy")
        self.date_to.setDate(QDate.currentDate())
        self.date_to.dateChanged.connect(self.refresh)
        bar.addWidget(self.date_to)
        
        bar.addSpacing(16)  # небольшой отступ от периода

        self.btn_add = QPushButton("+ Добавить выплату")
        self.btn_add.setObjectName("Primary")
        self.btn_add.clicked.connect(self.add_payment)
        bar.addWidget(self.btn_add)
        self.btn_edit = QPushButton("✎ Редактировать")
        self.btn_edit.clicked.connect(self.edit_payment); self.btn_edit.setEnabled(False)
        bar.addWidget(self.btn_edit)
        self.btn_delete = QPushButton("🗑 Удалить")
        self.btn_delete.clicked.connect(self.delete_payment); self.btn_delete.setEnabled(False)
        bar.addWidget(self.btn_delete)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        self.chk_monthly = QCheckBox("Делать ежемесячный итог")
        self.chk_monthly.setChecked(True)
        self.chk_monthly.stateChanged.connect(self.refresh)
        bar.addWidget(self.chk_monthly)

        bar.addStretch()

        layout.addLayout(bar)

        t = _t()
        self.summary = QLabel("")
        self.summary.setStyleSheet(
            f"font-size: 13px; font-weight: 600; color: {t['text']};"
            f" background: {t['card']}; border-radius: 8px; padding: 10px 16px;"
            f" border: 1px solid {t['border']};")
        layout.addWidget(self.summary)

        self.table = QTableWidget()
        _setup_table(self.table, [(c[0], c[1]) for c in self.COLUMNS],
                     table_key='monthly_main')
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        layout.addWidget(self.table, 1)

        self._toggle_period_widgets()
        self.refresh()

    def _toggle_period_widgets(self):
        period = self.period_combo.currentText()
        self.year_combo.setVisible(period in ("Год", "Месяц"))
        self.month_combo.setVisible(period == "Месяц")
        self.date_from.setVisible(period == "Произвольный")
        self.date_to.setVisible(period == "Произвольный")
        self.chk_monthly.setVisible(period in ("Все", "Год"))

    def _on_period_change(self):
        self._toggle_period_widgets()
        self.refresh()

    def _filter_payments(self, payments):
        period = self.period_combo.currentText()
        if period == "Все": return payments
        from datetime import date as _d
        if period == "Произвольный":
            df = self.date_from.date().toString("yyyy-MM-dd")
            dt = self.date_to.date().toString("yyyy-MM-dd")
            return [p for p in payments if df <= p['payment_date'][:10] <= dt]
        year = int(self.year_combo.currentText())
        if period == "Год":
            return [p for p in payments if p['payment_date'][:4] == str(year)]
        if period == "Месяц":
            month = self.month_combo.currentIndex() + 1
            prefix = f"{year}-{month:02d}"
            return [p for p in payments if p['payment_date'][:7] == prefix]
        return payments

    def refresh(self):
        from collections import defaultdict
        payments = db.get_all_payments()
        payments = self._filter_payments(payments)
        payments.sort(key=lambda p: p['payment_date'])

        period = self.period_combo.currentText()
        monthly = self.chk_monthly.isChecked() and period in ("Все", "Год")
        rows = []
        if monthly:
            by_month = defaultdict(list)
            for p in payments:
                by_month[p['payment_date'][:7]].append(p)
            for month in sorted(by_month.keys()):
                rows.append(('header', month))
                for p in by_month[month]: rows.append(('payment', p))
                total = sum(x['amount'] for x in by_month[month])
                after = sum(x['amount_after_tax'] for x in by_month[month])
                rows.append(('total', month, total, after))
        else:
            by_year = defaultdict(list)
            for p in payments:
                by_year[p['payment_date'][:4]].append(p)
            for year in sorted(by_year.keys()):
                rows.append(('header', year))
                for p in by_year[year]: rows.append(('payment', p))
                total = sum(x['amount'] for x in by_year[year])
                after = sum(x['amount_after_tax'] for x in by_year[year])
                rows.append(('total', year, total, after))

        grand_before = sum(p['amount'] for p in payments)
        grand_after = sum(p['amount_after_tax'] for p in payments)
        self.summary.setText(
            f"Всего без НДФЛ: <b>{_fmt(grand_before)} ₽</b>  ·  "
            f"После налога: <b style='color:{COLOR_POS}'>"
            f"{_fmt(grand_after)} ₽</b>  ·  "
            f"Выплат: <b>{len(payments)}</b>")

        self.table.setSortingEnabled(False)
        self.table.clearSpans()
        self.table.setRowCount(len(rows))
        self.current_payment_id = None
        self.btn_edit.setEnabled(False); self.btn_delete.setEnabled(False)
        counter = 0
        month_names = ['', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
                       'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']

        for i, row in enumerate(rows):
            kind = row[0]
            if kind == 'header':
                label = row[1]
                if monthly:
                    y, m = label.split('-')
                    text = f"▸ {month_names[int(m)]} {y}"
                else:
                    text = f"▸ Год {label}"
                t = _t()
                it = QTableWidgetItem(text)
                it.setBackground(QColor(t['header_bg']))
                it.setForeground(QColor(t['text']))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.table.setItem(i, 0, it)
                self.table.setSpan(i, 0, 1, len(self.COLUMNS))
            elif kind == 'payment':
                counter += 1
                p = row[1]
                is_iis = (p.get('account') == 'ИИС')
                self.table.setItem(i, 0, _num_cell(counter))
                self.table.setItem(i, 1, _center_item(_fmt_date(p['payment_date'])))
                self.table.setItem(i, 2, _center_item(p['payment_type']))
                issuer = '—'; base_name = ''
                if p['asset_type'] == 'bond':
                    b = db.get_bond(p['asset_id'])
                    if b and (b.get('name') or b.get('ticker')):
                        base_name = b['name'] or b['ticker']
                    elif p.get('issuer_name'): base_name = p['issuer_name']
                elif p['asset_type'] == 'stock':
                    s = db.get_stock(p['asset_id'])
                    if s and (s.get('name') or s.get('ticker')):
                        base_name = s['name'] or s['ticker']
                    elif p.get('issuer_name'): base_name = p['issuer_name']
                issuer = base_name
                if is_iis and issuer and '(ИИС)' not in issuer:
                    issuer = f"{issuer} (ИИС)"
                issuer_item = QTableWidgetItem(issuer)
                if is_iis:
                    f = issuer_item.font(); f.setItalic(True); issuer_item.setFont(f)
                self.table.setItem(i, 3, issuer_item)
                a1 = QTableWidgetItem(_fmt(p['amount']))
                a1.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if is_iis:
                    f = a1.font(); f.setItalic(True); a1.setFont(f)
                self.table.setItem(i, 4, a1)
                a2 = QTableWidgetItem(_fmt(p['amount_after_tax']))
                a2.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                a2.setForeground(QColor(COLOR_POS))
                if is_iis:
                    f = a2.font(); f.setItalic(True); a2.setFont(f)
                self.table.setItem(i, 5, a2)
            elif kind == 'total':
                label, total, after = row[1], row[2], row[3]
                if monthly:
                    y, m = label.split('-')
                    prefix = f"ИТОГ за {month_names[int(m)]} {y}"
                else:
                    prefix = f"ИТОГ за {label}"
                text = (f"{prefix}:  без НДФЛ {_fmt(total)} ₽  ·  "
                        f"после налога {_fmt(after)} ₽")
                t = _t()
                it = QTableWidgetItem(text)
                it.setBackground(QColor(t['primary_lt']))
                it.setForeground(QColor(t['primary']))
                f = it.font(); f.setBold(True); it.setFont(f)
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, 0, it)
                self.table.setSpan(i, 0, 1, len(self.COLUMNS))
        self.table.setSortingEnabled(True)
        _auto_size_columns(self.table)
        _center_all_cells(self.table, skip_columns=[3])
        _restore_column_widths(self.table)

    def _on_row_selected(self):
        items = self.table.selectedItems()
        if not items:
            self.current_payment_id = None
            self.btn_edit.setEnabled(False); self.btn_delete.setEnabled(False); return
        row = items[0].row()
        date_item = self.table.item(row, 1)
        if date_item is None:
            self.current_payment_id = None
            self.btn_edit.setEnabled(False); self.btn_delete.setEnabled(False); return
        pid = date_item.data(Qt.ItemDataRole.UserRole)
        if pid is None:
            self.current_payment_id = None
            self.btn_edit.setEnabled(False); self.btn_delete.setEnabled(False); return
        self.current_payment_id = pid
        self.btn_edit.setEnabled(True); self.btn_delete.setEnabled(True)

    def add_payment(self):
        if AddPaymentDialog(parent=self).exec(): self.refresh()
        
    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(self.table, self, "Месячная доходность"):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")        

    def edit_payment(self):
        if not self.current_payment_id: return
        p = db.get_payment(self.current_payment_id)
        if not p: return
        if AddPaymentDialog(payment=p, parent=self).exec(): self.refresh()

    def delete_payment(self):
        if not self.current_payment_id: return
        if QMessageBox.question(self, "Удалить", "Удалить эту выплату?"
        ) == QMessageBox.StandardButton.Yes:
            db.delete_payment(self.current_payment_id)
            self.current_payment_id = None
            self.refresh()


# ══════════════════════════════════════════════════════════
#   ОБЩАЯ ДОХОДНОСТЬ
# ══════════════════════════════════════════════════════════
class CalendarPage(QWidget):
    def __init__(self):
        super().__init__()
        self.show_archived = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        title = QLabel("ОБЩАЯ ДОХОДНОСТЬ — КАЛЕНДАРЬ ВЫПЛАТ")
        title.setObjectName("PageTitle")
        bar.addWidget(title)
        bar.addStretch()

        self.chk_arch = QCheckBox("Показывать архивные бумаги")
        self.chk_arch.setChecked(False)
        self.chk_arch.stateChanged.connect(self.refresh)
        bar.addWidget(self.chk_arch)

        b1 = QPushButton("🔄 Обновить")
        b1.clicked.connect(self.refresh)
        bar.addWidget(b1)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        layout.addLayout(bar)

        t = _t()
        self.summary = QLabel("")
        self.summary.setStyleSheet(
            f"font-size: 12px; color: {t['text']}; background: {t['card']};"
            f" border-radius: 8px; padding: 8px 14px; border: 1px solid {t['border']};")
        layout.addWidget(self.summary)

        self.total_table = QTableWidget()
        self.total_table.setRowCount(1)
        self.total_table.setColumnCount(0)
        self.total_table.setFixedHeight(34)
        self.total_table.verticalHeader().setVisible(False)
        self.total_table.horizontalHeader().setVisible(False)
        self.total_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.total_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.total_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.total_table.setStyleSheet(
            f"QTableWidget {{ border: 0px; background: {t['primary_lt']}; }}"
            " QScrollBar:horizontal { height: 0px; background: transparent; }")
        layout.addWidget(self.total_table)

        self.table = QTableWidget()
        self.table.setObjectName('calendar_main')
        self.table._resizing = False
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(False)
        layout.addWidget(self.table, 1)

        self.table.horizontalScrollBar().valueChanged.connect(self._sync_hscroll)
        self.table.horizontalHeader().sectionResized.connect(self._sync_width)
        self.table.horizontalHeader().sectionResized.connect(
            lambda idx, old, new, t=self.table: _on_column_resized(t, idx, old, new))
        _bind_column_width_save(self.table, 'calendar_main')
        self.refresh()

    def _sync_hscroll(self, value):
        self.total_table.horizontalScrollBar().setValue(value)

    def _sync_width(self, index, old_size, new_size):
        if index < self.total_table.columnCount():
            self.total_table.setColumnWidth(index, new_size)

    def refresh(self):
        from collections import defaultdict
        t = _t()
        self.show_archived = self.chk_arch.isChecked()
        all_payments = db.get_all_payments()
        if not all_payments:
            self.summary.setText("Нет данных о выплатах")
            self.table.setRowCount(0); self.table.setColumnCount(0)
            self.total_table.setColumnCount(0); return

        saved_widths = {}
        for c in range(self.table.columnCount()):
            hdr_item = self.table.horizontalHeaderItem(c)
            if hdr_item:
                saved_widths[hdr_item.text()] = self.table.columnWidth(c)

        issuers = {}
        for p in all_payments:
            key = (p['asset_type'], p['asset_id'])
            if key in issuers: continue
            if p['asset_type'] == 'bond':
                b = db.get_bond(p['asset_id'])
                if b:
                    issuers[key] = {'name': b['name'] or b['ticker'],
                                    'account': b.get('account', 'ОСН'),
                                    'archived': bool(b.get('is_archived')),
                                    'asset_type': 'bond'}
                else:
                    name = p.get('issuer_name') or f"Облигация #{p['asset_id']}"
                    issuers[key] = {'name': name, 'account': p.get('account', 'ОСН'),
                                    'archived': False, 'asset_type': 'bond'}
            elif p['asset_type'] == 'stock':
                s = db.get_stock(p['asset_id'])
                if s:
                    issuers[key] = {'name': s['name'] or s['ticker'],
                                    'account': 'ОСН',
                                    'archived': bool(s.get('is_archived')),
                                    'asset_type': 'stock'}
                else:
                    name = p.get('issuer_name') or f"Акция #{p['asset_id']}"
                    issuers[key] = {'name': name, 'account': p.get('account', 'ОСН'),
                                    'archived': False, 'asset_type': 'stock'}

        months = sorted(set(p['payment_date'][:7] for p in all_payments))
        if not months: self.table.setRowCount(0); return

        matrix = defaultdict(lambda: defaultdict(float))
        for p in all_payments:
            key = (p['asset_type'], p['asset_id'])
            if key not in issuers: continue
            matrix[key][p['payment_date'][:7]] += p['amount_after_tax']

        rows = []
        for key, info in issuers.items():
            if info['archived'] and not self.show_archived: continue
            row_total = sum(matrix[key].values())
            rows.append((key, info, row_total))
        rows.sort(key=lambda r: (r[1]['archived'], r[1]['name'].lower()))

        n_months = len(months)
        n_cols = 4 + n_months
        self.table.clear(); self.table.clearSpans()
        self.table.setColumnCount(n_cols)

        headers = ["№", "Эмитент", "Тип", "Итого"]
        for m in months:
            y, mo = m.split('-'); headers.append(f"{mo}.{y[2:]}")
        self.table.setHorizontalHeaderLabels(headers)

        saved_json = settings.get_column_widths('calendar_main')
        defaults = {'№': 45, 'Эмитент': 280, 'Тип': 100, 'Итого': 120}
        self.table._resizing = True
        try:
            for i, hdr in enumerate(headers):
                w = saved_json.get(hdr)
                if not w: w = saved_widths.get(hdr)
                if not w: w = defaults.get(hdr, 90)
                self.table.setColumnWidth(i, w)
        finally:
            self.table._resizing = False

        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignCenter)

        self.table.setRowCount(len(rows))
        for i, (key, info, row_total) in enumerate(rows):
            style_italic = info['account'] == 'ИИС'
            style_archive = info['archived']

            num = _num_cell(i + 1)
            if style_italic:
                f = num.font(); f.setItalic(True); num.setFont(f)
            self.table.setItem(i, 0, num)

            name = info['name']
            name_item = QTableWidgetItem(name)
            if style_italic:
                f = name_item.font(); f.setItalic(True); name_item.setFont(f)
            self.table.setItem(i, 1, name_item)

            type_text = 'Облигация' if info['asset_type'] == 'bond' else 'Акция'
            type_item = _center_item(type_text)
            if info['asset_type'] == 'bond':
                type_item.setForeground(QColor('#1E40AF'))
            else:
                type_item.setForeground(QColor('#059669'))
            f = type_item.font(); f.setBold(True); type_item.setFont(f)
            if style_italic:
                f = type_item.font(); f.setItalic(True); type_item.setFont(f)
            self.table.setItem(i, 2, type_item)

            total_item = QTableWidgetItem(_fmt(row_total))
            total_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            f = total_item.font(); f.setBold(True); total_item.setFont(f)
            if row_total > 0: total_item.setForeground(QColor(COLOR_POS))
            if style_italic:
                f = total_item.font(); f.setItalic(True); total_item.setFont(f)
            self.table.setItem(i, 3, total_item)

            for j, m in enumerate(months):
                val = matrix[key].get(m, 0)
                if val == 0:
                    cell = _center_item('—')
                else:
                    cell = QTableWidgetItem(_fmt(val))
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if style_italic:
                    f = cell.font(); f.setItalic(True); cell.setFont(f)
                self.table.setItem(i, 4 + j, cell)

            if style_archive:
                for c in range(n_cols):
                    it = self.table.item(i, c)
                    if it:
                        it.setForeground(QColor(TXT_ARCHIVE))
                        it.setBackground(QColor(BG_ARCHIVE))
                        f = it.font(); f.setItalic(True); it.setFont(f)

        all_keys = list(issuers.keys())
        self.total_table.clear(); self.total_table.clearSpans()
        self.total_table.setColumnCount(n_cols); self.total_table.setRowCount(1)
        for c in range(n_cols):
            self.total_table.setColumnWidth(c, self.table.columnWidth(c))
        self.total_table.setRowHeight(0, 32)
        for c in range(n_cols):
            it = QTableWidgetItem(""); it.setBackground(QColor(t['primary_lt']))
            self.total_table.setItem(0, c, it)

        head = QTableWidgetItem("ИТОГО по месяцам:")
        head.setBackground(QColor(t['primary_lt'])); head.setForeground(QColor(t['primary']))
        f = head.font(); f.setBold(True); head.setFont(f)
        head.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.total_table.setItem(0, 0, head)
        self.total_table.setSpan(0, 0, 1, 3)

        grand_total = sum(matrix[k].get(m, 0) for k in all_keys for m in months)
        tci = QTableWidgetItem(_fmt(grand_total))
        tci.setBackground(QColor(t['primary_lt'])); tci.setForeground(QColor(t['primary']))
        f = tci.font(); f.setBold(True); tci.setFont(f)
        tci.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.total_table.setItem(0, 3, tci)

        for j, m in enumerate(months):
            month_total = sum(matrix[k].get(m, 0) for k in all_keys)
            it = QTableWidgetItem(_fmt(month_total))
            it.setBackground(QColor(t['primary_lt'])); it.setForeground(QColor(t['primary']))
            f = it.font(); f.setBold(True); it.setFont(f)
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.total_table.setItem(0, 4 + j, it)

        grand_before = sum(p['amount'] for p in all_payments
                          if (p['asset_type'], p['asset_id']) in issuers)
        grand_after = sum(p['amount_after_tax'] for p in all_payments
                         if (p['asset_type'], p['asset_id']) in issuers)
        self.summary.setText(
            f"Эмитентов: <b>{len(rows)}</b>  ·  "
            f"Месяцев: <b>{len(months)}</b>  ·  "
            f"Сумма выплат без налога: <b>{_fmt(grand_before)} ₽</b>  ·  "
            f"Сумма выплат после налога: "
            f"<b style='color:{COLOR_POS}'>{_fmt(grand_after)} ₽</b>  "
            f"<span style='color:#94A3B8;font-size:11px;'>"
            f"(в таблице — суммы после налога)</span>")
            
    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(self.table, self, "Общая доходность"):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")            

# ══════════════════════════════════════════════════════════
#   СВОДНАЯ
# ══════════════════════════════════════════════════════════
class SummaryPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        t = QLabel("СВОДНАЯ ПО АКТИВАМ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addWidget(QLabel("Детализация:"))
        self.detail_combo = QComboBox()
        self.detail_combo.addItems(["Подробно", "Нормально", "Коротко"])
        self.detail_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.detail_combo)
        bar.addStretch()
        b1 = QPushButton("💵 Изменить свободные средства")
        b1.clicked.connect(self.edit_free_cash); bar.addWidget(b1)
        b2 = QPushButton("🔄 Обновить"); b2.clicked.connect(self.refresh); bar.addWidget(b2)
        layout.addLayout(bar)

        self.summary = QLabel("")
        self.summary.setStyleSheet(
            "font-size: 14px; font-weight: 700; color: #1E293B;"
            " background: white; border-radius: 8px; padding: 12px 16px;"
            " border: 1px solid #E2E8F0;")
        layout.addWidget(self.summary)

        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Вид актива", "Сумма", "Доля"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 220); self.table.setColumnWidth(2, 120)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.table, 1)
        self.refresh()

    def _calculate(self):
        """Считает портфель по ЗАКУПОЧНЫМ ценам."""
        # ── Акции: сумма закупки ──
        stocks_total = 0.0
        for s in db.get_stocks():
            pos = db.get_stock_position(s['id'])
            qty = pos['qty']
            if qty <= 0:
                continue
            avg = pos['avg_price'] or 0
            stocks_total += avg * qty

        # ── Облигации по категориям: сумма закупки ──
        gos_total = 0.0       # Гос + Муниц
        corp_rub = 0.0        # Корп в рублях
        corp_currency = 0.0   # Корп в валюте

        for b in db.get_bonds():
            pos = db.get_bond_position(b['id'])
            qty = pos['qty']
            if qty <= 0:
                continue
            avg = pos['avg_price'] or 0
            total = avg * qty

            btype = b.get('bond_type', 'Корп')
            ctype = (b.get('currency_type') or 'RUB').upper()

            if btype in ('Гос', 'Муниц'):
                gos_total += total
            elif ctype == 'RUB':
                corp_rub += total
            else:
                corp_currency += total

        free_cash = db.get_free_cash()

        return {
            'stocks': stocks_total,
            'gos': gos_total,
            'corp_rub': corp_rub,
            'corp_currency': corp_currency,
            'free_cash': free_cash,
        }

    def refresh(self):
        data = self._calculate()
        mode = self.detail_combo.currentText()
        if mode == "Подробно":
            rows = [
                ('Акции', data['stocks']),
                ('Облигации РФ — ОФЗ и муниципальные', data['gos']),
                ('Облигации РФ — Корпоративные', data['corp_rub']),
                ('Облигации валютные корпоративные', data['corp_currency']),
                ('Свободные средства', data['free_cash'])]
        elif mode == "Нормально":
            rows = [
                ('Акции', data['stocks']),
                ('Облигации РФ', data['gos'] + data['corp_rub']),
                ('Облигации валютные', data['corp_currency']),
                ('Свободные средства', data['free_cash'])]
        else:
            rows = [
                ('Акции', data['stocks']),
                ('Облигации', data['gos'] + data['corp_rub'] + data['corp_currency']),
                ('Свободные средства', data['free_cash'])]

        total = sum(v for _, v in rows)
        self.table.clearSpans()
        self.table.setRowCount(len(rows) + 1)
        for i, (name, amount) in enumerate(rows):
            self.table.setItem(i, 0, QTableWidgetItem(name))
            amt = QTableWidgetItem(f"{_fmt(amount)} ₽")
            amt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(i, 1, amt)
            pct = (amount / total * 100) if total > 0 else 0
            pct_item = QTableWidgetItem(f"{pct:.2f}%")
            pct_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if pct >= 30: pct_item.setForeground(QColor('#1E40AF'))
            elif pct >= 10: pct_item.setForeground(QColor('#475569'))
            else: pct_item.setForeground(QColor('#94A3B8'))
            self.table.setItem(i, 2, pct_item)
        total_row = len(rows)
        for col, text in [(0, "ИТОГО"), (1, f"{_fmt(total)} ₽"), (2, "100.00%")]:
            it = QTableWidgetItem(text)
            if col > 0:
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            f = it.font(); f.setBold(True); it.setFont(f)
            it.setBackground(QColor(t['primary_lt'])); it.setForeground(QColor(t['primary']))
            self.table.setItem(total_row, col, it)
        self.summary.setText(
            f"Общая закупочная стоимость портфеля: "
            f"<span style='color:#2563EB;'>{_fmt(total)} ₽</span>")
        _auto_size_columns(self.table)
        _center_all_cells(self.table)

    def edit_free_cash(self):
        dlg = FreeCashDialog(self)
        if dlg.exec(): self.refresh()


class FreeCashDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Свободные средства")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        hint = QLabel("Укажите сумму, которая сейчас лежит на счетах как "
                      "<b>свободные деньги</b> и не вложена в бумаги.")
        hint.setWordWrap(True); hint.setStyleSheet("color: #64748B; padding-bottom: 8px;")
        layout.addWidget(hint)
        form = QFormLayout()
        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0, 10_000_000_000)
        self.amount_spin.setDecimals(2)
        self.amount_spin.setValue(db.get_free_cash())
        form.addRow("Сумма, ₽:", self.amount_spin)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
    def _ok(self):
        db.set_free_cash(self.amount_spin.value()); self.accept()


# ══════════════════════════════════════════════════════════
#   ДЕНЕЖНЫЕ ОПЕРАЦИИ
# ══════════════════════════════════════════════════════════
class CashPage(QWidget):
    COLUMNS = [("№", 45), ("Дата", 120), ("Счёт", 130), ("Тип", 110), ("Сумма", 160)]

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)
        bar = QHBoxLayout()
        t = QLabel("ДЕНЕЖНЫЕ ОПЕРАЦИИ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addSpacing(12)
        b1 = QPushButton("＋ Пополнить"); b1.setObjectName("Primary")
        b1.clicked.connect(lambda: self.add_operation('Ввод')); bar.addWidget(b1)
        b2 = QPushButton("－ Вывести")
        b2.clicked.connect(lambda: self.add_operation('Вывод')); bar.addWidget(b2)

        from importlib.util import find_spec
        if find_spec('import_excel') is not None:
            import_button = QPushButton("📥 Импорт из Excel")
            import_button.clicked.connect(self.import_from_excel)
            bar.addWidget(import_button)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        bar.addStretch()
        self.total_label = QLabel("")
        self.total_label.setStyleSheet(
            "font-size: 12px; font-weight: 600; color: #1E293B; padding: 0 12px;")
        bar.addWidget(self.total_label)
        layout.addLayout(bar)

        # Карточки балансов — динамически из БД
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.card_labels = {}
        for acc in db.get_accounts():
            name = acc['name']
            card = QFrame()
            card.setObjectName("Card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 10, 14, 10)
            cl.setSpacing(2)
            la = QLabel(name)
            la.setStyleSheet(
                "color: #64748B; font-size: 11px; background: transparent;")
            lv = QLabel("0 ₽")
            lv.setStyleSheet(
                "font-size: 18px; font-weight: 700;"
                " background: transparent;")
            cl.addWidget(la)
            cl.addWidget(lv)
            self.card_labels[name] = lv
            cards.addWidget(card)
        cards.addStretch()
        layout.addLayout(cards)

        self.table = QTableWidget()
        _setup_table(self.table, [(c[0], c[1]) for c in self.COLUMNS],
                     table_key='cash_main')
        layout.addWidget(self.table, 1)
        self.refresh()

    def refresh(self):
        ops = db.get_cash_operations()
        ops = sorted(ops, key=lambda o: o['operation_date'], reverse=True)
        balances = db.get_cash_balance()
        total_all = 0
        for acc, lbl in self.card_labels.items():
            amount = balances.get(acc, 0)
            total_all += amount
            color = COLOR_POS if amount >= 0 else COLOR_NEG
            lbl.setText(f"<span style='color:{color}'>{_fmt(amount)} ₽</span>")
        c = COLOR_POS if total_all >= 0 else COLOR_NEG
        self.total_label.setText(
            f"Всего: <span style='color:{c}'>{_fmt_signed(total_all)} ₽</span>")

        self.table.setRowCount(len(ops))
        for row, op in enumerate(ops):
            self.table.setItem(row, 0, _num_cell(row + 1))
            self.table.setItem(row, 1, _center_item(_fmt_date(op['operation_date'])))
            self.table.setItem(row, 2, _center_item(op['account']))
            type_item = _center_item(op['operation_type'])
            type_item.setForeground(QColor(COLOR_POS if op['operation_type'] == 'Ввод' else COLOR_NEG))
            f = type_item.font(); f.setBold(True); type_item.setFont(f)
            self.table.setItem(row, 3, type_item)
            sign = '+' if op['operation_type'] == 'Ввод' else '−'
            amt = QTableWidgetItem(f"{sign}{_fmt(op['amount'])} ₽")
            amt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            amt.setForeground(QColor(COLOR_POS if op['operation_type'] == 'Ввод' else COLOR_NEG))
            f = amt.font(); f.setBold(True); amt.setFont(f)
            self.table.setItem(row, 4, amt)
        _auto_size_columns(self.table)
        _center_all_cells(self.table)
        _restore_column_widths(self.table)

        # Ищем MainWindow напрямую
        from PyQt6.QtWidgets import QApplication
        for w in QApplication.topLevelWidgets():
            if hasattr(w, 'apply_fonts'):
                w.apply_fonts()
                break

    def add_operation(self, op_type: str):
        dlg = CashOpDialog(op_type, self)
        if dlg.exec(): self.refresh()
        
    def import_from_excel(self):
        """Импорт денежных операций из Excel (лист Ввод-вывод)."""
        from PyQt6.QtWidgets import QFileDialog
        from pathlib import Path
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Выберите Excel-файл", "",
            "Excel (*.xlsx *.xls)")
        if not filepath:
            return
        try:
            from import_excel import import_cash_operations
            import_cash_operations(Path(filepath))
            self.refresh()
            QMessageBox.information(self, "Готово",
                                    "Импорт денежных операций завершён.")
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e))      

    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(self.table, self, "Денежные операции"):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")

class CashOpDialog(QDialog):
    def __init__(self, op_type: str, parent=None):
        super().__init__(parent)
        self.op_type = op_type
        self.setWindowTitle(f"{'Пополнение' if op_type == 'Ввод' else 'Вывод'}")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)
        self.account_combo = QComboBox()
        self.account_combo.addItems(["Облигации", "Акции", "ИИС"])
        form.addRow("Счёт:", self.account_combo)
        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0, 1_000_000_000)
        self.amount_spin.setDecimals(2)
        form.addRow("Сумма, ₽:", self.amount_spin)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
    def _ok(self):
        db.save_cash_operation({
            'operation_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'account': self.account_combo.currentText(),
            'operation_type': self.op_type,
            'amount': self.amount_spin.value()})
        self.accept()


# ══════════════════════════════════════════════════════════
#   ДИАЛОГ ДОБАВЛЕНИЯ ВЫПЛАТЫ
# ══════════════════════════════════════════════════════════
class AddPaymentDialog(QDialog):
    def __init__(self, payment: dict = None, parent=None):
        super().__init__(parent)
        self.payment = payment
        is_edit = bool(payment)
        self.setWindowTitle("Редактировать выплату" if is_edit else "Добавить выплату")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата:", self.date_edit)

        self.type_combo = QComboBox()
        self.type_combo.addItems(["Купон", "Дивидент"])
        self.type_combo.currentTextChanged.connect(self._on_type_changed)
        form.addRow("Тип выплаты:", self.type_combo)

        self.asset_combo = QComboBox()
        form.addRow("Эмитент:", self.asset_combo)

        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0, 1_000_000_000)
        self.amount_spin.setDecimals(2)
        form.addRow("Сумма (до налога):", self.amount_spin)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if is_edit:
            d = QDate.fromString(payment['payment_date'], "yyyy-MM-dd")
            if d.isValid(): self.date_edit.setDate(d)
            self.type_combo.setCurrentText(payment['payment_type'])
            self.amount_spin.setValue(float(payment['amount']))
            self._populate_assets(payment['asset_type'], payment['asset_id'])
        else:
            self._populate_assets('bond', None)

    def _on_type_changed(self, text):
        if text == "Купон": self._populate_assets('bond', None)
        else: self._populate_assets('stock', None)

    def _populate_assets(self, asset_type, selected_id=None):
        self.asset_combo.blockSignals(True)
        self.asset_combo.clear()
        if asset_type == 'bond':
            for b in db.get_bonds():
                label = b['name'] or b['ticker']
                if b.get('account') == 'ИИС' and '(ИИС)' not in label:
                    label += ' (ИИС)'
                self.asset_combo.addItem(label, f"bond:{b['id']}")
        else:
            for s in db.get_stocks():
                label = s['name'] or s['ticker']
                self.asset_combo.addItem(label, f"stock:{s['id']}")
        if selected_id:
            for i in range(self.asset_combo.count()):
                data = self.asset_combo.itemData(i)
                if data and data.endswith(f":{selected_id}"):
                    self.asset_combo.setCurrentIndex(i); break
        self.asset_combo.blockSignals(False)

    def _ok(self):
        if self.asset_combo.count() == 0:
            QMessageBox.warning(self, "Ошибка", "Нет доступных бумаг"); return
        data = self.asset_combo.currentData()
        asset_type, asset_id = data.split(':')
        asset_id = int(asset_id)
        account = 'ОСН'
        if asset_type == 'bond':
            b = db.get_bond(asset_id)
            if b: account = b.get('account', 'ОСН')
        payload = {
            'asset_type': asset_type, 'asset_id': asset_id,
            'payment_date': self.date_edit.date().toString("yyyy-MM-dd"),
            'payment_type': self.type_combo.currentText(),
            'account': account, 'amount': self.amount_spin.value(),
            'tax_rate': settings.get('tax_rate', 0.13)}
        if self.payment: db.update_payment(self.payment['id'], payload)
        else: db.save_payment(payload)
        self.accept()
