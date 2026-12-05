"""Вкладка 'Настройки' — 7 шрифтов, столбцы, логика, бэкапы."""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QSpinBox, QDoubleSpinBox, QCheckBox, QLineEdit, QPushButton,
    QMessageBox, QScrollArea, QLabel, QGridLayout,
    QRadioButton, QButtonGroup
)
from PyQt6.QtCore import Qt

from settings import settings


BOND_COLUMNS = [
    ('num',           '№'),
    ('name',          'Наименование'),
    ('ticker',        'Тикер'),
    ('issue_date',    'Дата выпуска'),
    ('maturity_date', 'Дата погашения'),
    ('years_left',    'Осталось лет'),
    ('amortization',  'Амортизация'),
    ('offer',         'Оферта'),
    ('coupon_type',   'Тип купона'),
    ('bond_type',     'Тип облигации'),
    ('rating',        'Рейтинг'),
    ('currency',      'Валюта'),
    ('nominal',       'Номинал'),    
    ('coupon_rub',    'Купон ₽'),
    ('coupon_pct',    'Купон %'),
    ('price_avg',     'Цена средняя'),
    ('price_current', 'Цена текущая'),
    ('sum_buy',       'Сумма закупки'),
    ('share',         'Доля'),
    ('sum_current',   'Сумма текущая'),
    ('delta_rub',     'Δ ₽'),
    ('delta_pct',     'Δ %'),
    ('source',        'Источник'),
    ('reg_number',    'Рег. номер'),
]

STOCK_COLUMNS = [
    ('num',           '№'),
    ('name',          'Наименование'),
    ('ticker',        'Тикер'),
    ('price_avg',     'Цена средняя'),
    ('price_current', 'Цена текущая'),
    ('sum_buy',       'Сумма закупки'),
    ('share',         'Доля'),
    ('sum_current',   'Сумма текущая'),
    ('delta_rub',     'Δ ₽'),
    ('delta_pct',     'Δ %'),
    ('qty',           'Остаток'),
    ('total_result',  'Результат'),
    ('dividends',     'Дивиденды'),
    ('source',        'Источник'),
]

FUND_COLUMNS = [
    ('num',           '№'),
    ('name',          'Наименование'),
    ('ticker',        'Тикер'),
    ('price_avg',     'Цена средняя'),
    ('price_current', 'Цена текущая'),
    ('sum_buy',       'Сумма закупки'),
    ('sum_current',   'Сумма текущая'),
    ('delta_rub',     'Δ ₽'),
    ('delta_pct',     'Δ %'),
    ('qty',           'Остаток'),
    ('total_result',  'Результат'),
    ('source',        'Источник'),
]


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    """QDoubleSpinBox, который НЕ реагирует на прокрутку колёсиком мыши.
    Значение меняется только стрелками или ручным вводом."""
    def wheelEvent(self, event):
        event.ignore()


class SettingsTab(QWidget):
    def __init__(self):
        super().__init__()
        self._widgets = {}
        self._col_checks = {}
        self._stock_col_checks = {}
        self._fund_col_checks = {}
        self._theme_radios = {}
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 14, 20, 14)
        outer.setSpacing(6)

        title = QLabel("НАСТРОЙКИ"); title.setObjectName("PageTitle")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll, 1)

        container = QWidget()
        scroll.setWidget(container)
        layout = QVBoxLayout(container)
        layout.setSpacing(14)

        layout.addWidget(self._build_fonts_group())
        layout.addWidget(self._build_theme_group())
        layout.addWidget(self._build_column_width_group())
        layout.addWidget(self._build_columns_group())
        layout.addWidget(self._build_stock_columns_group())
        layout.addWidget(self._build_fund_columns_group())
        layout.addWidget(self._build_bonds_extra_group())
        layout.addWidget(self._build_logic_group())
        layout.addWidget(self._build_profile_backup_group())
        layout.addWidget(self._build_market_refresh_group())
        layout.addWidget(self._build_api_group())
        layout.addStretch()

        btns = QHBoxLayout()

        btn_folder = QPushButton("📁 Открыть папку данных")
        btn_folder.clicked.connect(self._open_data_folder)
        btns.addWidget(btn_folder)

        btn_reset = QPushButton("Сбросить всё")
        btn_reset.clicked.connect(self._reset)
        btns.addWidget(btn_reset)

        btn_save = QPushButton("Сохранить")
        btn_save.setObjectName("Primary")
        btn_save.clicked.connect(self._save)
        btns.addWidget(btn_save)

        btn_save_restart = QPushButton("Сохранить и перезапустить")
        btn_save_restart.clicked.connect(self._save_and_restart)
        btns.addWidget(btn_save_restart)

        btns.addStretch()
        outer.addLayout(btns)

    # ═════════════════ Шрифты (7 блоков) ═════════════════
    def _build_fonts_group(self) -> QGroupBox:
        g = QGroupBox("Размеры шрифтов")
        form = QFormLayout(g)

        def add_spin(key, label, default=11):
            w = QSpinBox()
            w.setRange(8, 24)
            w.setSuffix(" pt")
            w.setValue(int(settings.get(key, default)))
            w.valueChanged.connect(self._on_font_changed)
            self._widgets[key] = w
            form.addRow(label, w)

        add_spin('font_sidebar_size',
                 'Боковое меню:', 12)
        add_spin('font_value_size',
                 'Основное заполняемое поле (таблицы):', 11)
        add_spin('font_result_size',
                 'Правый блок с результатом:', 11)
        add_spin('font_topbar_size',
                 'Верхний блок с тремя виджетами:', 10)
        add_spin('font_button_size',
                 'Блок кнопок:', 11)
        add_spin('font_header_size',
                 'Название таблиц:', 10)
        add_spin('font_info_size',
                 'Правый блок с доп. информацией:', 11)

        hint = QLabel("Изменения применяются мгновенно.")
        hint.setStyleSheet(
            "color: #94A3B8; font-size: 11px; font-style: italic;")
        form.addRow("", hint)

        return g

    # ═════════════════ Отображение ═════════════════
    def _build_display_group(self) -> QGroupBox:
        g = QGroupBox("Отображение")
        form = QFormLayout(g)

        w = QCheckBox("Разграничить разными шрифтами Флоатеры и Фиксы")
        w.setChecked(settings.get('floater_distinct_font', False))
        w.stateChanged.connect(self._on_display_changed)
        self._widgets['floater_distinct_font'] = w
        form.addRow("", w)

        w = QCheckBox("Нумеровать строки с ведущими нулями (01, 02, ...)")
        w.setChecked(settings.get('show_row_numbers_with_zeros', True))
        self._widgets['show_row_numbers_with_zeros'] = w
        form.addRow("", w)

        return g

    # ═════════════════ Ширина столбцов ═════════════════
    def _build_column_width_group(self) -> QGroupBox:
        g = QGroupBox("Ширина столбцов таблиц")
        v = QVBoxLayout(g)

        hint = QLabel("Как подгонять ширину столбцов при отрисовке таблиц.")
        hint.setStyleSheet("color: #64748B; padding-bottom: 6px;")
        hint.setWordWrap(True)
        v.addWidget(hint)

        self._width_group = QButtonGroup(self)

        self.rb_auto = QRadioButton(
            "Автоматически подгонять под самую длинную строку")

        self.rb_manual = QRadioButton(
            "Ручной подгон с правой фиксацией (ширина сохранится при закрытии)")

        self.rb_right_fixed = QRadioButton(
            "Свободный ручной подгон (ширина сохранится при закрытии)")

        mode = settings.get('column_resize_mode', 'accordion')
        auto = settings.get('auto_column_width', True)
        if auto:
            self.rb_auto.setChecked(True)
        elif mode == 'right_fixed':
            self.rb_right_fixed.setChecked(True)
        else:
            self.rb_manual.setChecked(True)

        self._width_group.addButton(self.rb_auto, 0)
        self._width_group.addButton(self.rb_manual, 1)
        self._width_group.addButton(self.rb_right_fixed, 2)

        v.addWidget(self.rb_auto)
        v.addWidget(self.rb_manual)
        v.addWidget(self.rb_right_fixed)

        return g

    # ═════════════════ Столбцы облигаций ═════════════════
    def _build_columns_group(self) -> QGroupBox:
        g = QGroupBox("Столбцы таблицы Облигаций")
        v = QVBoxLayout(g)

        hint = QLabel("Снимите галочку, чтобы скрыть столбец. "
                      "Изменения применяются после сохранения и перезапуска.")
        hint.setStyleSheet("color: #64748B; padding-bottom: 6px;")
        hint.setWordWrap(True)
        v.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(4)

        for i, (key, label) in enumerate(BOND_COLUMNS):
            chk = QCheckBox(label)
            chk.setChecked(settings.is_bond_column_visible(key))
            self._col_checks[key] = chk
            grid.addWidget(chk, i // 3, i % 3)

        v.addLayout(grid)

        btns = QHBoxLayout()
        btn_all = QPushButton("Показать все")
        btn_all.clicked.connect(lambda: self._set_all_columns(True))
        btns.addWidget(btn_all)
        btn_none = QPushButton("Скрыть все")
        btn_none.clicked.connect(lambda: self._set_all_columns(False))
        btns.addWidget(btn_none)
        btns.addStretch()
        v.addLayout(btns)

        return g

    def _set_all_columns(self, value: bool):
        for chk in self._col_checks.values():
            chk.setChecked(value)

    # ═════════════════ Столбцы акций ═════════════════
    def _build_stock_columns_group(self) -> QGroupBox:
        g = QGroupBox("Столбцы таблицы Акций")
        v = QVBoxLayout(g)

        hint = QLabel("Снимите галочку, чтобы скрыть столбец.")
        hint.setStyleSheet("color: #64748B; padding-bottom: 6px;")
        hint.setWordWrap(True)
        v.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(4)

        for i, (key, label) in enumerate(STOCK_COLUMNS):
            chk = QCheckBox(label)
            chk.setChecked(settings.is_stock_column_visible(key))
            self._stock_col_checks[key] = chk
            grid.addWidget(chk, i // 3, i % 3)

        v.addLayout(grid)

        btns = QHBoxLayout()
        btn_all = QPushButton("Показать все")
        btn_all.clicked.connect(lambda: self._set_all_stock_columns(True))
        btns.addWidget(btn_all)
        btn_none = QPushButton("Скрыть все")
        btn_none.clicked.connect(lambda: self._set_all_stock_columns(False))
        btns.addWidget(btn_none)
        btns.addStretch()
        v.addLayout(btns)

        return g

    def _set_all_stock_columns(self, value: bool):
        for chk in self._stock_col_checks.values():
            chk.setChecked(value)
            
    def _build_fund_columns_group(self) -> QGroupBox:
        g = QGroupBox("Столбцы таблицы Фондов")
        v = QVBoxLayout(g)

        hint = QLabel("Снимите галочку, чтобы скрыть столбец.")
        hint.setStyleSheet("color: #64748B; padding-bottom: 6px;")
        hint.setWordWrap(True)
        v.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(4)

        for i, (key, label) in enumerate(FUND_COLUMNS):
            chk = QCheckBox(label)
            chk.setChecked(settings.is_fund_column_visible(key))
            self._fund_col_checks[key] = chk
            grid.addWidget(chk, i // 3, i % 3)

        v.addLayout(grid)

        btns = QHBoxLayout()
        btn_all = QPushButton("Показать все")
        btn_all.clicked.connect(lambda: self._set_all_fund_columns(True))
        btns.addWidget(btn_all)
        btn_none = QPushButton("Скрыть все")
        btn_none.clicked.connect(lambda: self._set_all_fund_columns(False))
        btns.addWidget(btn_none)
        btns.addStretch()
        v.addLayout(btns)

        return g

    def _set_all_fund_columns(self, value: bool):
        for chk in self._fund_col_checks.values():
            chk.setChecked(value)            

    # ═════════════════ Обновление доп. данных облигаций ═════════════════
    def _build_bonds_extra_group(self) -> QGroupBox:
        g = QGroupBox("Обновление дополнительных данных (Облигации)")
        v = QVBoxLayout(g)

        hint = QLabel(
            "Галочки управляют кнопкой «Обновить доп. данные» на панели "
            "в разделе Облигации. Кнопки ниже работают независимо от галочек.")
        hint.setStyleSheet("color: #64748B; padding-bottom: 6px;")
        hint.setWordWrap(True)
        v.addWidget(hint)

        self._chk_show_extra = QCheckBox(
            "Показывать кнопку «Обновить доп. данные» на панели в Облигациях")
        self._chk_show_extra.setChecked(
            settings.get('bonds_show_extra_button', True))
        self._chk_show_extra.stateChanged.connect(self._on_extra_toggled)
        v.addWidget(self._chk_show_extra)

        self._chk_extra_coupons = QCheckBox("Обновлять купоны")
        self._chk_extra_coupons.setChecked(
            settings.get('bonds_extra_coupons', True))
        v.addWidget(self._chk_extra_coupons)

        self._chk_extra_offers = QCheckBox("Обновлять оферты")
        self._chk_extra_offers.setChecked(
            settings.get('bonds_extra_offers', True))
        v.addWidget(self._chk_extra_offers)

        self._chk_extra_amort = QCheckBox("Обновлять амортизации")
        self._chk_extra_amort.setChecked(
            settings.get('bonds_extra_amortizations', True))
        v.addWidget(self._chk_extra_amort)

        btns = QHBoxLayout()
        btn1 = QPushButton("Обновить купоны")
        btn1.clicked.connect(self._update_coupons_now)
        btns.addWidget(btn1)
        btn2 = QPushButton("Обновить оферты")
        btn2.clicked.connect(self._update_offers_now)
        btns.addWidget(btn2)
        btn3 = QPushButton("Обновить амортизации")
        btn3.clicked.connect(self._update_amort_now)
        btns.addWidget(btn3)
        btns.addStretch()
        v.addLayout(btns)

        self._on_extra_toggled()
        return g
        
    def _build_theme_group(self) -> QGroupBox:
        from ui.styles import THEMES

        g = QGroupBox("Тема оформления")
        v = QVBoxLayout(g)

        hint = QLabel(
            "Внешний вид приложения. Изменения применяются мгновенно."
        )
        hint.setStyleSheet("color: #64748B; padding-bottom: 6px;")
        hint.setWordWrap(True)
        v.addWidget(hint)

        self._theme_group = QButtonGroup(self)

        order = ['classic', 'modern', 'minimal', 'dark']
        descriptions = {
            'classic': 'Классический — светлый, синий акцент',
            'modern':  'Модерн — индиго, скруглённые углы',
            'minimal': 'Минимализм — строгий, монохром, светлое меню',
            'dark':    'Стильно — тёмная тема, светлый текст',
        }

        current = settings.get('theme', 'classic')
        self._theme_radios = {}

        for i, key in enumerate(order):
            name = descriptions.get(key, THEMES[key]['name'])
            rb = QRadioButton(name)
            rb.setChecked(key == current)
            rb.toggled.connect(self._on_theme_changed)
            self._theme_group.addButton(rb, i)
            self._theme_radios[key] = rb
            v.addWidget(rb)

        return g

    def _on_theme_changed(self):
        # Находим выбранную тему
        selected = None
        for key, rb in self._theme_radios.items():
            if rb.isChecked():
                selected = key
                break
        if not selected:
            return
        settings.set('theme', selected)
        # Применяем немедленно
        from PyQt6.QtWidgets import QApplication
        for w in QApplication.topLevelWidgets():
            if hasattr(w, 'apply_fonts'):
                w.apply_fonts()
                break        

    def _on_extra_toggled(self):
        show = self._chk_show_extra.isChecked()
        for chk in (self._chk_extra_coupons, self._chk_extra_offers,
                    self._chk_extra_amort):
            chk.setEnabled(show)
            if not show:
                chk.setChecked(False)

    def _update_coupons_now(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_bond_coupons()
            QMessageBox.information(self, "Купоны", f"Обновлено: {r['updated']}")
            self._reload_bonds_tab()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e))

    def _update_offers_now(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_bond_offers()
            QMessageBox.information(self, "Оферты", f"Обновлено: {r['updated']}")
            self._reload_bonds_tab()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e))

    def _update_amort_now(self):
        from services.market_data import MarketDataService
        try:
            r = MarketDataService().refresh_all_bond_amortizations()
            QMessageBox.information(self, "Амортизации",
                                    f"Обновлено: {r['updated']}")
            self._reload_bonds_tab()
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", str(e))

    def _reload_bonds_tab(self):
        parent = self.parent()
        while parent and not hasattr(parent, 'pages'):
            parent = parent.parent()
        if parent:
            for page in parent.pages:
                if page.__class__.__name__ == 'BondsPage':
                    if hasattr(page, 'refresh'):
                        page.refresh()
                    break

    # ═════════════════ Логика ═════════════════
    def _build_logic_group(self) -> QGroupBox:
        g = QGroupBox("Логика")
        form = QFormLayout(g)

        # ← Специальный спиннер, который не крутится колёсиком мыши
        w = NoWheelDoubleSpinBox()
        w.setRange(0, 1)
        w.setSingleStep(0.01)
        w.setDecimals(3)
        w.setValue(float(settings.get('tax_rate', 0.13)))
        self._widgets['tax_rate'] = w
        form.addRow("Ставка НДФЛ:", w)

        w = QCheckBox("ИИС не облагается налогом")
        w.setChecked(settings.get('iis_tax_free', True))
        self._widgets['iis_tax_free'] = w
        form.addRow("", w)

        w = QCheckBox("Автоматически архивировать при нулевом остатке")
        w.setChecked(settings.get('auto_archive_on_zero', True))
        self._widgets['auto_archive_on_zero'] = w
        form.addRow("", w)

        return g

    # ═════════════════ API ═════════════════
    def _build_profile_backup_group(self):
        group = QGroupBox('Резервные копии профиля')
        layout = QVBoxLayout(group)
        automatic = QCheckBox('Автоматически создавать копию профиля при запуске')
        automatic.setChecked(settings.get('backup_on_startup', True))
        self._widgets['backup_on_startup'] = automatic
        layout.addWidget(automatic)
        hint = QLabel('Основной режим — автоматический: база, настройки и защищённые токены. '
                      'Ручное создание, проверка и восстановление доступны отдельно.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        button = QPushButton('Резервные копии профиля…')
        button.clicked.connect(self._make_backup_now)
        layout.addWidget(button)
        return group

    def _build_market_refresh_group(self) -> QGroupBox:
        g = QGroupBox("Автоматическое обновление цен")
        form = QFormLayout(g)

        enabled = QCheckBox(
            "Обновлять автоматически при запуске и во время работы")
        enabled.setChecked(settings.get('auto_refresh_on_startup', True))
        self._widgets['auto_refresh_on_startup'] = enabled
        form.addRow("", enabled)

        interval = QSpinBox()
        interval.setRange(15, 1440)
        interval.setSingleStep(15)
        interval.setSuffix(" мин")
        interval.setValue(int(settings.get('auto_refresh_interval_min', 60)))
        self._widgets['auto_refresh_interval_min'] = interval
        form.addRow("Интервал:", interval)

        hint = QLabel(
            "Обновляются цены через MOEX и курсы ЦБ, пока приложение открыто. "
            "Брокерские операции и выплаты этим обновлением не загружаются.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #64748B; padding: 3px 0;")
        form.addRow("", hint)
        return g

    # ═════════════════ API ═════════════════
    def _build_api_group(self) -> QGroupBox:
        g = QGroupBox("API")
        form = QFormLayout(g)

        w = QCheckBox("Использовать MOEX ISS")
        w.setChecked(settings.get('enable_moex', True))
        self._widgets['enable_moex'] = w
        form.addRow("", w)

        w = QCheckBox("Использовать SPB Exchange (ALOR)")
        w.setChecked(settings.get('enable_spbex', False))
        self._widgets['enable_spbex'] = w
        form.addRow("", w)

        w = QLineEdit(settings.get('alor_token', ''))
        w.setEchoMode(QLineEdit.EchoMode.Password)
        w.setPlaceholderText("Bearer-токен ALOR (для SPBEX)")
        self._widgets['alor_token'] = w
        form.addRow("ALOR токен:", w)

        return g

    # ═════════════════ Обработчики ═════════════════
    def _on_font_changed(self):
        font_keys = ('font_sidebar_size', 'font_value_size', 'font_result_size',
                     'font_topbar_size', 'font_button_size',
                     'font_header_size', 'font_info_size')
        for key in font_keys:
            if key in self._widgets:
                settings.set(key, self._widgets[key].value())

        from PyQt6.QtWidgets import QApplication
        for w in QApplication.topLevelWidgets():
            if hasattr(w, 'apply_fonts'):
                w.apply_fonts()
                break

    def _on_display_changed(self):
        for key in ('floater_distinct_font',):
            if key in self._widgets:
                settings.set(key, self._widgets[key].isChecked())

    # ═════════════════ Действия ═════════════════
    def _save(self):
        if settings.read_only:
            QMessageBox.warning(self, 'Настройки',
                                'Сейчас открыт просмотр без записи. Настройки не сохранены.')
            return False
        values = {}
        for key, widget in self._widgets.items():
            if isinstance(widget, QCheckBox):
                values[key] = widget.isChecked()
            elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                values[key] = widget.value()
            elif isinstance(widget, QLineEdit):
                values[key] = widget.text()

        for setting_key, checks in (
            ('visible_bond_columns', self._col_checks),
            ('visible_stock_columns', self._stock_col_checks),
            ('visible_fund_columns', self._fund_col_checks),
        ):
            # Keep existing order and unknown/future columns, like the old setters.
            current = settings.get(setting_key, [])
            for key, checkbox in checks.items():
                if checkbox.isChecked() and key not in current:
                    current.append(key)
                elif not checkbox.isChecked() and key in current:
                    current.remove(key)
            values[setting_key] = current

        values['auto_column_width'] = self.rb_auto.isChecked()
        values['column_resize_mode'] = ('right_fixed'
                                       if self.rb_right_fixed.isChecked() else 'accordion')
        values.update({
            'bonds_show_extra_button': self._chk_show_extra.isChecked(),
            'bonds_extra_coupons': self._chk_extra_coupons.isChecked(),
            'bonds_extra_offers': self._chk_extra_offers.isChecked(),
            'bonds_extra_amortizations': self._chk_extra_amort.isChecked(),
        })
        try:
            settings.update(values)
        except (OSError, TypeError, ValueError):
            # Do not expose a token or JSON value in a serialization error message.
            QMessageBox.warning(self, 'Настройки',
                                'Не удалось сохранить изменения. Ранее сохранённый файл не заменён. '
                                'Проверьте доступ к папке данных.')
            return False

        parent = self.parent()
        while parent and not hasattr(parent, 'apply_column_visibility'):
            parent = parent.parent()
        if parent:
            parent.apply_column_visibility()
        QMessageBox.information(self, 'Настройки', 'Сохранено')
        return True

    def _save_and_restart(self):
        if not self._save():
            return
        QMessageBox.information(
            self, 'Готово',
            'Настройки сохранены.\n'
            'Перезапустите приложение, чтобы применились все изменения.')

    def _reset(self):
        if QMessageBox.question(
            self, "Сброс",
            "Сбросить все настройки к значениям по умолчанию?"
        ) == QMessageBox.StandardButton.Yes:
            settings.reset()
            QMessageBox.information(self, "Готово", "Перезапустите приложение.")

    def _make_backup_now(self):
        from runtime.bootstrap import get_context
        from ui.profile_backup_dialog import show_profile_backups
        show_profile_backups(self, get_context())

    def _open_data_folder(self):
        import subprocess
        import sys
        from runtime.bootstrap import get_context
        context = get_context()
        folder = context.config.data_dir
        if not folder.is_dir():
            QMessageBox.warning(self, 'Данные', 'Папка данных не существует')
            return
        if sys.platform == 'win32':
            subprocess.run(['explorer', str(folder)])
        elif sys.platform == 'darwin':
            subprocess.run(['open', str(folder)])
        else:
            subprocess.run(['xdg-open', str(folder)])
