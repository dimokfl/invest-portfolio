"""Вкладка 'Счета' — сводка по всем счетам и их активам."""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QFrame, QScrollArea, QApplication, QPushButton, QMessageBox,
    QFileDialog, QCheckBox
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette, QFont

from database import db
from settings import settings


COLOR_POS = '#10B981'
COLOR_NEG = '#EF4444'
COLOR_MUTED = '#94A3B8'

class _NumItem(QTableWidgetItem):
    """Ячейка с числом — сортируется как число, а не как строка."""
    def __init__(self, text: str, num):
        super().__init__(text)
        self._num = num
        self.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        if isinstance(other, _NumItem):
            return self._num < other._num
        return super().__lt__(other)


def _fmt(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:,.{decimals}f}".replace(',', ' ')


def _fmt_signed(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:+,.{decimals}f}".replace(',', ' ')


def _fmt_date(value) -> str:
    if not value:
        return ''
    s = str(value)[:10]
    if len(s) != 10 or s[4] != '-' or s[7] != '-':
        return s
    y, m, d = s.split('-')
    return f"{d}.{m}.{y}"


def _text_color() -> str:
    """Актуальный цвет текста из темы."""
    try:
        return QApplication.palette().color(
            QPalette.ColorRole.WindowText).name()
    except Exception:
        return '#1E293B'


def _muted_color() -> str:
    """Приглушённый цвет — полупрозрачный основной."""
    try:
        c = QApplication.palette().color(QPalette.ColorRole.WindowText)
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.6)"
    except Exception:
        return '#64748B'


def collect_account_assets(account_id: int) -> list:
    """Собирает все активы на счёте — облигации, акции, опционы, фьючерсы."""
    items = []

    # Облигации
    for b in db.get_bonds():
        pos = db.get_bond_position(b['id'])
        for acc in pos.get('accounts', []):
            if acc['account_id'] != account_id:
                continue
            qty = acc['qty']
            if qty == 0:
                continue
            avg = acc['avg_price'] or 0
            cur = (b.get('current_price_rub')
                   or b.get('manual_price_rub') or 0)
            sum_buy = avg * qty
            sum_cur = cur * qty
            result = sum_cur - sum_buy
            pct = (result / sum_buy * 100) if sum_buy else 0
            items.append({
                'name': b['name'] or b['ticker'],
                'type': 'Облигация',
                'qty': qty, 'price': avg, 'sum_buy': sum_buy,
                'result_rub': result, 'result_pct': pct,
            })

    # Акции
    for s in db.get_stocks():
        pos = db.get_stock_position(s['id'])
        for acc in pos.get('accounts', []):
            if acc['account_id'] != account_id:
                continue
            qty = acc['qty']
            if qty == 0:
                continue
            avg = acc['avg_price'] or 0
            cur = s.get('current_price') or s.get('manual_price') or 0
            sum_buy = avg * qty
            sum_cur = cur * qty
            result = sum_cur - sum_buy
            pct = (result / sum_buy * 100) if sum_buy else 0
            items.append({
                'name': s['name'] or s['ticker'],
                'type': 'Акция',
                'qty': qty, 'price': avg, 'sum_buy': sum_buy,
                'result_rub': result, 'result_pct': pct,
            })

    # Опционы
    for o in db.get_options():
        pos = db.get_option_position(o['id'])
        for acc in pos.get('accounts', []):
            if acc['account_id'] != account_id:
                continue
            qty = acc['qty']
            if qty == 0:
                continue
            avg = acc['avg_price'] or 0
            sum_buy = avg * qty
            result = acc['total_result']
            pct = (result / sum_buy * 100) if sum_buy else 0
            items.append({
                'name': f"{o['base_asset']} {o['option_type']}",
                'type': 'Опцион',
                'qty': qty, 'price': avg, 'sum_buy': sum_buy,
                'result_rub': result, 'result_pct': pct,
            })

    # Фьючерсы
    for f in db.get_futures():
        pos = db.get_future_position(f['id'])
        for acc in pos.get('accounts', []):
            if acc['account_id'] != account_id:
                continue
            qty = acc['qty']
            if qty == 0:
                continue
            avg = acc['avg_price'] or 0
            sum_buy = avg * qty
            result = acc['total_result']
            pct = (result / sum_buy * 100) if sum_buy else 0
            items.append({
                'name': f['base_asset'] or '—',
                'type': 'Фьючерс',
                'qty': qty, 'price': avg, 'sum_buy': sum_buy,
                'result_rub': result, 'result_pct': pct,
            })

    return items


class AccountsPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        t = QLabel("СЧЕТА")
        t.setObjectName("PageTitle")
        bar.addWidget(t)
        bar.addSpacing(12)

        bar.addWidget(QLabel("Показать:"))
        self.filter_combo = QComboBox()
        self.filter_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.filter_combo)

        bar.addSpacing(16)

        self.btn_add = QPushButton("+ Добавить счёт")
        self.btn_add.setObjectName("Primary")
        self.btn_add.clicked.connect(self.add_account)
        bar.addWidget(self.btn_add)

        self.btn_edit = QPushButton("✎ Редактировать")
        self.btn_edit.clicked.connect(self.edit_account)
        bar.addWidget(self.btn_edit)

        self.chk_hide_empty = QCheckBox("Скрыть пустые")
        self.chk_hide_empty.setChecked(
            settings.get('accounts_hide_empty', False))
        self.chk_hide_empty.stateChanged.connect(self._on_hide_empty_changed)
        bar.addWidget(self.chk_hide_empty)

        bar.addStretch()

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        layout.addLayout(bar)

        # Общий скролл — один на всю страницу
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        layout.addWidget(self.scroll, 1)

        self.container = QWidget()
        self.scroll.setWidget(self.container)
        self.container_layout = QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(0, 0, 0, 0)
        self.container_layout.setSpacing(14)

        self.refresh()

    def _populate_filter(self):
        current = self.filter_combo.currentText()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem("Все счета")
        for acc in db.get_accounts(include_hidden=True):
            self.filter_combo.addItem(acc['name'])
        if current:
            idx = self.filter_combo.findText(current)
            if idx >= 0:
                self.filter_combo.setCurrentIndex(idx)
        self.filter_combo.blockSignals(False)

    def _on_hide_empty_changed(self):
        settings.set('accounts_hide_empty',
                     self.chk_hide_empty.isChecked())
        self.refresh()

    def add_account(self):
        from ui.dialogs import AddAccountDialog
        if AddAccountDialog(parent=self).exec():
            self.refresh()

    def edit_account(self):
        from ui.dialogs import EditAccountDialog
        if EditAccountDialog(parent=self).exec():
            self.refresh()

    def refresh(self):
        self._populate_filter()

        while self.container_layout.count():
            item = self.container_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        accounts = db.get_accounts()
        filter_text = self.filter_combo.currentText()
        if filter_text != "Все счета":
            accounts = [a for a in accounts if a['name'] == filter_text]

        # Скрываем пустые счета, если включена галочка
        if self.chk_hide_empty.isChecked():
            accounts = [a for a in accounts
                        if collect_account_assets(a['id'])]

        if not accounts:
            empty = QLabel("Нет счетов для отображения")
            empty.setStyleSheet("color: #94A3B8; padding: 20px;")
            self.container_layout.addWidget(empty)
            return

        for acc in accounts:
            block = self._build_account_block(acc)
            self.container_layout.addWidget(block)

        self.container_layout.addStretch()

        # После пересоздания виджетов пересобираем QSS —
        # иначе новые таблицы не получают актуальный шрифт
        from PyQt6.QtWidgets import QApplication
        for w in QApplication.topLevelWidgets():
            if hasattr(w, 'apply_fonts'):
                w.apply_fonts()
                break
                
    def export_excel(self):
        """Экспорт всех счетов в один .xlsx (сводная таблица)."""
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment

        accounts = db.get_accounts()
        filter_text = self.filter_combo.currentText()
        if filter_text != "Все счета":
            accounts = [a for a in accounts if a['name'] == filter_text]
        if not accounts:
            QMessageBox.warning(self, "Экспорт",
                                "Нет данных для экспорта")
            return

        default = ("Счета" if filter_text == "Все счета"
                   else f"Счет_{filter_text}")
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт в Excel", f"{default}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith('.xlsx'):
            path += '.xlsx'

        wb = Workbook()
        ws = wb.active
        ws.title = "Счета"

        # Заголовки
        headers = ["Счёт", "№", "Наименование", "Тип", "Кол-во",
                   "Цена ср.", "Сумма закупки",
                   "Результат ₽", "Результат %"]
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal='center',
                                       vertical='center')

        for acc in accounts:
            items = collect_account_assets(acc['id'])
            if not items:
                continue

            # Заголовок счёта — отдельная жирная строка
            ws.append([acc['name']])
            last_row = ws.max_row
            ws.merge_cells(start_row=last_row, start_column=1,
                           end_row=last_row, end_column=len(headers))
            c = ws.cell(row=last_row, column=1)
            c.font = Font(bold=True)
            c.alignment = Alignment(horizontal='left')

            for i, it in enumerate(
                    sorted(items, key=lambda x: -x['sum_buy']), start=1):
                ws.append([
                    acc['name'],
                    i,
                    it['name'],
                    it['type'],
                    it['qty'],
                    round(it['price'], 2),
                    round(it['sum_buy'], 2),
                    round(it['result_rub'], 2),
                    round(it['result_pct'], 2),
                ])

        # Автоширина
        for col_idx in range(1, len(headers) + 1):
            letter = ws.cell(row=1, column=col_idx).column_letter
            max_len = 0
            for row_idx in range(1, ws.max_row + 1):
                v = ws.cell(row=row_idx, column=col_idx).value
                if v is not None:
                    max_len = max(max_len, len(str(v)))
            ws.column_dimensions[letter].width = min(max_len + 3, 50)

        try:
            wb.save(path)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка экспорта", str(e))
            return
        QMessageBox.information(self, "Экспорт", "Файл сохранён")                

    def _build_account_block(self, acc: dict) -> QWidget:
        block = QFrame()
        block.setObjectName("Card")
        bl = QVBoxLayout(block)
        bl.setContentsMargins(14, 12, 14, 12)
        bl.setSpacing(8)

        # Актуальные цвета и размеры из темы и настроек
        text_color = _text_color()
        muted = _muted_color()
        info_size = settings.get('font_info_size', 11)
        value_size = settings.get('font_value_size', 11)
        header_size = settings.get('font_header_size', 11)

        # Заголовок счёта
        head = QHBoxLayout()
        name_lbl = QLabel(acc['name'])
        name_lbl.setStyleSheet(
            f"font-size: {info_size + 3}px; font-weight: 700;"
            f" color: {text_color}; background: transparent;")
        head.addWidget(name_lbl)

        date_str = _fmt_date(acc.get('created_at', ''))
        if date_str:
            date_lbl = QLabel(f"(создан {date_str})")
            date_lbl.setStyleSheet(
                f"font-size: {info_size - 1}px; color: {muted};"
                f" background: transparent;")
            head.addWidget(date_lbl)

        head.addStretch()
        bl.addLayout(head)

        items = collect_account_assets(acc['id'])

        total_buy = sum(i['sum_buy'] for i in items)
        total_result = sum(i['result_rub'] for i in items)
        total_pct = (total_result / total_buy * 100) if total_buy else 0

        # Денежные поступления по этому счёту
        cash_balance = db.get_cash_balance()
        cash_in = cash_balance.get(acc['name'], 0)

        # Общий результат = Сумма закупки − Денежные поступления
        overall = total_buy - cash_in

        c_res = COLOR_POS if total_result >= 0 else COLOR_NEG
        c_overall = COLOR_POS if overall >= 0 else COLOR_NEG

        overall_pct = (overall / total_buy * 100) if total_buy else 0
        counter = QLabel(
            f"Активов: <b>{len(items)}</b>  ·  "
            f"Сумма закупки: <b>{_fmt(total_buy)} ₽</b>  ·  "
            f"Текущий результат: "
            f"<span style='color:{c_res}; font-weight: 700;'>"
            f"{_fmt_signed(total_result)} ₽ ({total_pct:+.2f}%)</span>  ·  "
            f"Общий результат: "
            f"<span style='color:{c_overall}; font-weight: 700;'>"
            f"{_fmt_signed(overall)} ₽ ({overall_pct:+.2f}%)</span>"
        )
        counter.setTextFormat(Qt.TextFormat.RichText)
        counter.setStyleSheet(
            f"font-size: {info_size}px; color: {muted}; padding: 4px 0;"
            f" background: transparent; border: none;")
        bl.addWidget(counter)

        # Таблица
        columns = ["№", "Наименование", "Тип", "Кол-во",
                   "Цена ср.", "Сумма закупки",
                   "Результат ₽", "Результат %"]
        tbl = QTableWidget()
        tbl.setColumnCount(len(columns))
        tbl.setHorizontalHeaderLabels(columns)
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tbl.setAlternatingRowColors(True)
        tbl.setSortingEnabled(True)
        tbl.horizontalHeader().setSortIndicatorShown(True)
        tbl.horizontalHeader().setSectionsClickable(True)
        # Убираем вертикальный скролл — общий у QScrollArea
        tbl.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tbl.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # Шрифты таблицы — через локальный QSS, чтобы не слетали при apply_fonts
        tbl.setStyleSheet(
            f"QTableWidget {{ font-size: {value_size + 3}px; }}"
            f"QTableWidget::item {{ font-size: {value_size + 3}px; }}"
        )
        header = tbl.horizontalHeader()
        header.setStyleSheet(
            f"QHeaderView::section {{ font-size: {header_size + 2}px; }}"
        )
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)

        tbl.setColumnWidth(0, 45)
        tbl.setColumnWidth(1, 240)
        tbl.setColumnWidth(2, 100)
        tbl.setColumnWidth(3, 80)
        tbl.setColumnWidth(4, 110)
        tbl.setColumnWidth(5, 140)
        tbl.setColumnWidth(6, 130)
        tbl.setColumnWidth(7, 110)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        tbl.setRowCount(len(items))
        for i, it in enumerate(sorted(items, key=lambda x: -x['sum_buy'])):
            # 0. № — числовая сортировка, но при пересортировке меняем текст
            num_item = _NumItem(str(i + 1), i + 1)
            num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            tbl.setItem(i, 0, num_item)

            # 1. Наименование — строкой
            tbl.setItem(i, 1, QTableWidgetItem(it['name']))

            # 2. Тип — строкой, с цветом
            type_item = QTableWidgetItem(it['type'])
            type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if it['type'] == 'Облигация':
                type_item.setForeground(QColor('#60A5FA'))
            elif it['type'] == 'Акция':
                type_item.setForeground(QColor('#34D399'))
            elif it['type'] == 'Опцион':
                type_item.setForeground(QColor('#A78BFA'))
            elif it['type'] == 'Фьючерс':
                type_item.setForeground(QColor('#FBBF24'))
            tbl.setItem(i, 2, type_item)

            # 3. Кол-во — числом
            tbl.setItem(i, 3, _NumItem(str(it['qty']), it['qty']))

            # 4. Цена ср. — числом
            tbl.setItem(i, 4, _NumItem(_fmt(it['price']),
                                       it['price'] or 0))

            # 5. Сумма закупки — числом
            tbl.setItem(i, 5, _NumItem(_fmt(it['sum_buy']),
                                       it['sum_buy'] or 0))

            # 6. Результат ₽ — числом с цветом
            res_color = COLOR_POS if it['result_rub'] >= 0 else COLOR_NEG
            res_item = _NumItem(_fmt_signed(it['result_rub']),
                                it['result_rub'] or 0)
            res_item.setForeground(QColor(res_color))
            f = res_item.font(); f.setBold(True); res_item.setFont(f)
            tbl.setItem(i, 6, res_item)

            # 7. Результат % — числом с цветом
            pct_item = _NumItem(f"{it['result_pct']:+.2f}%",
                                it['result_pct'] or 0)
            pct_item.setForeground(QColor(res_color))
            f = pct_item.font(); f.setBold(True); pct_item.setFont(f)
            tbl.setItem(i, 7, pct_item)

        # Высота — ровно под содержимое
        row_h = tbl.verticalHeader().defaultSectionSize()
        hdr_h = header.height() or 30
        n_rows = max(len(items), 1)
        total_h = hdr_h + row_h * n_rows + 6
        tbl.setFixedHeight(total_h)

        bl.addWidget(tbl)

        return block