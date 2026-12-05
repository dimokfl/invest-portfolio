"""Synthetic UI preview. Does not import database/settings or contact providers."""
from ui.account_labels import account_label,account_scope_name
from dataclasses import dataclass,replace
from datetime import date,timedelta
from decimal import Decimal
from PyQt6.QtCore import Qt,QRectF,QPointF,pyqtSignal,QDate
from PyQt6.QtGui import QColor,QFont,QPainter,QPen,QPainterPath,QLinearGradient
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QFrame,QPushButton,
    QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QToolTip,QMessageBox,
    QStackedWidget,QTabBar,QCheckBox,QGridLayout)
from .calendar_preview import IncomeCalendar
from ui.dropdown import BelowComboBox as QComboBox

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


def status_color(status,soft=False):
    # Principal is capital returned, visually distinct from income and forecasts.
    return QColor('#DDA461' if soft and status=='principal' else STATUSES[status][1])


def stack_outline(segments):
    path=QPainterPath()
    if not segments:return path
    rect=QRectF(segments[0][1])
    for _,segment in segments[1:]:rect=rect.united(segment)
    radius=min(6.0,rect.width()*0.28,rect.height()/2)
    path.moveTo(rect.left(),rect.bottom());path.lineTo(rect.left(),rect.top()+radius)
    path.quadTo(rect.left(),rect.top(),rect.left()+radius,rect.top())
    path.lineTo(rect.right()-radius,rect.top());path.quadTo(rect.right(),rect.top(),rect.right(),rect.top()+radius)
    path.lineTo(rect.right(),rect.bottom());path.closeSubpath()
    return path


def paint_status(painter,rect,status,highlighted=False,soft=False):
    color=status_color(status,soft);color=color.lighter(110 if soft else 125) if highlighted else color
    if soft:
        gradient=QLinearGradient(rect.topLeft(),rect.bottomLeft())
        gradient.setColorAt(0,color.lighter(108));gradient.setColorAt(1,color.darker(103))
        painter.fillRect(rect,gradient)
    else:painter.fillRect(rect,color)
    if status in ('estimated','waiting','principal'):
        painter.save();painter.setClipRect(rect,Qt.ClipOperation.IntersectClip)
        ink=color.darker(160);ink.setAlpha(105 if soft else 255);painter.setPen(QPen(ink,1))
        step=8 if status=='estimated' else 14
        if soft and status=='principal':
            for y in range(int(rect.top())+6,int(rect.bottom()),12):painter.drawLine(int(rect.left()),y,int(rect.right()),y)
        else:
            for offset in range(-int(rect.height()),int(rect.width())+int(rect.height())+step,step):
                painter.drawLine(int(rect.left()+offset),int(rect.bottom()),int(rect.left()+offset+rect.height()),int(rect.top()))
        painter.restore()


class StatusSwatch(QWidget):
    def __init__(self,status,parent=None):
        super().__init__(parent);self.status=status;self.setFixedSize(22,14);self.setAccessibleName(STATUSES[status][0])
    def paintEvent(self,event):
        painter=QPainter(self);soft=getattr(self,'soft_style',False)
        if soft:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip=QPainterPath();clip.addRoundedRect(QRectF(self.rect()),3,3);painter.setClipPath(clip)
        paint_status(painter,QRectF(self.rect()),self.status,soft=soft)


class IncomeChart(QWidget):
    month_selected=pyqtSignal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName('IncomeLineCanvas')
        self.rows=();self.monthly_series=();self.selected=None;self.hovered=None;self.focus_month=1
        self.kind_series=()
        self.months=tuple(date(date.today().year,m,1) for m in range(1,13))
        self.setMinimumHeight(240)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName('Выплаты по месяцам. Стрелки для выбора, Enter для фильтра.')

    def month_rect(self,month):
        left=62 if getattr(self,'soft_style',False) else 38
        width=(self.width()-left-18)/12
        return QRectF(left+(month-1)*width,12,width,max(40,self.height()-36))

    def month_end(self,index):
        return self.bucket_ends[index] if hasattr(self,'bucket_ends') else add_months(self.months[index],1)

    def month_totals(self):
        if self.monthly_series:
            by_month={(point.period_start.year,point.period_start.month):point.total for point in self.monthly_series}
            return tuple(by_month.get((day.year,day.month),Decimal(0)) for day in self.months)
        return tuple(sum((r.amount for r in self.rows if day<=r.day<self.month_end(index)),Decimal(0)) for index,day in enumerate(self.months))

    def segment_rects(self,month):
        totals=self.month_totals();peak=max(totals,default=Decimal(0)) or Decimal(1)
        baseline=self.height()-(54 if getattr(self,'modern_layout',False) else 40);height=baseline-42
        box=self.month_rect(month);x=box.x()+box.width()*0.22;bar_w=box.width()*0.56;y=baseline;result=[]
        point=next((p for p in self.monthly_series if (p.period_start.year,p.period_start.month)==(self.months[month-1].year,self.months[month-1].month)),None)
        amounts=dict(point.amounts_by_status) if point is not None else None
        for status in STATUSES:
            amount=amounts.get(status,Decimal(0)) if amounts is not None else sum((r.amount for r in self.rows if self.months[month-1]<=r.day<self.month_end(month-1) and r.status==status),Decimal(0))
            bar_h=float(amount/peak)*height
            if bar_h>0:result.append((status,QRectF(x,y-bar_h,bar_w,bar_h)));y-=bar_h
        return result

    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        totals=self.month_totals();peak=max(totals,default=Decimal(0)) or Decimal(1)
        baseline=self.height()-(54 if getattr(self,'modern_layout',False) else 40); height=baseline-42
        font=QFont('Segoe UI',9)
        if getattr(self,'visual_px',None):font.setPixelSize(13)
        painter.setFont(font);visual=getattr(self,'visual_colors',{});soft=getattr(self,'soft_style',False)
        if soft:
            if not self.rows:
                painter.setPen(QColor(visual.get('muted','#526985')))
                painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'Нет записей по выбранным фильтрам')
                return
            self._paint_soft_line(painter,totals,baseline,visual)
            return
        for step in range(1,4):
            y=baseline-height*step/3
            grid=QColor(visual.get('divider','#293447'))
            if soft:grid.setAlpha(125)
            painter.setPen(QPen(grid,0.8 if soft else 1,Qt.PenStyle.DashLine))
            painter.drawLine(35,int(y),self.width()-12,int(y))
        for month in range(1,13):
            box=self.month_rect(month);x=box.x()+box.width()*0.22;bar_w=box.width()*0.56
            y=baseline
            segments=self.segment_rects(month);outline=stack_outline(segments)
            if soft and segments:
                painter.save();painter.translate(0,2);painter.fillPath(outline,QColor(0,0,0,28));painter.restore()
                painter.save();painter.setClipPath(outline)
            for status,rect in segments:
                paint_status(painter,rect,status,highlighted=month in (self.selected,self.hovered),soft=soft)
                y=rect.top()
            if soft and segments:painter.restore()
            painter.setPen(QColor(visual.get('text','#e7eef8') if month==self.selected else visual.get('muted','#9eafc7')))
            painter.drawText(QRectF(box.x(),y-27,box.width(),22),Qt.AlignmentFlag.AlignCenter,
                             f'{totals[month-1]/1000:.1f}'.replace('.',','))
            if getattr(self,'modern_layout',False):
                painter.drawText(QRectF(box.x(),baseline+5,box.width(),20),Qt.AlignmentFlag.AlignCenter,MONTHS[self.months[month-1].month-1])
                painter.drawText(QRectF(box.x(),baseline+24,box.width(),18),Qt.AlignmentFlag.AlignCenter,str(self.months[month-1].year))
            else:
                painter.drawText(QRectF(box.x(),baseline+8,box.width(),22),Qt.AlignmentFlag.AlignCenter,f'{MONTHS[self.months[month-1].month-1]} {str(self.months[month-1].year)[2:]}')
            if self.hasFocus() and month==self.focus_month:
                painter.setPen(QPen(QColor('#62cfff'),1));painter.setBrush(Qt.BrushStyle.NoBrush)
                if soft and segments:painter.drawPath(outline)
                else:painter.drawRect(QRectF(x-1,y-1,bar_w+2,baseline-y+2))

    def _kind_series(self):
        if not self.rows or any(row.kind not in ('Купон','Дивиденд') or row.amount<0 for row in self.rows):
            return ()
        return tuple(
            (label,tuple(sum((row.amount for row in self.rows if row.kind==kind and day<=row.day<self.month_end(index)),Decimal(0))
                         for index,day in enumerate(self.months)))
            for kind,label in (('Купон','Купоны'),('Дивиденд','Дивиденды'))
            if any(row.kind==kind for row in self.rows)
        )

    def _paint_soft_line(self,painter,totals,baseline,visual):
        """Show payment kinds when every source amount can be represented."""
        left=62;right=self.width()-18;top=35
        baseline=max(top+40,baseline-4);height=max(32,baseline-top)
        grid=QColor(visual.get('divider','#C5D2E3'))
        axis=QColor(visual.get('muted','#526985'))
        accent=visual.get('accent','#3568D4')
        violet=visual.get('dividend','#8762B9')
        kinds=self.kind_series
        if kinds:
            series=[(label,values,accent if label=='Купоны' else violet) for label,values in kinds]
        else:
            series=[('Все выплаты',totals,accent)]
        low=min((value for _,values,_ in series for value in values),default=Decimal(0))
        low=min(low,Decimal(0))
        high=max((value for _,values,_ in series for value in values),default=Decimal(0))
        span=max(high,Decimal(0))-low
        if span<=0:span=Decimal(1)
        painter.setFont(QFont('Segoe UI',10))
        legend_x=left
        for label,_,color in series:
            painter.setPen(QPen(QColor(color),2,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            painter.drawLine(legend_x,14,legend_x+13,14)
            painter.setPen(axis);painter.drawText(legend_x+19,18,label)
            legend_x+=painter.fontMetrics().horizontalAdvance(label)+39
        for step in range(4):
            y=baseline-height*step/3
            painter.setPen(QPen(grid,1,Qt.PenStyle.DashLine))
            painter.drawLine(left,int(y),right,int(y))
            tick=low+span*Decimal(step)/Decimal(3)
            painter.setPen(axis)
            painter.drawText(QRectF(0,y-9,left-9,18),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,
                             f'{tick/1000:.1f}'.replace('.',',')+' тыс.')
        centers=[self.month_rect(index+1).center().x() for index in range(len(totals))]
        highlighted=self.hovered or self.selected or (self.focus_month if self.hasFocus() else None)
        if highlighted:
            x=centers[highlighted-1]
            painter.setPen(QPen(axis,1,Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(x,top),QPointF(x,baseline))
        for _,values,color in series:
            line=QColor(color)
            points=[QPointF(x,baseline-float((value-low)/span)*height) for x,value in zip(centers,values)]
            painter.setPen(QPen(line,2.5,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
            for current,following in zip(points,points[1:]):painter.drawLine(current,following)
            for index,point in enumerate(points,1):
                painter.setPen(QPen(line,2));painter.setBrush(QColor(visual.get('panel','#FFFFFF')))
                radius=5 if index==highlighted else 3
                painter.drawEllipse(point,radius,radius)
        for month,x in enumerate(centers,1):
            painter.setPen(axis)
            painter.drawText(QRectF(x-31,baseline+8,62,20),Qt.AlignmentFlag.AlignCenter,MONTHS[self.months[month-1].month-1])
            painter.drawText(QRectF(x-31,baseline+26,62,18),Qt.AlignmentFlag.AlignCenter,str(self.months[month-1].year))

    def _month_at(self,pos):
        return next((m for m in range(1,13) if self.month_rect(m).contains(pos)),None)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            month=self._month_at(event.position())
            if month:self.focus_month=month;self.month_selected.emit(month)

    def leaveEvent(self,event):
        self.hovered=None;self.update();super().leaveEvent(event)

    def mouseMoveEvent(self,event):
        month=self._month_at(event.position())
        if month!=self.hovered:self.hovered=month;self.update()
        if month:
            breakdown=''
            if getattr(self,'soft_style',False):
                breakdown=''.join(f'\n{label}: {rub(values[month-1])}' for label,values in self.kind_series)
            QToolTip.showText(event.globalPosition().toPoint(),f'{self.months[month-1]:%d.%m.%Y} — {self.month_end(month-1)-timedelta(days=1):%d.%m.%Y} · {rub(self.month_totals()[month-1])}{breakdown}\nНажмите, чтобы увидеть выплаты',self)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right):
            self.focus_month=((self.focus_month-1+(1 if event.key()==Qt.Key.Key_Right else -1))%12)+1
            self.update()
        elif event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
            self.month_selected.emit(self.focus_month)
        else:super().keyPressEvent(event)


class IncomeStatusChart(QWidget):
    """Count-based composition for the currently displayed payment rows."""
    status_selected=pyqtSignal(str)
    ORDER=('received','waiting','announced','estimated','principal')
    def __init__(self,parent=None):
        super().__init__(parent);self.rows=();self.counts_by_status=None;self.regions=[];self.hovered=None;self.focus_index=0
        self.setMinimumSize(220,220);self.setMouseTracking(True);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('Количество записей по статусу')
        self.setAccessibleDescription('Выберите статус, чтобы отфильтровать строки отчёта. Суммы показаны на графике слева.')
    def _entries(self):
        labels={key:value[0] for key,value in STATUSES.items()}
        counts=dict(self.counts_by_status) if self.counts_by_status is not None else {key:sum(1 for row in self.rows if row.status==key) for key in self.ORDER}
        colors=getattr(self,'status_colors',{})
        return [(key,labels.get(key,key),counts.get(key,0),colors.get(key,STATUSES.get(key,('', '#93A4B8'))[1])) for key in self.ORDER if key in labels]
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing);self.regions=[]
        visual=getattr(self,'visual_colors',{});entries=self._entries()
        if not any(count for _,_,count,_ in entries):
            painter.setPen(QColor(visual.get('muted','#92a3bb')))
            painter.drawText(self.rect().adjusted(18,12,-18,-12),Qt.AlignmentFlag.AlignCenter,'Нет записей в выбранной области')
            return
        if getattr(self,'soft_style',False):
            self._paint_soft_ring(painter,entries,visual)
            return
        maximum=max(count for _,_,count,_ in entries) or 1
        left=16;label_width=min(144,max(92,int(self.width()*.39)));count_width=34
        bar_left=left+label_width+10;bar_right=max(bar_left+10,self.width()-left-count_width-8);bar_width=bar_right-bar_left
        row_height=min(50,max(34,(self.height()-28)//max(1,len(entries))))
        for index,(key,label,count,color) in enumerate(entries):
            y=14+index*row_height;region=QRectF(7,y-4,self.width()-14,row_height-2);self.regions.append((key,region))
            if index==self.hovered or (self.hasFocus() and index==self.focus_index):
                painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(visual.get('hover','#26384a')));painter.drawRoundedRect(region,7,7)
            font=QFont('Segoe UI',12);painter.setFont(font);painter.setPen(QColor(visual.get('text','#e9eff9')))
            painter.drawText(QRectF(left,y,label_width,row_height-4),Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(label,Qt.TextElideMode.ElideRight,label_width))
            painter.setPen(QColor(visual.get('muted','#92a3bb')))
            painter.drawText(QRectF(bar_right+7,y,count_width,row_height-4),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight,str(count))
            track=QRectF(bar_left,y+row_height*.63,bar_width,7);painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(visual.get('divider','#293447')));painter.drawRoundedRect(track,3,3)
            if count:
                bar=QRectF(bar_left,y+row_height*.63,max(3,bar_width*count/maximum),7);painter.setBrush(QColor(color));painter.drawRoundedRect(bar,3,3)

    def _paint_soft_ring(self,painter,entries,visual):
        total=sum(count for _,_,count,_ in entries)
        side=min(138,max(92,int(min(self.width()*.54,self.height()*.48))))
        ring=QRectF((self.width()-side)/2,8,side,side)
        pen_width=max(10,min(16,side*.105))
        painter.setPen(QPen(QColor(visual.get('divider','#C5D2E3')),pen_width,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring,0,360*16)
        angle=90*16
        visible=[entry for entry in entries if entry[2]>0]
        for key,label,count,color in visible:
            span=round(360*16*count/total)
            painter.setPen(QPen(QColor(color),pen_width,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring,angle,-max(1,span-2*16))
            angle-=span
        center=ring.adjusted(pen_width,pen_width,-pen_width,-pen_width)
        painter.setPen(QColor(visual.get('text','#183452')))
        value_font=QFont('Segoe UI',17,QFont.Weight.DemiBold);painter.setFont(value_font)
        painter.drawText(QRectF(center.left(),center.center().y()-20,center.width(),24),Qt.AlignmentFlag.AlignCenter,str(total))
        painter.setPen(QColor(visual.get('muted','#536A83')));painter.setFont(QFont('Segoe UI',9))
        painter.drawText(QRectF(center.left(),center.center().y()+4,center.width(),18),Qt.AlignmentFlag.AlignCenter,'записей')
        top=ring.bottom()+12;row_height=max(18,min(28,(self.height()-top-4)//max(1,len(entries))))
        label_width=max(80,int(self.width()*.66))
        for index,(key,label,count,color) in enumerate(entries):
            y=top+index*row_height;region=QRectF(4,y,self.width()-8,row_height);self.regions.append((key,region))
            if index==self.hovered or (self.hasFocus() and index==self.focus_index):
                painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(visual.get('hover','#E1EBFC')));painter.drawRoundedRect(region,6,6)
            painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(color));painter.drawRoundedRect(QRectF(12,y+row_height/2-2,12,4),2,2)
            painter.setPen(QColor(visual.get('text','#183452')));painter.setFont(QFont('Segoe UI',9))
            painter.drawText(QRectF(31,y,label_width-28,row_height),Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(label,Qt.TextElideMode.ElideRight,label_width-28))
            painter.setPen(QColor(visual.get('muted','#536A83')))
            painter.drawText(QRectF(self.width()-42,y,30,row_height),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,str(count))
    def _entry_at(self,point):
        return next((index for index,(_,rect) in enumerate(self.regions) if rect.contains(point)),None)
    def mouseMoveEvent(self,event):
        index=self._entry_at(event.position())
        if index!=self.hovered:
            self.hovered=index;self.update()
            if index is not None:
                key,_,count,_=self._entries()[index];self.setToolTip(STATUSES.get(key,(key,''))[0]+f' · {count} записей')
        super().mouseMoveEvent(event)
    def leaveEvent(self,event):self.hovered=None;self.update();super().leaveEvent(event)
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            index=self._entry_at(event.position())
            if index is not None:self.focus_index=index;self.status_selected.emit(self._entries()[index][0]);self.update()
        super().mousePressEvent(event)
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Up,Qt.Key.Key_Right,Qt.Key.Key_Down):
            self.focus_index=(self.focus_index+(1 if event.key() in (Qt.Key.Key_Right,Qt.Key.Key_Down) else -1))%max(1,len(self._entries()));self.update();event.accept();return
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space) and self._entries():
            self.status_selected.emit(self._entries()[self.focus_index][0]);event.accept();return
        super().keyPressEvent(event)


STYLE="""
QWidget#IncomePreview {background:#0d131d;color:#e9eff9;}
QFrame#Hero {background:#142b35;border:1px solid #2a4d56;border-radius:18px;}
QFrame#ControlBar {background:transparent;}
QLabel {color:#e9eff9;background:transparent;}
QLabel#Muted {color:#92a3bb;}
QLabel#Demo {color:#b9dff0;background:#172a39;border:1px solid #29485d;border-radius:12px;padding:7px 12px;}
QFrame#Card,QFrame#Panel {background:#172130;border:1px solid #293447;border-radius:16px;}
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
        self.setObjectName('IncomePreview');self.setWindowTitle('Investments · Доходы · Вариант 2')
        self.setStyleSheet(STYLE);self.setFont(QFont('Segoe UI',10));self.setMinimumSize(1100,800)
        self.today=today or date.today()
        self.all_rows=demo_payments(self.today);self.selected_month=None
        self.selected_dates=None;self.range_anchor=None
        root=QVBoxLayout(self);root.setContentsMargins(28,24,28,24);root.setSpacing(18)
        header=QHBoxLayout()
        identity=QVBoxLayout();identity.setSpacing(3)
        brand=QLabel('INVESTMENTS  /  МОЙ КАПИТАЛ');brand.setStyleSheet('color:#73c9d7;font-size:11px;letter-spacing:2px;')
        identity.addWidget(brand)
        title=QLabel('Доходы');title.setFont(QFont('Segoe UI',27,QFont.Weight.DemiBold));identity.addWidget(title)
        header.addLayout(identity);header.addStretch()
        self.demo_banner=QLabel('Демонстрация · суммы до налога');self.demo_banner.setObjectName('Demo')
        self.demo_banner.setFixedHeight(34)
        self.demo_banner.setToolTip('Вымышленные выплаты и стоимость активов. Не является вашим портфелем.')
        header.addWidget(self.demo_banner);root.addLayout(header)
        hero=QFrame();hero.setObjectName('Hero');hero_layout=QHBoxLayout(hero);hero_layout.setContentsMargins(24,21,24,21);hero_layout.setSpacing(35)
        primary=QVBoxLayout();primary.setSpacing(5)
        caption=QLabel('Доход за выбранный период');self.primary_caption=caption;caption.setObjectName('Muted');primary.addWidget(caption)
        main_value=QLabel();main_value.setFont(QFont('Segoe UI',35,QFont.Weight.DemiBold));primary.addWidget(main_value)
        self.period_label=QLabel();self.period_label.setStyleSheet('color:#8fb7c4;font-size:13px;');primary.addWidget(self.period_label)
        hero_layout.addLayout(primary,5)
        metrics=QGridLayout();metrics.setHorizontalSpacing(28);metrics.setVerticalSpacing(16)
        self.cards=[main_value];self.metric_captions=[]
        for index,label in enumerate(('В среднем за месяц','В среднем за день','Уже получено','Доходность выплат')):
            group=QVBoxLayout();group.setSpacing(3)
            cap=QLabel(label);self.metric_captions.append(cap);cap.setObjectName('Muted');group.addWidget(cap)
            value=QLabel();value.setFont(QFont('Segoe UI',18,QFont.Weight.DemiBold));group.addWidget(value)
            self.cards.append(value);metrics.addLayout(group,index//2,index%2)
        hero_layout.addLayout(metrics,5)
        self.yield_note=QLabel(self);self.yield_note.hide()
        yield_info=QPushButton('?');yield_info.setFixedSize(34,34);yield_info.setToolTip('Как считается доходность выплат')
        yield_info.clicked.connect(self.show_yield_info)
        hero_layout.addWidget(yield_info,0,Qt.AlignmentFlag.AlignTop)
        root.addWidget(hero)
        controls=QFrame();controls.setObjectName('ControlBar');control_layout=QHBoxLayout(controls);control_layout.setContentsMargins(0,0,0,0)
        period_row=control_layout
        self.period_mode=QComboBox();self.period_mode.addItems(['Календарный год','12 месяцев от текущего месяца'])
        self.period_mode.setAccessibleName('Режим периода')
        self.year_filter=QComboBox()
        for year in range(self.today.year-2,self.today.year+3):self.year_filter.addItem(str(year),year)
        self.year_filter.setCurrentIndex(2);self.year_filter.setAccessibleName('Календарный год')
        period_row.addWidget(self.period_mode);period_row.addWidget(self.year_filter)
        self.period_hint=QLabel();self.period_hint.setObjectName('Muted');self.period_hint.hide()

        self.period_mode.currentIndexChanged.connect(self.change_period)
        self.year_filter.currentIndexChanged.connect(self.change_period)
        filter_row=control_layout;filter_row.addStretch();filter_row.setSpacing(9)
        self.account_filter=QComboBox();self.account_filter.addItems(['Все счета','Основной','ИИС']);self.account_filter.setAccessibleName('Счёт')
        self.kind_filter=QComboBox();self.kind_filter.addItems(['Все выплаты','Купон','Дивиденд']);self.kind_filter.setAccessibleName('Вид выплаты')
        self.status_filter=QComboBox();self.status_filter.addItem('Все статусы',None)
        for key,(label,_) in STATUSES.items():self.status_filter.addItem(label,key)
        self.status_filter.setAccessibleName('Статус выплаты')
        for combo in (self.account_filter,self.kind_filter,self.status_filter):
            combo.currentIndexChanged.connect(self.refresh);filter_row.addWidget(combo)
        root.addWidget(controls)
        main_row=QHBoxLayout();main_row.setSpacing(18);root.addLayout(main_row,1);self.main_row=main_row
        panel=QFrame();panel.setObjectName('Panel');pl=QVBoxLayout(panel);pl.setContentsMargins(15,12,15,10)
        view_heading=QHBoxLayout()
        self.view_tabs=QTabBar();self.view_tabs.addTab('Гистограмма');self.view_tabs.addTab('Календарь')
        self.view_tabs.setExpanding(False);self.view_tabs.setDrawBase(False)
        self.view_tabs.setStyleSheet('QTabBar::tab {background:#202e41;color:#aabbcf;padding:8px 18px;border-radius:5px;margin-right:6px;} QTabBar::tab:selected {background:#304d70;color:#f0f6ff;}')
        self.chart_heading=QLabel('Сумма выплат по месяцам');self.chart_heading.setObjectName('ReportHeading');self.chart_heading.hide();view_heading.addWidget(self.chart_heading)
        view_heading.addWidget(self.view_tabs);view_heading.addStretch()
        self.range_mode=QCheckBox('Диапазон');self.range_mode.setStyleSheet('color:#cad8e9;')
        self.range_mode.setToolTip('Два щелчка: сначала начало, затем конец диапазона. Можно выбрать даты в разных месяцах.')
        self.range_mode.toggled.connect(self.range_mode_changed);view_heading.addWidget(self.range_mode)
        pl.addLayout(view_heading)
        self.range_hint=QLabel('');self.range_hint.setWordWrap(True);self.range_hint.setObjectName('Muted');pl.addWidget(self.range_hint)
        self.views=QStackedWidget();self.views.setObjectName('IncomeVisualViews');self.views.setMinimumHeight(300)
        self.chart=IncomeChart();self.chart.month_selected.connect(self.select_month);self.views.addWidget(self.chart)
        self.calendar=IncomeCalendar();self.calendar.today=self.today
        self.calendar.clicked.connect(self.select_calendar_date);self.views.addWidget(self.calendar)
        self.view_tabs.currentChanged.connect(self.change_view)
        pl.addWidget(self.views,1)
        self.range_mode.hide()
        legend=QGridLayout();legend.setHorizontalSpacing(12);legend.setVerticalSpacing(8)
        for legend_index,(status,(label,color)) in enumerate(STATUSES.items()):
            item=QWidget();item.setProperty('income_legend_status',status);row=QHBoxLayout(item);row.setContentsMargins(0,0,0,0);row.setSpacing(8)
            row.addWidget(StatusSwatch(status));text=QLabel(label);text.setObjectName('Muted');row.addWidget(text);row.addStretch()
            legend.addWidget(item,legend_index//2,legend_index%2)
        pl.addLayout(legend)
        self.chart_panel=panel;chart_row=QHBoxLayout();chart_row.setSpacing(14);self.visual_column=QVBoxLayout();self.visual_column.setContentsMargins(0,0,0,0);self.visual_column.setSpacing(14);self.visual_column.addLayout(chart_row,1)
        composition_panel=QFrame();composition_panel.setObjectName('Panel');composition_layout=QVBoxLayout(composition_panel);composition_layout.setContentsMargins(16,14,16,12);composition_layout.setSpacing(8)
        composition_heading=QLabel('Состав записей');composition_heading.setObjectName('ReportHeading');composition_layout.addWidget(composition_heading)
        composition_note=QLabel('Количество по статусу · суммы показаны слева');composition_note.setObjectName('Muted');composition_note.setWordWrap(True);composition_layout.addWidget(composition_note)
        self.composition_chart=IncomeStatusChart();self.composition_chart.status_selected.connect(self.select_composition_status);composition_layout.addWidget(self.composition_chart,1)
        chart_row.addWidget(panel,3);chart_row.addWidget(composition_panel,2);self.composition_panel=composition_panel;self.composition_panel.hide();main_row.addLayout(self.visual_column,5)
        list_panel=QFrame();list_panel.setObjectName('Panel');list_layout=QVBoxLayout(list_panel);list_layout.setContentsMargins(18,16,18,12);list_layout.setSpacing(12)
        main_row.addWidget(list_panel,6)
        self.list_panel=list_panel
        list_heading=QHBoxLayout()
        self.selection_label=QLabel();self.selection_label.setFont(QFont('Segoe UI',12,QFont.Weight.DemiBold));list_heading.addWidget(self.selection_label)
        list_heading.addStretch();self.subtotal_label=QLabel();
        self.reset_button=QPushButton('Сбросить даты');self.reset_button.clicked.connect(self.clear_month);list_heading.addWidget(self.reset_button)
        list_layout.addLayout(list_heading)
        self.subtotal_label.setObjectName('Muted');list_layout.addWidget(self.subtotal_label)
        self.table=QTableWidget(0,4);self.table.setHorizontalHeaderLabels(['Дата','Актив / выплата','Статус','Сумма, ₽'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.table.setAlternatingRowColors(False);self.table.setShowGrid(False)
        self.table.verticalHeader().hide();self.table.verticalHeader().setDefaultSectionSize(66)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(170);self.table.cellDoubleClicked.connect(self.open_details)
        list_layout.addWidget(self.table,1)
        footer=QLabel('Двойной щелчок по выплате — подробности');footer.setObjectName('Muted');list_layout.addWidget(footer)
        self.refresh()

    def select_composition_status(self,status):
        if status=='principal' and hasattr(self,'principal_toggle'):
            self.principal_toggle.setChecked(not self.principal_toggle.isChecked());return
        current=self.status_filter.currentData();target=None if current==status else status
        index=self.status_filter.findData(target)
        if index>=0:self.status_filter.setCurrentIndex(index)

    def show_yield_info(self):
        box=QMessageBox(self);box.setWindowTitle('Доходность выплат');box.setText(self.yield_note.text())
        box.setStyleSheet('QMessageBox {background:#172130;} QLabel {color:#edf4ff;} QPushButton {color:#edf4ff;}')
        box.exec()

    def change_period(self,*_):
        self.selected_month=None;self.selected_dates=None;self.range_anchor=None
        self.refresh()

    def change_view(self,index):
        self.views.setCurrentIndex(index)
        self.range_mode.setVisible(index==1)
        self.range_hint.setText(('Диапазон: выберите начало, затем конец.' if self.range_mode.isChecked() else 'Выберите день. Повторный щелчок снимает выбор.') if index==1 else 'Выплаты, тыс. ₽ · Нажмите на месяц для детализации.')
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
        self.year_filter.setEnabled(not rolling);self.year_filter.setVisible(not rolling)
        start=date(self.today.year,self.today.month,1) if rolling else date(self.year_filter.currentData(),1,1)
        end=add_months(start,12)
        start,end=getattr(self,'report_period_override',(start,end))
        self.period_start,self.period_end=start,end
        self.period_label.setText(f'{MONTHS[start.month-1]} {start.year} — {MONTHS[add_months(start,11).month-1]} {add_months(start,11).year}')
        self.period_hint.setText('Текущий месяц + 11 следующих' if rolling else 'С 1 января по 31 декабря')
        # Synthetic valuation snapshots, scoped to the same accounts/assets.
        valuations={'Основной':{'Купон':Decimal('1500000'),'Дивиденд':Decimal('900000')},'ИИС':{'Купон':Decimal('600000')}}
        self.valuation=sum((value for acc,assets in valuations.items() for asset_kind,value in assets.items()
            if (account=='Все счета' or account==acc) and (kind=='Все выплаты' or kind==asset_kind)),Decimal(0))
        self.valuation=getattr(self,'valuation_override',self.valuation)
        months=getattr(self,'chart_months_override',tuple(add_months(start,i) for i in range(12)))
        bucket_ends=tuple(months[i+1] if i<11 else end for i in range(12))
        if self.selected_dates is not None:
            selected_start,selected_end=self.selected_dates
            detail_start=selected_start;detail_end=selected_end+timedelta(days=1)
        elif self.selected_month is not None:
            selected_start=months[self.selected_month-1]
            detail_start=selected_start
            detail_end=bucket_ends[self.selected_month-1]
            selected_end=detail_end-timedelta(days=1)
        else:
            selected_start=selected_end=detail_start=detail_end=None
        from features.income.report_contract import IncomePeriodRequest,build_income_period_report
        source_rows=getattr(self,'selection_rows_override',self.all_rows) if self.selected_dates is not None else self.all_rows
        data=getattr(self,'data',None);coverage=getattr(data,'coverage_text',None)
        completeness=tuple(part for part in coverage().split('\n\n') if part) if callable(coverage) else ()
        selected_id=self.account_filter.currentData()
        valuation_basis=getattr(data,'valuation_bases',{}).get(selected_id) if data is not None else None
        valuation_notes=tuple(getattr(valuation_basis,'notes',()))
        request=IncomePeriodRequest(
            period_start=start,period_end=end,
            account_id=selected_id,
            account_name=None if account=='Все счета' else account,
            payment_kind=None if kind=='Все выплаты' else kind,
            status=status,detail_start=detail_start,detail_end=detail_end,
            average_periods=getattr(self,'month_divisor',Decimal(12)),
            valuation_amount=self.valuation if self.valuation>0 else None,
            valuation_as_of=None if data is not None else min(start,self.today),
            valuation_notes=valuation_notes,
            currency_basis='rub-display-with-legacy-history-currency-unknown' if data is not None else 'synthetic-rub',
            completeness_notes=completeness,
        )
        self.period_report=build_income_period_report(self.all_rows,request,detail_source_rows=source_rows)
        rows=self.period_report.chart_rows
        self.annual_total=self.period_report.income_total
        received=self.period_report.received_total
        self.period_yield=self.period_report.payout_yield_percent
        for label,value in zip(self.cards,(self.annual_total,self.period_report.average_period_amount,self.period_report.average_daily_amount,received)):
            label.setText(rub(value))
        def percent(value):return f'{value:.2f} %'.replace('.',',') if value is not None else 'Нет оценки'
        self.cards[4].setText(percent(self.period_yield))
        valuation_day=min(start,self.today)
        self.yield_note.setText(f'Доходность выплат: суммы до налога ÷ стоимость активов на {valuation_day:%d.%m.%Y} ({rub(self.valuation)}, демо). Процент за выбранный период.')
        self.cards[4].setToolTip('Сумма полученных и ожидаемых выплат за период / оценка выбранных активов × 100%. Без годового пересчёта. Налог не рассчитан. Демо-оценка.')
        self.chart.months=months
        self.chart.bucket_ends=bucket_ends
        self.chart.monthly_series=self.period_report.monthly_series
        self.chart.rows=rows;self.chart.selected=self.selected_month
        kinds=self.chart._kind_series()
        self.chart.kind_series=kinds if kinds and tuple(map(sum,zip(*(values for _,values in kinds))))==self.chart.month_totals() else ()
        self.chart.update()
        self.calendar.rows=rows
        calendar_start,calendar_end=getattr(self,'calendar_bounds_override',(start,end))
        self.calendar.setMinimumDate(QDate(calendar_start.year,calendar_start.month,calendar_start.day))
        last=calendar_end-timedelta(days=1)
        self.calendar.setMaximumDate(QDate(last.year,last.month,last.day))
        if not (calendar_start.year,calendar_start.month)<=(self.calendar.yearShown(),self.calendar.monthShown())<=(last.year,last.month):
            focus=self.today if start<=self.today<end else start
            self.calendar.setCurrentPage(focus.year,focus.month)
        self.calendar.date_range=(selected_start,selected_end) if selected_start is not None else None
        self.calendar.updateCells()
        if self.range_mode.isChecked():
            hint='Выберите конец диапазона. Можно перелистнуть месяц.' if self.range_anchor is not None else 'Диапазон: выберите начало, затем конец.'
        else:hint='Выберите день. Повторный щелчок снимает выбор.'
        self.range_hint.setText(hint if self.view_tabs.currentIndex()==1 else 'Выплаты, тыс. ₽ · Нажмите на месяц для детализации.')
        self.visible_rows=self.period_report.detail_rows
        self.selected_total=self.period_report.detail_income_total
        if selected_start is None:title='Все выплаты за период'
        elif selected_start==selected_end:title=f'Выплаты · {selected_start:%d.%m.%Y}'
        else:title=f'Выплаты · {selected_start:%d.%m.%Y} — {selected_end:%d.%m.%Y}'
        self.selection_label.setText(title)
        selected_yield=self.period_report.detail_yield_percent
        self.subtotal_label.setText(f'{len(self.visible_rows)} записей  ·  {rub(self.selected_total)}  ·  {percent(selected_yield)} за выборку')
        self.reset_button.setEnabled(selected_start is not None)
        self.table.setRowCount(len(self.visible_rows))
        for index,row in enumerate(self.visible_rows):
            values=(row.day.strftime('%d.%m'),row.name.replace(' · демонстрационный выпуск','').replace(' · демо','')+'\n'+row.kind+' · '+account_label(row.account),STATUSES[row.status][0],rub(row.amount).replace(' ₽',''))
            for col,value in enumerate(values):
                item=QTableWidgetItem(value)
                if col==2:item.setForeground(QColor(STATUSES[row.status][1]))
                if col==3:item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                item.setToolTip(f'{row.day:%d.%m.%Y} · {row.name} · {row.kind} · {row.account}')
                self.table.setItem(index,col,item)
        if selected_start is not None:self.table.scrollToTop()

    def open_details(self,row,column):
        item=self.visible_rows[row]
        box=QMessageBox(self);box.setWindowTitle('Демонстрационная выплата')
        box.setText(f'{item.name}\n{item.day:%d.%m.%Y} · {item.account}\n{item.kind} · {STATUSES[item.status][0]}\n\nСумма до налога: {rub(item.amount)}\nФактический налог: неизвестен\nИсточник: синтетический пример')
        box.setStyleSheet('QMessageBox {background:#172130;} QLabel {color:#edf4ff;} QPushButton {color:#edf4ff;}');box.exec()
