"""Native Companion shell using the existing application runtime."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QByteArray, QEvent, Qt, QSize, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget, QWidgetAction, QGraphicsDropShadowEffect,
)

from features.portfolio.account_summary import cash_ledger
from features.fx_history import FxHistory, history_path
from ui.dropdown import BelowComboBox
from ui.companion import (archive_button, archive_heading, archive_label_colors, archive_material,
                          backdrop, botanical_pixmap, is_archive, is_companion)
from ui.companion_art import ArchiveChapter, ArchiveSpine, icon
from ui.companion_reports import CompanionReports
from ui.companion_holdings import CompanionHoldings
from ui.horizon import TOKENS
from ui.horizon_tabs import HorizonTabs
from ui.monitoring_shell import MonitoringShell
from ui.responsive_tables import CompanionTableWidths


class CompanionWindow(MonitoringShell):
    """New chrome and report composition; classic pages keep their data adapters."""

    use_native_initial_geometry = True
    preferred_window_size = (1920, 1080)

    def show_startup(self):
        store = self.window_mode_store
        geometry = store.value('geometry') if store is not None else None
        restored = isinstance(geometry, QByteArray) and not geometry.isEmpty() and self.restoreGeometry(geometry)
        if not restored:
            area = self.screen().availableGeometry()
            self.resize(min(self.preferred_window_size[0], max(1, area.width() - 32)),
                        min(self.preferred_window_size[1], max(1, area.height() - 52)))
            frame = self.frameGeometry()
            frame.moveCenter(area.center())
            self.move(frame.topLeft())
        self.apply_window_mode(self.startup_window_mode())

    def _show_normal_window(self):
        self.showNormal()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and not self.isMinimized():
            self._last_window_mode = ('fullscreen' if self.isFullScreen() else
                                      'maximized' if self.isMaximized() else 'window')

    def __init__(self, context, *, broker_module_root=None, managed_broker=None, allow_archive=True,
                 broker_only=False, **kwargs):
        theme = context.settings.get('monitoring_theme', '')
        if not is_companion(theme) or not allow_archive and is_archive(theme):
            context.settings.set('monitoring_theme', 'companion' if theme == 'archive' else 'companion_light')
        super().__init__(context, **kwargs)
        self._allow_archive = allow_archive
        self.calendar_page = None
        self.extra_reports = None
        self._setting_mode = False
        self._appearance = 'archive' if is_archive(self.portfolio.theme.currentData()) else 'companion'
        self.income_page = None
        self.broker_sources = None
        self.managed_broker = managed_broker
        self.broker_only = broker_only
        self.managed_panel = None
        self.bank_workspace = None
        self.bank_dataset = None
        self.reference_task = None
        self.reference_timer = None
        self.current_screen = 'overview'
        self.broker_module_root = broker_module_root
        self.settings_scroll = None
        self._historical_root = self.takeCentralWidget()
        self._historical_root.setParent(self)
        self._historical_root.hide()
        root = QWidget()
        root.setObjectName('CpWindowCanvas')
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(18)
        self.global_header = QFrame()
        self.global_header.setObjectName('CpGlobalHeader')
        header = QHBoxLayout(self.global_header)
        header.setContentsMargins(16, 6, 16, 6)
        header.setSpacing(9)
        self.global_mark = QLabel()
        self.global_mark.setFixedSize(34, 34)
        header.addWidget(self.global_mark)
        self.brand = QLabel('JARVIS\nHub')
        self.brand.setObjectName('CpBrand')
        header.addWidget(self.brand)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFixedHeight(30)
        header.addWidget(line)
        self.global_modules = []
        for text, active, kind in (('Финансы', False, 'accounts'), ('Инвестиции', True, 'sprout'), ('Все приложения', False, 'grid')):
            module = QFrame()
            module.setObjectName('CpActiveModule' if active else 'CpGlobalModule')
            module_layout = QHBoxLayout(module)
            module_layout.setContentsMargins(10, 5, 10, 5)
            module_layout.setSpacing(6)
            mark = QLabel()
            mark.setFixedSize(25, 25)
            module_layout.addWidget(mark)
            label = QLabel(text)
            label.setObjectName('CpModuleLabel')
            module_layout.addWidget(label)
            self.global_modules.append((mark, kind, active))
            header.addWidget(module, alignment=Qt.AlignmentFlag.AlignVCenter)
        header.addStretch()
        theme = QLabel('Companion')
        self.theme_name = theme
        theme.setObjectName('CpThemeName')
        header.addWidget(theme)
        self.archive_appearance = BelowComboBox()
        self.archive_appearance.setObjectName('CpArchiveAppearance')
        self.archive_appearance.setAccessibleName('Оформление')
        self.archive_appearance.addItem('Архив ▾', 'archive')
        self.archive_appearance.addItem('Companion', 'companion')
        self.archive_appearance.activated.connect(
            lambda _: self._set_appearance(self.archive_appearance.currentData()))
        self.archive_appearance.hide()
        header.addWidget(self.archive_appearance)
        mode_group = QFrame()
        mode_group.setObjectName('CpModeGroup')
        modes = QHBoxLayout(mode_group)
        modes.setContentsMargins(3, 3, 3, 3)
        modes.setSpacing(2)
        self.mode_buttons = {}
        for key, title in (('light', 'Светлая'), ('dark', 'Тёмная')):
            button = QPushButton(title)
            button.setObjectName('CpMode')
            button.setMinimumWidth(76)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, mode=key: self._set_mode(mode))
            self.mode_buttons[key] = button
            modes.addWidget(button)
        header.addWidget(mode_group, alignment=Qt.AlignmentFlag.AlignVCenter)
        if managed_broker is not None:
            header.setSpacing(10)
            self.refresh_broker = QPushButton('Обновить\nСнимков нет')
            self.refresh_broker.setObjectName('CpRefresh')
            self.refresh_broker.setIconSize(QSize(18, 18))
            self.refresh_broker.setAccessibleName('Обновить все счета Т-Инвестиций')
            self.refresh_broker.setToolTip('Обновить все подключённые счета')
            self.refresh_broker.clicked.connect(self._refresh_managed_broker)
            self.refresh_broker.setMinimumHeight(42)
            self.refresh_broker.setMinimumWidth(125)
            header.addWidget(self.refresh_broker, alignment=Qt.AlignmentFlag.AlignVCenter)
            self.refresh_age_timer = QTimer(self)
            self.refresh_age_timer.setInterval(60_000)
            self.refresh_age_timer.timeout.connect(self._render_refresh_age)
            self.refresh_age_timer.start()
        outer.addWidget(self.global_header)
        shadow = QGraphicsDropShadowEffect(self.global_header)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(39, 34, 23, 22))
        self.global_header.setGraphicsEffect(shadow)
        body = QWidget()
        body.setObjectName('CpBody')
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(18)
        self.archive_spine = ArchiveSpine()
        self.archive_spine.hide()
        body_layout.addWidget(self.archive_spine)
        self.archive_return = QPushButton('← Инвестиции')
        self.archive_return.setObjectName('CpArchiveReturn')
        self.archive_return.clicked.connect(lambda: self._show_screen('overview'))
        self.archive_return.hide()
        header.insertWidget(2, self.archive_return)
        self.chrome_layouts = outer, body_layout, header
        self.screens.currentChanged.connect(self._sync_archive_chrome)
        self.side = QFrame()
        self.side.setObjectName('CpRail')
        self.side.setFixedWidth(288)
        side_layout = QVBoxLayout(self.side)
        side_layout.setContentsMargins(13, 18, 13, 12)
        side_layout.setSpacing(6)
        rail_heading = QHBoxLayout()
        self.rail_mark = QLabel()
        self.rail_mark.setFixedSize(29, 29)
        rail_heading.addWidget(self.rail_mark)
        self.rail_title = QLabel('Инвестиции')
        self.rail_title.setObjectName('CpRailTitle')
        rail_heading.addWidget(self.rail_title, 1)
        side_layout.addLayout(rail_heading)
        self.main_navigation = QWidget()
        self.main_navigation.setObjectName('CpNavigation')
        nav = QVBoxLayout(self.main_navigation)
        nav.setContentsMargins(0, 8, 0, 0)
        nav.setSpacing(4)
        self.local_buttons = {}
        for key, title in (('overview', 'Главная'), ('accounts', 'Счета'), ('portfolio', 'Портфель'),
                           ('income', 'Доход'), ('calendar', 'Календарь'), ('analytics', 'Отчёты')):
            button = self._nav_button(title, lambda checked=False, target=key: self._show_screen(target))
            button.setProperty('kind', key)
            nav.addWidget(button)
            self.local_buttons[key] = button
        for key, title in (('fx', 'Курсы валют'), ('settings', 'Настройки'), ('help', 'Справка')):
            button = self._nav_button(title, lambda checked=False, target=key: self._show_screen(target))
            button.setProperty('kind', key)
            nav.addWidget(button)
            self.local_buttons[key] = button
        self.classic_link = QPushButton('Открыть Classic ↗')
        self.classic_link.setObjectName('CpClassicLink')
        self.classic_link.setToolTip('Операции и данные в прежнем интерфейсе на отдельной копии')
        self.classic_link.clicked.connect(self._open_legacy)
        nav.addWidget(self.classic_link)
        nav.addStretch(1)
        self.navigation_scroll = QScrollArea()
        self.navigation_scroll.setObjectName('CpNavigationScroll')
        self.navigation_scroll.setWidgetResizable(True)
        self.navigation_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.navigation_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.navigation_scroll.setWidget(self.main_navigation)
        side_layout.addWidget(self.navigation_scroll, 1)
        if managed_broker is not None:
            self.data_source = BelowComboBox()
            self.data_source.setAccessibleName('Источник данных Портфеля, Счетов и отчётов')
            self.data_source.addItem('Т-Банк', True)
            self.data_source.setItemData(0, 'Последний сохранённый снимок Т-Банка', Qt.ItemDataRole.ToolTipRole)
            if self.portfolio.model.groups and not self.broker_only:
                self.data_source.addItem('Учёт + котировки', 'combined')
                self.data_source.addItem('Сохранённый учёт', False)
                if not managed_broker.accounts():
                    self.data_source.setCurrentIndex(self.data_source.findData(False))
            self.data_source.currentIndexChanged.connect(self._source_changed)
            side_layout.addWidget(self.data_source)
        self.profile_note = QLabel('Сохранённый портфель\nПросмотр отдельной копии')
        self.profile_note.setObjectName('CpProfileNote')
        self.profile_note.setWordWrap(True)
        side_layout.addWidget(self.profile_note)
        self.botanical = QLabel()
        self.botanical.setFixedHeight(100)
        self.botanical.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side_layout.addWidget(self.botanical)
        body_layout.addWidget(self.side)
        document = QWidget()
        document.setObjectName('CpDocumentStack')
        document_layout = QVBoxLayout(document)
        document_layout.setContentsMargins(0, 0, 0, 0)
        document_layout.setSpacing(0)
        self.archive_chapter = ArchiveChapter()
        self.archive_chapter.hide()
        document_layout.addWidget(self.archive_chapter)
        document_layout.addWidget(self.screens, 1)
        body_layout.addWidget(document, 1)
        outer.addWidget(body, 1)
        today = context.clock.now().astimezone(ZoneInfo(context.config.timezone)).date()
        self._flows = cash_ledger(context.config.db_path, today, self.portfolio.model.accounts)
        self.home = CompanionReports(context, branding=self.logo_service)
        self.home.set_scope(self.portfolio.model, 'all', None, self._flows)
        self.home.set_report('overview')
        self.home.report_changed.connect(self._home_report_changed)
        self.home_scroll = QScrollArea()
        self.home_scroll.setObjectName('CpReportScroll')
        self.home_scroll.setWidgetResizable(True)
        self.home_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.home_scroll.setWidget(self.home)
        self.screens.addWidget(self.home_scroll)
        self.portfolio._companion_flows = self._flows
        self.holdings_view = CompanionHoldings(self.portfolio)
        combo = self.portfolio.theme
        blocked = combo.blockSignals(True)
        for index in reversed(range(combo.count())):
            if not is_companion(combo.itemData(index)):
                combo.removeItem(index)
        combo.blockSignals(blocked)
        self._change_theme(combo.currentData(), persist=False)
        self._table_widths = CompanionTableWidths(self)
        self.fx_page.explanation.hide()
        self.home.home_value_basis.hide()
        self._bind_screen_notes()
        self._show_screen('overview')

    def _bind_screen_notes(self):
        self.screen_notes = QToolButton()
        self.screen_notes.setText('Примечания')
        self.screen_notes.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.screen_notes.setToolTip('Источники, расчёты и ограничения текущего экрана')
        self.notes_menu = QMenu(self.screen_notes)
        self.notes_menu.aboutToShow.connect(self._populate_screen_notes)
        self.screen_notes.setMenu(self.notes_menu)
        self.statusBar().addPermanentWidget(self.screen_notes)
        self.statusBar().messageChanged.connect(lambda _: self._sync_notes_button())
        self.screens.currentChanged.connect(lambda _: self._sync_notes_button())
        self._sync_notes_button()

    def _sync_notes_button(self):
        visible = self.screens.currentWidget() in (
            self.home_scroll, self.fx_page, self.calendar_page, self.extra_reports,
            getattr(self, 'bank_scroll', None), getattr(self, 'income_scroll', None))
        self.screen_notes.setVisible(visible)
        bar = self.statusBar()
        bar.setVisible(visible or self.managed_broker is not None or bool(bar.currentMessage()))

    def _screen_notes(self):
        active = self.screens.currentWidget()
        if active is self.home_scroll:
            return [('Годовой график ¹', self.home.home_value_basis.text())]
        if active is self.fx_page:
            return [('Курсы Банка России ¹', self.fx_page.explanation.text())]
        if active is self.calendar_page:
            return [('Календарь ¹', self.calendar_page.notice.text()),
                    ('Покрытие расписания', self.calendar_page.coverage.toPlainText())]
        if active is self.extra_reports:
            report = self.extra_reports
            if report.catalog.currentData() == 'instrument_history':
                return [(report.report_title.text() + ' ¹', report.instrument_history.note)]
            if report.catalog.currentData() in ('contribution', 'benchmark'):
                return [(report.report_title.text(), report.performance.note)]
            if report.catalog.currentData() == 'heatmap':
                return [(report.report_title.text(), report.heatmap.coverage.text())]
            if report.bank_scroll is not None and report.bank_scroll.isVisible():
                return [(report.report_title.text(), report.bank_view.source.text())]
            return [(report.report_title.text() + ' ¹', report.note.text())]
        if active is getattr(self, 'bank_scroll', None):
            workspace = self.bank_workspace
            coverage = (workspace.account_coverage if workspace.screen == 'accounts'
                        else workspace.comparison_coverage.text())
            return [('Снимки счетов', workspace.source.text()), ('Текущая оценка ¹', coverage)]
        if active is getattr(self, 'income_scroll', None):
            return [('Доход ¹', self.income_page.notice.text())]
        return []

    def _populate_screen_notes(self):
        self.notes_menu.clear()
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(14, 10, 14, 12)
        for title, content in self._screen_notes():
            if not content.strip():
                continue
            heading = QLabel(title)
            heading.setTextFormat(Qt.TextFormat.PlainText)
            heading.setObjectName('CpConnectionTitle')
            layout.addWidget(heading)
            text = QLabel(content.strip())
            text.setTextFormat(Qt.TextFormat.PlainText)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(text)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        scroll.setFixedSize(min(550, self.width()-36), min(340, max(115, body.sizeHint().height())))
        action = QWidgetAction(self.notes_menu)
        action.setDefaultWidget(scroll)
        self.notes_menu.addAction(action)

    @staticmethod
    def _nav_button(title, action):
        button = QPushButton(title)
        button.setCheckable(True)
        button.setObjectName('CpNavButton')
        button.setMinimumHeight(40)
        button.clicked.connect(action)
        return button

    def restore_appearance(self, mode=None, appearance=None):
        store = self.window_mode_store
        if appearance is None and store is not None:
            appearance = store.value('appearance/family', type=str)
        if mode is None and store is not None:
            mode = store.value('appearance/mode', type=str)
        if appearance == 'companion' or appearance == 'archive' and self._allow_archive:
            self._appearance = appearance
        if mode == 'system':
            mode = 'dark' if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else 'light'
            self._set_mode(mode)
        else:
            self._set_mode(mode if mode in ('light', 'dark') else self._active_mode(), remember=False)

    def _set_appearance(self, appearance):
        if appearance == 'archive' and not self._allow_archive:
            return
        self._appearance = appearance
        self._set_mode(self._active_mode())

    def _active_mode(self):
        return 'light' if self.portfolio.theme.currentData().endswith('_light') else 'dark'

    def _set_mode(self, mode, *, remember=True):
        dark = mode == 'dark'
        theme = self._appearance if dark else self._appearance + '_light'
        combo = self.portfolio.theme
        self._setting_mode = True
        try:
            combo.setCurrentIndex(combo.findData(theme))
        finally:
            self._setting_mode = False
        if remember and self.window_mode_store is not None:
            self.window_mode_store.setValue('appearance/family', self._appearance)
            self.window_mode_store.setValue('appearance/mode', mode)
        self._sync_modes()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'botanical'):
            self._sync_archive_chrome()
            self.botanical.setVisible(event.size().height() >= 720)
        if hasattr(self, 'home'):
            chart_height = 175 if event.size().height() < 830 else 198
            self.home.fit_home_charts(chart_height)

    def _sync_modes(self):
        mode = self._active_mode()
        for key, button in self.mode_buttons.items():
            button.setChecked(key == mode)
        for key, button in getattr(self, 'setting_mode_buttons', {}).items():
            button.setChecked(key == mode)

    def _window_stylesheet(self, theme):
        if theme not in TOKENS:
            return super()._window_stylesheet(theme)
        c = TOKENS[theme]
        light = theme.endswith('_light')
        panel = ('qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FFFAF5,stop:1 #F4EDE4)' if light
                 else 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #2C4935,stop:1 #173A2B)')
        rail = ('qlineargradient(x1:0,y1:0,x2:0.8,y2:1,stop:0 #EFEDD9,stop:1 #F4EDE4)' if light
                else 'qlineargradient(x1:0,y1:0,x2:0.8,y2:1,stop:0 #374F36,stop:1 #1B3829)')
        mode_active = '#F8DCC6' if light else '#EEAE87'
        warm, warm_text = ('#B96F4D', '#FFF8ED') if light else ('#CA8B63', '#112D20')
        archive = is_archive(theme)
        if archive:
            panel = ('qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #FAEBD8,stop:1 #EBD5BC)' if light
                     else 'qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #532B30,stop:0.57 #462429,stop:1 #392022)')
            rail = ('qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #B18A66,stop:0.03 #CFAD89,stop:0.068 #ECDCBE,stop:0.085 #F6E8D3,stop:1 #F0DFC7)' if light
                    else 'qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #291516,stop:0.03 #75474A,stop:0.075 #4C282D,stop:0.09 #4F292E,stop:1 #3F2325)')
            warm, warm_text = archive_label_colors(theme)
            mode_active = '#E8CCB1' if light else '#E1B18A'
        style = (super()._window_stylesheet(theme) +
            'QWidget#CpWindowCanvas {background:' + backdrop(theme) + ';}'
            'QWidget#CpBody,QWidget#CpDocumentStack,QStackedWidget,QScrollArea#CpReportScroll,QWidget#CpNavigation {background:transparent;border:0;}'
            'QScrollArea#CpSettingsScroll,QWidget#CpSettings,QWidget#CpSettingsViewport {background:transparent;border:0;}'
            'QWidget#CpSettings QLabel {background:transparent;}'
            'QLabel#CpSettingsSection {font-size:21px;font-weight:650;}'
            'QLabel#CpConnectionTitle {font-size:16px;font-weight:650;}'
            'QLabel#CpConnectionDate {font-size:13px;color:' + c['muted'] + ';}'
            'QWidget#CpConnectionFigures {background:' + c['field'] + ';border:1px solid ' + c['divider'] + ';border-radius:9px;}'
            'QLabel#CpConnectionColumn {font-size:13px;color:' + c['muted'] + ';}'
            'QLabel#CpConnectionValue {font-size:15px;}'
            'QScrollArea#CpNavigationScroll,QScrollArea#CpNavigationScroll > QWidget > QWidget {background:transparent;border:0;}'
            'QFrame#CpGlobalHeader {background:' + panel + ';border:1px solid ' + c['border'] + ';border-radius:20px;}'
            'QFrame#CpGlobalHeader QLabel {background:transparent;color:' + c['text'] + ';}'
            'QLabel#CpBrand {font-size:18px;font-weight:700;} QLabel#CpModuleLabel {font-size:14px;font-weight:600;}'
            'QFrame#CpGlobalModule {background:transparent;border:0;} QFrame#CpActiveModule {background:' + warm + ';border:0;border-radius:12px;}'
            'QFrame#CpActiveModule QLabel {color:' + warm_text + ';background:transparent;}'
            'QLabel#CpThemeName {background:' + c['secondary'] + ';border-radius:15px;padding:6px 15px;font-size:13px;}'
            'QFrame#CpModeGroup {background:transparent;border:1px solid ' + c['border'] + ';border-radius:19px;}'
            'QPushButton#CpMode {background:transparent;border:1px solid transparent;border-radius:14px;padding:6px 9px;font-size:13px;font-weight:600;}'
            'QPushButton#CpMode:checked {background:' + mode_active + ';color:#392819;border:1px solid ' + c['border'] + ';}'
            'QPushButton#CpMode:focus {border:1px solid ' + c['accent'] + ';}'
            'QPushButton#CpRefresh {background:' + c['secondary'] + ';color:' + c['text'] + ';border:1px solid ' + c['border'] + ';border-radius:15px;padding:6px 11px;font-size:13px;font-weight:600;}'
            'QPushButton#CpRefresh:hover,QPushButton#CpRefresh:focus {border-color:' + c['accent'] + ';}'
            'QPushButton#CpRefresh:disabled {color:' + c['muted'] + ';}'
            'QFrame#CpRail {background:' + rail + ';border:1px solid ' + c['border'] + ';border-radius:22px;}'
            'QFrame#CpRail QLabel {background:transparent;} QLabel#CpRailTitle {font-size:18px;font-weight:700;}'
            'QPushButton#CpNavButton {text-align:left;background:transparent;border:1px solid transparent;border-radius:12px;padding:10px 12px;font-size:16px;}'
            'QPushButton#CpNavButton:hover {background:' + c['hover'] + ';}'
            'QPushButton#CpNavButton:checked {background:' + warm + ';color:' + warm_text + ';border:1px solid ' + c['border'] + ';font-weight:600;}'
            'QPushButton#CpNavButton:focus {border:1px solid ' + c['accent'] + ';}'
            'QPushButton#CpClassicLink {text-align:left;border:0;padding:7px 12px;font-size:13px;color:' + c['muted'] + ';}'
            'QPushButton#CpClassicLink:hover,QPushButton#CpClassicLink:focus {background:' + c['hover'] + ';}'
            'QLabel#CpProfileNote {font-size:12px;color:' + c['muted'] + ';padding:10px 5px;}'
        )
        if archive:
            material = f'background-image:url("{archive_material(theme)}");background-repeat:repeat-xy;'
            active = archive_button(theme)
            picker = '#E5D0B8' if light else '#59402C'
            style += (
                'QWidget#CpWindowCanvas {border:2px solid ' + ('#B69778' if light else '#552C32') + ';}'
                'QFrame#CpGlobalHeader {' + material + 'border-radius:2px;border-bottom:3px double ' + c['border'] + ';}'
                'QFrame#CpRail {' + material + 'border-radius:4px;}'
                'QFrame#CpActiveModule,QFrame#CpModeGroup,QPushButton#CpMode,QPushButton#CpNavButton,'
                'QPushButton#CpRefresh,QLabel#CpThemeName,QPushButton#CpArchiveReturn {border-radius:8px;}'
                'QFrame#CpActiveModule,QPushButton#CpNavButton:checked,QPushButton#CpSettingMode:checked,'
                'QPushButton#CpMode:checked {background:' + active + ';color:' + warm_text + ';}'
                'QLabel#CpBrand {font-family:Georgia;font-size:23px;letter-spacing:2px;}'
                'QLabel#CpRailTitle {font-family:Georgia;font-size:16px;color:' + archive_heading(theme) + ';}'
                'QComboBox#CpArchiveAppearance {font-size:13px;padding:4px 22px 4px 8px;'
                'background:' + picker + ';border-radius:8px;border:1px solid ' + c['border'] + ';}'
                'QFrame#CpSettingsAppearance {background:' + c['inspector'] + ';border:1px solid ' + c['border'] + ';border-radius:5px;}'
                'QLabel#CpSettingsCategory {font-family:Georgia;font-size:16px;font-weight:700;color:' + archive_heading(theme) + ';}'
            )
        return style

    def _sync_archive_chrome(self, *_):
        if not hasattr(self, 'home'):
            return
        archive = self._appearance == 'archive'
        reports = archive and self.screens.currentWidget() is self.extra_reports
        outer, body, header = self.chrome_layouts
        outer.setContentsMargins(*(7, 7, 7, 7) if archive else (18, 14, 18, 16))
        outer.setSpacing(3 if archive else 18)
        body.setSpacing(6 if archive else 18)
        header.setContentsMargins(*(12, 5, 12, 5) if archive else (20, 13, 20, 13))
        self.archive_spine.setVisible(archive)
        self.archive_chapter.setVisible(archive)
        self.archive_return.setVisible(reports)
        self.archive_appearance.setVisible(archive)
        self.side.setVisible(not reports)
        narrow = self.width() < 1400
        self.side.setFixedWidth((174 if narrow else 218) if archive else (184 if narrow else 288))
        self.theme_name.setVisible(not archive and self.width() >= 1240)

    def _change_theme(self, theme, persist=True):
        self.setProperty('companionTheme', theme if is_companion(theme) else None)
        super()._change_theme(theme, persist)
        if not hasattr(self, 'home'):
            return
        c = TOKENS[theme]
        archive = is_archive(theme)
        self._appearance = 'archive' if archive else 'companion'
        if archive:
            self.archive_appearance.setCurrentIndex(0)
            self.archive_chapter.set_dark(not theme.endswith('_light'))
            self.archive_spine.set_dark(not theme.endswith('_light'))
        self._sync_archive_chrome()
        self.theme_name.setText('Archive' if archive else 'Companion')
        self.brand.setText('JARVIS' if archive else 'JARVIS\nHub')
        if hasattr(self, 'appearance_select'):
            previous = self.appearance_select.blockSignals(True)
            self.appearance_select.setCurrentIndex(self.appearance_select.findData(self._appearance))
            self.appearance_select.blockSignals(previous)
        if hasattr(self, 'refresh_broker'):
            self.refresh_broker.setIcon(icon('refresh', theme))
        warm_text = (archive_label_colors(theme)[1] if archive else
                     '#FFF8ED' if theme.endswith('_light') else '#112D20')
        self.home.set_theme(theme)
        self.home.fit_home_charts(175 if self.height() < 830 else 198)
        if self.income_page is not None:
            self.income_page.set_theme(theme)
        if self.extra_reports is not None:
            self.extra_reports.set_theme(theme)
        if self.calendar_page is not None:
            self.calendar_page.set_theme(theme)
        if self.settings_scroll is not None:
            self.settings_tabs.set_marker_color(c['accent'])
            self._arrange_appearance_settings(archive)
        if self.broker_sources is not None:
            self.broker_sources.set_theme(theme)
        if self.bank_workspace is not None:
            self.bank_workspace.set_theme(theme)
        self.global_mark.setPixmap(icon('analytics' if archive else 'leaf', theme, c['accent']).pixmap(34, 34))
        for mark, kind, active in self.global_modules:
            mark.setPixmap(icon(kind, theme, warm_text if active else c['text']).pixmap(25, 25))
        self.rail_mark.setPixmap(icon('portfolio' if archive else 'sprout', theme, c['accent']).pixmap(29, 29))
        self.botanical.setPixmap(botanical_pixmap(theme))
        for key, button in self.local_buttons.items():
            kind = 'home' if key == 'overview' else key
            mark = icon(kind, theme)
            if archive:
                mark.addPixmap(icon(kind, theme, warm_text).pixmap(34, 34), QIcon.Mode.Normal, QIcon.State.On)
            button.setIcon(mark)
            button.setIconSize(QSize(23, 23))
        self._sync_modes()

    def _show_screen(self, key):
        if not hasattr(self, 'home'):
            return super()._show_screen(key)
        self.current_screen = key
        if (self._bank_combined() or self._bank_enabled()) and self.bank_dataset is None:
            self._sync_bank_overlay()
        bank_enabled = self._bank_enabled()
        if bank_enabled and key in ('portfolio', 'accounts'):
            self._show_bank_workspace(key)
            return
        if key == 'overview':
            self._show_home()
            return
        if key == 'analytics':
            self._show_reports()
            return
        if key == 'income':
            self._show_income()
            return
        if key in ('settings', 'broker'):
            self._show_settings(connections=key == 'broker')
            return
        if key == 'calendar':
            if self.calendar_page is None:
                from ui.companion_calendar import CompanionCalendar
                self.calendar_page = CompanionCalendar(self.context, self.portfolio.model, branding=self.logo_service)
                self.calendar_page.notice.hide()
                self.calendar_page.instrument_requested.connect(self._show_payment_instrument)
                self.screens.addWidget(self.calendar_page)
            self.calendar_page.show_calendar()
            source = self._bank_data() if bank_enabled or self._bank_combined() else None
            if self.calendar_page.bank_data is not source:
                self.calendar_page.set_bank_data(source)
            self.screens.setCurrentWidget(self.calendar_page)
            for name, button in self.local_buttons.items():
                button.setChecked(name == key)
            return
        super()._show_screen(key)
        if key == 'portfolio':
            self.portfolio.show_list()
            self.holdings_view.reveal_selection()
        elif key == 'accounts':
            if not hasattr(self.accounts_page, '_companion_view'):
                CompanionHoldings(self.accounts_page, accounts=True)
            self.accounts_page._companion_view.bank_data = self.bank_dataset if self._bank_combined() else None
            self.accounts_page.show_list()
            self.accounts_page._companion_view.refresh()
        for name, button in self.local_buttons.items():
            button.setChecked(name == key)

    def _source_changed(self):
        self._sync_bank_overlay()
        if self.current_screen == 'analytics' and self.extra_reports is not None:
            self._show_reports()
            return
        if self.current_screen in ('overview', 'portfolio', 'analytics', 'accounts', 'income', 'calendar'):
            self._show_screen(self.current_screen)

    def _bank_combined(self):
        return self.managed_broker is not None and self.data_source.currentData() == 'combined'

    def _bank_enabled(self):
        return self.managed_broker is not None and self.data_source.currentData() is True

    def _bank_data(self):
        if self.bank_dataset is None:
            from features.portfolio.bank_view import BankDataset
            self.bank_dataset = BankDataset(
                self.managed_broker, ZoneInfo(self.context.config.timezone),
                self.context.settings.get('tinvest_cash_sources40', {}),
            )
        return self.bank_dataset

    def _sync_bank_overlay(self):
        bank_mode = self._bank_enabled()
        data = self._bank_data() if self._bank_combined() else None
        self.home.bank_data = self._bank_data() if bank_mode else data
        self.home.refresh()
        self._render_refresh_age()
        bank_status = ('Автообновление' if hasattr(self, 'broker_refresh_timer') else 'Обновление по кнопке')
        self.profile_note.setText('Снимки Т-Банка\n' + bank_status if bank_mode else
                                  'Сохранённый учёт\nПросмотр отдельной копии')
        self.holdings_view.bank_data = data
        self.holdings_view.refresh()
        if self.income_page is not None:
            self.income_page.set_receipt_bank(self._bank_data() if bank_mode else None)
        if self.accounts_page is not None and hasattr(self.accounts_page, '_companion_view'):
            view = self.accounts_page._companion_view
            view.bank_data = data
            view.refresh()
        if self.calendar_page is not None:
            self.calendar_page.set_bank_data(self._bank_data() if bank_mode else data)

    def _show_bank_workspace(self, key):
        if self.bank_workspace is None:
            from ui.bank_workspace import BankWorkspace
            zone = ZoneInfo(self.context.config.timezone)
            self.bank_workspace = BankWorkspace(self.managed_broker, zone,
                                                lambda: self.context.clock.now().astimezone(zone).date(),
                                                dataset=self._bank_data(), branding=self.logo_service,
                                                instruments=self.portfolio.model.groups)
            self.bank_workspace.source.hide()
            self.bank_workspace.comparison_coverage.hide()
            self.bank_workspace.connections_requested.connect(lambda: self._show_screen('broker'))
            self.bank_workspace.set_theme(self.portfolio.theme.currentData())
            self.bank_scroll = QScrollArea()
            self.bank_scroll.setObjectName('CpReportScroll')
            self.bank_scroll.setWidgetResizable(True)
            self.bank_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.bank_scroll.setWidget(self.bank_workspace)
            self.screens.addWidget(self.bank_scroll)
        if self.home.public_quotes is not None:
            self.bank_workspace.live_prices = self.home.public_quotes.marks
        self.bank_workspace.show_screen(key)
        self.bank_scroll.verticalScrollBar().setValue(0)
        self.screens.setCurrentWidget(self.bank_scroll)
        for name, button in self.local_buttons.items():
            button.setChecked(name == key)
        self.navigation_scroll.ensureWidgetVisible(self.local_buttons[key], 0, 8)

    def _show_settings(self, *, connections, reveal=True):
        if self.settings_scroll is None:
            from ui.window_preferences import WindowPreferences
            settings = QWidget()
            settings.setObjectName('CpSettings')
            layout = QVBoxLayout(settings)
            layout.setContentsMargins(26, 22, 26, 18)
            layout.setSpacing(12)
            self.settings_title = QLabel('Настройки')
            self.settings_title.setObjectName('ScreenTitle')
            layout.addWidget(self.settings_title)
            self.settings_tabs = HorizonTabs()
            self.settings_tabs.setAccessibleName('Разделы настроек')
            self.settings_tabs.setExpanding(False)
            self.settings_tabs.setDrawBase(False)
            self.settings_tabs.addTab('Окно')
            self.settings_tabs.addTab('Подключения')
            if self.managed_broker is not None and self.context.settings.get('tinvest_cash_sources40'):
                self.settings_tabs.addTab('Сохранённые снимки')
            self.settings_tabs.set_marker_color(TOKENS[self.portfolio.theme.currentData()]['accent'])
            layout.addWidget(self.settings_tabs)
            self.settings_pages = QStackedWidget()
            self.window_settings = WindowPreferences(self, embedded=True)
            report_details = QCheckBox('Показывать технические данные отчётов')
            report_details.setChecked(self._report_debug_option())
            report_details.toggled.connect(self._set_report_debug_option)
            preferences = self.window_settings.layout()
            self.settings_appearance = QFrame()
            self.settings_appearance.setObjectName('CpSettingsAppearance')
            appearance = QVBoxLayout(self.settings_appearance)
            appearance_row = QHBoxLayout()
            appearance.addLayout(appearance_row)
            self.appearance_label = QLabel('Оформление')
            self.appearance_label.setObjectName('CpSettingsCategory')
            self.appearance_select = BelowComboBox()
            self.appearance_select.addItem('Companion', 'companion')
            if self._allow_archive:
                self.appearance_select.addItem('Archive', 'archive')
            self.appearance_select.setCurrentIndex(self.appearance_select.findData(self._appearance))
            self.appearance_select.setAccessibleName('Оформление')
            self.appearance_label.setBuddy(self.appearance_select)
            self.appearance_select.currentIndexChanged.connect(
                lambda: self._set_appearance(self.appearance_select.currentData()))
            appearance_row.addWidget(self.appearance_label)
            appearance_row.addWidget(self.appearance_select)
            appearance_row.addStretch(1)
            self.setting_modes = QWidget()
            modes = QHBoxLayout(self.setting_modes)
            modes.setContentsMargins(0, 0, 0, 0)
            self.setting_mode_buttons = {}
            for key, title in (('light', 'Светлая'), ('dark', 'Тёмная')):
                button = QPushButton(title)
                button.setObjectName('CpSettingMode')
                button.setCheckable(True)
                button.clicked.connect(lambda checked=False, selected=key: self._set_mode(selected))
                modes.addWidget(button)
                self.setting_mode_buttons[key] = button
            modes.addStretch(1)
            appearance.addWidget(self.setting_modes)
            preferences.insertWidget(preferences.count() - 1, self.settings_appearance)
            preferences.insertWidget(preferences.count() - 1, report_details)
            self.settings_appearance_anchor = report_details
            updater = getattr(self, 'software_update', None)
            if updater is not None:
                actions = QHBoxLayout()
                check = QPushButton('Проверить обновление программы')
                check.clicked.connect(updater[0])
                actions.addWidget(check)
                folder = QPushButton('Открыть папку обновлений')
                folder.clicked.connect(updater[1])
                actions.addWidget(folder)
                actions.addStretch()
                preferences.insertLayout(preferences.count() - 1, actions)
            open_data = QPushButton('Открыть папку данных')
            open_data.setToolTip(str(self.context.config.data_dir))
            open_data.clicked.connect(self._open_data_folder)
            preferences.insertWidget(preferences.count() - 1, open_data, 0, Qt.AlignmentFlag.AlignLeft)
            self.settings_pages.addWidget(self.window_settings)
            layout.addWidget(self.settings_pages, 1)
            self.settings_tabs.currentChanged.connect(self._settings_section_changed)
            self.settings_scroll = QScrollArea()
            self.settings_scroll.setObjectName('CpSettingsScroll')
            self.settings_scroll.viewport().setObjectName('CpSettingsViewport')
            self.settings_scroll.setWidgetResizable(True)
            self.settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.settings_scroll.setWidget(settings)
            self.screens.addWidget(self.settings_scroll)
            self._arrange_appearance_settings(self._appearance == 'archive')
            self._sync_modes()
        if connections:
            self.settings_tabs.setCurrentIndex(1)
        if not reveal:
            return
        self.settings_title.setText('Настройки')
        self.settings_tabs.show()
        self.screens.setCurrentWidget(self.settings_scroll)
        for name, button in self.local_buttons.items():
            button.setChecked(name == 'settings')
        self.navigation_scroll.ensureWidgetVisible(self.local_buttons['settings'], 0, 8)

    def _arrange_appearance_settings(self, archive):
        preferences = self.window_settings.layout()
        preferences.removeWidget(self.settings_appearance)
        preferences.insertWidget(0 if archive else preferences.indexOf(self.settings_appearance_anchor),
                                 self.settings_appearance)
        self.appearance_label.setText('Представление' if archive else 'Оформление')
        self.setting_modes.setVisible(archive)
        self.settings_appearance.layout().setContentsMargins(*(12, 10, 12, 10) if archive else (0, 0, 0, 0))

    def _report_debug_option(self):
        if self.window_mode_store is not None:
            return self.window_mode_store.value('reports/technical_details', False, type=bool)
        return self.context.settings.get('report_technical_details', False)

    def _set_report_debug_option(self, enabled):
        if self.window_mode_store is not None:
            self.window_mode_store.setValue('reports/technical_details', enabled)
            self.window_mode_store.sync()
        else:
            self.context.settings.set('report_technical_details', enabled)
        if self.extra_reports is not None:
            self.extra_reports.set_technical_details(enabled)

    def _settings_section_changed(self, index):
        if index == 1 and self.managed_broker is not None and self.managed_panel is None:
            from ui.managed_broker import ManagedBrokerPanel
            self.managed_panel = ManagedBrokerPanel(self.managed_broker)
            self.managed_panel.busy_changed.connect(lambda busy: self.refresh_broker.setEnabled(not busy))
            self.managed_panel.data_changed.connect(self._reload_bank_workspace)
            self.managed_panel.refresh_completed.connect(self.statusBar().showMessage)
            self.settings_pages.addWidget(self.managed_panel)
        if ((index == 1 and self.managed_broker is None) or index == 2) and self.broker_sources is None:
            from ui.companion_broker import BrokerSources
            self.broker_sources = BrokerSources(self.context, self.broker_module_root)
            self.broker_sources.set_theme(self.portfolio.theme.currentData())
            self.settings_pages.addWidget(self.broker_sources)
            self.broker_sources.refresh()
        page = (self.window_settings if index == 0 else
                self.managed_panel if index == 1 and self.managed_broker is not None else self.broker_sources)
        self.settings_pages.setCurrentWidget(page)
        self.settings_scroll.verticalScrollBar().setValue(0)

    def _create_help_page(self):
        from ui.help_page import HelpPage
        page = HelpPage(self, training=True)
        page.route_requested.connect(self._open_help_route)
        return page

    def _open_help_route(self, route):
        screen, _, report = route.partition(':')
        if screen == 'report':
            self.current_screen = 'analytics'
            self._show_reports(report=report)
        else:
            self._show_screen(screen)

    def _render_refresh_age(self):
        if not hasattr(self, 'refresh_broker'):
            return
        stamp_rows = self._bank_data().account_snapshot_times(None)
        valid = [stamp for _, stamp, _ in stamp_rows if stamp is not None]
        self.refresh_broker.setToolTip('\n'.join(
            f"{row['name']} · " + (f'{stamp:%d.%m.%Y %H:%M}' if stamp else 'снимков нет')
            + (' · обновление не удалось' if failed else '')
            for row, stamp, failed in stamp_rows))
        if not valid:
            self.refresh_broker.setText('Обновить\nСнимков нет')
            return
        minutes = max(0, int((self.context.clock.now() - min(valid)).total_seconds() // 60))
        elapsed = (f'{minutes // 60} ч назад' if minutes >= 60 else
                   f'{minutes} мин назад' if minutes else 'Только что')
        if len(valid) < len(stamp_rows) or any(failed for _, _, failed in stamp_rows):
            elapsed = 'Частично · ' + elapsed
        self.refresh_broker.setText('Обновить\n' + elapsed)
        self.refresh_broker.setAccessibleDescription(elapsed)

    def _refresh_managed_broker(self):
        self.home.enable_market_quotes(self.managed_broker)
        if self.home.public_quotes is not None:
            self.home.public_quotes.refresh()
        self._show_settings(connections=True, reveal=False)
        if not self.managed_panel.account.count():
            self._show_screen('broker')
            return
        self.statusBar().showMessage('Обновляем счета Т-Банка…')
        self.managed_panel.refresh()

    def enable_broker_auto_refresh(self):
        self.home.enable_market_quotes(self.managed_broker)
        if self.home.public_quotes is not None:
            self.home.public_quotes.changed.connect(self._render_position_marks)
        self.broker_refresh_timer = QTimer(self)
        self.broker_refresh_timer.setInterval(2 * 60 * 60 * 1000)
        self.broker_refresh_timer.timeout.connect(self._refresh_stale_broker_data)
        self.broker_refresh_timer.start()
        if self._bank_enabled():
            self.profile_note.setText('Снимки Т-Банка\nАвтообновление')
        QTimer.singleShot(20_000, self._refresh_stale_broker_data)
        self.reference_timer = QTimer(self)
        self.reference_timer.setInterval(15 * 60_000)
        self.reference_timer.timeout.connect(self._refresh_security_reference)
        self.reference_timer.start()
        QTimer.singleShot(2_000, self._refresh_security_reference)
        QTimer.singleShot(2_000, self._preload_company_logos)

    def _preload_company_logos(self):
        if not self.logo_service.enabled or not self._bank_enabled() or not self.isVisible():
            return
        from ui.bank_workspace import ASSET_KINDS

        bank = self._bank_data()
        instruments = {}
        for _, position in bank.position_records(None, None):
            kind = position.get('instrumentType')
            uid = position.get('instrumentUid')
            if kind not in ('bond', 'share', 'etf') or not uid or uid in instruments:
                continue
            reference = bank.security_reference.get(uid, {})
            ticker = reference.get('ticker') or position.get('ticker') or position.get('figi')
            name = reference.get('name') or bank.instrument_name(ticker, position.get('figi'), ())
            instruments[uid] = {'kind': ASSET_KINDS[kind], 'name': name, 'ticker': ticker,
                                'isin': reference.get('isin'), 'legs': [{'raw': {'brand': position.get('brand')}}]}
        theme = self.portfolio.theme.currentData()
        from ui.company_branding import issuer_icon

        for row in instruments.values():
            issuer_icon(self.logo_service, row, theme)

    def _render_position_marks(self):
        if self.bank_workspace is not None and self.current_screen in ('accounts', 'portfolio'):
            self.bank_workspace.live_prices = self.home.public_quotes.marks
            if self.current_screen == 'portfolio' or self.bank_workspace.account_tabs.currentIndex() == 1:
                self.bank_workspace.render()
        if self.extra_reports is not None:
            heatmap = self.extra_reports.heatmap
            heatmap.live_prices = self.home.public_quotes.marks
            if self.current_screen == 'analytics' and heatmap.isVisible():
                heatmap.refresh()

    def _refresh_security_reference(self):
        method = getattr(self.managed_broker, 'refresh_security_reference', None)
        # The local ledger always opens offline and read-only. The managed broker
        # opts in separately through enable_broker_auto_refresh.
        if (self.reference_timer is None or not self.reference_timer.isActive() or not callable(method)
                or self.reference_task is not None or not self.isVisible() or not self._bank_enabled()):
            return
        if self.managed_panel is not None and self.managed_panel.task is not None:
            return
        bank = self._bank_data()
        positions = sorted({(uid, position['instrumentType']) for _, position in bank.position_records(None, None)
                            if position.get('instrumentType') in ('bond', 'share', 'etf', 'futures', 'option')
                            and (uid := position.get('instrumentUid'))})
        from features.portfolio.instrument_history import catalogue
        from ui.managed_broker import BrokerTask

        missing_names = tuple(dict.fromkeys(
            uid for paper in catalogue(bank, self.portfolio.model.groups).values() if not paper['named']
            for uid in sorted(paper['uids'])))
        if not positions and not missing_names:
            return
        today = self.context.clock.now().astimezone(bank.zone).date()
        self.reference_task = BrokerTask(lambda _: method(positions, today, name_uids=missing_names), self)
        self.reference_task.succeeded.connect(self._publish_security_reference)
        self.reference_task.failed.connect(self._reference_refresh_failed)
        self.reference_task.finished.connect(self._finish_security_reference)
        self.reference_task.start()

    def _publish_security_reference(self, entries):
        if entries:
            self._bank_data().security_reference.update(entries)
            self._preload_company_logos()
            if self.extra_reports is not None:
                self.extra_reports.refresh_bank_assets()
            if self.bank_workspace is not None and self.current_screen in ('accounts', 'portfolio'):
                self.bank_workspace.render()
            if self.calendar_page is not None and self.current_screen == 'calendar':
                self.calendar_page.refresh()
            if self.income_page is not None and self.current_screen == 'income':
                self.income_page.refresh()

    def _finish_security_reference(self):
        self.reference_task.deleteLater()
        self.reference_task = None

    def _reference_refresh_failed(self, _message):
        self.statusBar().showMessage('Справочник бумаг не обновился. Используются сохранённые данные.', 10_000)

    def _refresh_stale_broker_data(self):
        if self.managed_broker is None or not self.isVisible():
            return
        if self.managed_panel is not None and (self.managed_panel.task or self.managed_panel.refresh_dialog):
            return
        bank = self._bank_data()
        cutoff = self.context.clock.now() - timedelta(hours=2)
        if not bank.accounts or all(
                (fetched := bank.snapshots.get(account['id'], {}).get('fetched_at'))
                and datetime.fromisoformat(fetched) > cutoff for account in bank.accounts):
            return
        self._show_settings(connections=True, reveal=False)
        self.statusBar().showMessage('Фоновое обновление Т-Банка…')
        self.managed_panel.refresh(background=True)

    def _reload_bank_workspace(self):
        # Publish committed positions before the reference worker picks them up.
        QTimer.singleShot(250, self._refresh_security_reference)
        if self.bank_dataset is not None:
            self.bank_dataset.reload()
        self._preload_company_logos()
        self._sync_bank_overlay()
        if self.extra_reports is not None and self.extra_reports.bank_view is not None:
            self.extra_reports.bank_view.reload_accounts()
            self.extra_reports.bank_view.render()
            self.extra_reports.refresh_bank_assets()
        if self.bank_workspace is not None:
            self.bank_workspace.reload_accounts()
            self.bank_workspace.render()

    def closeEvent(self, event):
        if self.extra_reports is not None and self.extra_reports.performance.job is not None:
            self.statusBar().showMessage('Дождитесь завершения расчёта отчёта.')
            event.ignore()
            return
        if self.reference_task is not None or self.home.public_quotes is not None and (
                self.home.public_quotes.task is not None or self.home.public_quotes.name_task is not None):
            event.ignore()
            self.statusBar().showMessage('Дождитесь завершения запроса котировок.', 5000)
            return
        if self.managed_panel is not None and self.managed_panel.task is not None:
            event.ignore()
            self.statusBar().showMessage('Дождитесь завершения запроса к Т-Банку.', 5000)
            return
        if self.broker_sources is not None and self.broker_sources.active():
            from PyQt6.QtWidgets import QMessageBox
            event.ignore()
            QMessageBox.information(self, 'Т-Инвестиции', 'Сначала завершите работу в отдельном окне подключения.')
            return
        visible = self.isVisible()
        super().closeEvent(event)
        if visible and event.isAccepted() and self.window_mode_store is not None:
            self.window_mode_store.setValue('geometry', self.saveGeometry())
            self.window_mode_store.setValue('startup_mode', getattr(self, '_last_window_mode', self.startup_window_mode()))
            self.window_mode_store.sync()

    def _open_analytics(self, source):
        self._show_reports(source, 'assets')

    def _show_income(self):
        if self.income_page is None:
            self.income_page = CompanionReports(self.context, branding=self.logo_service)
            self.home._history()
            self.income_page.snapshot = self.home.snapshot
            self.income_page.configure_receipts()
            self.income_page.set_scope(self.portfolio.model)
            self.income_page.set_receipt_bank(self._bank_data() if self._bank_enabled() else None)
            today = self.context.clock.now().astimezone(ZoneInfo(self.context.config.timezone)).date()
            year = self.income_page.year_filter.findData(today.year)
            if year >= 0:
                self.income_page.year_filter.setCurrentIndex(year)
            self.income_page.set_theme(self.portfolio.theme.currentData())
            self.income_page.notice.hide()
            self.income_scroll = QScrollArea()
            self.income_scroll.setObjectName('CpReportScroll')
            self.income_scroll.setWidgetResizable(True)
            self.income_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.income_scroll.setWidget(self.income_page)
            self.screens.addWidget(self.income_scroll)
        self.screens.setCurrentWidget(self.income_scroll)
        for name, button in self.local_buttons.items():
            button.setChecked(name == 'income')

    def _open_data_folder(self):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.context.config.data_dir))):
            self.statusBar().showMessage('Не удалось открыть папку данных.', 5000)

    def _show_home(self):
        if self.home.report != 'overview':
            self.home.set_report('overview')
        self.screens.setCurrentWidget(self.home_scroll)
        for name, button in self.local_buttons.items():
            button.setChecked(name == 'overview')

    def _show_reports(self, source=None, report=None):
        first = self.extra_reports is None
        if first:
            from ui.analytics_catalog import AnalyticsPage
            self.extra_reports = AnalyticsPage(self, branding=self.logo_service)
            self.extra_reports.heatmap.market_reader = self.managed_broker
            self.extra_reports.heatmap.fx_history = FxHistory(history_path(self.context.config.data_dir))
            self.extra_reports.heatmap.live_prices = self.home.public_quotes.marks if self.home.public_quotes else {}
            self.extra_reports.external_notes = True
            self.extra_reports.broker_only = self.broker_only
            self.extra_reports.currency_requested.connect(lambda: self._show_screen('fx'))
            self.extra_reports.set_technical_details(self._report_debug_option())
            if self.managed_broker is not None:
                from ui.bank_workspace import BankWorkspace
                zone = ZoneInfo(self.context.config.timezone)
                widget = BankWorkspace(self.managed_broker, zone, lambda: self.context.clock.now().astimezone(zone).date(),
                                       dataset=self._bank_data(), embedded=True, branding=self.logo_service,
                                       instruments=self.portfolio.model.groups)
                widget.source.hide()
                self.extra_reports.attach_bank_view(widget)
            self.screens.addWidget(self.extra_reports)
            self.extra_reports.set_theme(self.portfolio.theme.currentData())
        self.extra_reports.set_bank_asset_source(self._bank_enabled())
        if report:
            self.extra_reports.open_report(report)
        if first or source is not None:
            self.home._history()
            from features.portfolio.report_catalog import saved_cash_facts
            snapshot = self.home.snapshot
            self.extra_reports.fx_book = snapshot.fx_book
            self.extra_reports.set_scope(
                self.portfolio.model, source.kind if source else 'all',
                source.account.currentData() if source else None, self._flows,
                taxes=saved_cash_facts(snapshot, 'tax'),
                financing=saved_cash_facts(snapshot, 'financing'),
                as_of=snapshot.today,
            )
        self.screens.setCurrentWidget(self.extra_reports)
        for name, button in self.local_buttons.items():
            button.setChecked(name == 'analytics')

    def _home_report_changed(self, key):
        if (self._bank_combined() or self._bank_enabled()) and key in ('payouts', 'funding', 'structure'):
            self._show_reports(report='bank:' + key)
            return
        if key == 'payouts':
            self._show_income()
        elif key != 'overview':
            self._show_reports(report={'structure': 'assets', 'funding': 'funding'}.get(key, 'assets'))

    def _show_position_scope(self, kind, account):
        if self._bank_enabled():
            index = self.data_source.findData('combined')
            if index >= 0:
                self.data_source.setCurrentIndex(index)
        for index in range(self.portfolio.tabs.count()):
            if self.portfolio.tabs.tabData(index) == kind:
                self.portfolio.tabs.setCurrentIndex(index)
                break
        self.portfolio.account.setCurrentIndex(max(0, self.portfolio.account.findData(account)))
        self._show_screen('portfolio')

    def _show_payment_instrument(self, payment):
        target = self.calendar_page.instrument(payment)
        if target is None:
            return
        if self.calendar_page.bank_data is not None:
            self.data_source.setCurrentIndex(self.data_source.findData(True))
            self._show_screen('portfolio')
            view = self.bank_workspace
            kind = target.get('instrumentType')
            index = next((i for i, (asset, *_) in enumerate(view.asset_choices) if asset == kind), 0)
            view.asset_tabs.setCurrentIndex(index)
            view.position_state.setCurrentIndex(view.position_state.findData('all'))
            view.search.clear()
            if payment.bank_instrument:
                for index in range(view.positions.topLevelItemCount()):
                    item = view.positions.topLevelItem(index)
                    account, position, _, _ = item.data(0, Qt.ItemDataRole.UserRole)
                    if (account == payment.account_id and payment.bank_instrument
                            in (position.get('instrumentUid'), position.get('figi'))):
                        view.positions.setCurrentItem(item)
                        view.positions.scrollToItem(item)
                        return
            else:
                view.search.setText(payment.name)
            return
        self._show_position_scope(payment.asset_type, payment.account_id)
        self.portfolio.state.setCurrentIndex(self.portfolio.state.findData('all'))
        self.portfolio.search.clear()
        for i in range(self.portfolio.tree.topLevelItemCount()):
            item = self.portfolio.tree.topLevelItem(i)
            from ui.portfolio_page import ROLE
            if self.portfolio._row_key(item.data(0, ROLE)) == self.portfolio._row_key(target):
                self.portfolio.tree.setCurrentItem(item)
                self.holdings_view.focus_inline()
                return
