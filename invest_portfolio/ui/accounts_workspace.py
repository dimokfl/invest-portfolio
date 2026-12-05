"""Read-only account positions and a separate, source-aware capital ledger."""
import re
from ui.horizon import is_family
from decimal import Decimal
from datetime import date
from zoneinfo import ZoneInfo
from PyQt6.QtCore import Qt,QTimer,QSize,QRectF,QEvent,pyqtSignal
from PyQt6.QtGui import QColor,QPainter,QFont,QShortcut,QKeySequence
from PyQt6.QtWidgets import (QTabBar,QWidget,QVBoxLayout,QHBoxLayout,QBoxLayout,QFrame,QLabel,
    QToolTip,QScrollArea,QStackedWidget,QTreeWidget,QTreeWidgetItem,QLineEdit,QPushButton,QMessageBox,QSizePolicy)
from ui.portfolio_page import PortfolioPage,PortfolioHeader,PortfolioTree,fmt
from ui.security_name_delegate import RowStateDelegate
from ui.account_labels import account_label
from ui.dropdown import BelowComboBox
from ui.responsive_tables import ProportionalColumns
from ui.monitoring_theme import PALETTES
from features.portfolio.account_summary import cash_ledger

CASH_ROLE=Qt.ItemDataRole.UserRole+1
SOURCE_ROLE=Qt.ItemDataRole.UserRole+2

def cash_day(value):
    try:return date.fromisoformat(str(value)).strftime('%d.%m.%Y')
    except ValueError:return str(value)

def cash_search_normalize(text):
    return ''.join(str(text).casefold().replace('ё','е').replace('−','-').replace('.',',').split())

def cash_search_terms(query):
    query=str(query).replace('−','-')
    query=re.sub(r'([+-])\s+(?=\d)',r'\1',query)
    # Keep a spaced amount together, while a four-digit year remains its own term.
    query=re.sub(r'(?<![\w\d])([+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?)(?!\d)',lambda match:''.join(match[0].split()),query)
    return tuple(cash_search_normalize(term) for term in query.split())

def cash_search_matches(row,terms):
    if not terms:return True
    signed=-row['amount'] if row['valid'] and row['kind']=='Вывод' else row['amount']
    display=('+' if row['valid'] and row['kind']=='Ввод' else '')+fmt(signed)
    text=cash_search_normalize(' '.join([str(row['account']),account_label(row['account']),cash_day(row['day']),str(row['day']),str(row['kind'] or 'Не определена'),display,'₽ RUB руб']))
    return all(cash_search_normalize(display).startswith(term) if term in ('+','-') else term in text for term in terms)

class CashItem(QTreeWidgetItem):
    def __lt__(self,other):
        column=self.treeWidget().sortColumn()
        left,right=self.data(column,CASH_ROLE),other.data(column,CASH_ROLE)
        if left is None or right is None:
            return left is not None and right is None
        return left<right

class CashHistoryChart(QWidget):
    """Read-only annual capital movement; never an investment return chart."""
    yearSelected=pyqtSignal(str)
    def __init__(self,parent=None):
        super().__init__(parent);self.rows=[];self.theme='horizon_family';self.hit_years=[];self.selected_year=None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus);self.setAccessibleName('Движение денег по годам');self.setMinimumWidth(260);self.setMinimumHeight(260);self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('Внесения и выводы по сохранённой истории счёта. Нажмите год, чтобы отфильтровать таблицу. Стрелки вверх/вниз — выбрать год, Home/End — первый/последний, Esc — все годы. Не доходность; переводы и валюты требуют сверки.')
    def set_rows(self,rows,theme):
        totals={}
        for row in rows:
            if not row['valid']:continue
            year=row['day'][:4];entry=totals.setdefault(year,{'Ввод':Decimal(0),'Вывод':Decimal(0)})
            entry[row['kind']]+=row['amount']
        self.rows=sorted(totals.items());self.setMinimumHeight(max(260,len(self.rows)*54+114));self.theme=theme;self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);c=PALETTES[self.theme];p.setPen(QColor(c['accent'] if self.hasFocus() else c['border']));p.setBrush(QColor(c['panel']));p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),8,8)
        font=QFont('Segoe UI');font.setPixelSize(14);p.setFont(font);p.setPen(QColor(c['muted']))
        p.drawText(14,24,'Движение по годам, тыс. ₽')
        part=(self.width()-80)/2
        for offset,(tone,text) in enumerate([('positive','+ Внесено'),('negative','− Выведено')]):
            p.setPen(QColor(c[tone]));p.drawText(QRectF(65+offset*part,34,part-3,20),Qt.AlignmentFlag.AlignRight,text)
        self.hit_years=[]
        if not self.rows:p.setPen(QColor(c['muted']));p.drawText(14,90,'Нет распознанных операций');return
        ceiling=max(max(v.values()) for _,v in self.rows) or Decimal(1)
        step=min(78,max(48,(self.height()-106)/len(self.rows)));bar_width=max(10,self.width()-30)
        for index,(year,values) in enumerate(self.rows):
            y=84+index*step
            if year==self.selected_year:
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(c['selected']));p.drawRoundedRect(QRectF(7,y-22,self.width()-14,step-3),6,6)
            p.setPen(QColor(c['text']));p.drawText(14,int(y),year)
            for offset,(kind,tone,sign) in enumerate([('Ввод','positive','+'),('Вывод','negative','−')]):
                by=y+8+offset*10;length=float(values[kind]/ceiling)*bar_width
                if values[kind]>0:p.fillRect(QRectF(14,by,max(1,length),5),QColor(c[tone]))
                p.setPen(QColor(c[tone]));small=QFont(font);small.setPixelSize(12);p.setFont(small)
                part=(self.width()-80)/2
                p.drawText(QRectF(65+offset*part,y-16,part-3,18),Qt.AlignmentFlag.AlignRight,(sign+' '+fmt(values[kind]/1000,1)) if values[kind] else '0,0')
                p.setFont(font)
            self.hit_years.append((QRectF(0,y-22,self.width(),step-3),year))
        p.setPen(QColor(c['muted']));font.setPixelSize(12);p.setFont(font)
        p.drawText(QRectF(14,self.height()-30,self.width()-28,26),Qt.AlignmentFlag.AlignLeft,'Нажмите год → фильтр таблицы')
    def year_rect(self,year):
        index=next((i for i,(key,_) in enumerate(self.rows) if key==year),None)
        if index is None:return QRectF()
        step=min(78,max(48,(self.height()-106)/len(self.rows)))
        return QRectF(0,62+index*step,self.width(),step-3)

    def year_tooltip(self,year):
        values=next((values for key,values in self.rows if key==year),None)
        if values is None:return ''
        return (year+' · по распознанным записям'+chr(10)+'Внесено: '+fmt(values['Ввод'])+' ₽'+chr(10)+'Выведено: '+fmt(values['Вывод'])+' ₽'+chr(10)+'Разница: '+fmt(values['Ввод']-values['Вывод'])+' ₽'+chr(10)+'Старый учёт, требуется сверка. Разница не является прибылью.')

    def event(self,event):
        if event.type()==QEvent.Type.ToolTip:
            year=next((year for year,_ in self.rows if self.year_rect(year).contains(event.pos().x(),event.pos().y())),None)
            if year is not None:
                QToolTip.showText(event.globalPos(),self.year_tooltip(year),self,self.year_rect(year).toRect());return True
        return super().event(event)

    def keyPressEvent(self,event):
        keys=[year for year,_ in self.rows];key=event.key()
        if key==Qt.Key.Key_Escape:self.yearSelected.emit('');event.accept();return
        if not keys:return super().keyPressEvent(event)
        current=keys.index(self.selected_year) if self.selected_year in keys else -1
        if key==Qt.Key.Key_Home:index=0
        elif key==Qt.Key.Key_End:index=len(keys)-1
        elif key==Qt.Key.Key_Down:index=min(len(keys)-1,current+1)
        elif key==Qt.Key.Key_Up:index=max(0,current-1) if current>=0 else len(keys)-1
        elif key in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):index=max(0,current)
        else:return super().keyPressEvent(event)
        self.yearSelected.emit(keys[index]);event.accept()

    def mousePressEvent(self,event):
        for rect,year in self.hit_years:
            if rect.contains(event.position()):self.setFocus(Qt.FocusReason.MouseFocusReason);self.yearSelected.emit(year);break
        super().mousePressEvent(event)

class AccountsPage(PortfolioPage):
    def __init__(self,context,parent=None):
        super().__init__(context,parent,initial_kind='all')
        self.cash_flows=cash_ledger(context.config.db_path,context.clock.now().astimezone(ZoneInfo(context.config.timezone)).date(),self.model.accounts)
        root=self.workspace.widget(0).layout()
        self.screen_title.setText('Счета');self.screen_subtitle.setText('Позиции и результат счёта — отдельно от истории движения собственного капитала.')
        self.theme.hide();self.font_size.hide();self.tabs.hide();self.account.hide()
        self.asset_class=BelowComboBox()
        for title,key in [('Все классы','all'),('Облигации','bond'),('Акции','stock'),('Опционы','option'),('Фьючерсы','future'),('Фонды','fund')]:self.asset_class.addItem(title,key)
        self.asset_class.setToolTip('Класс активов фильтрует только таблицу. Верхняя сводка — весь выбранный счёт; состав столбцов не меняется.')
        self.position_bar=self.left_layout.itemAt(0).layout();self.position_bar.removeWidget(self.state);self.position_bar.removeWidget(self.expand)
        self.position_bar.setDirection(QBoxLayout.Direction.TopToBottom);self.position_bar.setSpacing(8)
        self.position_filters=QWidget();filters=QHBoxLayout(self.position_filters);filters.setContentsMargins(0,0,0,0);filters.setSpacing(8)
        filters.addWidget(self.asset_class);filters.addWidget(self.state);filters.addWidget(self.expand);filters.addStretch();self.position_bar.addWidget(self.position_filters)
        self.asset_class.currentIndexChanged.connect(self.render)
        self.account_tabs=QTabBar();self.account_tabs.setExpanding(False)
        for title,identity in [('Все счета',None),*[(a['name'],a['id']) for a in self.model.accounts]]:
            i=self.account_tabs.addTab(account_label(title));self.account_tabs.setTabData(i,identity)
            if title=='Основной':self.account_tabs.setTabToolTip(i,'Облигационный счёт · в исходном учёте «Основной». Название в базе не изменено.')
        self.account_navigation=QWidget();self.account_navigation.setObjectName('AccountNavigation');navigation=QHBoxLayout(self.account_navigation);navigation.setContentsMargins(0,0,0,0);navigation.setSpacing(18)
        root.insertWidget(root.indexOf(self.tabs),self.account_navigation)
        self.section_tabs=QTabBar();self.section_tabs.setObjectName('AccountSections');self.section_tabs.addTab('Позиции');self.section_tabs.addTab('Вводы и выводы');self.section_tabs.setExpanding(False)
        self.account_tabs.setDrawBase(False);self.section_tabs.setDrawBase(False)
        self.account_tabs.setUsesScrollButtons(True);self.section_tabs.setUsesScrollButtons(False);self.section_tabs.setMinimumWidth(310)
        navigation.addWidget(self.account_tabs);divider=QFrame();divider.setFrameShape(QFrame.Shape.VLine);divider.setFixedHeight(24);navigation.addWidget(divider);navigation.addWidget(self.section_tabs);navigation.addStretch()
        self.cash_shelf=QFrame();self.cash_shelf.setObjectName('PortfolioShelf');self.cash_shelf.setFixedHeight(184 if is_family(self._theme) else 220);shelf=QVBoxLayout(self.cash_shelf);shelf.setContentsMargins(22,17,22,15);shelf.setSpacing(12)
        shelf.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.cash_context=QLabel();self.cash_context.setFixedHeight(30);self.cash_context.setObjectName('ShelfCaption');shelf.addWidget(self.cash_context)
        metrics=QHBoxLayout();metrics.setSpacing(24);self.cash_values={}
        for key,title in [('incoming','Внесено'),('outgoing','Выведено'),('net','Нетто-пополнения')]:
            cell=QFrame();cell.setObjectName('ShelfMetric');box=QVBoxLayout(cell);box.setContentsMargins(0,0,0,0);box.setSpacing(5);box.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            label=QLabel(title);label.setObjectName('ShelfCaption');box.addWidget(label)
            value=QLabel('—');value.setObjectName('ShelfPrimary' if key=='net' else 'ShelfValue');value.setWordWrap(True);value.setMinimumWidth(0);value.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);box.addWidget(value)
            value.setStyleSheet('font-size:30px;');self.cash_values[key]=value;metrics.addWidget(cell,1)
        shelf.addLayout(metrics);shelf.addStretch();self.cash_range=QLabel();self.cash_range.setObjectName('ShelfCaption');shelf.addWidget(self.cash_range);root.insertWidget(root.indexOf(self.metric_shelf)+1,self.cash_shelf);self.cash_shelf.hide()
        index=self.left_layout.indexOf(self.tree);self.left_layout.removeWidget(self.tree)
        self.positions_note=self.left_layout.itemAt(self.left_layout.count()-1).widget()
        self.account_content=QStackedWidget();self.account_content.addWidget(self.tree)
        funding=QWidget();funding.setObjectName('AccountFunding');layout=QVBoxLayout(funding);layout.setContentsMargins(0,0,0,0);layout.setSpacing(10)
        self.cash_caption=QLabel();self.cash_caption.setWordWrap(True);self.cash_caption.setObjectName('Muted');layout.addWidget(self.cash_caption)
        controls=QHBoxLayout();controls.setSpacing(9)
        self.cash_kind=BelowComboBox()
        for text,value in [('Все операции',None),('Вводы','Ввод'),('Выводы','Вывод')]:self.cash_kind.addItem(text,value)
        self.cash_year=BelowComboBox();self.cash_year.addItem('Все годы',None)
        self.cash_search=QLineEdit();self.cash_search.setPlaceholderText('Поиск по счёту, дате или сумме');self.cash_search.setClearButtonEnabled(True)
        self.cash_reset=QPushButton('Сбросить');self.cash_reset.setToolTip('Сбросить фильтры истории; выбранный счёт сохранится')
        controls.addWidget(self.cash_kind);controls.addWidget(self.cash_year);controls.addWidget(self.cash_search,1);controls.addWidget(self.cash_reset);layout.addLayout(controls)
        self.cash_count=QLabel();self.cash_count.setObjectName('Muted');self.cash_count.setWordWrap(True);layout.addWidget(self.cash_count)
        selected_line=QHBoxLayout();selected_line.setSpacing(18);self.cash_selection_values={}
        for key in ('incoming','outgoing','net'):
            value=QLabel();value.setWordWrap(True);value.setTextFormat(Qt.TextFormat.PlainText);value.setMinimumWidth(0);self.cash_selection_values[key]=value;selected_line.addWidget(value,1)
        layout.addLayout(selected_line)
        self.cash_table=PortfolioTree();self.cash_table.setItemDelegate(RowStateDelegate(self,self.cash_table));self.cash_table.setSelectionBehavior(QTreeWidget.SelectionBehavior.SelectRows);self.cash_table.setObjectName('CashLedger');self.cash_table.setColumnCount(5);self.cash_table.setHeaderLabels(['№','Дата','Счёт','Операция','Сумма, ₽']);self.cash_table.setRootIsDecorated(False)
        self.cash_table.setHeader(PortfolioHeader(Qt.Orientation.Horizontal,self.cash_table));self.cash_table.setAlternatingRowColors(True);self.cash_table.setUniformRowHeights(True);self.cash_table.setWordWrap(False)
        self.cash_table.setProperty('fillColumns',True);self.cash_table.setSortingEnabled(True);self.cash_table.sortItems(1,Qt.SortOrder.AscendingOrder)
        self.cash_columns=ProportionalColumns(self.cash_table);self.cash_columns.configure({0:38,1:125,2:195,3:125,4:185});self.cash_body=QHBoxLayout();self.cash_body.setSpacing(16);self.cash_body.addWidget(self.cash_table,3)
        self.cash_chart=CashHistoryChart();self.cash_chart_area=QScrollArea();self.cash_chart_area.setObjectName('CashTrend');self.cash_chart_area.setWidgetResizable(True);self.cash_chart_area.setFrameShape(QFrame.Shape.NoFrame);self.cash_chart_area.setMinimumWidth(275);self.cash_chart_area.setMaximumWidth(350);self.cash_chart_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.cash_chart_area.setWidget(self.cash_chart);self.cash_body.addWidget(self.cash_chart_area,1);layout.addLayout(self.cash_body,1)
        self.cash_empty=QLabel();self.cash_empty.setObjectName('Muted');self.cash_empty.setWordWrap(True);self.cash_empty.setAlignment(Qt.AlignmentFlag.AlignCenter);layout.addWidget(self.cash_empty,1);self.cash_empty.hide()
        self.cash_hint=QLabel('Суммы — движение капитала. Enter или двойной щелчок — источник записи.');self.cash_hint.setObjectName('Muted');self.cash_hint.setWordWrap(True);hint_line=QHBoxLayout();hint_line.addWidget(self.cash_hint,1);self.cash_source_button=QPushButton('Источник записи');self.cash_source_button.setEnabled(False);self.cash_source_button.clicked.connect(lambda:self._show_cash_source(self.cash_table.currentItem()));hint_line.addWidget(self.cash_source_button);layout.addLayout(hint_line)
        self.account_content.addWidget(funding);self.left_layout.insertWidget(index,self.account_content,1)
        self.account_tabs.currentChanged.connect(self._choose_account);self.section_tabs.currentChanged.connect(self._choose_section)
        self.cash_kind.currentIndexChanged.connect(self._render_cash);self.cash_year.currentIndexChanged.connect(self._render_cash);self.cash_search.textChanged.connect(self._render_cash);self.cash_reset.clicked.connect(self._reset_cash_filters)
        self.cash_chart.yearSelected.connect(lambda year:self.cash_year.setCurrentIndex(max(0,self.cash_year.findData(year if year else None))))
        self.cash_table.header().sortIndicatorChanged.connect(lambda *_:QTimer.singleShot(0,self._renumber_cash));self.cash_table.itemActivated.connect(self._show_cash_source);self.cash_table.currentItemChanged.connect(lambda current,*_:self.cash_source_button.setEnabled(current is not None))
        self._account_shortcuts=[]
        find=QShortcut(QKeySequence(QKeySequence.StandardKey.Find),self);find.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);find.activated.connect(self._focus_account_search);self._account_shortcuts.append(find)
        for field in (self.search,self.cash_search):
            clear=QShortcut(QKeySequence('Escape'),field);clear.setContext(Qt.ShortcutContext.WidgetShortcut);clear.activated.connect(field.clear);self._account_shortcuts.append(clear)
            field.setToolTip('Ctrl+F — поиск в текущей вкладке; Esc — очистить только текст поиска.')
        self.cash_search.setToolTip(self.cash_search.toolTip()+' Слова — в любом порядке. Сумма: −235 127,64 или -235127.64. Дата: 30.03.2026 или 2026-03-30.')
        self.cash_hint.setText(self.cash_hint.text()+' Ctrl+F — поиск; Ctrl+C — строка.')
        self.render();self._render_cash();self._choose_section(0);self._scope_note()

    def _visible_rows(self,state=None,query=None):
        rows=super()._visible_rows(state,query);kind=self.asset_class.currentData() if hasattr(self,'asset_class') else 'all'
        return rows if kind=='all' else [row for row in rows if row['kind']==kind]

    def render(self,*args):
        super().render(*args)
        if hasattr(self,'positions_note'):
            self.positions_note.setText('Таблица: '+self.asset_class.currentText()+(' · Сводка: все счета' if self.account.currentData() is None else ' · Сводка: весь счёт')+' · Цены сохранены')
            if self.section_tabs.currentIndex()!=0:self.empty_state.hide()
        if hasattr(self,'position_filters'):QTimer.singleShot(0,self._layout_positions_toolbar)

    def _layout_positions_toolbar(self):
        if not hasattr(self,'position_filters'):return
        direction=QBoxLayout.Direction.TopToBottom if self.left_panel.width()<820 else QBoxLayout.Direction.LeftToRight
        if self.position_bar.direction()!=direction:self.position_bar.setDirection(direction)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'position_filters'):QTimer.singleShot(0,self._layout_positions_toolbar)

    def _focus_account_search(self):
        field=self.search if self.section_tabs.currentIndex()==0 else self.cash_search
        field.setFocus(Qt.FocusReason.ShortcutFocusReason);field.selectAll()

    def _choose_account(self,index):
        self.account.setCurrentIndex(self.account.findData(self.account_tabs.tabData(index)));self._render_cash();self._choose_section(self.section_tabs.currentIndex())

    def _choose_section(self,index):
        self.account_content.setCurrentIndex(index);positions=index==0
        self.metric_shelf.setVisible(positions);self.cash_shelf.setVisible(not positions);self.compact_panel.setVisible(positions)
        for control in (self.search,self.state,self.expand):control.setVisible(positions)
        self.empty_state.setVisible(positions and not self.rows)
        self.positions_note.setVisible(positions);self.position_filters.setVisible(positions);QTimer.singleShot(0,self._layout_positions_toolbar)
        if positions:self.splitter.apply_ratio()
        else:self.cash_columns.apply();QTimer.singleShot(0,self._reveal_cash_year)

    def _reveal_cash_year(self):
        if not self.cash_chart_area.isVisible():return
        rect=self.cash_chart.year_rect(self.cash_year.currentData())
        if not rect.isEmpty():self.cash_chart_area.ensureVisible(int(rect.center().x()),int(rect.center().y()),0,int(rect.height()/2)+8)

    def _reset_cash_filters(self):
        for widget in (self.cash_kind,self.cash_year,self.cash_search):widget.blockSignals(True)
        self.cash_kind.setCurrentIndex(0);self.cash_year.setCurrentIndex(0);self.cash_search.clear()
        for widget in (self.cash_kind,self.cash_year,self.cash_search):widget.blockSignals(False)
        self._render_cash()

    def _render_cash(self,*_):
        self._cash_render_generation=getattr(self,'_cash_render_generation',0)+1;generation=self._cash_render_generation
        old_ids=tuple(self.cash_table.topLevelItem(i).data(0,SOURCE_ROLE)['id'] for i in range(self.cash_table.topLevelItemCount()))
        scroll=(self.cash_table.horizontalScrollBar().value(),self.cash_table.verticalScrollBar().value())
        previous=self.cash_table.currentItem();selected_id=previous.data(0,SOURCE_ROLE)['id'] if previous is not None else None
        identity=self.account.currentData();scoped=[r for r in self.cash_flows.rows if identity is None or r['account_id']==identity]
        years=sorted({r['day'][:4] for r in scoped if len(r['day'])==10 and r['day'][:4].isdigit()},reverse=True)
        selected=self.cash_year.currentData();self.cash_year.blockSignals(True);self.cash_year.clear();self.cash_year.addItem('Все годы',None)
        for year in years:self.cash_year.addItem(year,year)
        self.cash_year.setCurrentIndex(max(0,self.cash_year.findData(selected)));self.cash_year.blockSignals(False)
        kind,year,terms=self.cash_kind.currentData(),self.cash_year.currentData(),cash_search_terms(self.cash_search.text())
        def matches(row):
            return (kind is None or row['kind']==kind) and (year is None or row['day'].startswith(year+'-')) and cash_search_matches(row,terms)
        reveal=year!=self.cash_chart.selected_year or identity!=getattr(self,'_cash_chart_account',identity)
        self._cash_chart_account=identity;self.cash_chart.selected_year=year;self.cash_chart.set_rows(scoped,self._theme)
        if reveal:QTimer.singleShot(0,self._reveal_cash_year)
        dates=sorted(r['day'] for r in scoped if r['valid']);self.cash_range.setText(('Сохранённая история: '+cash_day(dates[0])+' — '+cash_day(dates[-1])+' · '+str(len(scoped))+' операций · требуется сверка с брокером') if dates else 'Нет распознанных дат в сохранённой истории')
        rows=[r for r in scoped if matches(r)];totals=self.cash_flows.total(identity)
        unresolved=sum(1 for r in self.cash_flows.rows if r['account_id'] is None)
        self.cash_context.setText(self.account.currentText()+' · вводы и выводы за всё время · RUB по сохранённой форме учёта')
        known=any(r['valid'] for r in scoped)
        for key,value in self.cash_values.items():
            amount=totals[key] if known and self.cash_flows.available else None
            value.setText((fmt(amount)+' ₽'+(' *' if not totals['complete'] else '')) if amount is not None else 'Нет полных данных')
            tone='negative' if key=='outgoing' and amount is not None and amount>0 or key=='net' and amount is not None and amount<0 else 'positive' if amount is not None and amount>0 else 'neutral'
            value.setProperty('financialTone',tone);value.style().unpolish(value);value.style().polish(value)
            value.setToolTip('За всю сохранённую историю выбранных счетов. Фильтры таблицы не меняют эту сумму. Не сверено с брокером; это не прибыль и не свободный остаток.')
        warning='Старый учёт: вводы и выводы — движение капитала, а не доход. Переводы и валюта требуют сверки.'
        if unresolved:warning+=' Не распределено по счетам: '+str(unresolved)+'. Нетто не подтверждено.'
        if not totals['complete']:warning+=' * — известная часть истории; нулём пропуски не заменяются.'
        self.cash_caption.setText(warning);self.cash_count.setText('В таблице: '+str(len(rows))+' из '+str(len(scoped))+' операций · итоги выше — за всё время')
        self._update_cash_selection(rows)
        self.cash_table.setSortingEnabled(False);self.cash_table.clear();self.cash_table.setColumnHidden(2,identity is not None)
        for index,row in enumerate(rows,1):
            day=row['day'];day=day[8:10]+'.'+day[5:7]+'.'+day[:4] if len(day)==10 else day
            signed=-row['amount'] if row['valid'] and row['kind']=='Вывод' else row['amount']
            text=('+' if row['valid'] and row['kind']=='Ввод' and signed is not None else '')+fmt(signed)
            item=CashItem(self.cash_table,[str(index),day,account_label(row['account']),str(row['kind'] or 'Не определена'),text])
            for column,key in enumerate((index,row['day'],account_label(row['account']),str(row['kind'] or ''),signed)):
                item.setData(column,CASH_ROLE,key);item.setToolTip(column,row['source']+(' · запись требует проверки' if not row['valid'] else ''));item.setTextAlignment(column,Qt.AlignmentFlag.AlignCenter)
            item.setData(0,SOURCE_ROLE,row)
        self.cash_table.setSortingEnabled(True);self._renumber_cash()
        target=next((self.cash_table.topLevelItem(i) for i in range(self.cash_table.topLevelItemCount()) if self.cash_table.topLevelItem(i).data(0,SOURCE_ROLE)['id']==selected_id),self.cash_table.topLevelItem(0))
        if target is not None:self.cash_table.setCurrentItem(target)
        for col in range(5):self.cash_table.headerItem().setTextAlignment(col,Qt.AlignmentFlag.AlignCenter)
        self.cash_table.setVisible(bool(rows));self.cash_empty.setVisible(not rows)
        self.cash_empty.setText('История вводов и выводов недоступна.' if not self.cash_flows.available else 'Нет сохранённых операций для этого счёта.' if not scoped else 'По выбранным фильтрам операций нет. Измените фильтры или нажмите «Сбросить».')
        self._style_cash();self.cash_columns.apply()
        new_ids=tuple(self.cash_table.topLevelItem(i).data(0,SOURCE_ROLE)['id'] for i in range(self.cash_table.topLevelItemCount()))
        if old_ids and new_ids==old_ids:QTimer.singleShot(0,lambda:self._restore_cash_scroll(generation,scroll))


    def _restore_cash_scroll(self,generation,scroll):
        if generation!=self._cash_render_generation:return
        self.cash_table.doItemsLayout()
        self.cash_table.horizontalScrollBar().setValue(scroll[0]);self.cash_table.verticalScrollBar().setValue(scroll[1])

    def _update_cash_selection(self,rows):
        valid=[row for row in rows if row['valid']];partial=len(valid)!=len(rows)
        known=self.cash_flows.available and (bool(valid) or not rows)
        incoming=sum((row['amount'] for row in valid if row['kind']=='Ввод'),Decimal(0))
        outgoing=sum((row['amount'] for row in valid if row['kind']=='Вывод'),Decimal(0))
        self._cash_selection=(rows,incoming,outgoing,known,partial)
        values={'incoming':incoming,'outgoing':outgoing,'net':incoming-outgoing}
        for key,label in self.cash_selection_values.items():
            title={'incoming':'Внесено','outgoing':'Выведено','net':'Разница'}[key]
            label.setText(title+' по выборке: '+(fmt(values[key])+' ₽'+(' *' if partial else '') if known else 'Нет полных данных'))
            label.setToolTip('Только строки таблицы после фильтров. Разница — внесено минус выведено, не прибыль. * — сумма по распознанным строкам; есть записи, требующие сверки.')
        self._style_cash_selection()

    def _style_cash_selection(self):
        if not hasattr(self,'_cash_selection'):return
        rows,incoming,outgoing,known,partial=self._cash_selection;colors=PALETTES[self._theme]
        for key,label in self.cash_selection_values.items():
            amount={'incoming':incoming,'outgoing':outgoing,'net':incoming-outgoing}[key]
            tone='muted' if not known or not amount else 'negative' if key=='outgoing' or amount<0 else 'positive'
            label.setStyleSheet('background:transparent;font-size:14px;color:'+colors[tone]+';')

    def _renumber_cash(self):
        if not hasattr(self,'cash_table'):return
        sorting=self.cash_table.isSortingEnabled();self.cash_table.setSortingEnabled(False)
        for i in range(self.cash_table.topLevelItemCount()):self.cash_table.topLevelItem(i).setText(0,str(i+1))
        self.cash_table.setSortingEnabled(sorting)

    def _show_cash_source(self,item,*_):
        if item is None:return
        row=item.data(0,SOURCE_ROLE)
        if not row:return
        QMessageBox.information(self,'Источник операции',account_label(row['account'])+'\n'+cash_day(row['day'])+' · '+str(row['kind'])+' · '+fmt(row['amount'])+' ₽\n\n'+row['source']+'\n\n'+('Формат записи распознан. Сверка с брокером ещё не выполнена.' if row['valid'] else 'Не все поля записи распознаны; итог может быть неполным.'))

    def _style_cash(self):
        if not hasattr(self,'cash_table'):return
        from ui.horizon import is_horizon,is_family,set_text_font
        self.cash_shelf.setFixedHeight(184 if is_family(self._theme) else 220)
        self.cash_year.setMinimumWidth(self.cash_year.fontMetrics().horizontalAdvance('Все годы')+56)
        colors=PALETTES[self._theme];self._style_cash_selection()
        if not hasattr(self,'_cash_header_bounds'):self._cash_header_bounds=(self.cash_table.header().minimumHeight(),self.cash_table.header().maximumHeight())
        if is_horizon(self._theme):self.cash_table.header().setFixedHeight(46 if is_family(self._theme) else 54)
        else:
            minimum,maximum=self._cash_header_bounds;self.cash_table.header().setMinimumHeight(minimum);self.cash_table.header().setMaximumHeight(maximum)
        for i in range(self.cash_table.topLevelItemCount()):
            item=self.cash_table.topLevelItem(i);row=item.data(0,SOURCE_ROLE)
            tone='positive' if row['valid'] and row['kind']=='Ввод' else 'negative' if row['valid'] and row['kind']=='Вывод' else 'muted'
            for col in range(5):
                font=item.font(col);set_text_font(font,self._theme,self.details._font_points,getattr(self.details,'_font_px',17));item.setFont(col,font)
                item.setForeground(col,QColor(colors[tone] if col in (3,4) else colors['text'] if row['valid'] else colors['muted']))
            item.setSizeHint(0,QSize(0,38 if is_family(self._theme) else 0))

    def set_theme(self,theme):
        super().set_theme(theme)
        if hasattr(self,'cash_table'):self._style_cash();self.cash_columns.apply();self.cash_chart.set_rows(self.cash_flows.rows if self.account.currentData() is None else [r for r in self.cash_flows.rows if r['account_id']==self.account.currentData()],self._theme)

    def _scope_note(self):
        from ui.horizon import is_family
        if is_family(self._theme):return
        partial='* — неполные данные' in self.shelf_context.text() or any(value.text().endswith(' *') for value in self.cards.values())
        self.shelf_context.setText('За всё время · до налога · Без свободных денег · взносы: старый учёт'+(' · * — неполные данные' if partial else ''))

    def _update_scope_shelf(self):
        super()._update_scope_shelf()
        if hasattr(self,'cash_flows'):self._scope_note()
