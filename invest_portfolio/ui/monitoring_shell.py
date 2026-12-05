"""First shell slice. Original application entry point remains unchanged."""
from pathlib import Path
import sys
from PyQt6.QtCore import Qt,QProcess,QSize
from PyQt6.QtWidgets import QMainWindow,QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QFrame,QMessageBox,QStackedWidget,QScrollArea,QMenu
from ui.portfolio_page import PortfolioPage
from ui.monitoring_theme import PALETTES,stylesheet
from ui.window_preferences import DEFAULT_WINDOW, fit_window
from PyQt6.QtGui import QPalette,QColor,QIcon,QShortcut,QKeySequence



class MonitoringShell(QMainWindow):
    preferred_window_size = DEFAULT_WINDOW
    window_mode_store = None
    use_native_initial_geometry = False

    def __init__(self,context,initial_kind='all',initial_ticker=None,public_logos=False,logo_cache_dir=None):
        super().__init__();self.context=context
        self.navigation_buttons={key:[] for key in ('portfolio','accounts','income','calendar','fx','help','analytics','settings')}
        self.analytics_page=None;self.window_settings=None;self._analytics_source=None
        self.income_workspace=None;self.accounts_page=None;self.help_page=None;self._help_return_screen='accounts'
        from ui.fx_page import FxPage
        self.fx_page=FxPage(context,self);self.fx_page.changed.connect(self._rates_changed)
        self._font_points=13;self._horizon_font_px=17
        self.setWindowTitle('InvestFolio · мониторинг'+(' · просмотр без записи' if context.config.read_only else ''))
        if not self.use_native_initial_geometry:
            self.setMinimumSize(1120,630)
            self.resize(*self.preferred_window_size)
        self.setStyleSheet(stylesheet(context.settings.get('monitoring_theme','dark')))
        central=QWidget();self.setCentralWidget(central);outer=QVBoxLayout(central);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        self.top_nav=QFrame();self.top_nav.setObjectName('TopNavigation');top=QHBoxLayout(self.top_nav);top.setContentsMargins(22,8,22,8)
        brand_top=QLabel('INVESTFOLIO / КОНТУР');brand_top.setObjectName('Brand');top.addWidget(brand_top);top.addSpacing(30)
        for name in ['Портфель','Счета','Доход портфеля','Календарь инвестора','Курсы валют','Аналитика']:
            button=QPushButton(name)
            key={'Портфель':'portfolio','Счета':'accounts','Доход портфеля':'income','Календарь инвестора':'calendar','Курсы валют':'fx','Аналитика':'analytics','Настройки':'settings'}.get(name)
            if key:
                self._bind_navigation(button,key)
                if key=='portfolio':self.top_portfolio_button=button
            else:button.setEnabled(False)
            top.addWidget(button)
        more=QPushButton('Ещё');more.setObjectName('NavigationOverflow');more_menu=QMenu(more)
        home_action=more_menu.addAction('Главная');home_action.triggered.connect(lambda:self._show_screen('portfolio'))
        operations_action=more_menu.addAction('Операции');operations_action.triggered.connect(self._open_legacy)
        corrections_action=more_menu.addAction('Данные и корректировки');corrections_action.triggered.connect(self._open_legacy)
        more_menu.addSeparator();settings_action=more_menu.addAction('Настройки');settings_action.triggered.connect(lambda:self._show_screen('settings'))
        more.setMenu(more_menu);more.setToolTip('Главная, операции, данные и настройки');top.addWidget(more)
        help_top=QPushButton('Справка');self._bind_navigation(help_top,'help');top.addWidget(help_top)
        top.addStretch();compare=QPushButton('Исходный интерфейс');compare.clicked.connect(self._open_legacy);top.addWidget(compare)
        outer.addWidget(self.top_nav);self.top_nav.hide()
        self.horizon_header=QFrame();self.horizon_header.setObjectName('HorizonHeader')
        header=QHBoxLayout(self.horizon_header);header.setContentsMargins(20,8,22,8);header.setSpacing(10)
        self.horizon_mark=QLabel();self.horizon_mark.setFixedSize(30,30);header.addWidget(self.horizon_mark)
        wordmark=QLabel('InvestFolio');wordmark.setObjectName('HorizonWordmark');header.addWidget(wordmark);self.wordmark=wordmark
        descriptor=QLabel('Мониторинг портфеля');descriptor.setObjectName('Muted');header.addWidget(descriptor);self.descriptor=descriptor
        header.addStretch()
        self.horizon_theme_button=QPushButton()
        self.horizon_theme_button.clicked.connect(self._toggle_horizon_theme)
        header.addWidget(self.horizon_theme_button);outer.addWidget(self.horizon_header)
        body=QWidget();layout=QHBoxLayout(body);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0);outer.addWidget(body,1)
        sidebar=QFrame();self.sidebar=sidebar;sidebar.setObjectName('Navigation');sidebar.setFixedWidth(225);nav=QVBoxLayout(sidebar);nav.setContentsMargins(14,14,14,18)
        brand=QLabel('InvestFolio');brand.setObjectName('Brand');nav.addWidget(brand);self.rail_brand=brand
        caption=QLabel('МОНИТОРИНГ ПОРТФЕЛЯ');caption.setContentsMargins(10,6,0,16);nav.addWidget(caption);self.rail_caption=caption
        for name in ['Главная','Портфель','Счета','Доход портфеля','Календарь инвестора','Курсы валют','Аналитика','Операции','Данные и корректировки','Настройки']:
            button=QPushButton(name)
            button.setProperty('navigationIcon',{'Главная':'home','Портфель':'portfolio','Счета':'accounts','Доход портфеля':'income','Календарь инвестора':'calendar','Курсы валют':'fx','Аналитика':'analytics','Операции':'operations','Данные и корректировки':'data','Настройки':'settings'}[name])
            key={'Портфель':'portfolio','Счета':'accounts','Доход портфеля':'income','Календарь инвестора':'calendar','Курсы валют':'fx','Аналитика':'analytics','Настройки':'settings'}.get(name)
            if name=='Главная':
                self._bind_navigation(button,'portfolio');self.home_button=button
            elif key:
                self._bind_navigation(button,key)
                if key=='portfolio':self.portfolio_button=button
            elif name in ('Операции','Данные и корректировки'):
                self._bind_legacy_navigation(button)
            else:button.setEnabled(False);button.setToolTip('Этот раздел переносится следующим этапом. Доступен в исходном интерфейсе.')
            nav.addWidget(button)
        help_button=QPushButton('Справка');help_button.setProperty('navigationIcon','help');self._bind_navigation(help_button,'help');nav.addWidget(help_button)
        nav.addStretch();note=QLabel('Просмотр сохранённых данных\n'+('Сеть отключена' if context.config.offline or context.config.read_only else 'Курсы ЦБ обновляются автоматически'));note.setWordWrap(True)
        if public_logos:note.setText('Данные без обновления'+chr(10)+'Логотипы — автоматически')
        nav.addWidget(note)
        self.companion_decoration=QLabel();self.companion_decoration.setFixedHeight(90);self.companion_decoration.setAlignment(Qt.AlignmentFlag.AlignCenter);nav.addWidget(self.companion_decoration);self.companion_decoration.hide()
        legacy=QPushButton('Исходный интерфейс ↗');legacy.clicked.connect(self._open_legacy);nav.addWidget(legacy)
        self.nav_scroll=QScrollArea();self.nav_scroll.setWidgetResizable(True);self.nav_scroll.setFrameShape(QFrame.Shape.NoFrame);self.nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.nav_scroll.setFixedWidth(225);sidebar.setMinimumWidth(0);sidebar.setMaximumWidth(16777215);self.nav_scroll.setWidget(sidebar)
        layout.addWidget(self.nav_scroll);self.portfolio=PortfolioPage(context,initial_kind=initial_kind,initial_ticker=initial_ticker)
        self.screens=QStackedWidget();self.screens.addWidget(self.portfolio);self.screens.addWidget(self.fx_page);layout.addWidget(self.screens,1)
        self.portfolio.analytics_requested.connect(lambda:self._open_analytics(self.portfolio))
        self.portfolio.theme_changed.connect(self._change_theme)
        self.portfolio.font_size.currentIndexChanged.connect(self._change_font_size)
        from ui.company_branding import LogoController
        logo_folder = logo_cache_dir or context.config.data_dir / 'market-cache' / 'issuer-logos'
        self.logo_service=LogoController(logo_folder,self,enabled=public_logos or (not context.config.offline and not context.config.read_only))
        self.logo_service.changed.connect(self._logos_changed);self.portfolio.logo_provider=self.logo_service;self.portfolio.details.logo_provider=self.logo_service
        self.help_shortcut=QShortcut(QKeySequence('F1'),self);self.help_shortcut.activated.connect(lambda:self._show_screen('help'))
        self._change_theme(self.portfolio.theme.currentData(),persist=False)

    def _prepare_analytics(self,source):
        from ui.analytics_workspace import AnalyticsPage
        if self.analytics_page is None:
            self.analytics_page=AnalyticsPage(self);self.analytics_page.back_requested.connect(lambda:self._show_screen('accounts' if self._analytics_source is self.accounts_page else 'portfolio'))
            self.analytics_scroll=QScrollArea();self.analytics_scroll.setWidgetResizable(True);self.analytics_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.analytics_scroll.setWidget(self.analytics_page);self.screens.addWidget(self.analytics_scroll)
        self._analytics_source=source
        flows=getattr(source,'cash_flows',None)
        if flows is None:
            from features.portfolio.account_summary import cash_ledger
            from zoneinfo import ZoneInfo
            flows=cash_ledger(self.context.config.db_path,self.context.clock.now().astimezone(ZoneInfo(self.context.config.timezone)).date(),source.model.accounts)
        self.analytics_page.set_scope(source.model,source.kind,source.account.currentData(),flows);self.analytics_page.set_theme(self.portfolio.theme.currentData())

    def _open_analytics(self,source):
        self._prepare_analytics(source);self._show_screen('analytics')

    def show_startup(self):
        self.apply_window_mode(self.startup_window_mode())

    def startup_window_mode(self):
        existing = self.context.settings.get('monitoring_window_mode', 'window')
        return self.window_mode_store.value('startup_mode', existing, type=str) if self.window_mode_store is not None else existing

    def fitted_window_size(self, area):
        return fit_window(area.width(), area.height())

    def apply_window_mode(self,mode,persist=False):
        mode=mode if mode in ('window','maximized','fullscreen') else 'window'
        if mode=='maximized':self.showMaximized()
        elif mode=='fullscreen':self.showFullScreen()
        else:self._show_normal_window()
        if persist:
            try:
                if self.window_mode_store is None:
                    self.context.settings.set('monitoring_window_mode', mode)
                else:
                    self.window_mode_store.setValue('startup_mode', mode)
                    self.window_mode_store.sync()
                    if self.window_mode_store.status() != self.window_mode_store.Status.NoError:
                        raise OSError('Window preferences were not saved')
            except (OSError, ValueError, TypeError):
                QMessageBox.warning(self, 'Окно', 'Режим применён, но сохранить выбор не удалось.')

    def _show_normal_window(self):
        self.showNormal()
        area = self.screen().availableGeometry()
        self.resize(*self.fitted_window_size(area))
        frame = self.frameGeometry()
        frame.moveCenter(area.center())
        self.move(frame.topLeft())

    def _bind_navigation(self,button,key):
        button.setCheckable(True);button.setChecked(key=='portfolio')
        self.navigation_buttons[key].append(button)
        button.clicked.connect(lambda checked=False,target=key:self._show_screen(target))

    def _bind_legacy_navigation(self,button):
        button.setToolTip('Пока доступно в исходном интерфейсе. Откроется изолированная копия данных.')
        button.clicked.connect(self._open_legacy)

    def _show_screen(self,key):
        if key not in self.navigation_buttons:return
        if key=='help':
            if self.screens.currentWidget() is not self.help_page:
                self._help_return_screen=next((name for name,buttons in self.navigation_buttons.items() if name!='help' and any(button.isChecked() for button in buttons)),'accounts')
            if self.help_page is None:
                self.help_page=self._create_help_page()
                self.help_page.back_requested.connect(lambda:self._show_screen(self._help_return_screen));self.screens.addWidget(self.help_page)
            self.help_page.set_theme(self.portfolio.theme.currentData());target=self.help_page
        elif key=='analytics':
            if self.analytics_page is None:self._prepare_analytics(self.portfolio)
            target=self.analytics_scroll
        elif key=='settings':
            if self.window_settings is None:
                from ui.window_preferences import WindowPreferences
                self.window_settings=WindowPreferences(self);self.screens.addWidget(self.window_settings)
            target=self.window_settings
        elif key=='portfolio':
            self.portfolio.show_list();target=self.portfolio
        elif key=='accounts':
            if self.accounts_page is None:
                from ui.accounts_workspace import AccountsPage
                self.accounts_page=AccountsPage(self.context,self);self.screens.addWidget(self.accounts_page)
                self.accounts_page.analytics_requested.connect(lambda:self._open_analytics(self.accounts_page))
                self.accounts_page.logo_provider=self.logo_service;self.accounts_page.details.logo_provider=self.logo_service
                self.accounts_page._font_points=self._font_points;self.accounts_page._font_px=self._horizon_font_px
                self.accounts_page.details._font_points=self._font_points;self.accounts_page.details._font_px=self._horizon_font_px
                self.accounts_page.set_theme(self.portfolio.theme.currentData())
            target=self.accounts_page
        elif key=='fx':target=self.fx_page
        else:
            if self.income_workspace is None:
                from ui.income.workspace import IncomeWorkspace
                try:workspace=IncomeWorkspace(self.context,self,enable_auto_refresh=False)
                except Exception:
                    QMessageBox.warning(self,'Доходы','Не удалось открыть сохранённые данные выплат. Портфель остаётся доступен.')
                    return
                self.income_workspace=workspace
                workspace.set_logo_provider(self.logo_service)
                workspace.set_visual_theme(self.portfolio.theme.currentData(),self._horizon_font_px)
                for screen in workspace.screens:self.screens.addWidget(screen)
            target=self.income_workspace.screens[0 if key=='income' else 1]
        self.screens.setCurrentWidget(target)
        if key=='help':self.help_page.focus_search()
        for name,buttons in self.navigation_buttons.items():
            for button in buttons:button.setChecked(name==key)

    def _create_help_page(self):
        from ui.help_page import HelpPage
        return HelpPage(self)

    def _rates_changed(self):
        self.portfolio.model.reload();self.portfolio.render()
        if self.accounts_page is not None:self.accounts_page.model.reload();self.accounts_page.render()
        if self.income_workspace is not None:
            try:self.income_workspace.reload_rates()
            except Exception:QMessageBox.warning(self,'Курсы валют','Курс сохранён, но календарь пока не удалось пересчитать. Повторите открытие приложения.')

    def _show_portfolio(self):self._show_screen('portfolio')

    def _toggle_horizon_theme(self):
        combo=self.portfolio.theme
        from ui.companion import is_companion
        family='companion' if is_companion(combo.currentData()) else 'horizon_family'
        target=family if combo.currentData().endswith('_light') else family+'_light'
        combo.setCurrentIndex(combo.findData(target))

    def _change_theme(self,theme,persist=True):
        theme=theme if theme in PALETTES else 'dark'
        from ui.horizon import is_horizon,apply_surface
        self._sync_font_control(theme)
        self.portfolio._font_px=self._horizon_font_px;self.portfolio.details._font_px=self._horizon_font_px
        colors=PALETTES[theme]
        palette=self.palette()
        for role,key in [(QPalette.ColorRole.Window,'bg'),(QPalette.ColorRole.Base,'panel'),
                         (QPalette.ColorRole.AlternateBase,'alternate'),(QPalette.ColorRole.Text,'text'),
                         (QPalette.ColorRole.WindowText,'text'),(QPalette.ColorRole.Button,'panel'),
                         (QPalette.ColorRole.ButtonText,'text'),(QPalette.ColorRole.Highlight,'selected'),
                         (QPalette.ColorRole.HighlightedText,'selected_text'),(QPalette.ColorRole.PlaceholderText,'placeholder')]:
            palette.setColor(role,QColor(colors[key]))
        self.setPalette(palette)
        self.setStyleSheet(self._window_stylesheet(theme))
        self.top_nav.setVisible(theme=='contour');self.sidebar.setVisible(theme!='contour');self.nav_scroll.setVisible(theme!='contour')
        self.portfolio.set_theme(theme)
        from ui.horizon import is_family
        from ui.horizon_icons import navigation_icon
        family=is_family(theme)
        from ui.companion import is_companion
        companion=is_companion(theme)
        self.companion_decoration.setVisible(companion)
        if companion:
            from ui.companion import botanical_pixmap
            self.companion_decoration.setPixmap(botanical_pixmap(theme))
        self.wordmark.setText('JARVIS / Investments' if companion else 'InvestFolio')
        self.descriptor.setText('Companion' if companion else 'Мониторинг портфеля')
        self.horizon_header.setVisible(family);self.rail_brand.setVisible(not family);self.rail_caption.setVisible(not family)
        rail_width=198 if family else 270 if theme=='terminal' else 225
        self.sidebar.setFixedWidth(rail_width);self.nav_scroll.setFixedWidth(rail_width)
        if family:
            self.horizon_mark.setPixmap(navigation_icon('leaf' if companion else 'analytics',theme).pixmap(26,26))
            self.horizon_theme_button.setText(('Тёмная тема' if companion else 'Графитовая тема') if theme.endswith('_light') else 'Светлая тема')
        for button in self.sidebar.findChildren(QPushButton):
            key=button.property('navigationIcon')
            if key:
                button.setIcon(navigation_icon(key,theme) if family else QIcon());button.setIconSize(QSize(19,19))
                if key=='analytics':button.setText('Отчёты' if family else 'Аналитика')
                if key=='calendar':button.setText('Календарь' if family else 'Календарь инвестора')
                if key=='data':button.setText('Данные' if family else 'Данные и корректировки')
        if self.accounts_page is not None:
            p=self.accounts_page;p._font_points=self._font_points;p._font_px=self._horizon_font_px
            p.details._font_points=self._font_points;p.details._font_px=self._horizon_font_px;p.set_theme(theme)
        self.setMinimumWidth(1120)
        apply_surface(self.fx_page,theme,self._horizon_font_px)
        self.fx_page.set_chart_theme(theme)
        if self.income_workspace is not None:self.income_workspace.set_visual_theme(theme,self._horizon_font_px)
        if self.help_page is not None:self.help_page.set_theme(theme)
        if self.analytics_page is not None:self.analytics_page.set_theme(theme)
        if persist:
            try:self.context.settings.set('monitoring_theme',theme)
            except (OSError,ValueError,TypeError):
                QMessageBox.warning(self,'Оформление','Тема окна изменена, но сохранить выбор не удалось.')

    def _window_stylesheet(self, theme):
        from ui.horizon import is_horizon
        return stylesheet(theme, self._horizon_font_px if is_horizon(theme) else self._font_points)

    def _sync_font_control(self,theme):
        from ui.horizon import is_horizon
        combo=self.portfolio.font_size;values=(16,17,18) if is_horizon(theme) else (12,13,14,16)
        value=self._horizon_font_px if is_horizon(theme) else self._font_points
        old=combo.blockSignals(True)
        try:
            combo.clear()
            for size in values:combo.addItem(str(size)+(' px' if is_horizon(theme) else ' пт'),size)
            combo.setCurrentIndex(combo.findData(value));combo.setToolTip('Размер текста в логических пикселях Qt' if is_horizon(theme) else 'Размер текста в пунктах')
        finally:combo.blockSignals(old)

    def _change_font_size(self,*_):
        from ui.horizon import is_horizon
        if is_horizon(self.portfolio.theme.currentData()):self._horizon_font_px=self.portfolio.font_size.currentData() or 17
        else:self._font_points=self.portfolio.font_size.currentData() or 13
        self.portfolio._font_points=self._font_points
        self.portfolio.details._font_points=self._font_points
        self._change_theme(self.portfolio.theme.currentData(),persist=False)
        self.portfolio.details._apply_ledger_fonts()
        self.portfolio.details.set_compact(True)

    def _open_legacy(self):
        # The comparison launcher always makes its own writable disposable clone.
        try:
            root=Path(__file__).resolve().parents[1]
            args=['-B',str(root/'tools/preview_monitoring_shell.py'),'--data-dir',str(self.context.config.data_dir),'--legacy']
            if getattr(sys,'frozen',False):args=['--data-dir',str(self.context.config.data_dir),'--legacy']
            ok,_=QProcess.startDetached(sys.executable,args,str(root))
            if not ok:raise OSError()
        except Exception:QMessageBox.warning(self,'Исходный интерфейс','Не удалось открыть отдельную копию для сравнения.')

    def _logos_changed(self,key):
        for page in (self.portfolio,self.accounts_page):
            if page is None:continue
            page._apply_subject_icons()
            page.details._apply_subject_icon(page.details._last_row[0] if page.details._last_row else None)
        if self.income_workspace is not None:self.income_workspace.refresh_logos()

    def closeEvent(self,event):
        if hasattr(self,'logo_service'):self.logo_service.close()
        super().closeEvent(event)
