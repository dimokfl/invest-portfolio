"""Shared Horizon shelf geometry; income adapters only mirror existing labels."""
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QSizePolicy
from PyQt6.QtGui import QFontMetrics
from ui.horizon import is_family,TOKENS

def shelf_height(width):return 220 if width<1050 else 184

class IncomeShelf(QFrame):
 def __init__(self,page):
  super().__init__(page);self.page=page;self.setObjectName('PortfolioShelf');self.values=[];self.captions=[];self.secondary=[]
  root=QVBoxLayout(self);root.setContentsMargins(22,17,22,15);root.setSpacing(12);grid=QGridLayout();grid.setHorizontalSpacing(20);root.addLayout(grid)
  for i in range(4):
   group=QFrame();group.setObjectName('MetricPair');group.setProperty('lastPair',i==3);box=QVBoxLayout(group);box.setContentsMargins(0,0,12,0);box.setSpacing(6)
   caption=QLabel();caption.setObjectName('ShelfCaption');caption.setWordWrap(True);caption.setFixedHeight(34)
   value=QLabel();value.setObjectName('ShelfPrimary' if i==0 else 'ShelfValue');value.setFixedHeight(32);value.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
   secondary=QLabel();secondary.setObjectName('ShelfCaption');secondary.setWordWrap(True);secondary.setMinimumWidth(0)
   for widget in (caption,value,secondary):box.addWidget(widget)
   grid.addWidget(group,0,i);grid.setColumnStretch(i,1);self.captions.append(caption);self.values.append(value);self.secondary.append(secondary)
  foot=QHBoxLayout();self.context=QLabel('Поступления до налога · возврат номинала отдельно');self.context.setObjectName('ShelfCaption');self.context.setWordWrap(True);foot.addWidget(self.context,1)
  info=QPushButton('Как считается доходность');info.clicked.connect(page.show_yield_info);foot.addWidget(info);root.addLayout(foot)
 def sync(self):
  page=self.page;calendar=page.report_kind=='calendar';indices=[0,1,2,4] if calendar else [0,1,3,4]
  titles=[page.primary_caption.text(),page.metric_captions[0].text() if calendar else 'В среднем за месяц',page.metric_captions[1].text() if calendar else page.metric_captions[2].text(),page.metric_captions[3].text()]
  secondary=[page.period_label.text(),'Фактические поступления' if calendar else page.cards[2].text()+' в день',('Ближайшая выплата: '+page.cards[3].text()) if calendar else 'Фактические выплаты · до налога','Оценка · методика по кнопке ниже']
  for i,index in enumerate(indices):
   self.captions[i].setText(titles[i]);self.values[i].setText(page.cards[index].text());self.values[i].setToolTip(page.cards[index].toolTip());self.secondary[i].setText(secondary[i])
  self.fit();QTimer.singleShot(0,self.fit)
 def fit(self):
  parent=self.page.parentWidget();width=min(self.page.width(),parent.width()) if parent else self.page.width();self.setFixedHeight(shelf_height(width))
  for i,value in enumerate(self.values):
   font=value.font();size=27 if i==0 else 23
   while size>13:
    font.setPixelSize(size)
    if QFontMetrics(font).horizontalAdvance(value.text())<=max(1,value.width()-2):break
    size-=1
   value.setStyleSheet('font-size:'+str(size)+'px;')
 def resizeEvent(self,event):
  super().resizeEvent(event);QTimer.singleShot(0,self.fit)

def update_income_shelf(page,theme):
 if not hasattr(page,'_original_income_hero'):
  page._original_income_hero=page.findChild(QFrame,'Hero');page._original_income_margins=page.layout().getContentsMargins();page._original_income_spacing=page.layout().spacing()
 active=is_family(theme)
 if active and not hasattr(page,'shared_shelf'):
  page.shared_shelf=IncomeShelf(page);page.layout().insertWidget(page.layout().indexOf(page._original_income_hero)+1,page.shared_shelf)
 if hasattr(page,'shared_shelf'):
  page.shared_shelf.setVisible(active)
  if active:
   tokens=TOKENS[theme];page.shared_shelf.setStyleSheet('QFrame#PortfolioShelf {background:'+tokens['inspector']+';border:1px solid '+tokens['border']+';border-radius:12px;} QFrame#MetricPair {background:transparent;border:0;border-right:1px solid '+tokens['divider']+';} QFrame#MetricPair[lastPair="true"] {border-right:0;}')
   for label in [*page.shared_shelf.captions,*page.shared_shelf.secondary,page.shared_shelf.context]:label.setStyleSheet('background:transparent;font-size:14px;color:'+tokens['muted']+';')
   page.shared_shelf.sync()
 page._original_income_hero.setVisible(not active)
 page.layout().setContentsMargins(*( (26,22,26,20) if active else page._original_income_margins));page.layout().setSpacing(14 if active else page._original_income_spacing)
