"""Shared profile FX view with single-flight background official-rate refresh."""
from datetime import date, timedelta
import threading
import time
from PyQt6.QtCore import QDate, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDateEdit, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                             QSlider, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)
from features.fx_history import FIRST_YEAR, FxHistory, history_path
from features.fx_rates import load_book, save_book, profile_fx_path


class FxPage(QWidget):
    changed=pyqtSignal()
    completed=pyqtSignal(object,str)
    latest_ready=pyqtSignal(object)

    def __init__(self,context,parent=None):
        super().__init__(parent);self.setObjectName('FxPage');self.context=context;self.path=profile_fx_path(context.config.data_dir)
        self.book=load_book(self.path);self.busy=False;self.retry_at=0
        self.history = FxHistory(history_path(context.config.data_dir))
        self.enabled = False
        self.today = context.clock.now().date()
        layout=QVBoxLayout(self);layout.setContentsMargins(24,20,24,20)
        title=QLabel('Курсы валют');title.setStyleSheet('font-size:24pt;font-weight:600');layout.addWidget(title)
        self.summary=QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        self.explanation=QLabel('Курс за 1 единицу валюты. Будущие валютные купоны показываются в рублях по этому курсу как прогноз. Уже полученные рублёвые выплаты не пересчитываются.')
        self.explanation.setWordWrap(True);layout.addWidget(self.explanation)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        rates = QWidget()
        rate_layout = QVBoxLayout(rates)
        selection = QHBoxLayout()
        self.first = date(FIRST_YEAR, 1, 1)
        self.day = self._date_control('Дата курса', self.today)
        selection.addWidget(self.day)
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setAccessibleName('Дата курса')
        self.timeline.setRange(0, (self.today - self.first).days)
        self.timeline.setValue(self.timeline.maximum())
        selection.addWidget(self.timeline, 1)
        self.refresh_button = QPushButton('Обновить курсы')
        self.refresh_button.clicked.connect(lambda: self.check(force=True))
        self.refresh_button.hide()
        selection.addWidget(self.refresh_button)
        rate_layout.addLayout(selection)
        self.table=QTableWidget(0,3);self.table.setHorizontalHeaderLabels(['Валюта','Рублей за 1 единицу','Действует с'])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);rate_layout.addWidget(self.table,1)
        self.tabs.addTab(rates, 'Курсы на дату')
        graph = QWidget()
        graph_layout = QVBoxLayout(graph)
        filters = QHBoxLayout()
        self.base, self.quote = QComboBox(), QComboBox()
        self.base.setAccessibleName('Базовая валюта')
        self.quote.setAccessibleName('Валюта котировки')
        self.start = self._date_control('Начало периода', self.today - timedelta(days=365))
        self.stop = self._date_control('Конец периода', self.today)
        for caption, widget in (('Валюта', self.base), ('К', self.quote), ('С', self.start), ('По', self.stop)):
            filters.addWidget(QLabel(caption))
            filters.addWidget(widget)
        filters.addStretch()
        graph_layout.addLayout(filters)
        from ui.analytics_catalog import CartesianReport
        self.chart = CartesianReport()
        self.chart.line = self.chart.temporal = True
        self.chart.use_data_range = True
        self.chart.setAccessibleName('График официального курса валютной пары')
        self.point = QLabel()
        graph_layout.addWidget(self.chart, 1)
        graph_layout.addWidget(self.point)
        self.tabs.addTab(graph, 'График валютной пары')
        self.chart.selected.connect(self._select_point)
        self.day.dateChanged.connect(self._select_day)
        self.timeline.valueChanged.connect(lambda value: self.day.setDate(
            QDate.fromString((self.first + timedelta(days=value)).isoformat(), Qt.DateFormat.ISODate)))
        for currency in (self.base, self.quote):
            currency.currentIndexChanged.connect(self._render_chart)
        for bound in (self.start, self.stop):
            bound.dateChanged.connect(self._render_chart)
        self.tabs.currentChanged.connect(self._render_chart)
        self.source_link = QLabel()
        self.source_link.setOpenExternalLinks(True)
        self.source_link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                                 Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        layout.addWidget(self.source_link)
        self.set_chart_theme('light')
        self.completed.connect(self.on_completed)
        self.latest_ready.connect(self._show_latest)
        self.render();self._currencies()
        self.status.setText('Просмотр сохранённых курсов.')
        self.timer=QTimer(self);self.timer.setInterval(60000);self.timer.timeout.connect(self.check)
        if not (context.config.offline or context.config.read_only):
            self.enable_public_refresh()

    def enable_public_refresh(self):
        self.enabled = True
        self.refresh_button.show()
        self.status.setText('Проверка официальных курсов при запуске и ежедневно.')
        self.timer.start()
        QTimer.singleShot(600, self.check)

    def _date_control(self, name, value):
        control = QDateEdit(QDate(value.year, value.month, value.day))
        control.setCalendarPopup(True)
        control.setDisplayFormat('dd.MM.yyyy')
        control.setAccessibleName(name)
        control.setMinimumDate(QDate(FIRST_YEAR, 1, 1))
        control.setMaximumDate(QDate(self.today.year, self.today.month, self.today.day))
        return control

    def _select_day(self):
        self.timeline.setValue((self.day.date().toPyDate() - self.first).days)
        self.render()

    def _currencies(self):
        codes = sorted(set(self.history.codes()) | (set(self.book.rates) if self.book else set()) | {'USD'})
        for widget, default in ((self.base, 'USD'), (self.quote, 'RUB')):
            current = widget.currentText() or default
            widget.blockSignals(True)
            widget.clear()
            widget.addItems(codes)
            widget.setCurrentText(current if current in codes else default)
            widget.blockSignals(False)
        self._render_chart()

    def _render_chart(self):
        if self.tabs.currentIndex() != 1:
            return
        self.chart.unit = self.quote.currentText()
        self.chart.entries = [(index, day.isoformat(), value) for index, (day, value) in enumerate(
            self.history.pair(self.base.currentText(), self.chart.unit, self.start.date().toPyDate(),
                              self.stop.date().toPyDate()))]
        self.chart.active = None
        self.chart.update()
        self.point.setText('Выберите точку, чтобы увидеть дату и курс.' if self.chart.entries else 'Нет данных за выбранный период.')

    def _select_point(self, index):
        _, day, value = self.chart.entries[index]
        self.chart.active = index
        self.chart.update()
        self.point.setText(f'{date.fromisoformat(day):%d.%m.%Y} · 1 {self.base.currentText()} = '
                           + (f'{value:.8g} {self.chart.unit}' if value is not None else 'нет курса'))

    def set_chart_theme(self, theme):
        from ui.monitoring_theme import PALETTES
        self.chart.theme = theme if theme in PALETTES else 'dark'
        link_color = '#164C92' if theme == 'light' or theme.endswith('_light') else '#B9DAFF'
        self.source_link.setText('<a style="color:' + link_color + '; font-weight:600" '
                                 'href="https://cbr.ru/development/sxml/">Источник и правила: Банк России</a>')
        self.chart.update()

    def render(self):
        target = self.day.date().toPyDate()
        effective, rates = self.history.on(target)
        if self.book and self.book.effective_date <= target and (effective is None or self.book.effective_date > effective):
            effective, rates = self.book.effective_date, self.book.rates
        self.summary.setText(f'На {target:%d.%m.%Y} · действует с {effective:%d.%m.%Y}' if effective
                             else 'На выбранную дату сохранённого курса нет.')
        preferred=['RUB','USD','EUR','CNY']
        codes=sorted(rates,key=lambda c:(preferred.index(c) if c in preferred else 4,c))
        self.table.setRowCount(len(codes))
        for row,code in enumerate(codes):
            for col,value in enumerate((code,format(rates[code],'f'),effective.strftime('%d.%m.%Y'))):
                item=QTableWidgetItem(value);item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft);self.table.setItem(row,col,item)

    def check(self, *, force=False):
        if not self.enabled or self.busy or not force and time.monotonic()<self.retry_at:return
        from zoneinfo import ZoneInfo
        now=self.context.clock.now();day=now.astimezone(ZoneInfo(self.context.config.timezone)).date()
        if day > self.today:
            follow_latest = self.day.date().toPyDate() == self.today
            self.today = day
            maximum = QDate(day.year, day.month, day.day)
            for control in (self.day, self.start, self.stop):
                control.setMaximumDate(maximum)
            self.timeline.setMaximum((day - self.first).days)
            if follow_latest:
                self.day.setDate(maximum)
        if not force and self.history.state('daily_through') == day.isoformat():
            return
        self.busy=True;self.status.setText('Загружаем официальные курсы в фоне · приложение доступно')
        def run():
            try:
                def accept_latest(book):
                    save_book(self.path, book)
                    self.latest_ready.emit(book)
                book=self.history.refresh(day, on_latest=accept_latest);error=''
            except Exception:book=None;error='Не удалось обновить курсы ЦБ. Последний сохранённый курс остаётся доступен; повтор через 15 минут.'
            try:self.completed.emit(book,error)
            except RuntimeError:pass
        threading.Thread(target=run,daemon=True,name='cbr-fx-refresh').start()

    def _show_latest(self, book):
        self.book = book
        self.render()
        self._currencies()
        self.changed.emit()

    def on_completed(self,book,error):
        self.busy=False
        if error:
            self.retry_at=time.monotonic()+900
            self.status.setText(error)
            self.render();self._currencies()
            return
        self.book=book;self.retry_at=0;self.render();self._currencies()
        self.status.setText('Курсы Банка России сохранены.');self.changed.emit()
