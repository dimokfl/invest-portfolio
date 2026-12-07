"""Keep column proportions; use horizontal scrolling below readable widths."""
from math import ceil,floor
from PyQt6.QtCore import QObject,QEvent,QPointF,QRect,QTimer,Qt
from PyQt6.QtWidgets import (QApplication, QHeaderView, QSplitter, QStyle, QStyleOptionHeader,
                             QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QToolTip, QTreeWidget, QTreeWidgetItem)
from PyQt6.QtGui import QFontMetrics,QPainter,QPalette,QPolygonF


class WrappedReportNames(QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if self.parent().property('positionRegister') or self.parent().uniformRowHeights():
            return size
        prepared = QStyleOptionViewItem(option)
        self.initStyleOption(prepared, index)
        margin = 36 if prepared.features & QStyleOptionViewItem.ViewItemFeature.HasDecoration else 18
        width = max(20, self.parent().columnWidth(index.column()) - margin)
        height = prepared.fontMetrics.boundingRect(
            QRect(0, 0, width, 10000), Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere,
            prepared.text).height()
        size.setHeight(max(size.height(), height + 12))
        return size


class ReportHeader(QHeaderView):
    def __init__(self, parent):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.sort_color = None

    def paintSection(self, painter, rect, logical_index):
        if not self.isSortIndicatorShown() or logical_index != self.sortIndicatorSection():
            super().paintSection(painter, rect, logical_index)
            return
        option = QStyleOptionHeader()
        self.initStyleOption(option)
        self.initStyleOptionForIndex(option, logical_index)
        option.rect = rect
        option.sortIndicator = QStyleOptionHeader.SortIndicator.None_
        self.style().drawControl(QStyle.ControlElement.CE_Header, option, painter, self)
        x, y = rect.right() - 11, rect.center().y()
        direction = 1 if self.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder else -1
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.sort_color or option.palette.color(QPalette.ColorRole.WindowText))
        painter.drawPolygon(QPolygonF([QPointF(x - 4, y + 2*direction), QPointF(x, y - 3*direction),
                                      QPointF(x + 4, y + 2*direction)]))
        painter.restore()


class ReportTableItem(QTreeWidgetItem):
    SORT_VALUES = Qt.ItemDataRole.UserRole + 1

    def __lt__(self, other):
        table = self.treeWidget()
        column = table.sortColumn()
        own_values = self.data(0, self.SORT_VALUES) or {}
        other_values = other.data(0, self.SORT_VALUES) or {}
        if column not in own_values or column not in other_values:
            return self.text(column).casefold() < other.text(column).casefold()
        left, right = own_values[column], other_values[column]
        if left is None or right is None:
            ascending = table.header().sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
            return left is not None if ascending else right is not None
        return left < right


def center_report_table(table):
    table.header().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
    for column in range(table.columnCount()):
        table.headerItem().setTextAlignment(column, Qt.AlignmentFlag.AlignCenter)


def center_report_row(item):
    for column in range(item.columnCount()):
        item.setTextAlignment(column, Qt.AlignmentFlag.AlignCenter)


def proportional_widths(available,weights,minimums):
    if len(weights)!=len(minimums) or not weights or any(w<=0 for w in weights):
        raise ValueError('Positive matching column weights required')
    canvas=max(int(available),sum(ceil(m) for m in minimums))
    remaining=set(range(len(weights)));exact=[0.0]*len(weights);budget=canvas
    while remaining:
        total=sum(weights[i] for i in remaining)
        proposed={i:budget*weights[i]/total for i in remaining}
        pinned={i for i in remaining if proposed[i]<minimums[i]}
        if not pinned:
            for i in remaining:exact[i]=proposed[i]
            break
        for i in pinned:exact[i]=minimums[i];budget-=minimums[i]
        remaining-=pinned
    sizes=[floor(v) for v in exact]
    for i in sorted(range(len(sizes)),key=lambda i:exact[i]-sizes[i],reverse=True)[:canvas-sum(sizes)]:sizes[i]+=1
    return sizes


def compact_widths(available, preferred, minimums, stretch_index):
    """Keep numeric fields stable; the security name receives spare width."""
    if len(preferred)!=len(minimums) or not preferred or not 0<=stretch_index<len(preferred):
        raise ValueError('Matching columns and valid stretch index required')
    if any(w<=0 for w in preferred) or any(m<0 for m in minimums):
        raise ValueError('Positive preferred widths and non-negative minimums required')
    widths=[max(ceil(p),ceil(m)) for p,m in zip(preferred,minimums)]
    if available<sum(widths):return proportional_widths(available,preferred,minimums)
    widths[stretch_index]+=int(available)-sum(widths)
    return widths


class ProportionalColumns(QObject):
    def __init__(self,table):
        super().__init__(table);self.table=table;self.weights={};self._busy=False
        table.viewport().installEventFilter(self)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.apply)

    def configure(self,weights):
        self.weights=dict(weights);self.apply();self.timer.start(0)

    def eventFilter(self,obj,event):
        if event.type() in (QEvent.Type.Resize,QEvent.Type.Show,QEvent.Type.FontChange):self.timer.start(0)
        return False

    def apply(self):
        if self._busy or not self.weights or self.table.property('fitCompanionTable'):return
        self._busy=True
        try:
            table=self.table;header=table.header();header.setStretchLastSection(False)
            indices=[i for i in range(table.columnCount()) if not table.isColumnHidden(i)]
            weights=[self.weights.get(i,100) for i in indices]
            fm=header.fontMetrics()
            minimums=[max(34,max(fm.horizontalAdvance(s) for s in table.headerItem().text(i).split('\n'))+12) for i in indices]
            for j,i in enumerate(indices):
                label=table.headerItem().text(i).replace('\n',' ')
                if label in ('Бумага','Фонд','Опцион','Фьючерс'):
                    minimums[j]=max(minimums[j],165 if table.property('companionRegister') else 245 if table.property('compactPortfolioColumns') else 210)
                if label=='Счёт':minimums[j]=max(minimums[j],fm.horizontalAdvance('Облигационный')+20,100)
                if label=='Актив':minimums[j]=max(minimums[j],fm.horizontalAdvance('Облигация')+20)
                if label in ('Доля, %','Дельта, %'):minimums[j]=max(minimums[j],table.fontMetrics().horizontalAdvance('-100,00')+16)
                if label in ('Средняя покупки','Текущая цена','Стоимость покупки','Дельта, ₽'):
                    minimums[j]=max(minimums[j],fm.horizontalAdvance('-123 456,78')+12)
            # Dates and signed monetary values must remain legible, even in a narrow pane.
            for j,i in enumerate(indices):
                if table.headerItem().text(i) in ('Дата','Сумма сделки','Сумма'):minimums[j]=max(minimums[j],fm.horizontalAdvance('-123 456,78')+12)
            readable=table.property('readableColumnMinimums') or {}
            for j,i in enumerate(indices):minimums[j]=max(minimums[j],readable.get(i,0))
            if table.property('compactPortfolioColumns'):
                # Fit actual displayed coupons/rates/prices at the value font,
                # not only shorter column captions at the smaller header font.
                value_metrics=table.fontMetrics()
                for j,i in enumerate(indices):
                    if table.headerItem().text(i) in ('№','Бумага','Фонд','Опцион','Фьючерс'):continue
                    content=max((max(value_metrics.horizontalAdvance(table.topLevelItem(r).text(i)),
                                     QFontMetrics(table.topLevelItem(r).font(i)).horizontalAdvance(table.topLevelItem(r).text(i)))
                                 for r in range(min(table.topLevelItemCount(),2000))),default=0)
                    option=QStyleOptionViewItem();option.initFrom(table)
                    delegate=table.itemDelegateForColumn(i) or table.itemDelegate()
                    styled=max((delegate.sizeHint(option,table.indexFromItem(table.topLevelItem(r),i)).width()
                                for r in range(min(table.topLevelItemCount(),2000))),default=0)
                    minimums[j]=max(minimums[j],content+18,styled+4)
            gutter=next((j for j,i in enumerate(indices) if table.headerItem().text(i)=='№'),None)
            fixed = max(36, table.fontMetrics().horizontalAdvance(str(max(10, table.topLevelItemCount()))) + 12) if gutter is not None else 0
            flexible=[j for j in range(len(indices)) if j!=gutter]
            available=max(0,table.viewport().width()-fixed-8)
            preferred=[max(minimums[j],weights[j]) for j in flexible]
            name=next((j for j,i in enumerate(indices) if table.headerItem().text(i) in ('Бумага','Фонд','Опцион','Фьючерс')),None)
            if table.property('compactPortfolioColumns') and name in flexible:
                sizes=compact_widths(available,preferred,[minimums[j] for j in flexible],flexible.index(name))
            elif table.property('packedColumns') and not table.property('fillColumns'):
                sizes=preferred[:]
            elif available>=sum(preferred):
                sizes=proportional_widths(available,[weights[j] for j in flexible],[minimums[j] for j in flexible])
            else:sizes=proportional_widths(available,[weights[j] for j in flexible],[minimums[j] for j in flexible])
            calculated={indices[j]:size for j,size in zip(flexible,sizes)}
            if gutter is not None:calculated[indices[gutter]]=fixed
            for i,width in calculated.items():
                header.setSectionResizeMode(i,QHeaderView.ResizeMode.Fixed);table.setColumnWidth(i,width)
        finally:self._busy=False


class CompanionTableWidths(QObject):
    """Fit data tables to the Companion viewport, including tables in owned dialogs."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.Show or not isinstance(obj, (QTreeWidget, QTableWidget)):
            return False
        if obj.property('fitCompanionTable') or obj.property('reportNavigator') or obj.property('useOwnColumnWidths'):
            return False
        owner = obj.parent()
        while owner is not None and owner is not self.window:
            owner = owner.parent()
        if owner is self.window:
            obj.setProperty('fitCompanionTable', True)
            obj.companion_columns = FittedColumns(obj)
        return False


class FittedColumns(QObject):
    def __init__(self, table):
        super().__init__(table)
        self.table = table
        self._fitting = False
        self.header = table.header() if isinstance(table, QTreeWidget) else table.horizontalHeader()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.fit)
        table.viewport().installEventFilter(self)
        self.header.sectionResized.connect(self.schedule)
        self.header.sectionCountChanged.connect(self.schedule)
        model = table.model()
        model.headerDataChanged.connect(self.schedule)
        model.columnsRemoved.connect(self.schedule)
        model.columnsInserted.connect(self.schedule)
        if table.property('reportDataTable'):
            model.rowsRemoved.connect(self.schedule)
            model.rowsInserted.connect(self.schedule)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.header.setMinimumSectionSize(1)
        self.schedule()

    def schedule(self, *_):
        if not self._fitting:
            self._schedule_viewport_fit()

    def _schedule_viewport_fit(self):
        if not self.timer.isActive():
            self.timer.start(16)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.FontChange, QEvent.Type.Show):
            self._schedule_viewport_fit()
        elif event.type() == QEvent.Type.ToolTip:
            index = self.table.indexAt(event.pos())
            text = index.data()
            if text and not index.data(Qt.ItemDataRole.ToolTipRole):
                rect = self.table.visualRect(index)
                if self.table.fontMetrics().horizontalAdvance(str(text)) + 20 > rect.width():
                    QToolTip.showText(event.globalPos(), str(text), self.table, rect)
                    return True
        return False

    @staticmethod
    def _weight(label):
        if label == '№':
            return 5
        if any(key in label for key in ('Инструмент', 'Бумага', 'Наименование', 'Выплата ·', 'Дата файла', 'Категория')):
            return 32
        if any(key in label for key in ('Источник', 'Основание', 'Описание', 'Пояснение')):
            return 23
        if label.startswith(('Дата', 'Месяц', 'Действует')):
            return 12
        if label in ('Счёт', 'Статус', 'Сумма', 'Валюта'):
            return 15
        return 13

    def fit(self):
        if self._fitting or not self.table.isVisible():
            return
        self._fitting = True
        try:
            self._fit_visible()
        finally:
            self._fitting = False

    def _fit_visible(self):
        table, header = self.table, self.header
        columns = [i for i in range(header.count()) if not header.isSectionHidden(i)]
        detailed = table.property('detailedHoldingsRegister')
        dossier = table.property('companionDossierLedger')
        policy = Qt.ScrollBarPolicy.ScrollBarAsNeeded if detailed or dossier else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        if table.horizontalScrollBarPolicy() != policy:
            table.setHorizontalScrollBarPolicy(policy)
        if detailed or dossier:
            header.setStretchLastSection(False)
            header.setResizeContentsPrecision(-1)
            minimums = (table.property('readableColumnMinimums') or {}) if dossier else {}
            for column in columns:
                if header.sectionResizeMode(column) != QHeaderView.ResizeMode.Fixed:
                    header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
                table.resizeColumnToContents(column)
                if header.sectionSize(column) < minimums.get(column, 0):
                    header.resizeSection(column, minimums[column])
            if detailed and table.property('purchaseSortColumns'):
                order = [header.logicalIndex(index) for index in range(4)]
                name = order[1]
                remainder = table.viewport().width() - sum(header.sectionSize(index) for index in order if index != name)
                header.resizeSection(name, min(header.sectionSize(name), max(100, remainder)))
            return
        available = table.viewport().width()
        if not columns or available < len(columns):
            return
        if header.minimumSectionSize() != 1:
            header.setMinimumSectionSize(1)
        labels = [str(table.model().headerData(i, Qt.Orientation.Horizontal) or '').replace('\n', ' ') for i in columns]
        weights = [self._weight(label) for label in labels]
        metrics = table.fontMetrics()
        minimums = [min(110, max(28, header.fontMetrics().horizontalAdvance(label) + 17)) for label in labels]
        rules = {'Название': (25, 'Бумага'), 'Тикер': (18, 'RU000A10BQV8'), 'Счёт': (15, 'Облигационный'),
                 'Сумма': (12, '9 999 999,99 ₽'), 'Δ': (20, '−999 999,99 ₽ / −99,99 %'),
                 'Кол-во': (6, 'Кол-во'), 'Доля': (6, '100,00 %')}
        register = table.property('positionRegister') and all(label in rules for label in labels)
        if register:
            weights = [rules[label][0] for label in labels]
            minimums = [metrics.horizontalAdvance(rules[label][1]) + 14 for label in labels]
        for i, label in enumerate(labels if not register else ()):
            if label == '№':
                minimums[i] = 32
            elif label.startswith('Дата') or label == 'Срок':
                minimums[i] = max(minimums[i], metrics.horizontalAdvance('00.00.0000') + 18)
            elif label == 'Счёт':
                minimums[i] = max(minimums[i], metrics.horizontalAdvance('Облигационный') + 22)
            elif label in ('С покупки', 'Δ'):
                weights[i] = 24
                minimums[i] = max(minimums[i], metrics.horizontalAdvance('−999 999,99 ₽') + 12)
            elif label == 'Покупка' or any(word in label for word in ('Сумма', 'Стоимость', 'Вывод', 'Пополнен', 'Остаток')):
                example = '999 999,99 ₽' if table.property('structureTable') else '−9 999 999,99 ₽ *'
                minimums[i] = max(minimums[i], metrics.horizontalAdvance(example) + 12)
                if table.property('reportDataTable') and isinstance(table, QTreeWidget):
                    # The report groups can show amounts with an explicit exposure or premium label.
                    minimums[i] = max(minimums[i], max(
                        (metrics.horizontalAdvance(table.topLevelItem(row).text(columns[i])) + 24
                         for row in range(table.topLevelItemCount())), default=0))
        requested = sum(minimums)
        if requested > available:
            minimums = [max(1, floor(value * available / requested)) for value in minimums]
        if sum(minimums) > available:
            minimums = [1] * len(columns)
        sizes = proportional_widths(available, weights, minimums)
        if header.stretchLastSection():
            header.setStretchLastSection(False)
        changed = False
        for i, width in zip(columns, sizes):
            if header.sectionResizeMode(i) != QHeaderView.ResizeMode.Fixed:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
            if header.sectionSize(i) != width:
                header.resizeSection(i, width)
                changed = True
        if changed and table.property('reportDataTable'):
            table.scheduleDelayedItemsLayout()


class PortfolioSplitter(QSplitter):
    """A chosen percentage survives window resizes; dragging changes that percentage."""
    def __init__(self,orientation):
        super().__init__(orientation);self.ratio=.80;self._applying=False
        self.splitterMoved.connect(self._moved)

    def _moved(self,*_):
        sizes=self.sizes()
        if not self._applying and sum(sizes):self.ratio=sizes[0]/sum(sizes)

    def apply_ratio(self):
        if self.count()!=2:return
        self._applying=True
        try:
            width=max(1,self.width()-self.handleWidth())
            right=430 if self.widget(1).isVisible() else 0
            self.handle(1).setEnabled(False)
            self.setSizes([max(1,width-right),right])
        finally:self._applying=False

    def resizeEvent(self,event):
        super().resizeEvent(event);self.apply_ratio()
