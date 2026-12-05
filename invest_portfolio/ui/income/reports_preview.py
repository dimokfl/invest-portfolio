"""Two independent synthetic report screens; no user storage or broker access."""
from ui.account_labels import account_label,account_scope_name
from calendar import monthrange
from datetime import date,timedelta
from decimal import Decimal
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QTabBar,QStackedWidget,QPushButton,QLabel
from .redesign import IncomePreview as BasePage,DemoPayment,demo_payments,add_months,rub


def shift_month(day,count):
    month=add_months(day,count)
    return date(month.year,month.month,min(day.day,monthrange(month.year,month.month)[1]))


class ReportPage(BasePage):
    def __init__(self,kind,today):
        self.report_kind=kind;self.year_offset=0;self.focus_month=date(today.year,today.month,1)
        self._refreshing=False;self._series_cache={}
        self._seed=demo_payments(today)
        self._templates={}
        for row in self._seed:
            if row.day.year==today.year:
                key=(row.day.month,row.day.day,row.name,row.kind,row.account)
                self._templates[key]=self._templates.get(key,Decimal(0))+row.amount
        super().__init__(today=today)
        self.view_tabs.setCurrentIndex(0 if kind=='income' else 1)
        self.view_tabs.hide();self.period_mode.hide();self.year_filter.hide()
        self.views.setCurrentIndex(0 if kind=='income' else 1)
        self.range_mode.hide()
        self.calendar.range_selected.connect(self.select_date_range)
        self.range_mode.setText('Диапазон дат')
        controls=self.layout().itemAt(2).widget().layout();self.report_controls=controls
        previous=QPushButton('← Год' if kind=='income' else '← Месяц')
        following=QPushButton('Год →' if kind=='income' else 'Месяц →')
        current=QPushButton('От сегодня' if kind=='income' else 'Этот месяц')
        previous.clicked.connect(lambda:self.move_period(-1));following.clicked.connect(lambda:self.move_period(1))
        current.clicked.connect(self.reset_period)
        self.navigation_caption=QLabel();self.navigation_caption.setObjectName('Muted')
        for index,widget in enumerate((previous,self.navigation_caption,following,current)):
            controls.insertWidget(index,widget)
        self.period_strip=None
        if kind=='income':
            for widget in (previous,following,current,self.navigation_caption):widget.hide()
            self.period_strip=QWidget();self.period_strip.setObjectName('IncomePeriodStrip');self.period_strip_layout=QHBoxLayout(self.period_strip)
            self.period_strip_layout.setContentsMargins(0,0,0,0);self.period_strip_layout.setSpacing(7)
            self.layout().insertWidget(2,self.period_strip)
        if kind=='calendar':
            for widget in (previous,following,current,self.navigation_caption):widget.hide()
        self.kind_filter.addItem('Прочее')
        self.calendar.currentPageChanged.connect(self.calendar_page_changed)
        for label in self.findChildren(QLabel):
            if label.text()=='Доходы':label.setText('Доход портфеля' if kind=='income' else 'Календарь инвестора')
        self.refresh()

    def rows_for_year(self,year):
        if year in self._series_cache:return self._series_cache[year]
        rows=[]
        for key,amount in self._templates.items():
            month,day,name,kind,account=key
            target=date(year,month,day)
            if target<self.today:
                # Synthetic fixed history fixtures; never infer actual user receipts.
                stored=[r for r in self._seed if r.day==target and r.name==name and r.account==account]
                if stored:rows.extend(stored)
            else:
                status='announced' if (target-self.today).days<90 else 'estimated'
                rows.append(DemoPayment(target,name,kind,account,status,amount))
        for month in (3,6,9,12):
            target=date(year,month,28)
            if target>=self.today:
                rows.append(DemoPayment(target,'Денежный фонд · демо','Прочее','Основной','estimated',Decimal('1800')))
        self._series_cache[year]=tuple(rows)
        return self._series_cache[year]

    def select_period(self,index):
        self.year_offset=index;self.clear_month()

    def update_period_strip(self):
        if self.period_strip is None:return
        layout=self.period_strip_layout
        while layout.count():
            item=layout.takeAt(0)
            if item.widget():item.widget().deleteLater()
        previous=QPushButton('‹');previous.setFixedWidth(36);previous.clicked.connect(lambda:self.move_period(-1));layout.addWidget(previous)
        indices=list(range(-4,5)) if -4<=self.year_offset<=4 else sorted(set([0,*range(self.year_offset-3,self.year_offset+4)]))
        for index in indices:
            year=self.today.year+index+(1 if index<0 else 0)
            label='На год вперёд' if index==0 else str(year)
            button=QPushButton(label);button.setCheckable(True);button.setChecked(index==self.year_offset)
            button.setStyleSheet('QPushButton:checked {background:#285963;color:#f4ffff;border:1px solid #6bbbc9;}')
            button.clicked.connect(lambda checked=False,selected=index:self.select_period(selected));layout.addWidget(button)
        following=QPushButton('›');following.setFixedWidth(36);following.clicked.connect(lambda:self.move_period(1));layout.addWidget(following);layout.addStretch()

    def move_period(self,step):
        if self.report_kind=='income':
            if not 1901<=self.today.year+self.year_offset+step<=2098:return
            self.year_offset+=step
        else:self.focus_month=shift_month(self.focus_month,step)
        self.clear_month()

    def reset_period(self):
        self.year_offset=0;self.focus_month=date(self.today.year,self.today.month,1);self.clear_month()

    def calendar_page_changed(self,year,month):
        if self._refreshing:return
        self.focus_month=date(year,month,1)
        self.selected_dates=None;self.selected_month=None;self.range_anchor=None
        self.refresh()

    def select_date_range(self,start,end):
        if (start.year,start.month)!=(self.focus_month.year,self.focus_month.month) or (end.year,end.month)!=(self.focus_month.year,self.focus_month.month):return
        self.selected_dates=(start,end);self.selected_month=None;self.range_anchor=None;self.refresh()

    def select_calendar_date(self,qday):
        day=qday.toPyDate()
        if (day.year,day.month)!=(self.focus_month.year,self.focus_month.month):return
        self.selected_month=None
        if self.range_anchor is None:
            self.range_anchor=day;self.selected_dates=(day,day)
        else:
            self.selected_dates=None if self.range_anchor==day else tuple(sorted((self.range_anchor,day)))
            self.range_anchor=None
        self.refresh()

    def refresh(self,*_):
        if self._refreshing:return
        self._refreshing=True
        try:
            if self.report_kind=='income':
                if self.year_offset==0:
                    start=date(self.today.year,self.today.month,1);end=add_months(start,12)
                else:
                    year=self.today.year+self.year_offset+(1 if self.year_offset<0 else 0)
                    start=date(year,1,1);end=date(year+1,1,1)
                self.month_divisor=Decimal(12)
                self.chart_months_override=tuple(shift_month(start,i) for i in range(12))
            else:
                start=self.focus_month;end=add_months(start,1);self.month_divisor=Decimal(1)
                self.calendar_bounds_override=(date(self.today.year-2,1,1),date(2100,1,1))
            self.report_period_override=(start,end)
            years={start.year,end.year}
            if self.selected_dates:years.update(range(self.selected_dates[0].year,self.selected_dates[1].year+1))
            self.all_rows=tuple(sorted((r for year in sorted(years) for r in self.rows_for_year(year)),key=lambda r:r.day))
            if self.report_kind=='calendar':
                account=account_scope_name(self.account_filter);kind=self.kind_filter.currentText();status=self.status_filter.currentData()
                self.selection_rows_override=tuple(r for r in self.all_rows if
                    (account=='Все счета' or r.account==account) and (kind=='Все выплаты' or r.kind==kind)
                    and (status is None or r.status==status))
            super().refresh()
            self.period_label.setText(f'{start:%d.%m.%Y} — {end-timedelta(days=1):%d.%m.%Y}')
            self.year_filter.hide()
            if hasattr(self,'period_strip'):self.update_period_strip()
            if hasattr(self,'navigation_caption'):
                self.navigation_caption.setText(str(start.year)+'–'+str(end.year) if self.report_kind=='income' else start.strftime('%m.%Y'))
            if self.report_kind=='income':
                self.chart.setStyleSheet('background:transparent;')
                self.primary_caption.setText('Исторический доход' if end<=self.today else 'Ориентировочный доход за год')
                self.range_hint.setText('Поступления по полным месяцам, тыс. ₽')
                self.demo_banner.setToolTip('Демонстрация. Будущий доход рассчитан по текущим демоактивам без роста портфеля. Исторические примеры пока не подключены к рабочей базе.')
                self.selection_label.setText(self.selection_label.text().replace('Все выплаты за период','Выплаты за год'))
                if end<=self.today and not any(start<=r.day<end for r in self.all_rows):
                    self.cards[0].setText('Нет истории')
                    for card in self.cards[1:]:card.setText('—')
                    self.subtotal_label.setText('История за период отсутствует в демонстрации')
                    self.range_hint.setText('За этот период в демонстрации нет истории. В рабочем режиме история поступает из базы.')
            else:
                self.primary_caption.setText('Выплаты за показанный месяц')
                filtered=self.calendar.rows
                received=sum((r.amount for r in filtered if r.status=='received'),Decimal(0))
                expected=sum((r.amount for r in filtered if r.status!='received'),Decimal(0))
                upcoming=next((r.day for r in filtered if r.day>=self.today and r.status!='received'),None)
                self.metric_captions[0].setText('Получено за месяц');self.cards[1].setText(rub(received))
                self.metric_captions[1].setText('Ожидается за месяц');self.cards[2].setText(rub(expected))
                self.metric_captions[2].setText('Ближайшая выплата');self.cards[3].setText(upcoming.strftime('%d.%m') if upcoming else '—')
                self.metric_captions[3].setText('Доходность месяца')
                self.calendar.rows=filtered
                self.calendar.setCurrentPage(start.year,start.month);self.calendar.updateCells()
                self.range_hint.setText('Выберите конец диапазона или протяните мышью.' if self.range_anchor is not None else 'Диапазон: два щелчка или протягивание мышью.')
                if self.selected_dates is None:self.selection_label.setText('Выплаты за месяц')
        finally:self._refreshing=False


class ReportsPreview(QWidget):
    def __init__(self,today=None):
        super().__init__();today=today or date.today()
        self.setWindowTitle('Investments · Два отчёта · Демонстрация')
        self.setObjectName('ReportsPreview')
        self.setStyleSheet('QWidget#ReportsPreview {background:#0d131d;color:#edf4ff;}')
        layout=QVBoxLayout(self);layout.setContentsMargins(0,12,0,0);layout.setSpacing(0)
        self.view_tabs=QTabBar();self.view_tabs.addTab('Доход портфеля');self.view_tabs.addTab('Календарь инвестора')
        self.view_tabs.setExpanding(False);self.view_tabs.setDrawBase(False)
        self.view_tabs.setStyleSheet('QTabBar::tab {background:#172130;color:#aabbcf;padding:12px 24px;margin-left:12px;border-radius:8px;} QTabBar::tab:selected {background:#244852;color:#f2fbff;}')
        self.pages=QStackedWidget();self.pages.addWidget(ReportPage('income',today));self.pages.addWidget(ReportPage('calendar',today))
        self.view_tabs.currentChanged.connect(self.pages.setCurrentIndex)
        layout.addWidget(self.view_tabs);layout.addWidget(self.pages,1)
