"""Calendar renderer for the synthetic income preview."""
from datetime import date,timedelta
from decimal import Decimal
from PyQt6.QtCore import Qt,QLocale,QRectF,QDate,QEvent,pyqtSignal
from PyQt6.QtGui import QColor,QFont,QPen,QTextCharFormat
from PyQt6.QtWidgets import QCalendarWidget,QTableView,QToolButton,QToolTip


class IncomeCalendar(QCalendarWidget):
    range_selected=pyqtSignal(object,object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.rows=();self.date_range=None;self.today=date.today()
        self._press_day=None;self._drag_day=None;self._drag_active=False
        self.setDateEditEnabled(False)
        self._grid=self.findChild(QTableView)
        self._grid.viewport().installEventFilter(self);self._grid.installEventFilter(self)
        for name in ('qt_calendar_monthbutton','qt_calendar_yearbutton'):
            button=self.findChild(QToolButton,name)
            if button is not None:button.setEnabled(False)
        self.setLocale(QLocale(QLocale.Language.Russian,QLocale.Country.Russia))
        self.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
        self.setSelectionMode(QCalendarWidget.SelectionMode.SingleSelection)
        self.setGridVisible(False);self.setMinimumHeight(250)
        header=QTextCharFormat();header.setBackground(QColor('#172130'));header.setForeground(QColor('#9eafc7'))
        self.setHeaderTextFormat(header)
        self.setAccessibleName('Календарь текущего месяца. Диапазон: два щелчка или протягивание мышью. Соседние даты неактивны.')
        self.setStyleSheet("""
            QCalendarWidget {background:#172130;color:#e9eff9;}
            QCalendarWidget QWidget#qt_calendar_navigationbar {background:#172130;}
            QCalendarWidget QToolButton {color:#e9eff9;background:#23344c;border:0;border-radius:5px;padding:5px;}
            QCalendarWidget QSpinBox {color:#e9eff9;background:#23344c;}
            QCalendarWidget QAbstractItemView {background:#172130;color:#aabbcf;outline:0;selection-background-color:#23344c;}
        """)

    def _day_at(self,pos):
        index=self._grid.indexAt(pos)
        if not index.isValid() or index.row()<1 or not 0<=index.column()<7:return None
        first=date(self.yearShown(),self.monthShown(),1)
        value=self._grid.model().index(1,0).data(Qt.ItemDataRole.DisplayRole)
        offset=first.weekday() if first.weekday() else (0 if str(value)=='1' else 7)
        day=first-timedelta(days=offset)+timedelta(days=(index.row()-1)*7+index.column())
        if (day.year,day.month)!=(first.year,first.month):return None
        qday=QDate(day.year,day.month,day.day)
        return day if self.minimumDate()<=qday<=self.maximumDate() else None

    def day_summary(self,day):
        rows=[row for row in self.rows if row.day==day]
        income=sum((row.amount for row in rows if row.status!='principal'),Decimal(0))
        principal=sum((row.amount for row in rows if row.status=='principal'),Decimal(0))
        return income,principal,len(rows)

    def eventFilter(self,obj,event):
        if obj is self._grid.viewport():
            kind=event.type()
            if kind==QEvent.Type.ToolTip and getattr(self,'soft_style',False):
                day=self._day_at(event.pos())
                if day is not None:
                    from .redesign import rub
                    income,principal,count=self.day_summary(day)
                    text=f'{day:%d.%m.%Y}'+('\nНет выплат по выбранным фильтрам' if not count else f'\nВыплаты: {count}\nДоход до налога: {rub(income)}')
                    if count:
                        from .preview import STATUSES
                        for status,(label,_) in STATUSES.items():
                            if status=='principal':continue
                            rows=[row for row in self.rows if row.day==day and row.status==status]
                            if rows:text+='\n'+label+': '+rub(sum((row.amount for row in rows),Decimal(0)))
                    if principal:text+='\nВозврат номинала: '+rub(principal)+' (вне дохода)'
                    QToolTip.showText(event.globalPos(),text,self._grid.viewport())
                else:QToolTip.hideText()
                return True
            if kind==QEvent.Type.Wheel:return True
            if kind==QEvent.Type.MouseButtonDblClick:return True
            if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
                self._press_day=self._day_at(event.position().toPoint());self._drag_day=self._press_day;self._drag_active=False
                self._grid.setFocus()
                if self._press_day is not None:
                    day=self._press_day;self.setSelectedDate(QDate(day.year,day.month,day.day))
                return True
            if kind==QEvent.Type.MouseMove and self._press_day is not None:
                day=self._day_at(event.position().toPoint())
                if day is not None:
                    self._drag_day=day
                    if day!=self._press_day:self._drag_active=True
                    if self._drag_active:self.date_range=tuple(sorted((self._press_day,day)));self.updateCells()
                return True
            if kind==QEvent.Type.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton:
                day=self._day_at(event.position().toPoint())
                start=self._press_day;end=self._drag_day;dragged=self._drag_active
                self._press_day=None;self._drag_day=None;self._drag_active=False
                if start is not None:
                    if dragged and end is not None:self.range_selected.emit(*sorted((start,end)))
                    elif day==start:self.clicked.emit(QDate(day.year,day.month,day.day))
                return True
        if obj is self._grid and event.type()==QEvent.Type.KeyPress:
            key=event.key();current=self.selectedDate().toPyDate()
            if (current.year,current.month)!=(self.yearShown(),self.monthShown()):current=date(self.yearShown(),self.monthShown(),1)
            shifts={Qt.Key.Key_Left:-1,Qt.Key.Key_Right:1,Qt.Key.Key_Up:-7,Qt.Key.Key_Down:7}
            if key in shifts:
                day=current+timedelta(days=shifts[key])
                if (day.year,day.month)==(self.yearShown(),self.monthShown()):self.setSelectedDate(QDate(day.year,day.month,day.day))
                return True
            if key in (Qt.Key.Key_PageUp,Qt.Key.Key_PageDown,Qt.Key.Key_Home,Qt.Key.Key_End):return True
            if key in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
                self.clicked.emit(QDate(current.year,current.month,current.day));return True
        return super().eventFilter(obj,event)

    def wheelEvent(self,event):
        event.ignore()

    def paintCell(self,painter,rect,qday):
        from .preview import STATUSES
        day=qday.toPyDate()
        inside=self.minimumDate()<=qday<=self.maximumDate()
        visible=qday.month()==self.monthShown() and qday.year()==self.yearShown()
        cell=QRectF(rect).adjusted(3,2,-3,-2)
        painter.save();painter.setRenderHint(painter.RenderHint.Antialiasing)
        visual=getattr(self,'visual_colors',{})
        selected=visible and inside and self.date_range is not None and self.date_range[0]<=day<=self.date_range[1]
        if getattr(self,'soft_style',False):
            painter.fillRect(QRectF(rect),QColor(visual.get('inspector','#172130')))
            self._paint_soft_day(painter,cell,day,visible and inside,selected,visual)
            painter.restore();return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(visual.get('selected','#304d70') if selected else visual.get('alternate','#1d2a3c') if visible and inside and any(r.day==day for r in self.rows) else visual.get('inspector','#172130')))
        painter.drawRoundedRect(cell,6,6)
        if visible and inside and day==self.today:
            painter.setPen(QPen(QColor(visual.get('accent','#50c5ef')),1));painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(cell,6,6)
        painter.setPen(QColor(visual.get('text','#f1f6ff') if inside and visible else visual.get('muted','#465366')))
        font=QFont('Segoe UI',10)
        if getattr(self,'visual_px',None):font.setPixelSize(self.visual_px)
        painter.setFont(font)
        painter.drawText(cell.adjusted(0,0,0,-6),Qt.AlignmentFlag.AlignCenter,str(day.day))
        statuses=[key for key in STATUSES if visible and inside and any(r.day==day and r.status==key for r in self.rows)]
        for index,status in enumerate(statuses):
            painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(getattr(self,'status_colors',{}).get(status,STATUSES[status][1])))
            x=cell.center().x()+(index-(len(statuses)-1)/2)*9
            painter.drawEllipse(QRectF(x-2.5,cell.bottom()-7,5,5))
        painter.restore()

    def _paint_soft_day(self,painter,cell,day,enabled,selected,visual):
        from .preview import STATUSES
        income,principal,count=self.day_summary(day) if enabled else (Decimal(0),Decimal(0),0)
        has_amount=bool(count and cell.height()>=58 and cell.width()>=66)
        diameter=min(34.0,cell.height()-(24 if has_amount else 7),cell.width()-8)
        circle=QRectF(cell.center().x()-diameter/2,cell.top()+2,diameter,diameter)
        painter.setPen(Qt.PenStyle.NoPen)
        if selected:
            painter.setBrush(QColor(visual.get('selected','#304d70')));painter.drawRoundedRect(cell,9,9)
        if count:
            back=QColor(visual.get('selected','#304d70'));back.setAlpha(120);painter.setBrush(back);painter.drawEllipse(circle)
        if enabled and day==self.today:
            painter.setPen(QPen(QColor(visual.get('accent','#50c5ef')),1.5));painter.setBrush(Qt.BrushStyle.NoBrush);painter.drawEllipse(circle)
        text=QColor(visual.get('text','#f1f6ff') if enabled else visual.get('muted','#465366'))
        if not enabled:text.setAlpha(95)
        painter.setPen(text);font=QFont('Segoe UI');font.setPixelSize(18);font.setWeight(QFont.Weight.DemiBold if count or selected else QFont.Weight.Normal);painter.setFont(font)
        painter.drawText(circle,Qt.AlignmentFlag.AlignCenter,str(day.day))
        if has_amount:
            font.setPixelSize(11);font.setWeight(QFont.Weight.Normal);painter.setFont(font)
            total=income+principal
            value=(f'{total/1000:.1f} тыс.' if abs(total)>=10000 else f'{total:,.0f}'.replace(',',' ')+' ₽').replace('.',',')
            painter.drawText(QRectF(cell.left(),circle.bottom()+1,cell.width(),16),Qt.AlignmentFlag.AlignCenter,value)
        statuses=[key for key in STATUSES if enabled and any(r.day==day and r.status==key for r in self.rows)]
        for index,status in enumerate(statuses):
            painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(getattr(self,'status_colors',{}).get(status,STATUSES[status][1])))
            x=cell.center().x()+(index-(len(statuses)-1)/2)*8
            painter.drawEllipse(QRectF(x-2,cell.bottom()-5,4,4))
