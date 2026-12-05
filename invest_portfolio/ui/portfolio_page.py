"""Unified read-only positions view; per-class fields stay separate."""
from decimal import Decimal
from datetime import datetime,date
from zoneinfo import ZoneInfo
from features.portfolio.dossier import position_metrics
from features.portfolio.compact import columns_for,TAB_ORDER,share_percent,lifetime_result,scoped_payments,number,summarize_results
from ui.dropdown import BelowComboBox
from PyQt6.QtCore import Qt,pyqtSignal,QTimer,QSize,QPersistentModelIndex
from PyQt6.QtGui import QColor,QIcon,QPainterPath,QRegion,QPainter,QCursor,QKeySequence,QContextMenuEvent
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,
    QApplication,QMenu,QBoxLayout,QGridLayout,QSizePolicy,QSplitter,QPushButton,QTreeWidget,QTreeWidgetItem,QHeaderView,QFrame,QStackedWidget,QPlainTextEdit,QTabBar,QTreeWidgetItemIterator)
from features.portfolio.read_model import PortfolioReadModel,KINDS
from ui.monitoring_theme import PALETTES,THEME_NAMES
from ui.position_details import PositionDetails,full_type
from ui.account_labels import account_label
from ui.responsive_tables import ProportionalColumns,PortfolioSplitter
from ui.horizon_tabs import HorizonTabs

ROLE=Qt.ItemDataRole.UserRole


def fmt(value,digits=2):
    if value is None:return '—'
    return f'{value:,.{digits}f}'.replace(',',' ').replace('.',',')


def plain(value):return '—' if value is None or value=='' else str(value)


def meta(legs,key):
    values={str(leg['raw'].get(key)) for leg in legs if leg['raw'].get(key) is not None and leg['raw'].get(key)!=''}
    return next(iter(values)) if len(values)==1 else ('Разные значения' if values else '—')


class PositionItem(QTreeWidgetItem):
    def __lt__(self,other):
        col=self.treeWidget().sortColumn();left=self.data(col,ROLE+1);right=other.data(col,ROLE+1)
        if isinstance(left,Decimal) and isinstance(right,Decimal):return left<right
        return self.text(col).casefold()<other.text(col).casefold()


class PortfolioHeader(QHeaderView):
    """The row-number gutter is not a sortable data column."""
    def mousePressEvent(self,event):
        if self.logicalIndexAt(event.position().toPoint())==0:
            event.accept();return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self,event):
        if self.logicalIndexAt(event.position().toPoint())==0:
            event.accept();return
        super().mouseReleaseEvent(event)


class TableOutline(QWidget):
    def __init__(self,tree):
        super().__init__(tree);self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
    def paintEvent(self,event):
        owner=self.parent()
        while owner is not None and not isinstance(owner,PortfolioPage):owner=owner.parent()
        if owner is None:return
        from PyQt6.QtCore import QRectF
        from ui.horizon import is_family
        colors=PALETTES[owner._theme];family=is_family(owner._theme)
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(self.rect());rounded=QPainterPath();rounded.addRoundedRect(rect.adjusted(.5,.5,-.5,-.5),3.5,3.5)
        outside=QPainterPath();outside.addRect(rect)
        painter.fillPath(outside.subtracted(rounded),QColor(colors['bg']))
        edge=('#6E829C' if owner._theme.endswith('_light') else '#6485AC') if family else colors['border']
        painter.setPen(QColor(edge));painter.setBrush(Qt.BrushStyle.NoBrush);painter.drawPath(rounded)



class PortfolioTree(QTreeWidget):
    """Paint the expansion gutter as part of its row, without native branch boxes."""
    def __init__(self):
        super().__init__();self._hovered=QPersistentModelIndex();self.setMouseTracking(True);self.viewport().setMouseTracking(True);self.outline=TableOutline(self)
    def copy_text(self,with_headers=False,cell=False):
        item=self.currentItem()
        if item is None:return ''
        columns=[i for i in range(self.columnCount()) if not self.isColumnHidden(i)]
        if cell:columns=[self.currentColumn()] if self.currentColumn() in columns else columns[:1]
        def text(column):
            value=item.text(column)
            if not value and column==1 and item.parent() is not None:value=item.parent().text(column)
            return ' '.join(value.split())
        lines=[]
        if with_headers:lines.append(chr(9).join(' '.join(self.headerItem().text(i).split()) for i in columns))
        lines.append(chr(9).join(text(i) for i in columns))
        return chr(10).join(lines)

    def _copy_current(self,with_headers=False,cell=False):
        text=self.copy_text(with_headers,cell)
        if text:QApplication.clipboard().setText(text)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_C and event.modifiers()==(Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.ShiftModifier):
            self._copy_current(with_headers=True);event.accept();return
        if event.matches(QKeySequence.StandardKey.Copy):self._copy_current();event.accept();return
        super().keyPressEvent(event)

    def contextMenuEvent(self,event):
        point=self.visualRect(self.currentIndex()).center() if event.reason()==QContextMenuEvent.Reason.Keyboard else event.pos()
        index=self.indexAt(point)
        if not index.isValid():return
        self.setCurrentItem(self.itemFromIndex(index),index.column())
        menu=QMenu(self);self._copy_menu=menu
        owner=self.parent()
        while owner is not None and not isinstance(owner,PortfolioPage):owner=owner.parent()
        if owner is not None:
            colors=PALETTES[owner._theme]
            menu.setStyleSheet('QMenu {background:'+colors['panel']+';color:'+colors['text']+';border:1px solid '+colors['border']+';padding:4px;} QMenu::item {padding:8px 16px;} QMenu::item:selected {background:'+colors['selected']+';color:'+colors['selected_text']+';}')
        menu.addAction('Копировать ячейку',lambda:self._copy_current(cell=True))
        menu.addAction('Копировать строку',lambda:self._copy_current()).setShortcut(QKeySequence('Ctrl+C'))
        menu.addAction('Строка с заголовками',lambda:self._copy_current(with_headers=True)).setShortcut(QKeySequence('Ctrl+Shift+C'))
        menu.ensurePolished();menu.setMinimumWidth(menu.fontMetrics().horizontalAdvance('Строка с заголовками')+menu.fontMetrics().horizontalAdvance('Ctrl+Shift+C')+64)
        menu.aboutToHide.connect(menu.deleteLater);menu.popup(self.viewport().mapToGlobal(point));event.accept()

    def row_hovered(self,index):
        return self._hovered.isValid() and self._hovered.row()==index.row() and self._hovered.parent()==index.parent()
    def mouseMoveEvent(self,event):
        current=QPersistentModelIndex(self.indexAt(event.position().toPoint()).siblingAtColumn(0))
        if current!=self._hovered:self._hovered=current;self.viewport().update()
        super().mouseMoveEvent(event)
    def scrollContentsBy(self,dx,dy):
        super().scrollContentsBy(dx,dy)
        if not hasattr(self,'_hovered'):return
        point=self.viewport().mapFromGlobal(QCursor.pos())
        self._hovered=QPersistentModelIndex(self.indexAt(point).siblingAtColumn(0)) if self.viewport().rect().contains(point) else QPersistentModelIndex()
        # Qt reuses scrolled pixels; repaint the branch gutter with the whole row.
        self.viewport().update()

    def leaveEvent(self,event):
        self._hovered=QPersistentModelIndex();self.viewport().update();super().leaveEvent(event)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.outline.setGeometry(self.rect());self.outline.raise_()
        # Keep antialiasing: an integer QRegion mask makes the curve jagged.
        self.clearMask()

    def drawBranches(self,painter,rect,index):
        from ui.horizon import is_family,TOKENS
        owner=self.parent()
        while owner is not None and not isinstance(owner,PortfolioPage):owner=owner.parent()
        if owner is None or not is_family(owner._theme):return super().drawBranches(painter,rect,index)
        colors=TOKENS[owner._theme];item=self.itemFromIndex(index)
        painter.save();painter.fillRect(rect,QColor(colors['selected'] if item and item.isSelected() else colors['hover'] if self.row_hovered(index) else colors['inspector']))
        painter.setPen(QColor(colors['divider']));painter.drawLine(rect.left(),rect.bottom(),rect.right(),rect.bottom())
        if self.model().hasChildren(index):
            x=rect.right()-9;y=rect.center().y();painter.setPen(QColor(colors['muted']))
            if self.isExpanded(index):painter.drawLine(x-3,y-2,x,y+1);painter.drawLine(x,y+1,x+3,y-2)
            else:painter.drawLine(x-2,y-3,x+1,y);painter.drawLine(x+1,y,x-2,y+3)
        painter.restore()


class PortfolioPage(QWidget):
    analytics_requested=pyqtSignal()
    theme_changed=pyqtSignal(str)
    def __init__(self,context,parent=None,initial_kind='all',initial_ticker=None):
        super().__init__(parent);self.setObjectName('PortfolioPage');self.context=context;self.model=PortfolioReadModel(context.config.db_path)
        self.kind=initial_kind if initial_kind in ('all',*KINDS) else 'all';self._initial_ticker=initial_ticker;self.rows=[];self._expanded=False;self._account_expansion={};self._last_position_selection=None;self._theme='dark';self._split_sizes=[750,250];self._font_points=13
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0)
        self.workspace=QStackedWidget();outer.addWidget(self.workspace)
        list_page=QWidget();list_page.setObjectName('PortfolioListPage');layout=QVBoxLayout(list_page)
        list_page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout.setContentsMargins(26,20,26,18);layout.setSpacing(14)
        self.workspace.addWidget(list_page)
        heading=QHBoxLayout();title=QLabel('Портфель');title.setObjectName('ScreenTitle');self.screen_title=title;self.screen_emblem=QLabel();self.screen_emblem.setObjectName('ScreenEmblem');self.screen_emblem.setFixedSize(32,32);self.screen_emblem.hide();heading.addWidget(self.screen_emblem);heading.addWidget(title)
        heading.addStretch();badge=QLabel('Локальная копия · без записи');badge.setObjectName('Badge');heading.addWidget(badge)
        self.theme=BelowComboBox()
        for key,name in THEME_NAMES.items():self.theme.addItem(name,key)
        selected_theme=self.theme.findData(context.settings.get('monitoring_theme','dark'))
        self.theme.setCurrentIndex(max(0,selected_theme))
        self.theme.setToolTip('В режиме просмотра выбор действует для текущего окна.')
        heading.addWidget(self.theme)
        self.font_size=BelowComboBox();self.font_size.setToolTip('Размер текста таблиц и описания, в пунктах')
        for points in (12,13,14,16):self.font_size.addItem(str(points)+' пт',points)
        self.font_size.setCurrentIndex(1);heading.addWidget(self.font_size);layout.addLayout(heading)
        subtitle=QLabel('Выберите класс активов и счёт. Сделки и выплаты по бумаге откроются справа.')
        subtitle.setObjectName('Muted');self.screen_subtitle=subtitle;layout.addWidget(subtitle)
        self.tabs=HorizonTabs();self.tabs.setExpanding(False);self.tabs.setDrawBase(False)
        for text,key in [('Все активы' if key=='all' else KINDS[key],key) for key in TAB_ORDER]:
            index=self.tabs.addTab(text);self.tabs.setTabData(index,key)
        self.tabs.setCurrentIndex(next(i for i in range(self.tabs.count()) if self.tabs.tabData(i)==self.kind))
        layout.addWidget(self.tabs)
        self.dossier_band=QFrame();self.dossier_band.setObjectName('DossierBand')
        dossier_layout=QHBoxLayout(self.dossier_band);dossier_layout.setContentsMargins(18,12,18,12);dossier_layout.setSpacing(24)
        self.dossier_title_slot=QVBoxLayout();self.dossier_summary_slot=QVBoxLayout()
        dossier_layout.addLayout(self.dossier_title_slot,1);dossier_layout.addLayout(self.dossier_summary_slot,4)
        layout.addWidget(self.dossier_band);self.dossier_band.hide()
        bar=QHBoxLayout()
        from ui.instrument_search import InstrumentSearchEdit
        self.search=InstrumentSearchEdit();bar.addWidget(self.search,2)
        self.account=BelowComboBox();self.account.addItem('Все счета',None)
        for account in self.model.accounts:self.account.addItem(account_label(account['name'])+(' · скрытый' if account.get('hidden') else ''),account['id'])
        self.state=BelowComboBox()
        for text,key in [('Текущие позиции','current'),('Закрытые позиции','closed'),('Все позиции','all')]:self.state.addItem(text,key)
        self.view=BelowComboBox();self.view.addItems(['Краткий вид']);self.view.hide()
        bar.addWidget(self.account);bar.addWidget(self.state)
        self.metric_shelf=QFrame();self.metric_shelf.setObjectName('PortfolioShelf');self.metric_shelf.setMinimumHeight(132)
        shelf_layout=QVBoxLayout(self.metric_shelf);shelf_layout.setContentsMargins(22,17,22,15);shelf_layout.setSpacing(12)
        cards=QGridLayout();cards.setHorizontalSpacing(20);cards.setVerticalSpacing(12);shelf_layout.addLayout(cards);self.metrics_grid=cards
        self.cards={};self.metric_boxes=[]
        for key,text in [('total','Общий результат до налога'),('positions','Инструменты'),('trade','Результат торговли'),('paid','Получено купонов'),('cost','Стоимость покупки'),('value','Текущая стоимость'),('delta','Изменение, ₽'),('percent','Изменение, %'),('archive','Архивные инструменты'),('receipts','Полученных выплат'),('net','Нетто-пополнения'),('growth_cost','Рост по стоимости покупки'),('growth_value','Рост по текущей стоимости')]:
            frame=QFrame();frame.setObjectName('ShelfMetric');frame.setProperty('metric_key',key)
            box=QBoxLayout(QBoxLayout.Direction.TopToBottom,frame);box.setContentsMargins(0,0,0,0);box.setSpacing(6)
            caption=QLabel(text);caption.setObjectName('ShelfCaption');caption.setWordWrap(True);caption.setMinimumWidth(0);box.addWidget(caption)
            value=QLabel('—');value.setObjectName('ShelfPrimary' if key=='total' else 'ShelfValue');value.setWordWrap(True);box.addWidget(value)
            value.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);self.cards[key]=value;self.metric_boxes.append((frame,box,caption,value));cards.addWidget(frame,(len(self.metric_boxes)-1)//4,(len(self.metric_boxes)-1)%4)
        shelf_footer=QHBoxLayout();shelf_footer.setSpacing(12);shelf_layout.addLayout(shelf_footer)
        self.shelf_context=QLabel();self.shelf_context.setWordWrap(True);self.shelf_context.setObjectName('ShelfCaption');shelf_footer.addWidget(self.shelf_context,1)
        self.more_metrics=QPushButton('Подробные показатели →');self.more_metrics.clicked.connect(self.analytics_requested);shelf_footer.addWidget(self.more_metrics)
        self.counter=QLabel();self.counter.setObjectName('ShelfCaption');shelf_footer.addWidget(self.counter);shelf_footer.addStretch()
        self.receipt_check=QPushButton('Сверка выплат');self.receipt_check.clicked.connect(self.show_receipt_check);shelf_footer.addWidget(self.receipt_check);self.receipt_check.hide()
        self.expand=QPushButton('Раскрыть счета');self.expand.clicked.connect(self._toggle_accounts);bar.addWidget(self.expand)
        self.open_details_button=QPushButton('Сделки и выплаты →');self.open_details_button.clicked.connect(self._open_details);shelf_footer.addWidget(self.open_details_button)
        self.tree=PortfolioTree();self.tree.setObjectName('PortfolioTable');self.tree.setAlternatingRowColors(True);self.tree.setRootIsDecorated(True)
        self.tree.setHeader(PortfolioHeader(Qt.Orientation.Horizontal,self.tree))
        self.tree.setUniformRowHeights(True);self.tree.setIndentation(16);self.tree.setTreePosition(1);self.tree.setSortingEnabled(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection);self.tree.setSelectionBehavior(QTreeWidget.SelectionBehavior.SelectRows)
        self.tree.header().setStretchLastSection(False)
        self.column_layout=ProportionalColumns(self.tree)
        from ui.security_name_delegate import SecurityNameDelegate,RowStateDelegate
        self.tree.setItemDelegate(RowStateDelegate(self))
        self.tree.setItemDelegateForColumn(1,SecurityNameDelegate(self))
        self.splitter=PortfolioSplitter(Qt.Orientation.Horizontal);self.splitter.setChildrenCollapsible(False)
        self.left_panel=QWidget();self.left_panel.setObjectName('PortfolioPositionList');self.left_layout=QVBoxLayout(self.left_panel)
        self.left_layout.setContentsMargins(0,0,0,0);self.left_layout.setSpacing(14)
        layout.insertWidget(layout.indexOf(self.tabs),self.metric_shelf)
        self.left_layout.addLayout(bar)
        self.empty_state=QLabel();self.empty_state.setWordWrap(True);self.empty_state.setObjectName('Muted');self.left_layout.addWidget(self.empty_state)
        self.left_layout.addWidget(self.tree,1)
        self.splitter.setHandleWidth(8);self.splitter.addWidget(self.left_panel)
        self.compact_panel=QWidget();self.compact_layout=QVBoxLayout(self.compact_panel)
        self.compact_layout.setContentsMargins(8,0,0,0)
        self.splitter.addWidget(self.compact_panel);self.splitter.setStretchFactor(0,3);self.splitter.setStretchFactor(1,1)
        self.tree.setMinimumWidth(0);self.compact_panel.setFixedWidth(430)
        layout.addWidget(self.splitter,1)
        self.tree.setToolTip('Выберите бумагу: справа досье, сделки и выплаты. № — служебный номер строки.')
        self.tree.setTreePosition(1)
        self.tree.header().sortIndicatorChanged.connect(lambda *_:QTimer.singleShot(0,self._renumber))
        history_page=QWidget();history_page.setObjectName('PortfolioHistoryPage');history_layout=QVBoxLayout(history_page)
        history_page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        history_layout.setContentsMargins(26,20,26,18);history_layout.setSpacing(14)
        history_header=QHBoxLayout()
        back=QPushButton('← К портфелю');back.clicked.connect(self.show_list);history_header.addWidget(back)
        caption=QLabel('Сделки и выплаты');caption.setObjectName('ScreenTitle');history_header.addWidget(caption)
        history_header.addStretch();history_layout.addLayout(history_header)
        self.history_layout=history_layout
        self.details=PositionDetails(self.model.accounts);self.compact_layout.addWidget(self.details,1)
        self.workspace.addWidget(history_page)
        note=QLabel('Сохранённые котировки · без обновления из сети. Источник, дата и валюта — в сведениях о бумаге.')
        note.setText('Сохранённые цены. Итоги — за всю историю выбранного класса и счетов, независимо от поиска и фильтра позиций.')
        note.setToolTip('Доля — по закупочной стоимости текущих позиций класса до поиска. Дельта — без выплат, налога и НКД. Полный итог после налогов не подменяется условными 13%. Валюта ряда исходных цен не указана.')
        note.setObjectName('Muted');note.setWordWrap(True);self.left_layout.addWidget(note)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.search.textChanged.connect(self.render);self.account.currentIndexChanged.connect(self.render)
        self.state.currentIndexChanged.connect(self.render);self.view.currentIndexChanged.connect(self._view_changed)
        self.tree.itemSelectionChanged.connect(self._show_details)
        self.tree.itemDoubleClicked.connect(lambda *_:self._open_details())
        self.theme.currentIndexChanged.connect(lambda _:self.theme_changed.emit(self.theme.currentData()))
        self._apply_view();self.render()
        QTimer.singleShot(0,self._initial_split)

    def _initial_split(self):
        if self.view.currentIndex()==0:
            available=max(1,self.splitter.width()-self.splitter.handleWidth());left=round(available*0.75)
            self.splitter.apply_ratio()

    def _tab_changed(self,index):self.kind=self.tabs.tabData(index);self.render()

    def columns(self):
        columns=columns_for(self.kind)
        if self.kind=='all':columns=columns[:2]+[('kind','Актив')]+columns[2:]
        if hasattr(self,'cash_flows') and self.account.currentData() is not None:columns=[c for c in columns if c[0]!='accounts']
        return columns

    @staticmethod
    def _row_key(row):
        return (row['kind'],tuple(sorted(str(asset['id']) for asset in row['raw_records'])),row.get('account_scope'))

    def _visible_rows(self,state=None,query=None):
        return self.model.select(self.kind,self.account.currentData(),self.state.currentData() if state is None else state,self.search.text() if query is None else query)

    def render(self,*_):
        self.search.set_choices((row['name'], row['ticker']) for row in self.model.groups
                                if self.kind == 'all' or row['kind'] == self.kind)
        old_column=self.tree.sortColumn();sort_key=self.tree.headerItem().data(old_column,ROLE) if old_column>=0 else None
        sort_order=self.tree.header().sortIndicatorOrder()
        previous=self.tree.currentItem()
        if previous:self._last_position_selection=self._row_key(previous.data(0,ROLE))
        selected=self._last_position_selection
        vertical=self.tree.verticalScrollBar().value();horizontal=self.tree.horizontalScrollBar().value()
        for i in range(self.tree.topLevelItemCount()):
            item=self.tree.topLevelItem(i)
            if item.childCount():self._account_expansion[self._row_key(item.data(0,ROLE))]=item.isExpanded()
        self.rows=self._visible_rows()
        closed=self._visible_rows('closed','')
        self.empty_state.setText('Нет открытых позиций. В истории '+str(len(closed))+' закрытых бумаг — выберите «Закрытые позиции» или «Все позиции».' if self.state.currentData()=='current' and closed else 'По выбранным условиям позиции не найдены.')
        self.empty_state.setVisible(not self.rows)
        columns=self.columns();self.tree.setSortingEnabled(False);self.tree.clear();self.details.clear()
        self.tree.setColumnCount(len(columns));self.tree.setHeaderLabels([label.replace(', ', ',\n').replace('Средняя покупки','Средняя\nпокупки').replace('Текущая цена','Текущая\nцена').replace('Стоимость покупки','Стоимость\nпокупки') for _,label in columns])
        for index,(key,_) in enumerate(columns):
            self.tree.headerItem().setTextAlignment(index,(Qt.AlignmentFlag.AlignLeft if key=='name' else Qt.AlignmentFlag.AlignHCenter)|Qt.AlignmentFlag.AlignVCenter)
            self.tree.headerItem().setData(index,ROLE,key)
        for group in self.rows:
            item=PositionItem(self.tree);self._fill(item,group,columns,group['name'])
            if len(group['accounts'])>1 and self.account.currentData() is None:
                for account in group['accounts']:
                    child=PositionItem(item);row={**group,**account,'name':group['name'],'accounts':[],'account_scope':account['legs'][0]['account_id'],
                        'detail_legs':[leg for leg in group.get('detail_legs',group['legs']) if leg['account_id']==account['legs'][0]['account_id']],
                        'display_account':account['name'],'account_restricted':True}
                    self._fill(child,row,columns,'')
            item.setExpanded(self._account_expansion.get(self._row_key(group),self._expanded))
        self.expand.setEnabled(any(item.childCount() for item in (self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()))))
        self.tree.setRootIsDecorated(True)
        self.expand.setToolTip('Раскрытие нужно для бумаг, которые есть на нескольких счетах.')
        sort_column=next((i for i,(key,_) in enumerate(columns) if key==sort_key and key!='ordinal'),None)
        self.tree.setSortingEnabled(True);self.tree.sortItems(1 if sort_column is None else sort_column,Qt.SortOrder.AscendingOrder if sort_column is None else sort_order)
        for index,(key,_) in enumerate(columns):
            self.tree.header().setSectionResizeMode(index,QHeaderView.ResizeMode.Interactive)
            self.tree.setColumnWidth(index,{'name':230,'kind':110,'accounts':115,'qty':95,'avg':115,'price':130,'state':105}.get(key,125))
        self.tree.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self._update_metrics()
        self._update_scope_shelf()
        self._renumber()
        self.open_details_button.setEnabled(bool(self.rows))
        target=None
        if self._initial_ticker and selected is None:
            selected=next((self._row_key(row) for row in self.rows if str(row['ticker']).casefold()==str(self._initial_ticker).casefold()),None)
        self._initial_ticker=None
        iterator=QTreeWidgetItemIterator(self.tree)
        while iterator.value():
            candidate=iterator.value()
            if self._row_key(candidate.data(0,ROLE))==selected:target=candidate;break
            iterator+=1
        if target is None and self.tree.topLevelItemCount():target=self.tree.topLevelItem(0)
        if target is not None:self.tree.setCurrentItem(target)
        self.tree.verticalScrollBar().setValue(vertical);self.tree.horizontalScrollBar().setValue(horizontal)
        self._apply_subject_icons()
        self._size_theme_columns();QTimer.singleShot(0,self._size_theme_columns)
        if hasattr(self,'_companion_view'):
            self._companion_view.refresh()
            if sort_key=='snapshot_value':self.tree.sortItems(len(columns),sort_order)

    def _fill(self,item,row,columns,name):
        metrics=position_metrics(row)
        account_text=row.get('display_account') or ((row['accounts'][0]['name'] if len(row['accounts'])==1 else str(len(row['accounts']))+' счёта') if row['accounts'] else '—')
        maturity=meta(row['legs'],'maturity_date');years=None
        for pattern in ('%Y-%m-%d','%d.%m.%Y'):
            try:
                day=datetime.strptime(maturity[:10],pattern).date()
                today=datetime.now(ZoneInfo(self.context.config.timezone)).date()
                years=max(Decimal(0),Decimal((day-today).days)/Decimal('365.25'));break
            except ValueError:pass
        denominator=self.model.select(row['kind'],self.account.currentData(),'current','')
        costs=[position_metrics(r)['cost'] for r in denominator]
        share=share_percent(metrics['cost'],costs)
        # Never call unknown-currency prices rubles or aggregate them as such.
        same_currency=all(r.get('unit')==row.get('unit') and r.get('unit') for r in denominator)
        if not same_currency:share=None
        values={'name':name,'kind':{'bond':'Облигация','stock':'Акция','fund':'Фонд','option':'Опцион','future':'Фьючерс'}.get(row['kind'],'—'),'accounts':account_label(account_text),'qty':fmt(row['qty'],0 if row['qty']==row['qty'].to_integral_value() else 4),
                'avg':fmt(metrics['avg']),'price':fmt(metrics['price']),'cost':fmt(metrics['cost']),
                'delta':fmt(metrics['delta']) if row.get('unit')=='RUB' else '—',
                'percent':fmt(metrics['percent']),'share':fmt(share),'maturity_years':fmt(years,1),
                'coupon_rub':fmt(number(meta(row['legs'],'coupon_rub'))),
                'coupon_percent':fmt(number(meta(row['legs'],'coupon_percent'))) if number(meta(row['legs'],'coupon_percent')) is not None else meta(row['legs'],'coupon_percent'),
                'ordinal':'','expiry_date':('Вечный' if all(leg['raw'].get('is_perpetual') for leg in row['legs']) else meta(row['legs'],'expiry_date'))}
        for col,(key,_) in enumerate(columns):
            item.setText(col,full_type(key,values.get(key,meta(row['legs'],key))))
            val=metrics.get(key) if key in metrics else {'share':share,'maturity_years':years,'qty':row['qty']}.get(key)
            if isinstance(val,Decimal):item.setData(col,ROLE+1,val)
            item.setTextAlignment(col,(Qt.AlignmentFlag.AlignLeft if key=='name' else Qt.AlignmentFlag.AlignHCenter)|Qt.AlignmentFlag.AlignVCenter)
            tip={'price':'Последняя сохранённая цена; '+', '.join(str(leg.get('quote_date') or 'дата неизвестна')+' · '+str(leg.get('quote_source') or 'источник неизвестен') for leg in row['legs']),
                 'avg':'Средневзвешенная цена оставшейся позиции, без комиссии и НКД.',
                 'cost':'Остаток × средняя цена покупки. Без комиссии и НКД.',
                 'share':'Доля закупочной стоимости в текущих позициях этого класса на выбранных счетах; поиск не меняет знаменатель. Нужна известная единая валюта.',
                 'delta':'Текущая стоимость минус закупочная стоимость остатка, без НКД, выплат, комиссий и налогов. Нужна подтверждённая валюта RUB.',
                 'percent':'Изменение стоимости оставшейся позиции относительно закупочной. Не полная доходность инвестиций.',
                 'rating':'Сохранённый рейтинг. Агентство и дата в этой базе не записаны; АКРА не подставляется автоматически.',
                 'qty':'Количество в единицах исходных операций. Размер лота для фондов и множитель производных ещё требуют справочника.'}.get(key,'')
            if tip:
                proofs=[leg['raw'].get('_currency_evidence') for leg in row['legs'] if leg['raw'].get('_currency_evidence')]
                if proofs and key in ('avg','price','cost','delta'):
                    tip+=' Валюта подтверждена брокерскими строками; ISIN: '+', '.join(sorted({str(p.get('isin','—')) for p in proofs}))+'.'
                item.setToolTip(col,tip)
            elif key in ('coupon_percent','coupon_rub','rating','direction','expiry_date','option_type'):item.setToolTip(col,item.text(col)+(' · '+', '.join(str(leg['raw'].get('_fx_note') or '') for leg in row['legs']) if key=='coupon_rub' and any(leg['raw'].get('_fx_note') for leg in row['legs']) else ''))
        item.setData(0,ROLE,row);self._style_position(item,row,columns)

    def _style_position(self,item,row,columns):
        archived=not row['open'] and row['history']
        for index,(key,_) in enumerate(columns):
            tone='muted' if archived else 'text'
            if not archived and key in ('delta','percent') and position_metrics(row).get(key) is not None:
                tone='positive' if position_metrics(row)[key]>=0 else 'negative'
            item.setForeground(index,QColor(PALETTES[self._theme][tone]))
            if not archived and self._theme in ('atlas','contour','dossier') and key in ('name','kind'):
                item.setForeground(index,QColor(PALETTES[self._theme]['accent']))
            font=item.font(index);font.setItalic(archived)
            from ui.horizon import set_text_font
            set_text_font(font,self._theme,self._font_points,getattr(self,'_font_px',17))
            font.setBold(self._theme=='atlas' and key=='name');item.setFont(index,font)
        is_child=row.get('account_restricted',False)
        display=meta(row['legs'],'base_asset') if row['kind'] in ('option','future') else str(row['name'])
        if display=='—':display=str(row['name'])
        item.setText(1,'' if is_child else display+('\n'+str(row['ticker']) if self._theme=='atlas' or row['kind'] in ('option','future') else ''))
        height=70 if row['kind'] in ('option','future') and not is_child else 96 if self._theme=='atlas' and not is_child else 48 if self._theme=='terminal' else 44 if self._theme in ('atlas','contour','dossier') else 0
        from ui.horizon import is_horizon,is_family
        if is_horizon(self._theme):
            height=40 if is_child else 48 if is_family(self._theme) else 44
            item.setText(1,'' if is_child else display);item.setToolTip(1,str(row['name'])+' · '+str(row['ticker']))
        item.setSizeHint(0,QSize(0,height) if height else QSize())

    def _show_details(self):
        items=self.tree.selectedItems()
        if not items:return
        row=items[0].data(0,ROLE);legs=row.get('detail_legs',row['legs'])
        self.details.show_position(row)
        lines=[str(row['name']),row['ticker'],'',KINDS[row['kind']],
               'Количество: '+fmt(row['qty'],4),'Средняя цена: '+fmt(row['avg']),
               'Сохранённая цена: '+fmt(row['price']),'Валюта цен: '+(row['unit'] or 'не задана в источнике'),
               '', 'Счета: '+', '.join(sorted({leg['account_name'] for leg in legs})),
               'Источник цены: '+', '.join(sorted({str(leg['quote_source'] or 'не указан') for leg in legs})),
               'Дата цены: '+', '.join(sorted({str(leg['quote_date'] or 'не указана') for leg in legs}))]
        for key,label in [('coupon_type','Тип купона'),('coupon_rub','Купон, RUB'),('maturity_date','Погашение'),
                          ('offer_date','Оферта'),('amortization','Амортизация'),('expiry_date','Экспирация'),('option_type','Тип опциона')]:
            text=full_type(key,meta(legs,key))
            if text!='—':lines.append(label+': '+text)
        lines+=['','Это представление сохранённых данных. Полный результат, выплаты и налоги доступны в отдельных отчётах.']
        self.details.setPlainText('\n'.join(lines))

    def _view_changed(self,*_):
        self._apply_view();self.render()

    def _apply_view(self):
        compact=self.view.currentIndex()==0
        if compact:
            self.compact_layout.addWidget(self.details,1)
            self.compact_panel.show();self.details.set_compact(True)
            self.splitter.setSizes(self._split_sizes);self.workspace.setCurrentIndex(0)
        else:
            self._split_sizes=self.splitter.sizes()
            self.history_layout.addWidget(self.details,1)
            self.compact_panel.hide();self.details.set_compact(False)
        self.open_details_button.setVisible(not compact)
        self._place_heading()

    def _size_theme_columns(self):
        if hasattr(self,'_companion_view'):
            self._companion_view.size_columns();return
        from ui.horizon import is_family
        self.tree.setProperty('compactPortfolioColumns',is_family(self._theme))
        family=is_family(self._theme)
        widths={'ordinal':42,'name':265 if family else 210,'accounts':100,'maturity_years':90,'rating':90,'coupon_rub':105 if family else 85,'coupon_percent':75,
                'qty':100,'share':80,'avg':105,'price':105,'cost':130,'delta':115,'percent':90,'option_type':65,'direction':100,'expiry_date':110}
        self.column_layout.configure({index:widths.get(key,100) for index,(key,_) in enumerate(self.columns())})

    def resizeEvent(self,event):
        super().resizeEvent(event)
        QTimer.singleShot(0,self._size_theme_columns)
        QTimer.singleShot(0,self._fit_shelf_values)

    def _place_heading(self):
        if hasattr(self,'_companion_view'):
            if hasattr(self,'_companion_security') and self.workspace.currentWidget() is self._companion_security:
                self._companion_security.attach_summary()
            else:
                self._companion_view.attach_inline_details()
            return
        self.details.main_layout.insertWidget(0,self.details.title_row)
        self.details.main_layout.insertWidget(1,self.details.summary_area);self.dossier_band.hide()
        self.details.title.show();self.details.summary_area.show()
        QTimer.singleShot(0,self.details.refresh_summary_geometry)

    def show_list(self):
        # The original list instance retains filters, expansion and scroll position.
        if hasattr(self,'_companion_view'):
            self._companion_view.attach_inline_details()
            self.workspace.setCurrentWidget(self._companion_view.list_widget)
        else:self.workspace.setCurrentIndex(0)

    def _open_details(self,*_):
        if hasattr(self,'_companion_view'):
            self._companion_view.focus_inline();return
        if not self.tree.selectedItems():return
        self._show_details()
        if self.view.currentIndex()==1:self.workspace.setCurrentIndex(1)

    def set_theme(self,theme):
        self._theme=theme if theme in PALETTES else 'dark'
        self._place_heading();self.details.set_theme(self._theme)
        self.compact_panel.setFixedWidth(430)
        from ui.horizon import is_horizon,is_family
        self.tabs.set_marker_color(PALETTES[self._theme]['accent'] if is_family(self._theme) else None)
        self.tree.setUniformRowHeights(not is_horizon(self._theme))
        if not hasattr(self,'_original_header_bounds'):self._original_header_bounds=(self.tree.header().minimumHeight(),self.tree.header().maximumHeight())
        if is_horizon(self._theme):self.tree.header().setFixedHeight(46 if is_family(self._theme) else 54)
        else:
            minimum,maximum=self._original_header_bounds;self.tree.header().setMinimumHeight(minimum);self.tree.header().setMaximumHeight(maximum)
        self.tree.setWordWrap(self._theme=='atlas')
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone if self._theme=='atlas' else Qt.TextElideMode.ElideRight)
        self.tree.setAlternatingRowColors(self._theme not in ('atlas','contour'))
        for frame,box,caption,value in self.metric_boxes:
            frame.setObjectName('ShelfMetric');caption.setObjectName('ShelfCaption')
            value.setObjectName('ShelfPrimary' if frame.property('metric_key')=='total' else 'ShelfValue')
            for widget in (frame,caption,value):widget.style().unpolish(widget);widget.style().polish(widget)
        columns=self.columns()
        self._apply_subject_icons()
        self._size_theme_columns();QTimer.singleShot(0,self._size_theme_columns)
        iterator=QTreeWidgetItemIterator(self.tree)
        while iterator.value():
            item=iterator.value();row=item.data(0,ROLE)
            if row:self._style_position(item,row,columns)
            iterator+=1
        self._apply_subject_icons()
        self._update_scope_shelf()

        if hasattr(self,'_companion_view'):
            self._companion_view.set_theme(self._theme)

    def _toggle_accounts(self):
        self._expanded=not self._expanded
        self._account_expansion.clear()
        self.tree.expandAll() if self._expanded else self.tree.collapseAll()
        self.expand.setText('Свернуть счета' if self._expanded else 'Раскрыть счета')

    def _renumber(self):
        # Service row numbers remain in place while the security cells sort.
        if self.tree.sortColumn()==0:self.tree.sortItems(1,Qt.SortOrder.AscendingOrder)
        sorting=self.tree.isSortingEnabled();self.tree.setSortingEnabled(False)
        for i in range(self.tree.topLevelItemCount()):
            item=self.tree.topLevelItem(i);item.setText(0,str(i+1));item.setData(0,ROLE+1,Decimal(i+1))
        self.tree.setSortingEnabled(sorting)

    def show_receipt_check(self):
        from ui.receipt_check import ReceiptCheckDialog
        actual=self.model.receipt_total(self.kind,self.account.currentData())
        if actual and (actual['pending'] or actual['gaps']):
            dialog=ReceiptCheckDialog(actual['pending'],self,positions=actual['gaps']);dialog.exec()

    def _update_metrics(self):
        rows=[row for row in self.model.select(self.kind,self.account.currentData(),'all','') if row['history'] or row['open']]
        totals=summarize_results(rows,self.model.accounts)
        actual=self.model.receipt_total(self.kind,self.account.currentData())
        self.receipt_check.setVisible(bool(actual and (actual['pending'] or actual['gaps'])))
        if actual:
            self.receipt_check.setText('Сверка данных ('+str(len(actual['pending'])+len(actual['gaps']))+')')
            self.receipt_check.setToolTip(str(len(actual['pending']))+' поступлений и '+str(len(actual['gaps']))+' позиций требуют сопоставления с портфелем')
            totals['paid']['amount']=actual['amount'];totals['paid']['complete']=actual['complete']
            if actual['pending'] or actual['gaps']:
                for field in ('trade','before_tax'):
                    totals[field]['complete']=False;totals[field]['details'].append({'name':'Несопоставленные выплаты','reasons':['Есть подтверждённое поступление, но его бумага/история операций ещё не сопоставлена']})
        self.cards['positions'].setText(str(len(self.rows)))
        self.shelf_context.setText('За всё время · '+KINDS.get(self.kind,'Все активы')+' · '+self.account.currentText())
        for key,field in [('trade','trade'),('paid','paid'),('total','before_tax')]:
            result=totals[field];value=result['amount']
            text=fmt(value)+' ₽' if value is not None else 'Нет суммы в RUB'
            if not result['complete'] and value is not None:text+=' · часть данных'
            self.cards[key].setText(text)
            details='\n'.join(item['name']+': '+ '; '.join(item['reasons']) for item in result['details'])
            self.cards[key].setToolTip('До налога, по всей сохранённой истории выбранного класса и счетов. '+
                'Учтено бумаг: '+str(result['included'])+' из '+str(len(rows))+'.'+('\nНе учтены:\n'+details if details else '')+
                '\nНеучтённые суммы не считаются нулём. Поиск и фильтр позиций не меняют этот итог.')
        for frame,box,caption,value in self.metric_boxes:
            key=frame.property('metric_key')
            frame.setVisible(key not in ('trade','paid') or self.kind in ('all','bond','stock'))
            if key=='paid':caption.setText('Дивиденды' if self.kind=='stock' else 'Получено купонов' if self.kind=='bond' else 'Полученные выплаты')
            if key=='total':caption.setText('Общий результат до налога')
        if actual:
            self.cards['paid'].setToolTip('До налога. Общий слой фактических выплат: те же поступления, что в календаре. Записей: '+str(actual['count'])+'. Несопоставленных: '+str(len(actual['pending']))+'. Старые записи вне покрытия отчётов остаются по прежнему учёту.'+(' Не все суммы подтверждены, показана известная часть.' if not actual['complete'] else ''))
        result=totals['before_tax']
        if actual and (actual['pending'] or actual['gaps']):
            self.counter.setText('Неполная история');return
        self.counter.setText('Учтено '+str(result['included'])+' из '+str(len(rows))+' бумаг' if not result['complete'] else '')

    def _update_scope_shelf(self):
        from features.portfolio.account_summary import scope_summary
        summary=scope_summary(self.model,self.kind,self.account.currentData(),getattr(self,'cash_flows',None))
        account_mode=hasattr(self,'cash_flows')
        from ui.horizon import is_family
        family=is_family(self._theme)
        keys=(['net','total','cost','value','delta','percent','trade','paid','growth_cost','growth_value','positions','archive'] if account_mode else
              (['cost','value','delta','percent','trade','paid','total','receipts','positions','archive'] if family else
               ['cost','value','delta','percent','trade','total','paid','receipts','positions','archive']))
        if not hasattr(self,'shelf_groups'):
            self.shelf_groups=[]
            for index in range(6):
                group=QFrame();group.setObjectName('MetricPair');group.setProperty('lastPair',False)
                group.setMinimumWidth(0);pair=QVBoxLayout(group);pair.setContentsMargins(0,0,12,0);pair.setSpacing(10)
                self.metrics_grid.addWidget(group,0,index);self.metrics_grid.setColumnStretch(index,1);self.shelf_groups.append((group,pair))
        for index,(group,pair) in enumerate(self.shelf_groups):
            group.setVisible(index<len(keys)//2);group.setProperty('lastPair',index==len(keys)//2-1)
            group.style().unpolish(group);group.style().polish(group)
            self.metrics_grid.setColumnStretch(index,1 if index<len(keys)//2 else 0)
        for frame,box,caption,value in self.metric_boxes:
            key=frame.property('metric_key');frame.setVisible(key in keys)
            if key in ('value','delta','total','paid'):caption.setText({'value':'Текущая стоимость','delta':'Изменение, ₽','total':'Общий результат до налога','paid':'Полученные выплаты'}[key])
            self.metrics_grid.removeWidget(frame)
            if key not in keys:continue
            index=keys.index(key);pair=self.shelf_groups[index//2][1];pair.insertWidget(min(index%2,pair.count()),frame)
            item=summary[key];v=item['amount']
            suffix='' if key in ('positions','archive','receipts') else ' %' if key=='percent' else ' ₽'
            value.setText((fmt(v,0 if key in ('positions','archive','receipts') else 2)+suffix if v is not None else 'Нет данных')+(' *' if v is not None and not item['complete'] else ''))
            if item.get('percent') is not None:value.setText(value.text()+' / '+fmt(item['percent'])+' %')
            signed=key in ('delta','percent','trade','total','growth_cost','growth_value')
            if family and signed and v is not None and v>0:value.setText('+'+value.text())
            value.setProperty('financialTone','positive' if (signed or key=='paid') and v is not None and v>0 else
                              'negative' if signed and v is not None and v<0 else 'neutral')
            frame.setProperty('counterMetric',key in ('positions','archive','receipts'))
            frame.style().unpolish(frame);frame.style().polish(frame)
            value.setProperty('compactAmount',key in ('growth_cost','growth_value'));value.style().unpolish(value);value.style().polish(value)
            value.setToolTip(item['note']);caption.setToolTip(item['note'])
            if key=='positions':caption.setText('Активные инструменты')
            if key=='trade':caption.setText('Результат операций')
        scope=('Счёт: '+self.account.currentText() if self.account.currentData() is not None else 'Все счета')
        context=scope+' · за всю историю · цены сохранённые · до налога'
        if family:
            context=scope+' · стоимость: текущие позиции · результаты и выплаты: вся история · до налога'
            if any(not summary[key]['complete'] for key in keys):context+=' · * — неполные данные'
        self.shelf_context.setText(context)
        self.metric_shelf.setFixedHeight(184) if family else self.metric_shelf.setMaximumHeight(16777215)
        self._compact_scope_shelf(summary,account_mode,family)
        QTimer.singleShot(0,self._fit_shelf_values)
        self.shelf_context.setToolTip('Выплаты и результаты за всю историю; стоимость и изменение — по текущему остатку. * — известная часть данных; подробности при наведении.')

    def _compact_scope_shelf(self,summary,account_mode,family):
        self.more_metrics.setVisible(family)
        if not hasattr(self,'shelf_secondary'):
            self.shelf_secondary=[]
            for group,pair in self.shelf_groups:
                label=QLabel();label.setObjectName('ShelfCaption');label.setWordWrap(True);label.setMinimumWidth(0);pair.addWidget(label);self.shelf_secondary.append(label)
        for label in self.shelf_secondary:label.hide()
        if not family:
            for frame,*_ in self.metric_boxes:frame.setMinimumHeight(0)
            return
        self.counter.hide()
        visible=['value','delta','paid','total']
        titles={'value':'Стоимость активов','delta':'Изменение цены','paid':'Полученные выплаты','total':'Результат за всю историю'}
        secondary=['Покупка остатка: '+self.cards['cost'].text(),self.cards['percent'].text()+' к цене покупки','Купоны и дивиденды · до налога','До налога · состав в отчётах']
        for index,(group,pair) in enumerate(self.shelf_groups):
            group.setVisible(index<4);group.setProperty('lastPair',index==3);self.metrics_grid.setColumnStretch(index,1 if index<4 else 0);group.style().unpolish(group);group.style().polish(group)
        for frame,box,caption,value in self.metric_boxes:
            key=frame.property('metric_key');frame.setVisible(key in visible)
            if key not in visible:continue
            i=visible.index(key);frame.setMinimumHeight(72);self.shelf_groups[i][1].insertWidget(0,frame);caption.setText(titles[key])
        for i,text in enumerate(secondary):self.shelf_secondary[i].setText(text);self.shelf_secondary[i].show()
        self.shelf_context.setText(('Внесено − выведено: '+self.cards['net'].text()+' · ' if account_mode else '')+'Без свободных денег'+(' · * — неполные данные' if any(not item['complete'] for item in summary.values()) else ''))

    def _fit_shelf_values(self):
        from ui.horizon import is_family
        from PyQt6.QtGui import QFontMetrics
        if not hasattr(self,'metric_boxes') or not is_family(self._theme):return
        from ui.metric_shelf import shelf_height
        height=shelf_height(self.width())
        if self.metric_shelf.height()!=height:self.metric_shelf.setFixedHeight(height)
        if hasattr(self,'cash_shelf'):self.cash_shelf.setFixedHeight(height)
        for frame,box,caption,value in self.metric_boxes:
            if not frame.isVisible():continue
            caption.setFixedHeight(34);value.setFixedHeight(32);value.setWordWrap(False)
            font=value.font();size=27 if frame.property('metric_key')=='total' else 23
            while size>13:
                font.setPixelSize(size)
                if QFontMetrics(font).horizontalAdvance(value.text())<=max(1,value.width()-2):break
                size-=1
            value.setStyleSheet('font-size:'+str(size)+'px;')
            value.ensurePolished()
            value.setFixedHeight(max(32,value.fontMetrics().height()+2))

    def _apply_subject_icons(self):
        from ui.horizon import is_family
        from ui.horizon_icons import subject_icon,account_subject
        active=is_family(self._theme)
        self.screen_emblem.setVisible(active)
        if active:self.screen_emblem.setPixmap(subject_icon('accounts' if hasattr(self,'cash_flows') else 'portfolio',self._theme).pixmap(32,32))
        self.tabs.setIconSize(QSize(22,22))
        for index in range(self.tabs.count()):
            key=self.tabs.tabData(index)
            self.tabs.setTabIcon(index,subject_icon('portfolio' if key=='all' else key,self._theme) if active else QIcon())
        if hasattr(self,'account_tabs'):
            self.account_tabs.setIconSize(QSize(22,22));names={a['id']:a['name'] for a in self.model.accounts}
            for index in range(self.account_tabs.count()):
                key=self.account_tabs.tabData(index);kind=account_subject(names.get(key,''))
                self.account_tabs.setTabIcon(index,subject_icon(kind,self._theme) if active else QIcon())
        self.tree.setIconSize(QSize(24,24));iterator=QTreeWidgetItemIterator(self.tree)
        while iterator.value():
            item=iterator.value();row=item.data(0,ROLE)
            if active and row and item.text(1):
                from ui.company_branding import circular_icon,initials
                provider=getattr(self,'logo_provider',None)
                icon=provider.icon(row,self._theme) if provider else circular_icon(None,initials(row['name']),self._theme)
                item.setIcon(1,icon)
            else:item.setIcon(1,QIcon())
            if row and item.text(1):item.setToolTip(1,item.text(1))
            iterator+=1
