"""Synthetic UI preview. Does not import database/settings or contact providers."""
from ui.account_labels import account_label,account_scope_name
from dataclasses import dataclass,replace
from datetime import date,timedelta
from decimal import Decimal
from PyQt6.QtCore import Qt,QRectF,pyqtSignal,QDate
from PyQt6.QtGui import QColor,QFont,QPainter,QPen
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QFrame,QPushButton,
    QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QToolTip,QMessageBox,
    QStackedWidget,QTabBar,QCheckBox)
from .calendar_preview import IncomeCalendar

MONTHS=('Янв','Фев','Мар','Апр','Май','Июн','Июл','Авг','Сен','Окт','Ноя','Дек')
STATUSES={'received':('Получено','#2DD4BF'),'waiting':('Ожидается зачисление','#F4C95D'),
          'announced':('Объявлено','#60A5FA'),'estimated':('Прогноз','#E58BC8')}


def rub(value):
    return f'{value:,.2f}'.replace(',',' ').replace('.',',')+' ₽'

@dataclass(frozen=True)
class DemoPayment:
    day:date
    name:str
    kind:str
    account:str
    status:str
    amount:Decimal


def add_months(day,count):
    index=day.year*12+day.month-1+count
    return date(index//12,index%12+1,1)


def demo_payments(today):
    rows=[]
    totals=(18400,22600,20100,27900,24500,31700,40900,26800,29400,33800,25200,36700)
    for year in range(today.year-2,today.year+3):
        factor=Decimal(1)+Decimal('0.06')*(year-today.year)
        for month,total in enumerate(totals,1):
            for day,name,kind,share,account in (
                (7,'ОФЗ · демонстрационный выпуск','Купон','0.45','Основной'),
                (16,'Северная энергия · демо','Дивиденд','0.35','Основной'),
                (24,'Инфраструктура · демо','Купон','0.20','ИИС')):
                payment_day=date(year,month,day)
                days_ahead=(payment_day-today).days
                status='received' if days_ahead<0 else ('announced' if days_ahead<90 else 'estimated')
                amount=(Decimal(total)*Decimal(share)*factor).quantize(Decimal('0.01'))
                rows.append(DemoPayment(payment_day,name,kind,account,status,amount))
    if today.day>7:
        original=next(r for r in rows if r.day==date(today.year,today.month,7))
        rows.remove(original)
        received=(original.amount*Decimal('0.4')).quantize(Decimal('0.01'))
        rows.extend((replace(original,status='received',amount=received),
                     replace(original,status='waiting',amount=original.amount-received)))
    return tuple(sorted(rows,key=lambda r:r.day))


class IncomeChart(QWidget):
    month_selected=pyqtSignal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.rows=();self.selected=None;self.focus_month=1
        self.months=tuple(date(date.today().year,m,1) for m in range(1,13))
        self.setMinimumHeight(240)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName('Выплаты по месяцам. Стрелки для выбора, Enter для фильтра.')

    def month_rect(self,month):
        width=(self.width()-56)/12
        return QRectF(38+(month-1)*width,12,width,max(40,self.height()-36))

    def month_totals(self):
        return tuple(sum((r.amount for r in self.rows if (r.day.year,r.day.month)==(day.year,day.month)),Decimal(0)) for day in self.months)

    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        totals=self.month_totals();peak=max(totals,default=Decimal(0)) or Decimal(1)
        baseline=self.height()-40; height=baseline-42
        painter.setFont(QFont('Segoe UI',9))
        for step in range(1,4):
            y=baseline-height*step/3
            painter.setPen(QPen(QColor('#293447'),1,Qt.PenStyle.DashLine))
            painter.drawLine(35,int(y),self.width()-12,int(y))
        for month in range(1,13):
            box=self.month_rect(month);x=box.x()+box.width()*0.22;bar_w=box.width()*0.56
            if month==self.selected:
                painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor('#233650'))
                painter.drawRoundedRect(box.adjusted(1,0,-1,0),10,10)
            y=baseline
            for status,(_,color) in STATUSES.items():
                amount=sum((r.amount for r in self.rows if (r.day.year,r.day.month)==(self.months[month-1].year,self.months[month-1].month) and r.status==status),Decimal(0))
                bar_h=float(amount/peak)*height
                if bar_h:
                    painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(color))
                    painter.drawRoundedRect(QRectF(x,y-bar_h,bar_w,bar_h),3,3)
                    y-=bar_h
            painter.setPen(QColor('#e7eef8' if month==self.selected else '#9eafc7'))
            painter.drawText(QRectF(box.x(),y-27,box.width(),22),Qt.AlignmentFlag.AlignCenter,
                             f'{totals[month-1]/1000:.1f} тыс'.replace('.',','))
            painter.drawText(QRectF(box.x(),baseline+8,box.width(),22),Qt.AlignmentFlag.AlignCenter,f'{MONTHS[self.months[month-1].month-1]} {str(self.months[month-1].year)[2:]}')
            if self.hasFocus() and month==self.focus_month:
                painter.setPen(QPen(QColor('#62cfff'),1));painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(box.adjusted(2,1,-2,-1),8,8)

    def _month_at(self,pos):
        return next((m for m in range(1,13) if self.month_rect(m).contains(pos)),None)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            month=self._month_at(event.position())
            if month:self.focus_month=month;self.month_selected.emit(month)

    def mouseMoveEvent(self,event):
        month=self._month_at(event.position())
        if month:
            QToolTip.showText(event.globalPosition().toPoint(),f'{MONTHS[self.months[month-1].month-1]} {self.months[month-1].year} · {rub(self.month_totals()[month-1])}\nНажмите, чтобы увидеть выплаты',self)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right):
            self.focus_month=((self.focus_month-1+(1 if event.key()==Qt.Key.Key_Right else -1))%12)+1
            self.update()
        elif event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
            self.month_selected.emit(self.focus_month)
        else:super().keyPressEvent(event)


STYLE="""
QWidget#IncomePreview {background:#101722;color:#e9eff9;}
QLabel {color:#e9eff9;background:transparent;}
QLabel#Muted {color:#92a3bb;}
QLabel#Demo {color:#b9dff0;background:#172a39;border:1px solid #29485d;border-radius:9px;padding:10px;}
QFrame#Card,QFrame#Panel {background:#172130;border:1px solid #293447;border-radius:13px;}
QComboBox,QPushButton {color:#dce7f7;background:#202e41;border:1px solid #34465f;border-radius:7px;padding:7px 12px;min-height:20px;}
QPushButton:hover,QComboBox:hover {background:#2b4058;border-color:#59b9e4;}
QPushButton:focus,QComboBox:focus {border-color:#78cefa;}
QPushButton:disabled {color:#6a7f98;}
QComboBox QAbstractItemView {background:#202e41;color:#edf4ff;selection-background-color:#36526e;}
QTableWidget {background:#172130;alternate-background-color:#1b2738;color:#e4edf9;border:0;gridline-color:#293447;selection-background-color:#2b4563;}
QHeaderView::section {background:#172130;color:#94a8c3;border:0;border-bottom:1px solid #34465f;padding:10px;text-align:left;}
QTableWidget::item {padding:8px;border-bottom:1px solid #263347;}
QScrollBar:vertical {background:#172130;width:10px;}
QScrollBar::handle:vertical {background:#3c5069;border-radius:4px;min-height:28px;}
QToolTip {background:#23344c;color:#f1f6ff;border:1px solid #425e80;padding:7px;}
"""


class IncomePreview(QWidget):
    def __init__(self,today=None):
        super().__init__()
        self.setObjectName('IncomePreview');self.setWindowTitle('Investments · Доходы · Демонстрация')
        self.setStyleSheet(STYLE);self.setFont(QFont('Segoe UI',10));self.setMinimumSize(980,740)
        self.today=today or date.today()
        self.all_rows=demo_payments(self.today);self.selected_month=None
        self.selected_dates=None;self.range_anchor=None
        root=QVBoxLayout(self);root.setContentsMargins(26,22,26,22);root.setSpacing(15)
        heading=QHBoxLayout()
        title=QLabel('Доходы от активов');title.setFont(QFont('Segoe UI',23,QFont.Weight.DemiBold));heading.addWidget(title)
        heading.addStretch();self.period_label=QLabel();self.period_label.setObjectName('Muted');heading.addWidget(self.period_label)
        root.addLayout(heading)
        self.demo_banner=QLabel('Демонстрационные данные · До налога · Не являются вашим портфелем')
        self.demo_banner.setObjectName('Demo');root.addWidget(self.demo_banner)
        self.cards=[];cards=QHBoxLayout();cards.setSpacing(10)
        for label in ('Доход за период','В среднем за месяц','В среднем за день','Уже получено','Доходность выплат'):
            card=QFrame();card.setObjectName('Card');layout=QVBoxLayout(card);layout.setContentsMargins(16,12,16,12)
            caption=QLabel(label);caption.setObjectName('Muted');layout.addWidget(caption)
            value=QLabel();value.setFont(QFont('Segoe UI',19,QFont.Weight.DemiBold));layout.addWidget(value)
            self.cards.append(value);cards.addWidget(card,1)
        root.addLayout(cards)
        self.yield_note=QLabel();self.yield_note.setObjectName('Muted');self.yield_note.setWordWrap(True)
        root.addWidget(self.yield_note)
        period_row=QHBoxLayout()
        self.period_mode=QComboBox();self.period_mode.addItems(['Календарный год','12 месяцев от текущего месяца'])
        self.period_mode.setAccessibleName('Режим периода')
        self.year_filter=QComboBox()
        for year in range(self.today.year-2,self.today.year+3):self.year_filter.addItem(str(year),year)
        self.year_filter.setCurrentIndex(2);self.year_filter.setAccessibleName('Календарный год')
        period_row.addWidget(self.period_mode);period_row.addWidget(self.year_filter)
        self.period_hint=QLabel();self.period_hint.setObjectName('Muted');period_row.addWidget(self.period_hint);period_row.addStretch()
        root.addLayout(period_row)
        self.period_mode.currentIndexChanged.connect(self.change_period)
        self.year_filter.currentIndexChanged.connect(self.change_period)
        filter_row=QHBoxLayout();filter_row.setSpacing(10)
        self.account_filter=QComboBox();self.account_filter.addItems(['Все счета','Основной','ИИС']);self.account_filter.setAccessibleName('Счёт')
        self.kind_filter=QComboBox();self.kind_filter.addItems(['Все выплаты','Купон','Дивиденд']);self.kind_filter.setAccessibleName('Вид выплаты')
        self.status_filter=QComboBox();self.status_filter.addItem('Все статусы',None)
        for key,(label,_) in STATUSES.items():self.status_filter.addItem(label,key)
        self.status_filter.setAccessibleName('Статус выплаты')
        for combo in (self.account_filter,self.kind_filter,self.status_filter):
            combo.currentIndexChanged.connect(self.refresh);filter_row.addWidget(combo)
        filter_row.addStretch();root.addLayout(filter_row)
        panel=QFrame();panel.setObjectName('Panel');pl=QVBoxLayout(panel);pl.setContentsMargins(15,12,15,10)
        view_heading=QHBoxLayout()
        self.view_tabs=QTabBar();self.view_tabs.addTab('Гистограмма');self.view_tabs.addTab('Календарь')
        self.view_tabs.setExpanding(False)
        self.view_tabs.setStyleSheet('QTabBar::tab {background:#202e41;color:#aabbcf;padding:8px 18px;border-radius:5px;margin-right:6px;} QTabBar::tab:selected {background:#304d70;color:#f0f6ff;}')
        view_heading.addWidget(self.view_tabs);view_heading.addStretch()
        self.range_mode=QCheckBox('Диапазон дат');self.range_mode.setStyleSheet('color:#cad8e9;')
        self.range_mode.setToolTip('Два щелчка: сначала начало, затем конец диапазона. Можно выбрать даты в разных месяцах.')
        self.range_mode.toggled.connect(self.range_mode_changed);view_heading.addWidget(self.range_mode)
        pl.addLayout(view_heading)
        self.range_hint=QLabel('');self.range_hint.setObjectName('Muted');pl.addWidget(self.range_hint)
        self.views=QStackedWidget();self.views.setMinimumHeight(260)
        self.chart=IncomeChart();self.chart.month_selected.connect(self.select_month);self.views.addWidget(self.chart)
        self.calendar=IncomeCalendar();self.calendar.today=self.today
        self.calendar.clicked.connect(self.select_calendar_date);self.views.addWidget(self.calendar)
        self.view_tabs.currentChanged.connect(self.change_view)
        pl.addWidget(self.views,1)
        self.range_mode.hide()
        legend=QHBoxLayout();legend.setSpacing(22)
        for label,color in STATUSES.values():
            item=QLabel(f'<span style="color:{color}">●</span>  {label}');item.setObjectName('Muted');legend.addWidget(item)
        legend.addStretch();pl.addLayout(legend);root.addWidget(panel,4)
        list_heading=QHBoxLayout()
        self.selection_label=QLabel();self.selection_label.setFont(QFont('Segoe UI',12,QFont.Weight.DemiBold));list_heading.addWidget(self.selection_label)
        list_heading.addStretch();self.subtotal_label=QLabel();list_heading.addWidget(self.subtotal_label)
        self.reset_button=QPushButton('Сбросить даты');self.reset_button.clicked.connect(self.clear_month);list_heading.addWidget(self.reset_button)
        root.addLayout(list_heading)
        self.table=QTableWidget(0,6);self.table.setHorizontalHeaderLabels(['Дата','Актив / эмитент','Выплата','Счёт','Статус','Сумма до налога'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide();self.table.verticalHeader().setDefaultSectionSize(43)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(170);self.table.cellDoubleClicked.connect(self.open_details)
        root.addWidget(self.table,3)
        footer=QLabel('Выбор месяца или даты фильтрует список. Цветные точки — статусы выплат. Двойной щелчок по строке — подробности.');footer.setObjectName('Muted');root.addWidget(footer)
        self.refresh()

    def change_period(self,*_):
        self.selected_month=None;self.selected_dates=None;self.range_anchor=None
        self.refresh()

    def change_view(self,index):
        self.views.setCurrentIndex(index)
        self.range_mode.setVisible(index==1)
        self.range_hint.setText(('Диапазон: выберите начало, затем конец.' if self.range_mode.isChecked() else 'Выберите день. Повторный щелчок снимает выбор.') if index==1 else 'Нажмите на столбец месяца, чтобы увидеть его выплаты.')
        if index==1 and self.selected_month is not None:
            month=self.chart.months[self.selected_month-1]
            self.calendar.setCurrentPage(month.year,month.month)

    def range_mode_changed(self,*_):
        self.range_anchor=None
        self.refresh()

    def select_calendar_date(self,qday):
        day=qday.toPyDate()
        if not self.period_start<=day<self.period_end:
            return
        self.selected_month=None
        if self.range_mode.isChecked():
            if self.range_anchor is None:
                self.range_anchor=day;self.selected_dates=(day,day)
            else:
                self.selected_dates=tuple(sorted((self.range_anchor,day)));self.range_anchor=None
        else:
            self.selected_dates=None if self.selected_dates==(day,day) else (day,day)
        self.refresh()

    def select_month(self,month):
        self.selected_month=None if self.selected_month==month else month
        self.selected_dates=None;self.range_anchor=None
        self.refresh()

    def clear_month(self):
        self.selected_month=None;self.selected_dates=None;self.range_anchor=None;self.refresh()

    def refresh(self,*_):
        account=account_scope_name(self.account_filter);kind=self.kind_filter.currentText();status=self.status_filter.currentData()
        rolling=self.period_mode.currentIndex()==1
        self.year_filter.setEnabled(not rolling)
        start=date(self.today.year,self.today.month,1) if rolling else date(self.year_filter.currentData(),1,1)
        end=add_months(start,12)
        self.period_start,self.period_end=start,end
        self.period_label.setText(f'{MONTHS[start.month-1]} {start.year} — {MONTHS[add_months(start,11).month-1]} {add_months(start,11).year}')
        self.period_hint.setText('Текущий месяц + 11 следующих' if rolling else 'С 1 января по 31 декабря')
        rows=tuple(r for r in self.all_rows if start<=r.day<end and (account=='Все счета'  or r.account==account)
            and (kind=='Все выплаты' or r.kind==kind) and (status is None or r.status==status))
        self.annual_total=sum((r.amount for r in rows),Decimal(0))
        received=sum((r.amount for r in rows if r.status=='received'),Decimal(0))
        for label,value in zip(self.cards,(self.annual_total,self.annual_total/12,self.annual_total/Decimal((end-start).days),received)):
            label.setText(rub(value))
        # Synthetic valuation snapshots, scoped to the same accounts/assets.
        valuations={'Основной':{'Купон':Decimal('1500000'),'Дивиденд':Decimal('900000')},'ИИС':{'Купон':Decimal('600000')}}
        self.valuation=sum((value for acc,assets in valuations.items() for asset_kind,value in assets.items()
            if (account=='Все счета' or account==acc) and (kind=='Все выплаты' or kind==asset_kind)),Decimal(0))
        self.period_yield=self.annual_total/self.valuation*100 if self.valuation else None
        def percent(value):return f'{value:.2f} %'.replace('.',',') if value is not None else 'Нет оценки'
        self.cards[4].setText(percent(self.period_yield))
        valuation_day=min(start,self.today)
        self.yield_note.setText(f'Доходность выплат: суммы до налога ÷ стоимость активов на {valuation_day:%d.%m.%Y} ({rub(self.valuation)}, демо). Процент за выбранный период.')
        self.cards[4].setToolTip('Сумма полученных и ожидаемых выплат за период / оценка выбранных активов × 100%. Без годового пересчёта. Налог не рассчитан. Демо-оценка.')
        self.chart.months=tuple(add_months(start,i) for i in range(12))
        self.chart.rows=rows;self.chart.selected=self.selected_month;self.chart.update()
        self.calendar.rows=rows
        self.calendar.setMinimumDate(QDate(start.year,start.month,start.day))
        last=end-timedelta(days=1)
        self.calendar.setMaximumDate(QDate(last.year,last.month,last.day))
        if not (start.year,start.month)<=(self.calendar.yearShown(),self.calendar.monthShown())<=(last.year,last.month):
            focus=self.today if start<=self.today<end else start
            self.calendar.setCurrentPage(focus.year,focus.month)
        if self.selected_dates is not None:
            selected_start,selected_end=self.selected_dates
        elif self.selected_month is not None:
            selected_start=self.chart.months[self.selected_month-1]
            selected_end=add_months(selected_start,1)-timedelta(days=1)
        else:
            selected_start=selected_end=None
        self.calendar.date_range=(selected_start,selected_end) if selected_start is not None else None
        self.calendar.updateCells()
        if self.range_mode.isChecked():
            hint='Выберите конец диапазона. Можно перелистнуть месяц.' if self.range_anchor is not None else 'Диапазон: выберите начало, затем конец.'
        else:hint='Выберите день. Повторный щелчок снимает выбор.'
        self.range_hint.setText(hint if self.view_tabs.currentIndex()==1 else 'Нажмите на столбец месяца, чтобы увидеть его выплаты.')
        self.visible_rows=tuple(r for r in rows if selected_start is None or selected_start<=r.day<=selected_end)
        self.selected_total=sum((r.amount for r in self.visible_rows),Decimal(0))
        if selected_start is None:title='Все выплаты за период'
        elif selected_start==selected_end:title=f'Выплаты · {selected_start:%d.%m.%Y}'
        else:title=f'Выплаты · {selected_start:%d.%m.%Y} — {selected_end:%d.%m.%Y}'
        self.selection_label.setText(title)
        selected_yield=self.selected_total/self.valuation*100 if self.valuation else None
        self.subtotal_label.setText(f'{len(self.visible_rows)} записей  ·  {rub(self.selected_total)}  ·  {percent(selected_yield)} за выборку')
        self.reset_button.setEnabled(selected_start is not None)
        self.table.setRowCount(len(self.visible_rows))
        for index,row in enumerate(self.visible_rows):
            values=(row.day.strftime('%d.%m.%Y'),row.name,row.kind,row.account,STATUSES[row.status][0],rub(row.amount))
            for col,value in enumerate(values):
                item=QTableWidgetItem(value)
                if col==4:item.setForeground(QColor(STATUSES[row.status][1]))
                if col==5:item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(index,col,item)
        if selected_start is not None:self.table.scrollToTop()

    def open_details(self,row,column):
        item=self.visible_rows[row]
        box=QMessageBox(self);box.setWindowTitle('Демонстрационная выплата')
        box.setText(f'{item.name}\n{item.day:%d.%m.%Y} · {item.account}\n{item.kind} · {STATUSES[item.status][0]}\n\nСумма до налога: {rub(item.amount)}\nФактический налог: неизвестен\nИсточник: синтетический пример')
        box.setStyleSheet('QMessageBox {background:#172130;} QLabel {color:#edf4ff;} QPushButton {color:#edf4ff;}');box.exec()
