"""Visual, read-only reports using the existing account summary contract."""
from decimal import Decimal
from PyQt6.QtCore import Qt,QPointF,QRectF,QSize,pyqtSignal
from PyQt6.QtGui import QPainter,QColor,QFont,QPen,QRadialGradient
from PyQt6.QtWidgets import QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QTabBar,QTreeWidget,QTreeWidgetItem,QHeaderView,QStackedWidget,QMessageBox
from features.portfolio.account_summary import scope_summary
from features.portfolio.read_model import KINDS
from features.portfolio.compact import TAB_ORDER
from ui.account_labels import account_label
from ui.monitoring_theme import PALETTES
from ui.portfolio_page import BelowComboBox
from ui.metric_shelf import shelf_height
from ui.horizon import is_family
from ui.companion import is_companion,series_colors

LABELS={'cost':'Стоимость покупки остатка','value':'Стоимость по сохранённым ценам','delta':'Изменение цены остатка','percent':'Изменение цены, %','trade':'Результат операций','paid':'Полученные купоны и дивиденды','total':'Результат за всю историю до налога','positions':'Активные инструменты','archive':'Архивные инструменты','receipts':'Записи полученных выплат','net':'Внесено минус выведено','growth_cost':'Стоимость покупки минус взносы','growth_value':'Текущая стоимость минус взносы'}
COUNTS={'positions','archive','receipts'}
GROUPS=[('Оценка активов',['cost','value','delta','percent'],['cost','value']),('Результаты',['trade','paid','total'],['trade','paid','total']),('Инструменты',['positions','archive','receipts'],['positions','archive']),('Взносы и стоимость',['net','growth_cost','growth_value'],['net','growth_cost','growth_value'])]
EXPLANATIONS=['Стоимость покупки и оценка одного и того же остатка.','Результат сделок, выплаты и итог за всю историю. Круги показывают отдельные показатели, их суммы не складываются.','Количество уникальных инструментов в каждом состоянии.','Сравнение стоимости со взносами. Свободные деньги в оценку не входят.']

def number_text(value,digits=2):return f'{value:,.{digits}f}'.replace(',',' ').replace('.',',')
def metric_text(key,item):
 value=item['amount']
 if value is None:return 'Нет данных'
 return number_text(value,0 if key in COUNTS else 2)+('' if key in COUNTS else ' %' if key=='percent' else ' ₽')+(' *' if not item['complete'] else '')

def paint_font(p,size,bold=False):
 font=QFont('Segoe UI');font.setPixelSize(size);font.setBold(bold);p.setFont(font)

class MetricChart(QWidget):
 selected=pyqtSignal(int)
 def __init__(self,parent=None,*,compact=False):
  super().__init__(parent);self.entries=[];self.theme='horizon_family';self.unit='₽';self.hover=-1;self.active=-1;self.partial_indices=set();self.series_colors=[];self.regions=[];self.composition_total=None
  self.compact=compact;self.setMinimumSize(240,218);self.setMouseTracking(True)
  self.horizontal_bars = False
  self.setObjectName('MetricInfographic');self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
  self.setAccessibleName('Сравнение показателей' if not compact else 'Разбивка показателя')
  self.setAccessibleDescription('Стрелки выбирают показатель, Enter открывает пояснение. Точные значения доступны в таблице.')

 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);c=PALETTES[self.theme];self.regions=[]
  if not self.entries:
   p.setPen(QColor(c['muted']));p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'Нет данных для сравнения');return
  if is_family(self.theme) and self.composition_total is not None and self.width()>=340:
   self._paint_composition(p,c)
   return
  if self.compact:
   self._paint_values(p,c)
  else:
   self._paint_comparison(p,c)

 def _amount(self,index):
  value=self.entries[index][1]
  if value is None:return 'Нет данных'
  return number_text(value,0 if self.unit=='шт.' else 2)+' '+self.unit+(' *' if index in self.partial_indices else '')

 def _color(self,index,colors):
  value=self.entries[index][1]
  return QColor(colors['muted'] if value is None else colors['negative'] if value<0 else self._series_color(index,colors))

 def _selection(self,p,index,region,colors):
  self.regions.append(region)
  if index in (self.hover,self.active):
   p.setPen(QPen(QColor(colors['accent']),1) if index==self.active and self.hasFocus() else Qt.PenStyle.NoPen)
   p.setBrush(QColor(colors['hover']));p.drawRoundedRect(region,11,11)

 def _draw_amount(self,p,index,rect,align,size):
  text=self._amount(index)
  while size>11:
   paint_font(p,size,True)
   if p.fontMetrics().horizontalAdvance(text)<=rect.width():break
   size-=1
  paint_font(p,size,True)
  p.drawText(rect,align|Qt.AlignmentFlag.AlignVCenter,text)

 def _paint_comparison(self,p,colors):
  count=len(self.entries)
  cell=(self.width()-12)/count
  band=min(258,self.height()-30)
  top=(self.height()-band-22)/2
  max_radius=min(70,(cell-16)/2,(band-94)/2)
  scale=max((abs(v) for _,v in self.entries if v is not None),default=0)
  for i,(label,value) in enumerate(self.entries):
   region=QRectF(6+i*cell,top,cell-3,band)
   self._selection(p,i,region,colors)
   tone=self._color(i,colors)
   center=QPointF(region.center().x(),top+max_radius+9)
   if value:
    radius=max_radius*float((Decimal(abs(value))/Decimal(scale)).sqrt())
    if is_companion(self.theme):
     fill=QColor(tone);fill.setAlpha(58)
     p.setPen(QPen(tone,2));p.setBrush(fill)
    else:
     fill=QRadialGradient(center,max(radius,1))
     middle=QColor(tone);middle.setAlpha(55)
     edge=QColor(tone);edge.setAlpha(135)
     fill.setColorAt(0,middle);fill.setColorAt(1,edge)
     p.setPen(Qt.PenStyle.NoPen);p.setBrush(fill)
    p.drawEllipse(center,radius,radius)
   else:
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(tone,1.5,Qt.PenStyle.DotLine if value is None else Qt.PenStyle.SolidLine))
    p.drawEllipse(center,9 if value is None else 4,9 if value is None else 4)
   value_top=top+2*max_radius+20
   p.setPen(tone if value is None or value<0 else QColor(colors['text']))
   self._draw_amount(p,i,QRectF(region.left()+5,value_top,region.width()-10,33),Qt.AlignmentFlag.AlignHCenter,22)
   paint_font(p,13);p.setPen(QColor(colors['muted']))
   flags=int(Qt.AlignmentFlag.AlignHCenter|Qt.AlignmentFlag.AlignTop)|int(Qt.TextFlag.TextWordWrap)
   p.drawText(QRectF(region.left()+8,value_top+37,region.width()-16,40),flags,label)
  paint_font(p,12);p.setPen(QColor(colors['muted']))
  p.drawText(QRectF(5,self.height()-22,self.width()-10,19),Qt.AlignmentFlag.AlignCenter,'Площадь круга показывает величину' + (' без учёта знака' if any(v is not None and v<0 for _,v in self.entries) else ''))

 def _paint_values(self,p,colors):
  if self.horizontal_bars:
   self._paint_horizontal_bars(p, colors)
   return
  row=min(57,(self.height()-24)/len(self.entries))
  top=(self.height()-len(self.entries)*row)/2
  scale=max((abs(v) for _,v in self.entries if v is not None),default=0)
  max_radius=min(13,row*.29)
  for i,(label,value) in enumerate(self.entries):
   region=QRectF(3,top+i*row,self.width()-6,row-2)
   self._selection(p,i,region,colors)
   tone=self._color(i,colors)
   radius=max_radius*float((Decimal(abs(value))/Decimal(scale)).sqrt()) if value else (5 if value is None else 2)
   p.setPen(QPen(tone,1.5));p.setBrush(tone if value else Qt.BrushStyle.NoBrush)
   p.drawEllipse(QPointF(18,region.center().y()),radius,radius)
   paint_font(p,14);p.setPen(QColor(colors['text']))
   label_width=(region.width()-38)*.45
   p.drawText(QRectF(38,region.y(),label_width-10,region.height()),Qt.AlignmentFlag.AlignVCenter,p.fontMetrics().elidedText(label,Qt.TextElideMode.ElideRight,int(label_width-10)))
   p.setPen(tone if value is None or value<0 else QColor(colors['text']))
   self._draw_amount(p,i,QRectF(32+label_width,region.y(),region.width()-40-label_width,region.height()),Qt.AlignmentFlag.AlignRight,17)

 def _paint_horizontal_bars(self, painter, colors):
  row = min(57, (self.height()-24)/len(self.entries))
  top = (self.height()-len(self.entries)*row)/2
  scale = max((abs(value) for _, value in self.entries if value is not None), default=0)
  signed = any(value is not None and value < 0 for _, value in self.entries)
  left, right = 15, self.width()-15
  axis = (left+right)/2 if signed else left
  extent = right-axis
  for index, (label, value) in enumerate(self.entries):
   region = QRectF(3, top+index*row, self.width()-6, row-2)
   self._selection(painter, index, region, colors)
   paint_font(painter, 13)
   painter.setPen(QColor(colors['text']))
   label_width = max(1, int((right-left)*.57))
   label_rect = QRectF(left, region.y()+4, label_width, row*.52)
   painter.drawText(label_rect, Qt.AlignmentFlag.AlignVCenter,
                    painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, label_width))
   amount_rect = QRectF(left+label_width+6, label_rect.y(), right-left-label_width-6, label_rect.height())
   self._draw_amount(painter, index, amount_rect, Qt.AlignmentFlag.AlignRight, 15)
   baseline = region.bottom()-10
   painter.setPen(QPen(QColor(colors['border']), 1))
   painter.drawLine(QPointF(left, baseline), QPointF(right, baseline))
   if value and scale:
    length = extent*float(value/scale)
    painter.setPen(QPen(self._color(index, colors), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    painter.drawLine(QPointF(axis, baseline), QPointF(axis+length, baseline))

 def _series_color(self,index,colors):
  return self.series_colors[index%len(self.series_colors)] if self.series_colors else colors['accent']

 def _paint_composition(self,p,colors):
  diameter=min(125,self.width()*.29)
  ring=QRectF(12,(self.height()-diameter)/2,diameter,diameter)
  p.setPen(QPen(QColor(colors['border']),9))
  p.drawEllipse(ring)
  angle=90*16
  legend_x=ring.right()+22
  line_height=min(44,(self.height()-24)/len(self.entries))
  top=(self.height()-line_height*len(self.entries))/2
  for index,(label,value) in enumerate(self.entries):
   span=round(float(value/self.composition_total)*360*16)
   color=QColor(self._series_color(index,colors))
   if span:
    gap=min(42,span//5) if span<360*16 else 0
    p.setPen(QPen(color,9,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
    p.drawArc(ring,angle-gap,-span+2*gap)
    angle-=span
   region=QRectF(legend_x-8,top+line_height*index,self.width()-legend_x+4,line_height-1)
   self._selection(p,index,region,colors)
   p.setPen(Qt.PenStyle.NoPen);p.setBrush(color);p.drawEllipse(QPointF(legend_x+3,region.center().y()),3,3)
   paint_font(p,13);p.setPen(QColor(colors['text']))
   pct=number_text(value/self.composition_total*100,1)+' %'
   label_width=max(1,int(region.width())-77)
   text_rect=QRectF(legend_x+13,region.y(),label_width,region.height())
   p.drawText(text_rect,Qt.AlignmentFlag.AlignVCenter,p.fontMetrics().elidedText(label,Qt.TextElideMode.ElideRight,label_width))
   p.drawText(region.adjusted(0,-7 if self.width()>=390 else 0,-8,-7 if self.width()>=390 else 0),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,pct)
   if self.width()>=390:
    paint_font(p,11);p.setPen(QColor(colors['muted']))
    p.drawText(region.adjusted(0,9,-8,9),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,self._amount(index))
  p.setPen(QColor(colors['text']))
  total=number_text(self.composition_total,0 if self.unit=='шт.' else 2)+' '+self.unit
  center_label=ring.adjusted(10,-10,-10,-10)
  for size in range(16,10,-1):
   paint_font(p,size,True)
   if p.fontMetrics().horizontalAdvance(total)<=center_label.width():break
  p.drawText(center_label,Qt.AlignmentFlag.AlignCenter,total)
  paint_font(p,12);p.setPen(QColor(colors['muted']))
  p.drawText(ring.adjusted(0,11,0,11),Qt.AlignmentFlag.AlignCenter,'всего')
 def mouseMoveEvent(self,event):
  index=next((i for i,r in enumerate(self.regions) if r.contains(event.position())),-1)
  if index!=self.hover:
   self.hover=index
   if index>=0:
    label,_=self.entries[index];self.setToolTip(label+'\n'+self._amount(index))
   else:self.setToolTip('')
   self.update()
  super().mouseMoveEvent(event)
 def leaveEvent(self,event):self.hover=-1;self.update();super().leaveEvent(event)
 def mousePressEvent(self,event):
  if event.button()==Qt.MouseButton.LeftButton:
   index=next((i for i,r in enumerate(self.regions) if r.contains(event.position())),-1)
   if index>=0:self.active=index;self.selected.emit(index);self.update()
  super().mousePressEvent(event)

 def keyPressEvent(self,event):
  if self.entries and event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right,Qt.Key.Key_Up,Qt.Key.Key_Down):
   step=1 if event.key() in (Qt.Key.Key_Right,Qt.Key.Key_Down) else -1
   self.active=(self.active+step)%len(self.entries) if self.active>=0 else 0
   self.update()
  elif self.active>=0 and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
   self.selected.emit(self.active)
  else:super().keyPressEvent(event)

class AnalyticsPage(QWidget):
 back_requested=pyqtSignal()
 def __init__(self,parent=None):
  super().__init__(parent);self.setObjectName('AnalyticsPage');self.scope={};self.metrics={};self.class_metrics={};self.theme='horizon_family';self._chart_keys=[];self._definition_full='';self._refreshing=False
  self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
  root=QVBoxLayout(self);root.setContentsMargins(26,22,26,20);root.setSpacing(14)
  head=QHBoxLayout();title=QLabel('Отчёты');title.setObjectName('ScreenTitle');head.addWidget(title);head.addStretch();self.back_button=QPushButton('Вернуться к списку');self.back_button.clicked.connect(self.back_requested);head.addWidget(self.back_button);root.addLayout(head)
  self.scope_label=QLabel();self.scope_label.setObjectName('ReportScope');self.scope_label.hide()
  filters=QHBoxLayout();filters.setSpacing(10);account_caption=QLabel('Счёт:');self.account_filter=BelowComboBox();self.account_filter.setAccessibleName('Счёт отчёта');self.account_filter.setMinimumWidth(180);self.account_filter.setMaximumWidth(260);account_caption.setBuddy(self.account_filter);filters.addWidget(account_caption);filters.addWidget(self.account_filter)
  kind_caption=QLabel('Класс активов:');self.kind_filter=BelowComboBox();self.kind_filter.setAccessibleName('Класс активов отчёта');self.kind_filter.setMinimumWidth(180);self.kind_filter.setMaximumWidth(280);kind_caption.setBuddy(self.kind_filter)
  for kind in TAB_ORDER:self.kind_filter.addItem(KINDS.get(kind,'Все активы'),kind)
  filters.addWidget(kind_caption);filters.addWidget(self.kind_filter);filters.addStretch();root.addLayout(filters)
  self._scope_model=None;self._scope_flows=None;self.account_filter.currentIndexChanged.connect(self._scope_changed);self.kind_filter.currentIndexChanged.connect(self._scope_changed)
  self.tabs=QTabBar();self.tabs.setExpanding(False);self.tabs.setDrawBase(False)
  for label,*_ in GROUPS:self.tabs.addTab(label)
  self.tabs.currentChanged.connect(self.refresh);root.addWidget(self.tabs)
  self.overview=QFrame();self.overview.setObjectName('PortfolioShelf');shelf=QVBoxLayout(self.overview);shelf.setContentsMargins(22,17,22,15);shelf.setSpacing(10);grid=QGridLayout();grid.setHorizontalSpacing(20);shelf.addLayout(grid);self.overview_values=[];self.overview_captions=[];self.overview_notes=[]
  for i in range(4):
   frame=QFrame();frame.setObjectName('MetricPair');frame.setProperty('lastPair',i==3);box=QVBoxLayout(frame);box.setContentsMargins(0,0,12,0);box.setSpacing(6)
   caption=QLabel();caption.setObjectName('ShelfCaption');caption.setWordWrap(True);caption.setFixedHeight(34);value=QLabel();value.setObjectName('ShelfPrimary' if i==3 else 'ShelfValue');value.setFixedHeight(32);note=QLabel();note.setObjectName('ShelfCaption');note.setWordWrap(True)
   for widget in (caption,value,note):box.addWidget(widget)
   grid.addWidget(frame,0,i);grid.setColumnStretch(i,1);self.overview_values.append(value);self.overview_captions.append(caption);self.overview_notes.append(note)
  self.overview_context=QLabel('Стоимость — текущие позиции · выплаты и результат — вся история');self.overview_context.setObjectName('ShelfCaption');shelf.addWidget(self.overview_context);root.addWidget(self.overview)
  toolbar=QHBoxLayout();self.explanation=QLabel();self.explanation.setWordWrap(True);self.explanation.setObjectName('Muted');toolbar.addWidget(self.explanation,1);self.table_button=QPushButton('Таблица значений');self.table_button.setCheckable(True);self.table_button.toggled.connect(self._choose_view);toolbar.addWidget(self.table_button);root.addLayout(toolbar)
  self.views=QStackedWidget();self.views.setObjectName('ReportViews');self.visual_view=QWidget();self.visual_view.setObjectName('ReportGraphics');visual=QHBoxLayout(self.visual_view);visual.setContentsMargins(0,0,0,0);visual.setSpacing(16)
  self.primary_card,self.chart_title,self.chart=self._chart_card('Сопоставление показателей');visual.addWidget(self.primary_card,3)
  self.class_card,self.class_title,self.class_chart=self._chart_card('По классам активов',compact=True);visual.addWidget(self.class_card,2)
  self.class_metric=BelowComboBox();self.class_metric.currentIndexChanged.connect(self._refresh_class_chart);self.class_card.layout().insertWidget(1,self.class_metric)
  self.views.addWidget(self.visual_view);self.table=QTreeWidget();self.table.setColumnCount(2);self.table.setHeaderLabels(['Показатель','Значение']);self.table.setRootIsDecorated(False);self.table.setAlternatingRowColors(True);self.table.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);self.table.header().setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents);self.table.itemSelectionChanged.connect(self._table_definition);self.views.addWidget(self.table);root.addWidget(self.views,1)
  self.class_details=QTreeWidget();self.class_details.setObjectName('ReportCompositionTable')
  self.class_details.setColumnCount(4);self.class_details.setHeaderLabels(['Класс активов','Сумма, ₽','Доля','Полнота данных'])
  self.class_details.setRootIsDecorated(False);self.class_details.setAlternatingRowColors(True)
  self.class_details.setMaximumHeight(172);self.class_details.setMinimumHeight(150)
  self.class_details.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
  for column in (1,2,3):self.class_details.header().setSectionResizeMode(column,QHeaderView.ResizeMode.ResizeToContents)
  self.class_details.itemSelectionChanged.connect(self._detail_definition)
  root.addWidget(self.class_details);self.class_details.hide()
  definition=QHBoxLayout();self.definition=QLabel();self.definition.setWordWrap(True);self.definition.setObjectName('Muted');definition.addWidget(self.definition,1);method=QPushButton('Пояснение');method.clicked.connect(self._show_definition);definition.addWidget(method);root.addLayout(definition)
  self.chart.selected.connect(self._select_metric);self.class_chart.selected.connect(self._class_definition)
 def _chart_card(self,title,*,compact=False):
  frame=QFrame();frame.setObjectName('ReportCard');box=QVBoxLayout(frame);box.setContentsMargins(18,16,18,12);box.setSpacing(10);heading=QLabel(title);heading.setObjectName('ReportHeading');box.addWidget(heading);chart=MetricChart(compact=compact);box.addWidget(chart,1);return frame,heading,chart
 def _choose_view(self,table):self.views.setCurrentWidget(self.table if table else self.visual_view)
 def set_scope(self,model,kind,account,flows=None):
  self._scope_model=model;self._scope_flows=flows
  self.account_filter.blockSignals(True);self.kind_filter.blockSignals(True)
  try:
   self.account_filter.clear();self.account_filter.addItem('Все счета',None)
   for entry in model.accounts:self.account_filter.addItem(account_label(entry['name']),entry['id'])
   self.account_filter.setCurrentIndex(max(0,self.account_filter.findData(account)));self.kind_filter.setCurrentIndex(max(0,self.kind_filter.findData(kind)))
  finally:self.account_filter.blockSignals(False);self.kind_filter.blockSignals(False)
  self._scope_changed()
 def _scope_changed(self,*_):
  if self._scope_model is None:return
  model=self._scope_model;kind=self.kind_filter.currentData();account=self.account_filter.currentData();flows=self._scope_flows if kind=='all' else None
  self.scope={'kind':kind,'account':account};self.metrics=scope_summary(model,kind,account,flows);self.class_metrics={key:scope_summary(model,key,account) for key in (KINDS if kind=='all' else [kind])};self.flows=flows
  self.scope_label.setText(self.account_filter.currentText()+'  /  '+self.kind_filter.currentText())
  was_funding=self.tabs.currentIndex()==3;blocked=self.tabs.blockSignals(True)
  try:
   self.tabs.setTabVisible(3,flows is not None)
   if flows is None and was_funding:self.tabs.setCurrentIndex(0)
  finally:self.tabs.blockSignals(blocked)
  self.refresh()
 def metric_text(self,key):return metric_text(key,self.metrics[key])
 def refresh(self,*_):
  if not self.metrics:return
  self._refreshing=True;index=max(0,self.tabs.currentIndex());_,keys,chart_keys=GROUPS[index];self.table.clear()
  for key in keys:
   if key not in self.metrics:continue
   row=QTreeWidgetItem(self.table,[LABELS[key],self.metric_text(key)]);row.setData(0,Qt.ItemDataRole.UserRole,key);row.setSizeHint(0,QSize(0,44));row.setToolTip(0,self.metrics[key]['note']);row.setTextAlignment(1,Qt.AlignmentFlag.AlignCenter)
  for i,key in enumerate(('value','delta','paid','total')):
   self.overview_captions[i].setText({'value':'Стоимость активов','delta':'Изменение цены','paid':'Полученные выплаты','total':'Результат за всю историю'}[key]);self.overview_values[i].setText(self.metric_text(key));self.overview_values[i].setToolTip(self.metrics[key]['note']);amount=self.metrics[key]['amount'];self.overview_values[i].setProperty('financialTone','negative' if amount is not None and amount<0 and key in ('delta','total') else 'positive' if amount is not None and amount>0 and key in ('delta','total','paid') else 'neutral');self.overview_values[i].style().unpolish(self.overview_values[i]);self.overview_values[i].style().polish(self.overview_values[i])
  for widget,text in zip(self.overview_notes,('Покупка остатка: '+self.metric_text('cost'),self.metric_text('percent')+' к цене покупки','Купоны и дивиденды · до налога','До налога · по сохранённым данным')):widget.setText(text)
  if 'net' in self.metrics:
   cash=self.flows.total(self.scope['account'])
   self.overview_context.setText(('Внесено: '+number_text(cash['incoming'])+' ₽ · Выведено: '+number_text(cash['outgoing'])+' ₽ · Нетто: '+self.metric_text('net')) if cash['complete'] else 'Нетто-пополнения: '+self.metric_text('net'))
   self.overview_context.setToolTip(self.metrics['net']['note'])
  else:
   self.overview_context.setText('Стоимость — текущие позиции · выплаты и результат — вся история');self.overview_context.setToolTip('Взносы относятся к счёту целиком и доступны при выборе Все активы.')
  self.explanation.setText(EXPLANATIONS[index]);self.chart_title.setText(['Покупка и текущая оценка','Результаты инвестирования','Текущие и закрытые позиции','Сравнение со взносами'][index]);self._chart_keys=[key for key in chart_keys if key in self.metrics];self.chart.entries=[(LABELS[key],self.metrics[key]['amount']) for key in self._chart_keys];self.chart.partial_indices={i for i,key in enumerate(self._chart_keys) if not self.metrics[key]['complete']};self.chart.unit='шт.' if index==2 else '₽';self.chart.active=-1;self.chart.update()
  previous_metric=self.class_metric.currentData();self.class_metric.blockSignals(True);self.class_metric.clear()
  for key in ([ 'value','cost'] if index==0 else ['total','trade','paid'] if index==1 else ['positions','archive'] if index==2 else []):self.class_metric.addItem(LABELS[key],key)
  self.class_metric.setCurrentIndex(max(0,self.class_metric.findData(previous_metric)))
  self.class_metric.blockSignals(False);self.class_metric.setVisible(index!=3);self._refreshing=False;self._refresh_class_chart();self._chart_definition(0);self._fit_overview()
 def _refresh_class_chart(self,*_):
  if self._refreshing or not self.metrics:return
  index=max(0,self.tabs.currentIndex());key=self.class_metric.currentData();self.class_title.setText('Движение капитала' if index==3 else 'По классам активов')
  if index==3:
   data=self.flows.total(self.scope['account']);self.class_chart.entries=[('Внесено',data['incoming'] if data['complete'] else None),('Выведено',data['outgoing'] if data['complete'] else None)]
  else:self.class_chart.entries=[(KINDS[k],m[key]['amount']) for k,m in self.class_metrics.items() if key in m]
  self.class_chart.partial_indices=set() if index==3 else {i for i,m in enumerate(self.class_metrics.values()) if key in m and not m[key]['complete']}
  self.class_chart.composition_total=None
  if index in (0,2) and self.scope['kind']=='all' and key and self.metrics[key]['complete'] and not self.class_chart.partial_indices:
   total=self.metrics[key]['amount']
   amounts=[value for _,value in self.class_chart.entries]
   if total is not None and total>0 and all(value is not None and value>=0 for value in amounts) and sum(amounts,Decimal(0))==total:
    self.class_chart.composition_total=total
  self.class_chart.unit='шт.' if index==2 else '₽';self.class_chart.active=-1;self.class_chart.update()
  self._fill_composition_table()

 def _fill_composition_table(self):
  self.class_details.blockSignals(True)
  try:
   self.class_details.clear()
   self.class_details.setHeaderLabels(['Движение капитала' if self.tabs.currentIndex()==3 else 'Класс активов',
                                      'Количество' if self.class_chart.unit=='шт.' else 'Сумма, ₽','Доля','Полнота данных'])
   total=self.class_chart.composition_total
   for index,(label,value) in enumerate(self.class_chart.entries):
    partial=index in self.class_chart.partial_indices
    amount='Нет данных' if value is None else number_text(value,0 if self.class_chart.unit=='шт.' else 2)
    share=number_text(value/total*100,1)+' %' if total and value is not None else '—'
    item=QTreeWidgetItem(self.class_details,[label,amount,share,'Нет данных' if value is None else 'Известная часть' if partial else 'По сохранённым данным'])
    item.setData(0,Qt.ItemDataRole.UserRole,index);item.setSizeHint(0,QSize(0,26))
    for column in (1,2):item.setTextAlignment(column,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
    item.setForeground(1,QColor(PALETTES[self.theme]['negative'] if value is not None and value<0 else PALETTES[self.theme]['text']))
  finally:self.class_details.blockSignals(False)

 def _detail_definition(self):
  item=self.class_details.currentItem()
  if item is not None:self._class_definition(item.data(0,Qt.ItemDataRole.UserRole))
 def _set_definition(self,text):
  self._definition_full=text;self.definition.setText(text if len(text)<185 else text[:182].rstrip()+'…');self.definition.setToolTip(text)
 def _chart_definition(self,index):
  if 0<=index<len(self._chart_keys):
   key=self._chart_keys[index]
   self._set_definition(self.metrics[key]['note'])
 def _select_metric(self,index):
  if 0<=index<len(self._chart_keys):
   choice=self.class_metric.findData(self._chart_keys[index])
   if choice>=0:self.class_metric.setCurrentIndex(choice)
   self._chart_definition(index)
 def _class_definition(self,index):
  key=self.class_metric.currentData();rows=list(self.class_metrics.values())
  if max(0,self.tabs.currentIndex())==3:self._set_definition('Вводы и выводы — движение собственного капитала, не инвестиционная прибыль. История требует сверки с брокером.')
  elif 0<=index<len(rows) and key in rows[index]:self._set_definition(rows[index][key]['note'])
  if 0<=index<self.class_details.topLevelItemCount():
   blocked=self.class_details.blockSignals(True)
   self.class_details.setCurrentItem(self.class_details.topLevelItem(index))
   self.class_details.blockSignals(blocked)
 def _table_definition(self):
  item=self.table.currentItem()
  if item is not None and item.data(0,Qt.ItemDataRole.UserRole) in self.metrics:self._set_definition(self.metrics[item.data(0,Qt.ItemDataRole.UserRole)]['note'])
 def _show_definition(self):
  box=QMessageBox(self);box.setWindowTitle('Пояснение показателя');box.setTextFormat(Qt.TextFormat.PlainText);box.setText(self._definition_full);box.exec()
 def _fit_overview(self):
  self.overview.setFixedHeight((158 if self.width()<1050 else 142) if is_companion(self.theme) else shelf_height(self.width()))
  for i,value in enumerate(self.overview_values):
   font=value.font();size=27 if i==3 else 23
   while size>13:
    font.setPixelSize(size)
    from PyQt6.QtGui import QFontMetrics
    if QFontMetrics(font).horizontalAdvance(value.text())<=max(1,value.width()-2):break
    size-=1
   value.setStyleSheet('background:transparent;font-size:'+str(size)+'px;')
 def resizeEvent(self,event):
  super().resizeEvent(event)
  from PyQt6.QtCore import QTimer
  QTimer.singleShot(0,self._fit_overview)
 def set_theme(self,theme):
  self.theme=theme;self.chart.theme=theme;self.class_chart.theme=theme;c=PALETTES[theme]
  self.chart.series_colors=[c['accent'],'#A76D23' if theme.endswith('_light') else '#E6B869',c['positive']]
  self.class_chart.series_colors=([c['accent'],'#A76D23','#367C74','#8262B2','#A45274'] if theme.endswith('_light') else [c['accent'],'#E6B869','#74CFC7','#B89AE8','#D9A2B7'])
  if is_companion(theme):
   self.chart.series_colors=series_colors(theme)[:3];self.class_chart.series_colors=series_colors(theme)
  self.class_details.setVisible(is_companion(theme))
  companion=is_companion(theme)
  self.setMinimumHeight(980 if companion else 0)
  self.layout().setSpacing(10 if companion else 14)
  self.primary_card.setMinimumHeight(310 if companion else 0)
  self.class_card.setMinimumHeight(310 if companion else 0)
  self.overview.layout().setContentsMargins(18 if companion else 22,10 if companion else 17,18 if companion else 22,10 if companion else 15)
  self.overview.layout().setSpacing(6 if companion else 10)
  for caption,value,note in zip(self.overview_captions,self.overview_values,self.overview_notes):
   caption.setFixedHeight(22 if companion else 34)
   value.setFixedHeight(30 if companion else 32)
   note.setMaximumHeight(22 if companion else 16777215)
  self.setStyleSheet('QFrame#ReportCard {background:'+c['panel']+';border:1px solid '+c['border']+';border-radius:16px;} QStackedWidget#ReportViews,QWidget#ReportGraphics,QWidget#MetricInfographic {background:transparent;} QLabel#ReportHeading {background:transparent;font-size:18px;font-weight:600;} QLabel#ReportScope {color:'+c['muted']+';font-size:15px;} QTreeWidget {border-radius:10px;} QTreeWidget::item {padding:12px;border-bottom:1px solid '+c['border']+';}')
  self.setStyleSheet(self.styleSheet()+' QTreeWidget#ReportCompositionTable {font-size:13px;border:1px solid '+c['border']+';background:'+c['panel']+';border-radius:10px;} QTreeWidget#ReportCompositionTable::item {padding:3px 8px;min-height:20px;border-bottom:1px solid '+c['border']+';} QTreeWidget#ReportCompositionTable QHeaderView::section {font-size:13px;padding:5px;background:'+c['header']+';color:'+c['muted']+';border:0;}')
  self.chart.update();self.class_chart.update();self._fit_overview()
  self._fill_composition_table()
