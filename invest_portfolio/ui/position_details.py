"""Selected-security ledger, payments and source metadata; no writes/net-tax model."""
from decimal import Decimal
from datetime import date,datetime
from collections import defaultdict
from PyQt6.QtCore import Qt,QSize,QTimer
from PyQt6.QtGui import QColor,QFontMetrics
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QFrame,QScrollArea,QLabel,QTabWidget,QTreeWidget,QTreeWidgetItem,QHeaderView,QPlainTextEdit,QSizePolicy
from features.portfolio.read_model import number,aggregate
from features.portfolio.dossier import full_type,position_metrics
from features.portfolio.compact import lifetime_result,operation_metrics
from features.portfolio.derivatives import closed_derivative_result
from ui.monitoring_theme import PALETTES
from ui.responsive_tables import ProportionalColumns
from ui.account_labels import account_label
from ui.inspector_header import AccountHeaderDelegate

NUMERIC_ROLE=Qt.ItemDataRole.UserRole+1


def amount(value,digits=2):
    return '—' if value is None else f'{value:,.{digits}f}'.replace(',',' ').replace('.',',')


def upcoming_event(legs,key):
    days=[];unparsed=[]
    for leg in legs:
        raw=leg['raw'].get(key)
        if not raw:continue
        text=str(raw).strip();day=None
        for pattern in ('%Y-%m-%d','%d.%m.%Y'):
            try:day=datetime.strptime(text[:10],pattern).date();break
            except ValueError:pass
        if day is not None:
            if day>=date.today():days.append(day)
        else:unparsed.append(text)
    return min(days).strftime('%d.%m.%Y') if days else 'Дата не распознана' if unparsed else 'Нет'


class LedgerItem(QTreeWidgetItem):
    def __lt__(self,other):
        index=self.treeWidget().sortColumn();left=self.data(index,NUMERIC_ROLE);right=other.data(index,NUMERIC_ROLE)
        if isinstance(left,Decimal) and isinstance(right,Decimal):return left<right
        return self.text(index)<other.text(index)


class SummaryLabel(QLabel):
    """Keep wrapped summary text tall enough inside a resizable scroll pane."""
    def resizeEvent(self, event):
        super().resizeEvent(event)
        natural = self.heightForWidth(max(1, self.width()))
        if natural > 0 and self.minimumHeight() != natural:
            self.setMinimumHeight(natural)


class PositionDetails(QWidget):
    def __init__(self,accounts,parent=None):
        super().__init__(parent);self._compact=False;self._theme='dark';self._font_points=13;self._last_row=None;self._collapsed_accounts=set();self._detached_rows={};self._changing_account=False;self.setObjectName('PositionDetails');self.account_names={a['id']:a['name'] for a in accounts}
        layout=QVBoxLayout(self);self.main_layout=layout;layout.setContentsMargins(7,7,7,7);layout.setSpacing(0)
        self.title=QLabel('Выберите бумагу — здесь появятся сделки и выплаты');self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setObjectName('SecurityTitle');self.title.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop);self.title.setWordWrap(True)
        self.title_row=QWidget();self.title_row.setStyleSheet('background:transparent;');heading=QHBoxLayout(self.title_row);heading.setContentsMargins(0,0,0,0);heading.setSpacing(8)
        self.subject_icon=QLabel();self.subject_icon.setObjectName('SubjectEmblem');self.subject_icon.setFixedSize(30,30);self.subject_icon.hide()
        heading.addWidget(self.subject_icon,0,Qt.AlignmentFlag.AlignTop)
        self.identity_box=QWidget();self.identity_box.setStyleSheet('background:transparent;');identity_layout=QVBoxLayout(self.identity_box);identity_layout.setContentsMargins(0,0,0,0);identity_layout.setSpacing(4)
        self.identity_subtitle=QLabel();self.identity_subtitle.setObjectName('IdentitySubtitle');self.identity_subtitle.setWordWrap(True);self.identity_subtitle.hide()
        identity_layout.addWidget(self.title);identity_layout.addWidget(self.identity_subtitle);heading.addWidget(self.identity_box,1);layout.addWidget(self.title_row)
        self.summary=QWidget();self.summary.setObjectName('PositionSummary');self.summary_grid=QGridLayout(self.summary)
        self._summary_count=0
        self.summary_grid.setContentsMargins(4,2,4,2);self.summary_grid.setHorizontalSpacing(12);self.summary_grid.setVerticalSpacing(1)
        self.summary_grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.summary_grid.setColumnStretch(1,1)
        self.summary_area=QScrollArea();self.summary_area.setWidgetResizable(True);self.summary_area.setFrameShape(QFrame.Shape.NoFrame)
        self.summary_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.summary_area.setWidget(self.summary);layout.addWidget(self.summary_area)
        self.summary_area.setMinimumHeight(0)
        layout.addSpacing(10)
        self.tabs=QTabWidget();self.tabs.setDocumentMode(True);self.tabs.tabBar().setDrawBase(False);layout.addWidget(self.tabs,1)
        self.trades=self._table(['№','Дата','Операция','Количество','Цена','Сумма сделки','НКД','Комиссия','Источник суммы'])
        self.trades.setItemDelegate(AccountHeaderDelegate(self));self.trades.setUniformRowHeights(False);self.trades.setExpandsOnDoubleClick(False);self.trades.setWordWrap(False)
        self.trades.itemClicked.connect(self._toggle_account_block)
        self.trades.itemCollapsed.connect(lambda item:self._account_tree_state(item,False))
        self.trades.itemExpanded.connect(lambda item:self._account_tree_state(item,True))
        self.payments=self._table(['№','Дата','Выплата','Счёт в источнике','Сумма'])
        self.trades.setObjectName('TradesLedger');self.payments.setObjectName('PaymentsLedger')
        self.info=QPlainTextEdit();self.info.setReadOnly(True)
        self.tabs.addTab(self.trades,'Сделки');self.tabs.addTab(self.payments,'Купоны и дивиденды');self.tabs.addTab(self.info,'Сведения')
        self.note=QLabel('Вся история бумаги на выбранных счетах. Суммы — из базы; расчётная сумма не включает НКД и комиссии.')
        self.note.setToolTip('Включены прошлые закрытия. Сохранённая сумма показана как в источнике; множитель производных не угадывается. Выплаты показаны до налога, прежний расчёт налога не считается подтверждённым фактом.')
        self.note.setObjectName('Muted');self.note.setWordWrap(True);layout.addWidget(self.note)

    def _table(self,headers):
        table=QTreeWidget();table.setColumnCount(len(headers));table.setHeaderLabels(headers)
        table.setAlternatingRowColors(True);table.setUniformRowHeights(True);table.setWordWrap(True);table.setTextElideMode(Qt.TextElideMode.ElideNone);table.setIndentation(0);table.setRootIsDecorated(False)
        table.header().setStretchLastSection(False);table.setProperty('fillColumns',True);table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        for i in range(len(headers)):table.setColumnWidth(i,125 if i!=4 else 150)
        numeric={0,3,4,5,6,7} if len(headers)==9 else {0,4}
        for index in range(len(headers)):
            table.headerItem().setTextAlignment(index,Qt.AlignmentFlag.AlignHCenter|Qt.AlignmentFlag.AlignVCenter)
        table.header().setSectionsMovable(False)
        table.proportional_columns=ProportionalColumns(table)
        return table

    def set_compact(self,compact):
        self._compact=compact;self.setProperty('compactLedger',compact)
        inline = bool(self.property('companionInline'))
        self.tabs.tabBar().style().unpolish(self.tabs.tabBar());self.tabs.tabBar().style().polish(self.tabs.tabBar())
        self.tabs.setTabVisible(2,not compact)
        # Preserve every stored value; the narrow pane exposes the key columns.
        for index in range(self.trades.columnCount()):
            self.trades.setColumnHidden(index, index not in (1, 2, 5) if inline else compact and index not in (0, 1, 2, 5))
        for index in range(self.payments.columnCount()):
            self.payments.setColumnHidden(index, index not in (1, 4) if inline else compact and index in (2, 3))
        self.trades.headerItem().setText(5, 'Сумма' if inline else 'Сумма сделки')
        for index in range(self.trades.topLevelItemCount()):
            item = self.trades.topLevelItem(index)
            if isinstance(item.data(0, NUMERIC_ROLE + 1), dict):
                item.setFirstColumnSpanned(not inline)
        for table in (self.trades,self.payments):
            table.setMinimumWidth(0);table.setTextElideMode(Qt.TextElideMode.ElideRight)
            for index in range(table.columnCount()):
                table.header().setSectionResizeMode(index,QHeaderView.ResizeMode.Interactive)
                width=({0:30,1:100,2:95,5:118}.get(index,110) if table is self.trades else {0:32,1:105,2:90,4:145}.get(index,120)) if compact and self._theme not in ('dark','light') else ({0:28,1:88,2:82,5:98}.get(index,100) if table is self.trades else {0:32,1:95,2:78,4:130}.get(index,110)) if compact else (42 if index==0 else 150 if index==(5 if table is self.trades else 4) else 125)
                table.setColumnWidth(index,width)
            weights=({0:32,1:110,2:100,5:125} if table is self.trades else {0:32,1:110,4:145}) if compact else {i:(40 if i==0 else 125) for i in range(table.columnCount())}
            table.proportional_columns.configure(weights)
        self._center_ledger_cells()
        self._apply_ledger_fonts()
        self.note.setText('Результат до налога · по сохранённым данным.' if compact else
            'Вся история бумаги на выбранных счетах. Суммы — из базы; расчётная сумма не включает НКД и комиссии.')

    def clear(self):
        self.title.setText('Выберите бумагу — здесь появятся сделки и выплаты')
        self._last_row=None;self.subject_icon.clear();self.subject_icon.hide();self.identity_subtitle.clear();self.identity_subtitle.hide();self._clear_summary()
        self._detached_rows.clear();self.trades.clear();self.payments.clear();self.info.clear()
        self.tabs.setTabText(0,'Сделки');self.tabs.setTabText(1,'Купоны и дивиденды')

    def _clear_summary(self):
        self._summary_count=0
        while self.summary_grid.count():
            widget=self.summary_grid.takeAt(0).widget()
            if widget is not None:widget.hide();widget.deleteLater()

    def _summary_heading(self,text):
        heading=QLabel(text);heading.setObjectName('DossierSection')
        heading.setStyleSheet('color: '+PALETTES[self._theme]['accent']+';font-weight:650;padding-top:7px;')
        if self._theme=='dossier':
            row=(self._summary_count+3)//4
            self.summary_grid.addWidget(heading,row,0,1,4);self._summary_count=(row+1)*4
        else:
            self.summary_grid.addWidget(heading,self._summary_count,0,1,2);self._summary_count+=1

    def _summary_line(self,label,text,tone=None,tip=''):
        index=self._summary_count;self._summary_count+=1
        from ui.horizon import is_family
        compact_label='Итог до налога' if self._compact and is_family(self._theme) and label=='Итоговый результат до налога' else label
        caption=SummaryLabel(compact_label);caption.setToolTip(label);caption.setObjectName('SummaryCaption' if is_family(self._theme) else 'Muted');caption.setWordWrap(True);caption.setMinimumWidth(0);caption.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        value=SummaryLabel(str(text));value.setObjectName('SummaryValue');value.setTextFormat(Qt.TextFormat.PlainText);value.setWordWrap(True)
        value.setMinimumWidth(0);value.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        value.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        if tone:value.setStyleSheet('color: '+PALETTES[self._theme][tone]+';font-weight:600;')
        if self.property('companionDossier'):
            value.ensurePolished()
            value.setMinimumWidth(max((value.fontMetrics().horizontalAdvance(word) for word in str(text).split()), default=0) + 6)
        if tip:caption.setToolTip(tip);value.setToolTip(tip)
        tiled=not self._compact and (self._theme=='dossier' or (self._theme=='contour' and label in ('Результат торговли','Полученные выплаты','Общий результат')))
        if tiled:
            tile=QFrame();tile.setObjectName('ResultTile');box=QVBoxLayout(tile);box.setContentsMargins(12,8,12,10);box.setSpacing(4)
            caption.setObjectName('ResultCaption');value.setObjectName('ResultValue')
            if label not in ('Результат торговли','Полученные выплаты','Общий результат','Средняя цена покупки, ₽','Последняя цена, ₽','Сумма покупки остатка, ₽','Стоимость сейчас без НКД, ₽','Изменение, %','Изменение, ₽'):value.setStyleSheet('')
            value.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
            box.addWidget(caption);box.addWidget(value)
            if tip:tile.setToolTip(tip)
            if self._theme=='dossier':self.summary_grid.addWidget(tile,index//4,index%4)
            else:self.summary_grid.addWidget(tile,index,0,1,2)
        else:self.summary_grid.addWidget(caption,index,0);self.summary_grid.addWidget(value,index,1)

    def _show_summary(self,row,payments):
        self._clear_summary();legs=row.get('detail_legs',row['legs'])
        def field(key):
            values={str(leg['raw'][key]) for leg in legs if leg['raw'].get(key) is not None and leg['raw'].get(key)!=''}
            return next(iter(values)) if len(values)==1 else 'Разные значения' if values else 'Нет данных'
        state=aggregate(legs)
        self._summary_line('Статус','Активна' if state['open'] else 'Закрыта' if state['history'] else 'Нет операций', 'accent' if state['open'] else 'muted')
        if row['kind']=='bond':
            for label,key in [('Номер выпуска','registration_number'),('Дата выпуска','issue_date'),('Дата погашения','maturity_date'),('Валюта','currency_type')]:
                self._summary_line(label,field(key))
            self._summary_line('Тип купона',full_type('coupon_type',field('coupon_type')))
            self._summary_line('Тип облигации',full_type('bond_type',field('bond_type')))
            currency=field('currency_type');nominal=number(field('nominal_rub' if currency=='RUB' else 'nominal_currency'))
            self._summary_line('Номинал',amount(nominal)+' '+currency if nominal is not None and nominal>0 else 'Нет данных')
            self._summary_line('Частота выплат',field('coupon_frequency')+' в год' if field('coupon_frequency')!='Нет данных' else 'Нет данных')
            for label,key,flag in [('Амортизация','amortization_date','amortization'),('Оферта','offer_date','offer')]:
                future=upcoming_event(legs,key)
                self._summary_line(label,'Нет данных' if future=='Нет' and any(leg['raw'].get(flag) is None for leg in legs) else 'Дата не указана' if future=='Нет' and any(leg['raw'].get(flag) for leg in legs) else future)
        if row['kind']=='bond':
            coupons=[number(p.get('amount')) for p in payments if str(p.get('payment_type') or '').casefold() in ('купон','купоны','coupon')]
            income=sum(coupons,Decimal(0)) if all(v is not None for v in coupons) and not self._payment_scope_incomplete and not row.get('receipt_problem') else None
            self._summary_line('Купонный доход',amount(income)+' ₽' if income is not None else 'Нужна сверка','positive',tip='Полученные купоны за всю сохранённую историю на выбранных счетах, до налога.')
        if state['open']:
            self._summary_line('Итоговый результат до налога','В процессе','accent')
        else:
            result=lifetime_result(row,payments)
            value=result['before_tax'] if not self._payment_scope_incomplete and state['history'] else None
            text=amount(value)+(' ₽' if (row.get('result_unit') or row.get('unit'))=='RUB' else ' · валюта источника')+' · до налога' if value is not None else 'Нужна сверка'
            self._summary_line('Итоговый результат до налога',text,('positive' if value>=0 else 'negative') if value is not None else None,tip=result['reason'])


    def refresh_summary_geometry(self):
        if self.property('companionFullPage'):
            self.summary_area.setMinimumHeight(0);self.summary_area.setMaximumHeight(16777215);return
        # Natural line height, independent of how tall the right pane becomes.
        self.summary_grid.activate()
        width=max(1,self.summary_area.viewport().width())
        natural=self.summary_grid.totalHeightForWidth(width)
        if natural<0:natural=self.summary_grid.sizeHint().height()
        available=max(48,self.height()-self.title_row.sizeHint().height()-180)
        self.summary_area.setFixedHeight(max(1,min(natural+2*self.summary_area.frameWidth(),available)))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        QTimer.singleShot(0,self.refresh_summary_geometry)

    def _toggle_account_block(self,item,*_):
        status=item.data(0,NUMERIC_ROLE+1)
        if not isinstance(status,dict):return
        expanded=not item.isExpanded();self._set_account_expanded(item,expanded)
        if expanded:self._collapsed_accounts.discard(status['key'])
        else:self._collapsed_accounts.add(status['key'])
        self._style_account_block(item)

    def _account_rows(self,item):
        status=item.data(0,NUMERIC_ROLE+1)
        detached=self._detached_rows.get(status['key'],[]) if isinstance(status,dict) else []
        return [item.child(i) for i in range(item.childCount())]+detached

    def _account_tree_state(self,item,expanded):
        if self._changing_account:return
        status=item.data(0,NUMERIC_ROLE+1)
        if not isinstance(status,dict):return
        self._set_account_expanded(item,expanded)
        if expanded:self._collapsed_accounts.discard(status['key'])
        else:self._collapsed_accounts.add(status['key'])
        self._style_account_block(item)

    def _set_account_expanded(self,item,expanded):
        status=item.data(0,NUMERIC_ROLE+1)
        if not isinstance(status,dict):return
        key=status['key'];self._changing_account=True
        try:
            # Keep keyboard/UI Automation expansion available while rows are detached.
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            if expanded:
                rows=self._detached_rows.pop(key,[])
                if rows:item.addChildren(rows)
                item.setExpanded(True)
            else:
                # Invalidate cached model indices before the native collapse event.
                if item.childCount():self._detached_rows[key]=item.takeChildren()
                item.setExpanded(False)
        finally:self._changing_account=False

    def _style_account_block(self,item):
        status=item.data(0,NUMERIC_ROLE+1)
        if not isinstance(status,dict):return
        status['expanded']=item.isExpanded();item.setData(0,NUMERIC_ROLE+1,status)
        item.setText(0,('− ' if item.isExpanded() else '+ ')+status['caption'])
        colors=PALETTES[self._theme]
        for index in range(self.trades.columnCount()):
            from ui.horizon import TOKENS
            item.setBackground(index,QColor(TOKENS[self._theme]['trade_group'] if self._theme in TOKENS else colors['header']))
            item.setForeground(index,QColor(colors['muted' if status['closed'] else 'accent']))
        font=item.font(0);font.setBold(False);item.setFont(0,font)

    def set_theme(self,theme):
        self._theme=theme if theme in PALETTES else 'dark'
        from ui.horizon import is_horizon,is_family
        self.main_layout.setContentsMargins(10,10,10,8) if is_family(self._theme) else self.main_layout.setContentsMargins(7,7,7,7)
        self.identity_box.layout().setSpacing(2 if is_family(self._theme) else 4)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,is_horizon(self._theme))
        for i in range(self.trades.topLevelItemCount()):
            group=self.trades.topLevelItem(i);self._style_account_block(group)
            for item in self._account_rows(group):
                side=item.text(2)
                item.setForeground(2,QColor(PALETTES[self._theme]['positive' if side=='Покупка' else 'negative' if side=='Продажа' else 'accent' if side=='Погашение' else 'muted']))
        for index in range(self.payments.topLevelItemCount()):
            item=self.payments.topLevelItem(index);value=number(item.data(4,NUMERIC_ROLE))
            item.setForeground(4,QColor(PALETTES[self._theme]['positive' if value is not None and value>=0 else 'negative' if value is not None else 'text']))
        self.summary_grid.setContentsMargins(4,2,4,2)
        for index in range(4):self.summary_grid.setColumnStretch(index,1 if index<2 else 0)
        self.set_compact(self._compact)
        if self._last_row:self._show_summary(*self._last_row)
        self._apply_subject_icon(self._last_row[0] if self._last_row else None)
        QTimer.singleShot(0,self.refresh_summary_geometry)

    def _apply_ledger_fonts(self):
        from ui.horizon import is_horizon,is_family,set_text_font
        inline = bool(self.property('companionInline'))
        points=self._font_points;pixels=14 if inline else getattr(self,'_font_px',17)
        row_height = 34 if inline else 36 if is_family(self._theme) and self._compact else 40 if is_horizon(self._theme) else 0
        for table in (self.trades,self.payments):
            if not hasattr(table,'_original_header_bounds'):table._original_header_bounds=(table.header().minimumHeight(),table.header().maximumHeight())
            if is_horizon(self._theme):table.header().setFixedHeight(36 if inline else 42 if is_family(self._theme) and self._compact else 54)
            else:
                minimum,maximum=table._original_header_bounds;table.header().setMinimumHeight(minimum);table.header().setMaximumHeight(maximum)
        for index in range(self.trades.topLevelItemCount()):
            group=self.trades.topLevelItem(index)
            if isinstance(group.data(0,NUMERIC_ROLE+1),dict):
                font=group.font(0);set_text_font(font,self._theme,points,pixels)
                if inline:font.setPixelSize(pixels)
                group.setFont(0,font)
                group.setSizeHint(0,QSize(0,max(36,QFontMetrics(font).height()+12)))
                for item in self._account_rows(group):
                    for column in range(self.trades.columnCount()):
                        font=item.font(column);set_text_font(font,self._theme,points,pixels)
                        if inline:font.setPixelSize(pixels)
                        item.setFont(column,font)
                    item.setSizeHint(0,QSize(0,row_height))
        for index in range(self.payments.topLevelItemCount()):
            item=self.payments.topLevelItem(index)
            for column in range(self.payments.columnCount()):
                font=item.font(column);set_text_font(font,self._theme,points,pixels)
                if inline:font.setPixelSize(pixels)
                item.setFont(column,font)
            item.setSizeHint(0,QSize(0,row_height))

    def setPlainText(self,text):self.info.setPlainText(text)

    def show_position(self,row):
        self._detached_rows.clear();self.trades.clear();self.payments.clear()
        legs=row.get('detail_legs',row['legs'])
        scoped_ids={asset['id'] for asset in row['raw_records']};account_scope=row.get('account_scope')
        restricted=account_scope is not None or row.get('account_restricted',False)
        self.title.setText(str(row['name'])+' · '+str(row['ticker'])+'\n'+', '.join(sorted({account_label(leg['account_name']) for leg in legs})))
        self._apply_subject_icon(row)
        grouped=defaultdict(list);account_legs=defaultdict(list);seen=set()
        for leg in legs:
            account_legs[(leg['account_id'],leg['account_name'])].append(leg)
            for op in leg['operations']:
                key=(leg['raw']['id'],op['id'])
                if key in seen:continue
                seen.add(key);grouped[(leg['account_id'],leg['account_name'])].append(op)
        for block_index,((account_id,name),operations) in enumerate(sorted(grouped.items(),key=lambda value:value[0][1])):
            position=aggregate(account_legs[(account_id,name)])
            status='Встречные позиции' if position['mixed'] else 'Открыта' if position['open'] else 'Закрыта'
            qty=position['qty'];qty_text=amount(qty,0 if qty==qty.to_integral_value() else 4)
            if block_index:
                gap=QTreeWidgetItem(self.trades,['']);gap.setFirstColumnSpanned(True)
                gap.setFlags(Qt.ItemFlag.NoItemFlags);gap.setSizeHint(0,QSize(0,12))
            def result_of(part):
                if row['kind'] in ('option','future'):return closed_derivative_result(part)
                metrics=operation_metrics(part['operations'])
                return metrics['realized']+metrics['redemption_result'] if metrics['realized'] is not None and metrics['redemption_result'] is not None else None
            parts=[result_of(part) for part in account_legs[(account_id,name)] if part['history']]
            result=sum(parts,Decimal(0)) if parts and all(part is not None for part in parts) else None
            if row['kind'] in ('option','future') and any(number(op.get('total_amount')) is None for op in operations):result=None
            result_text=amount(result)
            if result is not None and result>0:result_text='+'+result_text
            caption=f'{account_label(name)} · Результат: {result_text} ₽'
            block_key=(row['kind'],tuple(sorted(str(record['id']) for record in row['raw_records'])),account_id)
            group=QTreeWidgetItem(self.trades,[caption])
            group.setFirstColumnSpanned(not self.property('companionInline'));group.setSizeHint(0,QSize(0,36))
            group.setText(1, account_label(name))
            group.setText(5, result_text + ' ₽' if result is not None else '—')
            group.setData(0,NUMERIC_ROLE+1,{'closed':not position['open'],'key':block_key,'caption':caption,'name':account_label(name),'quantity':qty_text+' шт.','result':result,'result_text':result_text})
            group.setToolTip(0,caption+'\n\nСостояние бумаги на этом счёте по всей сохранённой истории. Общая строка бумаги остаётся открытой, пока есть ненулевой остаток хотя бы на одном счёте.')
            self._style_account_block(group)
            for ordinal,op in enumerate(sorted(operations,key=lambda value:(str(value.get('operation_date') or ''),value['id'])),1):
                qty=number(op.get('quantity'));price=number(op.get('price'));stored=number(op.get('total_amount'))
                total=stored;source='Из базы' if stored is not None else 'Нет суммы в базе'
                if total is None and row['kind'] not in ('option','future') and qty is not None and price is not None:
                    total=abs(qty)*price;source='Цена × количество'
                side='Покупка' if qty is not None and qty>0 else 'Продажа' if qty is not None and qty<0 else 'Не определена'
                if op.get('execution')=='EX':side='Исполнение'
                if op.get('operation_kind')=='redemption':side='Погашение'
                date=str(op.get('operation_date') or '—')
                if self._compact and len(date)>=10 and date[4:5]=='-' and date[7:8]=='-':date=date[8:10]+'.'+date[5:7]+'.'+date[:4]
                values=[str(ordinal),date,side,amount(abs(qty) if qty is not None else None,4),
                        amount(price),amount(total),amount(number(op.get('nkd'))),amount(number(op.get('commission'))),source]
                item=LedgerItem(group,values)
                if op.get('operation_kind')=='redemption':
                    events=op.get('source_ref',{}).get('events',())
                    receipts='; '.join(str(event['day'])+': '+amount(number(event['amount']))+' ₽' for event in events)
                    explanation='Итоговое закрытие позиции на дату последнего поступления номинала. Фактические поступления: '+receipts+'. Возврат номинала не является купоном или продажей.'
                    for column in range(self.trades.columnCount()):item.setToolTip(column,explanation)

                item.setForeground(2,QColor(PALETTES[self._theme]['positive' if side=='Покупка' else 'negative' if side=='Продажа' else 'accent' if side=='Погашение' else 'muted']))
                font=item.font(2);font.setBold(True);item.setFont(2,font)
                for index,value in [(0,Decimal(ordinal)),(3,abs(qty) if qty is not None else None),(4,price),(5,total),(6,number(op.get('nkd'))),(7,number(op.get('commission')))]:
                    item.setData(index,NUMERIC_ROLE,value);item.setTextAlignment(index,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                item.setToolTip(1,' · '.join(f'{label}: {value}' for label,value in zip(['№','Дата','Операция','Количество','Цена','Сумма','НКД','Комиссия','Источник'],values)))
                item.setToolTip(5,('Брокерский отчёт: '+str(op['source_ref'])) if op.get('source_ref') else 'Сохранённая сумма без изменения состава' if stored is not None else 'Расчёт по цене и количеству; без НКД/комиссии' if total is not None else 'Для производных без суммы и множителя оценка не подставляется')
            self._set_account_expanded(group,block_key not in self._collapsed_accounts);self._style_account_block(group)
        shown_payments=0;visible_payments=[]
        aliases={'ОСН':'Основной','АКЦИИ':'Акционный','ИИС':'ИИС'}
        for payment in sorted(row.get('payments',[]),key=lambda value:(str(value.get('payment_date') or ''),str(value.get('id') or ''))):
            if payment.get('asset_id') not in scoped_ids:continue
            if self.property('companionInline'):
                allowed = {'купон', 'купоны', 'coupon'} if row['kind'] == 'bond' else (
                    {'дивиденд', 'дивиденды', 'дивидент', 'dividend'} if row['kind'] == 'stock' else set())
                if str(payment.get('payment_type') or '').strip().casefold() not in allowed:
                    continue
            raw=str(payment.get('account') or '').strip();label=aliases.get(raw.upper(),raw)
            account=next((key for key,name in self.account_names.items() if name.casefold()==label.casefold()),None)
            # Unknown attribution is shown explicitly, never silently assigned.
            if restricted and account is not None and account!=account_scope:continue
            account_text=label or 'Не указан'
            if account is None:account_text+=' · привязка не подтверждена'
            visible_payments.append((payment,account_text,account))
        for index,(payment,account_text,account) in enumerate(visible_payments):
            date=str(payment.get('payment_date') or '—')
            if self._compact and len(date)>=10 and date[4:5]=='-' and date[7:8]=='-':date=date[8:10]+'.'+date[5:7]+'.'+date[:4]
            ordinal=index+1
            item=LedgerItem(self.payments,[str(ordinal),date,str(payment.get('payment_type') or '—'),account_text,amount(number(payment.get('amount')))])
            item.setToolTip(1,'Счёт: '+account_text+' · '+str(payment.get('payment_type') or '—'));item.setData(0,NUMERIC_ROLE,Decimal(ordinal))
            if payment.get('source_ref'):
                for column in range(self.payments.columnCount()):item.setToolTip(column,str(payment['source_ref'])+' · '+str(payment.get('source_note') or ''))
            item.setData(4,NUMERIC_ROLE,number(payment.get('amount')))
            for col in (0,4):item.setTextAlignment(col,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
            shown_payments+=1
        if row['kind']=='future':
            for leg in legs:
                for event in leg.get('raw',{}).get('_derivative_audit',{}).get('margin',[]):
                    shown_payments+=1;day=event['day']
                    item=LedgerItem(self.payments,[str(shown_payments),day[8:10]+'.'+day[5:7]+'.'+day[:4],'Вариационная маржа',leg['account_name'],amount(number(event['amount']))])
                    item.setToolTip(4,event['source_ref']+' · деньги: '+event['cash_ref'])
                    item.setData(0,NUMERIC_ROLE,Decimal(shown_payments));item.setData(4,NUMERIC_ROLE,number(event['amount']))
                    item.setForeground(4,QColor(PALETTES[self._theme]['positive' if number(event['amount'])>=0 else 'negative']))
        # Unknown account links remain visible with a warning, but never enter a scoped total.
        summed=[p for p,_,account in visible_payments if not restricted or (account is not None and account==account_scope)]
        self._payment_scope_incomplete=restricted and any(account is None for _,_,account in visible_payments)
        self._last_row=(row,summed);self._show_summary(row,summed);QTimer.singleShot(0,self.refresh_summary_geometry)
        self.tabs.setTabText(0,f'Сделки ({len(seen)})');self.tabs.setTabText(1,f"{('Маржа' if row['kind']=='future' else 'Дивиденды' if row['kind']=='stock' else 'Купоны' if row['kind']=='bond' else 'Выплаты') if self._compact else 'Купоны и дивиденды'} ({shown_payments})")
        self.payments.setRootIsDecorated(False)
        self._center_ledger_cells()
        self._apply_ledger_fonts()

    def _center_ledger_cells(self):
        for table in (self.trades,self.payments):
            for i in range(table.topLevelItemCount()):
                item=table.topLevelItem(i)
                rows=self._account_rows(item) if table is self.trades else [item]
                for row in rows:
                    for col in range(table.columnCount()):row.setTextAlignment(col,Qt.AlignmentFlag.AlignCenter)

    def _apply_subject_icon(self,row):
        from ui.horizon import is_family
        from ui.horizon_icons import subject_icon
        active=bool(row) and is_family(self._theme);self.subject_icon.setVisible(active)
        icon_size=40 if active and self._compact else 48 if active else 30
        self.subject_icon.setFixedSize(icon_size,icon_size);self.identity_subtitle.setVisible(active)
        if active:
            from ui.company_branding import circular_icon,initials
            provider=getattr(self,'logo_provider',None)
            icon=provider.icon(row,self._theme) if provider else circular_icon(None,initials(row['name']),self._theme)
            self.subject_icon.setPixmap(icon.pixmap(icon_size,icon_size));self.title.setText(str(row['name']))
            self.identity_subtitle.setText(str(row['ticker'])+' · '+', '.join(sorted({account_label(leg['account_name']) for leg in row.get('detail_legs',row['legs'])})))
        else:
            self.subject_icon.clear()
            if row:self.title.setText(str(row['name'])+' · '+str(row['ticker'])+'\n'+', '.join(sorted({account_label(leg['account_name']) for leg in row.get('detail_legs',row['legs'])})))
