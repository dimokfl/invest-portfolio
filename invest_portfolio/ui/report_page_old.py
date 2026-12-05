"""Вкладка 'Отчёт' — таблица + круговая диаграмма."""
from collections import defaultdict

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QComboBox, QPushButton, QTableWidget,
                             QTableWidgetItem, QHeaderView, QSplitter,
                             QAbstractItemView, QMessageBox)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor

import matplotlib
matplotlib.use('QtAgg')
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from database import db
from settings import settings
from ui.styles import get_theme

def _t():
    """Возвращает словарь цветов текущей темы."""
    return get_theme(settings.get('theme', 'classic'))


COLOR_POS = '#10B981'
COLOR_NEG = '#EF4444'

PIE_COLORS = [
    '#2563EB', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6',
    '#EC4899', '#14B8A6', '#F97316', '#06B6D4', '#84CC16',
    '#6366F1', '#D946EF', '#0891B2', '#65A30D', '#EAB308',
    '#7C3AED', '#DB2777', '#059669', '#DC2626', '#0284C7',
]


def _fmt(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:,.{decimals}f}".replace(',', ' ')


def _fmt_signed(v, decimals=2):
    if v is None:
        return '—'
    return f"{v:+,.{decimals}f}".replace(',', ' ')
    
def _center_all_cells_report(table, skip_columns=None):
    skip = set(skip_columns or [])
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            if c in skip:
                continue
            it = table.item(r, c)
            if it:
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)    


# ══════════════════ КОНФИГУРАЦИЯ РАЗДЕЛОВ ══════════════════
SECTIONS_CONFIG = {
    'Распределение по активам': {
        'kind': 'pie',
        'calc': True,
        'detail': ['Подробно', 'Укрупненно', 'Общее'],
        'detail_default': 'Подробно',
    },
    'Распределение по валюте': {
        'kind': 'pie',
        'calc': True,
        'detail': None,
    },
    'Распределение по счетам': {
        'kind': 'pie',
        'calc': True,
        'detail': None,
    },
    'Облигации — амортизация': {
        'kind': 'pie',
        'calc': True,
        'detail': None,
    },
    'Облигации — оферты': {
        'kind': 'pie',
        'calc': True,
        'detail': None,
    },
    'Облигации — тип купона': {
        'kind': 'pie',
        'calc': True,
        'detail': None,
    },
    'Облигации — тип облигации': {
        'kind': 'pie',
        'calc': True,
        'detail': None,
    },
    'Акции — дивиденды': {
        'kind': 'pie',
        'calc': True,
        'detail': None,
    },
    'Финансовый результат по инструментам': {
        'kind': 'pie',   # тоже круговая, но по инструментам
        'calc': False,
        'detail': None,
    },
    'Лучшие результаты': {
        'kind': 'pie',
        'calc': False,
        'detail': ['Облигации', 'Акции', 'Опционы', 'Фьючерсы', 'Все'],
        'detail_default': 'Акции',
    },
    'Худшие результаты': {
        'kind': 'pie',
        'calc': False,
        'detail': ['Облигации', 'Акции', 'Опционы', 'Фьючерсы', 'Все'],
        'detail_default': 'Акции',
    },
}


class ReportPage(QWidget):
    """Отчёт: слева таблица + справа круговая диаграмма."""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        # ── Верхняя панель ──
        bar = QHBoxLayout()
        t = QLabel("ОТЧЁТ"); t.setObjectName("PageTitle"); bar.addWidget(t)
        bar.addSpacing(12)

        bar.addWidget(QLabel("Раздел:"))
        self.section_combo = QComboBox()
        self.section_combo.addItems(list(SECTIONS_CONFIG.keys()))
        self.section_combo.currentTextChanged.connect(self._on_section_change)
        bar.addWidget(self.section_combo)

        self.detail_label = QLabel("Детализация:")
        bar.addWidget(self.detail_label)
        self.detail_combo = QComboBox()
        self.detail_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.detail_combo)

        self.calc_label = QLabel("Расчёт:")
        bar.addWidget(self.calc_label)
        self.calc_combo = QComboBox()
        self.calc_combo.addItems(["По закупочным", "По текущим"])
        self.calc_combo.currentTextChanged.connect(self.refresh)
        bar.addWidget(self.calc_combo)

        bar.addStretch()

        b1 = QPushButton("🔄 Обновить")
        b1.clicked.connect(self.refresh)
        bar.addWidget(b1)

        self.btn_export = QPushButton("📥 Экспорт в Excel")
        self.btn_export.clicked.connect(self.export_excel)
        bar.addWidget(self.btn_export)

        layout.addLayout(bar)

        # ── Итог ──
        t = _t()
        self.summary = QLabel("")
        self.summary.setStyleSheet(
            f"font-size: 13px; font-weight: 600; color: {t['text']};"
            f" background: {t['card']}; border-radius: 8px; padding: 10px 16px;"
            f" border: 1px solid {t['border']};")
        layout.addWidget(self.summary)

        # ── Splitter ──
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table = QTableWidget()
        self.table.setObjectName('report_main')
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Категория", "Сумма", "Доля"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setColumnWidth(1, 180)
        self.table.setColumnWidth(2, 90)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        splitter.addWidget(self.table)

        chart_widget = QWidget()
        chart_layout = QVBoxLayout(chart_widget)
        chart_layout.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(figsize=(6, 6), dpi=90)
        self.figure.patch.set_facecolor(t['card'])
        self.canvas = FigureCanvasQTAgg(self.figure)
        chart_layout.addWidget(self.canvas)
        splitter.addWidget(chart_widget)

        splitter.setSizes([700, 700])
        layout.addWidget(splitter, 1)

        self._on_section_change()
        self.refresh()
        
        from ui.main_window import _bind_column_width_save
        _bind_column_width_save(self.table, 'report_main')        

    # ─────────── Показ/скрытие комбо ───────────
    def _on_section_change(self):
        section = self.section_combo.currentText()
        cfg = SECTIONS_CONFIG.get(section, {})

        detail_items = cfg.get('detail')
        show_detail = bool(detail_items)
        show_calc = cfg.get('calc', False)

        # Заполняем detail_combo
        if show_detail:
            self.detail_combo.blockSignals(True)
            self.detail_combo.clear()
            self.detail_combo.addItems(detail_items)
            default = cfg.get('detail_default')
            if default and default in detail_items:
                self.detail_combo.setCurrentText(default)
            self.detail_combo.blockSignals(False)

        self.detail_label.setVisible(show_detail)
        self.detail_combo.setVisible(show_detail)
        self.calc_label.setVisible(show_calc)
        self.calc_combo.setVisible(show_calc)

        self.refresh()
        

    # ══════════════════ СБОРЩИКИ ДАННЫХ ══════════════════
    def _bond_value(self, b, use_current):
        pos = db.get_bond_position(b['id'])
        qty = pos['qty']
        if qty <= 0:
            return 0.0
        if use_current:
            price = b.get('current_price_rub') or b.get('manual_price_rub') or 0
        else:
            price = pos['avg_price'] or 0
        return price * qty

    def _stock_value(self, s, use_current):
        pos = db.get_stock_position(s['id'])
        qty = pos['qty']
        if qty <= 0:
            return 0.0
        if use_current:
            price = s.get('current_price') or s.get('manual_price') or 0
        else:
            price = pos['avg_price'] or 0
        return price * qty

    # ── Активы ──
    def _collect_assets(self, use_current):
        stocks_total = sum(self._stock_value(s, use_current)
                           for s in db.get_stocks())
        gos = corp_rub = corp_curr = 0.0
        for b in db.get_bonds():
            total = self._bond_value(b, use_current)
            if total <= 0:
                continue
            btype = b.get('bond_type', 'Корп')
            ctype = (b.get('currency_type') or 'RUB').upper()
            if btype in ('Гос', 'Муниц'):
                gos += total
            elif ctype == 'RUB':
                corp_rub += total
            else:
                corp_curr += total
        return {
            'Акции': stocks_total,
            'ОФЗ / Муниципальные': gos,
            'Облигации РФ — Корпоративные': corp_rub,
            'Облигации — Валютные корпоративные': corp_curr,
            'Свободные средства': db.get_free_cash(),
        }

    def _aggregate_assets(self, base, level):
        if level == 'Подробно':
            return dict(base)
        if level == 'Укрупненно':
            return {
                'Акции': base['Акции'],
                'Облигации РФ': (base['ОФЗ / Муниципальные']
                                 + base['Облигации РФ — Корпоративные']),
                'Облигации валютные': base['Облигации — Валютные корпоративные'],
                'Свободные средства': base['Свободные средства'],
            }
        return {
            'Акции': base['Акции'],
            'Облигации': (base['ОФЗ / Муниципальные']
                          + base['Облигации РФ — Корпоративные']
                          + base['Облигации — Валютные корпоративные']),
            'Свободные средства': base['Свободные средства'],
        }

    def _collect_by_currency(self, use_current):
        result = defaultdict(float)
        for b in db.get_bonds():
            total = self._bond_value(b, use_current)
            if total <= 0:
                continue
            currency = (b.get('currency_type') or 'RUB').upper()
            result[currency] += total
        stocks_total = sum(self._stock_value(s, use_current)
                           for s in db.get_stocks())
        if stocks_total:
            result['RUB'] += stocks_total
        return dict(result)

    def _collect_by_account(self, use_current):
        osn = iis = stocks = 0.0
        for b in db.get_bonds():
            total = self._bond_value(b, use_current)
            if total <= 0:
                continue
            if b.get('account') == 'ИИС':
                iis += total
            else:
                osn += total
        for s in db.get_stocks():
            stocks += self._stock_value(s, use_current)
        return {
            'Облигации (ОСН)': osn,
            'ИИС': iis,
            'Акции': stocks,
        }

    def _collect_bonds_by_amortization(self, use_current):
        with_am = without = 0.0
        for b in db.get_bonds():
            total = self._bond_value(b, use_current)
            if total <= 0:
                continue
            if b.get('amortization'):
                with_am += total
            else:
                without += total
        return {'С амортизацией': with_am, 'Без амортизации': without}

    def _collect_bonds_by_offer(self, use_current):
        with_off = without = 0.0
        for b in db.get_bonds():
            total = self._bond_value(b, use_current)
            if total <= 0:
                continue
            if b.get('offer'):
                with_off += total
            else:
                without += total
        return {'С офертой': with_off, 'Без оферты': without}

    def _collect_bonds_by_coupon_type(self, use_current):
        fix = flo = 0.0
        for b in db.get_bonds():
            total = self._bond_value(b, use_current)
            if total <= 0:
                continue
            if b.get('coupon_type') == 'Флоат':
                flo += total
            else:
                fix += total
        return {'Фиксированный': fix, 'Плавающий': flo}

    def _collect_bonds_by_type(self, use_current):
        corp = gos = mun = 0.0
        for b in db.get_bonds():
            total = self._bond_value(b, use_current)
            if total <= 0:
                continue
            btype = b.get('bond_type', 'Корп')
            if btype == 'Гос':
                gos += total
            elif btype == 'Муниц':
                mun += total
            else:
                corp += total
        return {
            'Корпоративные': corp,
            'Государственные': gos,
            'Муниципальные': mun,
        }

    def _collect_stocks_by_dividends(self, use_current):
        div = nodiv = 0.0
        for s in db.get_stocks():
            total = self._stock_value(s, use_current)
            if total <= 0:
                continue
            if s.get('has_dividends'):
                div += total
            else:
                nodiv += total
        return {'С дивидендами': div, 'Без дивидендов': nodiv}

    # ── Финансовый результат по инструментам ──
    def _collect_financial_by_instrument(self):
        result = {}

        bonds = sum(db.get_bond_position(b['id'])['total_result']
                    for b in db.get_bonds())
        result['Облигации'] = bonds

        stocks = sum(db.get_stock_position(s['id'])['total_result']
                     for s in db.get_stocks())
        result['Акции'] = stocks

        options = sum(db.get_option_position(o['id'])['total_result']
                      for o in db.get_options())
        result['Опционы'] = options

        futures = sum(db.get_future_position(f['id'])['total_result']
                      for f in db.get_futures())
        result['Фьючерсы'] = futures

        return result

    # ── Топ-10 лучших/худших ──
    def _collect_top(self, instrument: str, worst: bool):
        """
        Возвращает словарь {name: result} для топ-10 по инструменту.
        Если instrument == 'Все' — собираем всё подряд и сортируем.
        """
        items = []

        def _add(name, result):
            items.append((name, result))

        if instrument in ('Облигации', 'Все'):
            for b in db.get_bonds():
                pos = db.get_bond_position(b['id'])
                if pos['total_result'] == 0 and pos['qty'] == 0 and not pos['blocks']:
                    continue
                name = b['name'] or b['ticker']
                _add(f"[Обл] {name}", pos['total_result'])

        if instrument in ('Акции', 'Все'):
            for s in db.get_stocks():
                pos = db.get_stock_position(s['id'])
                if pos['total_result'] == 0 and pos['qty'] == 0 and not pos['blocks']:
                    continue
                name = s['name'] or s['ticker']
                _add(f"[Акц] {name}", pos['total_result'])

        if instrument in ('Опционы', 'Все'):
            for o in db.get_options():
                pos = db.get_option_position(o['id'])
                if pos['total_result'] == 0 and pos['qty'] == 0 and not pos['blocks']:
                    continue
                name = f"{o['base_asset']} {o['option_type']}"
                _add(f"[Опц] {name}", pos['total_result'])

        if instrument in ('Фьючерсы', 'Все'):
            for f in db.get_futures():
                pos = db.get_future_position(f['id'])
                if pos['total_result'] == 0 and pos['qty'] == 0 and not pos['blocks']:
                    continue
                name = f['base_asset'] or '—'
                _add(f"[Фьюч] {name}", pos['total_result'])

        if worst:
            # Только отрицательные — если минусовых меньше 10, берём сколько есть
            items = [x for x in items if x[1] < 0]
            items.sort(key=lambda x: x[1])           # по возрастанию
            items = items[:10]
        else:
            # Только положительные — если плюсовых меньше 10, берём сколько есть
            items = [x for x in items if x[1] > 0]
            items.sort(key=lambda x: -x[1])          # по убыванию
            items = items[:10]

        return {name: val for name, val in items}

    # ─────────────── Диспетчер ───────────────
    def _collect(self, section, use_current, detail_value):
        if section == 'Распределение по активам':
            base = self._collect_assets(use_current)
            return self._aggregate_assets(base, detail_value)
        if section == 'Распределение по валюте':
            return self._collect_by_currency(use_current)
        if section == 'Распределение по счетам':
            return self._collect_by_account(use_current)
        if section == 'Облигации — амортизация':
            return self._collect_bonds_by_amortization(use_current)
        if section == 'Облигации — оферты':
            return self._collect_bonds_by_offer(use_current)
        if section == 'Облигации — тип купона':
            return self._collect_bonds_by_coupon_type(use_current)
        if section == 'Облигации — тип облигации':
            return self._collect_bonds_by_type(use_current)
        if section == 'Акции — дивиденды':
            return self._collect_stocks_by_dividends(use_current)
        if section == 'Финансовый результат по инструментам':
            return self._collect_financial_by_instrument()
        if section == 'Лучшие результаты':
            return self._collect_top(detail_value or 'Все', worst=False)
        if section == 'Худшие результаты':
            return self._collect_top(detail_value or 'Все', worst=True)
        return {}

    # ─────────────── Отрисовка ───────────────
    def refresh(self):
        t = _t()
        section = self.section_combo.currentText()
        cfg = SECTIONS_CONFIG.get(section, {})

        # Проверяем, нужен ли "Расчёт" для этого раздела
        show_calc = cfg.get('calc', False)
        use_current = (self.calc_combo.currentText() == "По текущим") if show_calc else False

        # Значение detail
        detail_items = cfg.get('detail')
        detail_value = self.detail_combo.currentText() if detail_items else None

        data = self._collect(section, use_current, detail_value)
        # Для "финансового результата" и "топ-10" нули оставляем
        preserve_negative = section in (
            'Финансовый результат по инструментам',
            'Лучшие результаты',
            'Худшие результаты',
        )
        if not preserve_negative:
            data = {k: v for k, v in data.items() if v and v > 0}

        if not data:
            self.summary.setText("Нет данных для отображения")
            self.table.setRowCount(0)
            self.figure.clear()
            self.canvas.draw()
            return

        # Для топ-10 итог считаем только по положительным значениям
        if preserve_negative:
            total = sum(data.values())
        else:
            total = sum(data.values())

        # Таблица
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(data))

        # Сортируем: для топ-10 и фин.результата — как есть, иначе по убыванию
        if section in ('Лучшие результаты', 'Худшие результаты'):
            items_sorted = list(data.items())
        else:
            items_sorted = sorted(data.items(), key=lambda x: -x[1])

        for i, (name, value) in enumerate(items_sorted):
            self.table.setItem(i, 0, QTableWidgetItem(name))

            amt = QTableWidgetItem(f"{_fmt(value)} ₽")
            amt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if value >= 0:
                amt.setForeground(QColor(COLOR_POS))
            else:
                amt.setForeground(QColor(COLOR_NEG))
            self.table.setItem(i, 1, amt)

            pct = (value / total * 100) if total != 0 else 0
            pct_item = QTableWidgetItem(f"{pct:+.2f}%" if total != 0 else '—')
            pct_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            pct_item.setForeground(QColor(t['primary']))
            f = pct_item.font(); f.setBold(True); pct_item.setFont(f)
            self.table.setItem(i, 2, pct_item)

        # Итого
        total_row = len(data)
        self.table.setRowCount(total_row + 1)
        t_name = QTableWidgetItem("ИТОГО")
        f = t_name.font(); f.setBold(True); t_name.setFont(f)
        t_name.setBackground(QColor(t['primary_lt']))
        t_name.setForeground(QColor(t['primary']))
        self.table.setItem(total_row, 0, t_name)

        t_amt = QTableWidgetItem(f"{_fmt_signed(total)} ₽")
        t_amt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        f = t_amt.font(); f.setBold(True); t_amt.setFont(f)
        t_amt.setBackground(QColor(t['primary_lt']))
        if total >= 0:
            t_amt.setForeground(QColor(t['primary']))
        else:
            t_amt.setForeground(QColor(COLOR_NEG))
        self.table.setItem(total_row, 1, t_amt)

        t_pct = QTableWidgetItem("—")
        t_pct.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        f = t_pct.font(); f.setBold(True); t_pct.setFont(f)
        t_pct.setBackground(QColor(t['primary_lt']))
        t_pct.setForeground(QColor(t['primary']))
        self.table.setItem(total_row, 2, t_pct)

        self.table.setSortingEnabled(True)
        _center_all_cells_report(self.table, skip_columns=[0])

        # Сводка
        count_label = ("Показано"
                       if section in ('Лучшие результаты', 'Худшие результаты')
                       else "Категорий")
        parts = [
            f"Общая сумма: <b>{_fmt_signed(total)} ₽</b>",
            f"{count_label}: <b>{len(data)}</b>",
        ]
        if show_calc:
            parts.append(f"Расчёт: <b>{self.calc_combo.currentText().lower()}</b>")
        if detail_items:
            parts.append(f"Раздел: <b>{detail_value.lower()}</b>")
        self.summary.setText("  ·  ".join(parts))

        # Диаграмма
        if section == 'Финансовый результат по инструментам':
            self._draw_bar_chart(data, total, section, detail_value, use_current)
        else:
            # Круговая — только если все значения ≥ 0
            has_negative = any(v < 0 for v in data.values())
            if has_negative or total <= 0:
                self.figure.clear()
                ax = self.figure.add_subplot(111)
                ax.text(0.5, 0.5,
                        "Диаграмма недоступна\n(есть отрицательные значения)",
                        ha='center', va='center', fontsize=12,
                        color='#94A3B8')
                ax.axis('off')
                self.canvas.draw()
            else:
                self._draw_pie(data, total, section, detail_value,
                               use_current)
            
        # Восстанавливаем ширины
        from ui.main_window import _restore_column_widths, _bind_column_width_save
        _restore_column_widths(self.table)   

    def export_excel(self):
        from ui.excel_export import export_page_to_excel
        if export_page_to_excel(self.table, self, "Отчёт"):
            QMessageBox.information(self, "Экспорт", "Файл сохранён")        

    def _draw_pie(self, data, total, section, detail_value, use_current):
        t = _t()
        self.figure.clear()
        self.figure.patch.set_facecolor(t['card'])
        ax = self.figure.add_subplot(111)
        ax.set_facecolor(t['card'])

        # Ограничиваем круг до топ-15
        items = sorted(data.items(), key=lambda x: -x[1])[:15]
        labels = [k for k, _ in items]
        values = [v for _, v in items]
        colors = PIE_COLORS[:len(labels)]

        def _autopct(pct):
            return f"{pct:.1f}%" if pct >= 4 else ''

        wedges, texts, autotexts = ax.pie(
            values,
            colors=colors,
            autopct=_autopct,
            startangle=90,
            textprops={'color': 'white', 'fontweight': 'bold', 'fontsize': 10},
            wedgeprops={'edgecolor': 'white', 'linewidth': 1.5},
        )

        legend_labels = [
            f"{name} — {_fmt(value)} ₽ ({value / total * 100:.1f}%)"
            for name, value in zip(labels, values)
        ]
        ax.legend(
            wedges, legend_labels,
            loc='upper center',
            bbox_to_anchor=(0.5, -0.02),
            ncol=1,
            frameon=False,
            fontsize=9,
            labelcolor=t['text'],
        )

        subtitle_parts = []
        if SECTIONS_CONFIG.get(section, {}).get('calc'):
            subtitle_parts.append(self.calc_combo.currentText().lower())
        if detail_value:
            subtitle_parts.append(detail_value.lower())

        title = section
        if subtitle_parts:
            title += f"\n({', '.join(subtitle_parts)})"

        ax.set_title(title, fontsize=13, fontweight='bold',
                     pad=16, color=t['text'])
        ax.axis('equal')

        self.figure.tight_layout()
        self.canvas.draw()
        
    def _draw_bar_chart(self, data, total, section, detail_value,
                        use_current):
        """Вертикальная гистограмма с цифрами над столбиками."""
        t = _t()
        self.figure.clear()
        self.figure.patch.set_facecolor(t['card'])
        ax = self.figure.add_subplot(111)
        ax.set_facecolor(t['card'])

        # Сортируем по убыванию — самое «плюсовое» слева
        items = sorted(data.items(), key=lambda x: -x[1])
        labels = [k for k, _ in items]
        values = [v for _, v in items]

        # Цвета: зелёный для плюса, красный для минуса
        colors = [COLOR_POS if v >= 0 else COLOR_NEG for v in values]

        bars = ax.bar(range(len(labels)), values,
                      color=colors, width=0.6)

        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, fontsize=10, color=t['text'])
        ax.tick_params(axis='y', colors=t['text'])
        ax.axhline(0, color=t['text_muted'], linewidth=0.8)

        # Подписи с суммами — крупно и жирно
        vmax = max(abs(v) for v in values) if values else 1
        offset = vmax * 0.04
        for bar, val in zip(bars, values):
            h = bar.get_height()
            if val >= 0:
                y = h + offset
                va = 'bottom'
            else:
                y = h - offset
                va = 'top'
            ax.text(bar.get_x() + bar.get_width() / 2, y,
                    f"{_fmt_signed(val)} ₽",
                    ha='center', va=va,
                    fontsize=11, fontweight='bold',
                    color=COLOR_POS if val >= 0 else COLOR_NEG)

        ax.set_title(section, fontsize=13, fontweight='bold',
                     pad=16, color=t['text'])

        # Чистые рамки
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        ax.spines['left'].set_color(t['border'])
        ax.spines['bottom'].set_color(t['border'])
        ax.grid(axis='y', color=t['border'], linestyle='--', alpha=0.5)
        ax.set_axisbelow(True)

        self.figure.tight_layout()
        self.canvas.draw()