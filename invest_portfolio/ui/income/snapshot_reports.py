"""Accepted report layout connected only to a read-only owner snapshot."""
from ui.account_labels import account_label,account_scope_name
from decimal import Decimal
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QFrame,QTabBar,QStackedWidget,QMessageBox,QPushButton,QCheckBox,QLabel,QTableWidgetItem,QHeaderView
from .reports_preview import ReportPage
from . import redesign,preview


class SnapshotReportPage(ReportPage):
    def __init__(self,kind,today,data):
        self.data=data;self.valuation_override=Decimal(0)
        self._selected_detail_key=None
        super().__init__(kind,today)
        self.account_filter.blockSignals(True);self.account_filter.clear()
        self.account_filter.source_account_names={None:'Все счета',**dict(data.account_catalog),'unresolved':'Без связи со счётом'}
        self.account_filter.addItem('Все счета',None)
        for identity,name in data.account_catalog:self.account_filter.addItem(account_label(name),identity)
        if 'Без связи со счётом' in data.accounts:self.account_filter.addItem('Без связи со счётом','unresolved')
        self.account_filter.blockSignals(False)
        self.status_filter.blockSignals(True);self.status_filter.clear()
        self.status_filter.addItem('История и прогноз',None)
        self.status_filter.addItem('Получено','received')
        self.status_filter.addItem('Сумма известна','announced')
        self.status_filter.addItem('Ожидается (прогноз)','estimated');self.status_filter.blockSignals(False)
        self.history_info=QPushButton('Источники и ограничения')
        self.history_info.clicked.connect(self.show_source_info)
        self.report_controls.insertWidget(0,self.history_info)
        self.coverage_button=QPushButton('Покрытие прогноза')
        self.coverage_button.clicked.connect(self.show_forecast_coverage)
        self.report_controls.insertWidget(1,self.coverage_button)
        self.subtotal_label.setWordWrap(True)
        self.subtotal_label.setFixedHeight(64)
        self.range_hint.setFixedHeight(42)
        self.principal_toggle=QCheckBox('Показывать возврат номинала')
        self.principal_toggle.setToolTip('Погашения и амортизация показываются отдельно от дохода. Доходность не меняется.')
        self.principal_toggle.toggled.connect(self.refresh)
        self.report_controls.addWidget(self.principal_toggle)
        self._build_detail_inspector()
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.refresh()

    def _build_detail_inspector(self):
        pane=QFrame();pane.setObjectName('PaymentInspector');pane.setMinimumWidth(226);pane.setMaximumWidth(280)
        layout=QVBoxLayout(pane);layout.setContentsMargins(18,16,18,16);layout.setSpacing(12)
        head=QHBoxLayout();self.detail_status=QLabel();self.detail_status.setObjectName('PaymentBadge');head.addWidget(self.detail_status);head.addStretch();self.detail_date=QLabel();self.detail_date.setObjectName('Muted');head.addWidget(self.detail_date);layout.addLayout(head)
        self.detail_name=QLabel();self.detail_name.setObjectName('PaymentTitle');self.detail_name.setWordWrap(True);layout.addWidget(self.detail_name)
        self.detail_amount=QLabel();self.detail_amount.setObjectName('PaymentAmount');layout.addWidget(self.detail_amount)
        self.detail_amount_caption=QLabel('Сумма записи');self.detail_amount_caption.setObjectName('Muted');layout.addWidget(self.detail_amount_caption)
        layout.addSpacing(4)
        for caption in ('Счёт','Вид выплаты','Источник'):
            line=QHBoxLayout();key=QLabel(caption);key.setObjectName('Muted');value=QLabel();value.setObjectName('PaymentDetailValue');value.setWordWrap(True);line.addWidget(key);line.addStretch();line.addWidget(value);layout.addLayout(line)
            setattr(self,'detail_'+{'Счёт':'account','Вид выплаты':'kind','Источник':'source'}[caption],value)
        self.detail_note=QLabel();self.detail_note.setWordWrap(True);self.detail_note.setObjectName('Muted');layout.addSpacing(6);layout.addWidget(self.detail_note);layout.addStretch()
        self.detail_unknown=QLabel('Удержания в этой таблице не представлены. Подробнее — в источниках и ограничениях.');self.detail_unknown.setWordWrap(True);self.detail_unknown.setObjectName('Muted');layout.addWidget(self.detail_unknown)
        self.detail_inspector=pane;self._render_selected_detail()

    @staticmethod
    def _detail_key(row):
        if row.payment_id is not None:return ('payment',str(row.payment_id))
        return ('source',str(row.source_ref),row.day,row.account_id,row.account,row.kind,row.name)

    def _selection_changed(self):
        index=self.table.currentRow()
        if 0<=index<len(self.visible_rows):self._selected_detail_key=self._detail_key(self.visible_rows[index])
        self._render_selected_detail()

    def _render_selected_detail(self):
        if not hasattr(self,'detail_name'):return
        index=self.table.currentRow() if self.table.rowCount() else -1
        row=self.visible_rows[index] if 0<=index<len(getattr(self,'visible_rows',())) else None
        if row is None:
            self.detail_status.setText('Нет выбора');self.detail_date.clear();self.detail_name.setText('Выберите выплату в таблице');self.detail_amount.setText('—')
            for name in ('account','kind','source'):getattr(self,'detail_'+name).setText('—')
            self.detail_note.clear();return
        self._selected_detail_key=self._detail_key(row)
        self.detail_status.setText(redesign.STATUSES.get(row.status,(row.status,''))[0]);self.detail_date.setText(row.day.strftime('%d.%m.%Y'))
        self.detail_name.setText(row.name);self.detail_amount.setText(redesign.rub(row.amount));self.detail_account.setText(account_label(row.account))
        self.detail_kind.setText(row.kind);self.detail_source.setText(row.source_ref or 'Не указан');self.detail_note.setText(row.note or 'Для этой записи нет дополнительного пояснения.')

    def rows_for_year(self,year):
        return self.data.rows_for_year(year)

    def refresh(self,*args):
        table=getattr(self,'table',None)
        if table is None or getattr(self,'_table_batch_active',False):return self._refresh_impl(*args)
        selected_key=getattr(self,'_selected_detail_key',None)
        self._table_batch_active=True
        header=table.horizontalHeader()
        modes=[header.sectionResizeMode(index) for index in range(table.columnCount())]
        updates=table.updatesEnabled();sorting=table.isSortingEnabled();signals=table.blockSignals(True)
        table.setUpdatesEnabled(False);table.setSortingEnabled(False)
        try:
            for index in range(table.columnCount()):header.setSectionResizeMode(index,QHeaderView.ResizeMode.Fixed)
            self._refresh_impl(*args)
        finally:
            for index,mode in enumerate(modes):header.setSectionResizeMode(index,mode)
            table.setSortingEnabled(sorting);table.setUpdatesEnabled(updates);table.blockSignals(signals)
            self._table_batch_active=False
            if updates:table.viewport().update()
        rows=getattr(self,'visible_rows',())
        if rows:
            selected=next((index for index,row in enumerate(rows) if self._detail_key(row)==selected_key),0)
            table.setCurrentCell(selected,0);table.selectRow(selected);self._selected_detail_key=self._detail_key(rows[selected])
        else:
            table.clearSelection();self._selected_detail_key=None
        self._render_selected_detail()

    def _refresh_impl(self,*args):
        basis=getattr(self.data,'valuation_bases',{}).get(self.account_filter.currentData())
        self.valuation_override=basis.amount if basis is not None and basis.complete and basis.amount>0 else Decimal(0)
        super().refresh(*args)
        if hasattr(self,'coverage_button'):
            from features.income.coverage import forecast_coverage
            account=account_scope_name(self.account_filter);kind=self.kind_filter.currentText()
            coverage=forecast_coverage(self.data,None if account=='Все счета' else account,None if kind=='Все выплаты' else kind)
            self.coverage_button.setText(f'Прогноз: {sum(r.included for r in coverage)} из {len(coverage)} позиций')
            self.coverage_button.setToolTip('Покрытие текущих остатков с учётом выбранного счёта и типа выплат. Нажмите для расшифровки.')
        last=max((r.day for r in self.data.history),default=None)
        self.demo_banner.setText('Последняя запись выплаты: '+(last.strftime('%d.%m.%Y') if last else 'нет истории'))
        if self.data.statement_sources:
            end=max(r['end'] for r in self.data.statement_sources)
            self.demo_banner.setText('История по отчётам: '+end+' · далее нет подтверждения')
        self.demo_banner.setToolTip(self.data.coverage_text())
        yield_text='Доходность выплат = поступления выбранного периода до налога / сохранённая оценка всего портфеля выбранных счетов × 100%. Основа одинаковая для всех периодов и типов выплат. Это оценка выплат, без изменения цены активов и без пересчёта в годовые проценты.'
        if basis is not None:
            yield_text+=' Основа: '+redesign.rub(basis.amount)+'. '+'; '.join(basis.notes)+'.'
        if self.period_yield is not None:self.cards[4].setText('≈ '+f'{self.period_yield:.2f}'.replace('.',',')+' %')
        else:self.cards[4].setText('Нет оценки')
        self.cards[4].setToolTip(yield_text);self.yield_note.setText(yield_text)
        if self.report_kind=='income':self.metric_captions[3].setText('Доходность выплат · оценка')
        self.subtotal_label.setText(f'{len(self.visible_rows)} записей · '+redesign.rub(self.selected_total)+' · до налога')
        if hasattr(self,'coverage_button'):
            unknown=[r for r in self.data.published_unknown if self.period_start<=r['day']<self.period_end and (account=='Все счета' or r['account']==account) and (kind=='Все выплаты' or kind=='Купон')]
            self.coverage_button.setToolTip(f'Охват текущих позиций. В выбранном периоде не включены в сумму {len(unknown)} дат из опубликованного графика: размер, валюта или право требуют уточнения. Нажмите для расшифровки.')
            if unknown:self.subtotal_label.setText(self.subtotal_label.text()+f' · ещё {len(unknown)} дат без расчёта')
        if self.report_kind=='income':
            self.metric_captions[2].setText('Получено за период')
            if self.period_end<=self.today:self.primary_caption.setText('История выплат')
            else:self.primary_caption.setText('История и частичный прогноз' if self.period_start<self.today else 'Частичный ориентировочный доход')
            if self.period_start>=self.today and not any(self.period_start<=r.day<self.period_end for r in self.all_rows):
                self.cards[0].setText('Нет прогноза')
                self.cards[1].setText('—');self.cards[2].setText('—')
            if self.status_filter.currentData()=='received':
                self.range_hint.setText('Полученные выплаты по сохранённым записям · до налога')
            else:
                self.range_hint.setText('Выплаты, тыс. ₽ · по записям с выбранным статусом')
        else:
            self.metric_captions[0].setText('История за месяц')
            self.metric_captions[1].setText('Прогноз за месяц')

        account=account_scope_name(self.account_filter);kind=self.kind_filter.currentText();status=self.status_filter.currentData()
        history_in_scope=any(self.period_start<=r.day<self.period_end and
            (account=='Все счета' or r.account==account) and (kind=='Все выплаты' or r.kind==kind)
            for r in self.data.history)
        received_index=3 if self.report_kind=='income' else 1
        if self.period_start<=self.today and not history_in_scope:
            self.cards[received_index].setText('Нет данных')
            self.cards[received_index].setToolTip('В выбранном периоде нет загруженных фактических записей. Это не подтверждение отсутствия выплат.')
            self.range_hint.setText('История за выбранный период не загружена; ожидаемые выплаты — оценочный прогноз.')
            if status=='received':
                self.cards[0].setText('Нет данных')
                if self.report_kind=='income':self.cards[1].setText('—');self.cards[2].setText('—')
        elif status is not None and status!='received':
            self.cards[received_index].setText('—')
            self.cards[received_index].setToolTip('Полученные выплаты скрыты выбранным фильтром статуса.')
        else:
            sources=[s for s in self.data.statement_sources if account=='Все счета' or s['account_id']==self.account_filter.currentData()]
            limits='; '.join(dict.fromkeys(s['end'] for s in sources))
            self.cards[received_index].setToolTip('Сумма фактически загруженных купонов, дивидендов и прочих выплат за выбранный период; до налога, без возврата номинала. '+('Отчёты заканчиваются: '+limits+'. Более поздние зачисления пока не подтверждены.' if limits else 'Старые записи не сверены с отчётами.'))

        if self.period_yield is not None:
            selected_yield=self.selected_total/self.valuation*100
            self.subtotal_label.setText(self.subtotal_label.text()+' · ≈ '+f'{selected_yield:.2f}'.replace('.',',')+' % за выборку')
        if getattr(self.data,'receipt_problem_kinds',set()) and self.cards[received_index].text() not in ('Нет данных','—'):
            self.cards[received_index].setText(self.cards[received_index].text()+' · часть данных')
        self.add_principal_layer()
        from ui.horizon import apply_surface
        if hasattr(self,'_visual_theme'):
            apply_surface(self,self._visual_theme,self._visual_px)
            from ui.metric_shelf import update_income_shelf
            update_income_shelf(self,self._visual_theme)
            from .presentation import update_income_presentation
            update_income_presentation(self,self._visual_theme)

    def add_principal_layer(self):
        enabled=hasattr(self,'principal_toggle') and self.principal_toggle.isChecked()
        for group in self.findChildren(QWidget):
            if group.property('income_legend_status')=='principal':
                policy=group.sizePolicy();policy.setRetainSizeWhenHidden(True);group.setSizePolicy(policy);group.setVisible(enabled)
        for label in self.findChildren(QLabel):
            if 'Возврат номинала' in label.text():
                policy=label.sizePolicy();policy.setRetainSizeWhenHidden(True);label.setSizePolicy(policy)
                label.setVisible(enabled)
        if not enabled:return
        from features.income.principal import principal_rows
        from features.income.snapshot_data import SnapshotRow
        from .principal_layer import apply_principal_layer
        rows=tuple(row for year in range(self.period_start.year,self.period_end.year+1) for row in principal_rows(self.data,year,SnapshotRow))
        apply_principal_layer(self,rows)

    def show_forecast_coverage(self):
        from .coverage_dialog import ForecastCoverageDialog
        account=account_scope_name(self.account_filter);kind=self.kind_filter.currentText()
        dialog=ForecastCoverageDialog(self.data,None if account=='Все счета' else account,None if kind=='Все выплаты' else kind,self,period_start=self.period_start,period_end=self.period_end)
        from ui.horizon import apply_surface
        apply_surface(dialog,getattr(self,'_visual_theme','dark'),getattr(self,'_visual_px',17));dialog.exec()

    def show_source_info(self):
        box=QMessageBox(self);box.setWindowTitle('Источники и полнота данных');box.setText(self.data.coverage_text())
        box.setStyleSheet('QMessageBox {background:#172130;} QLabel {color:#edf4ff;} QPushButton {color:#edf4ff;}')
        from ui.horizon import apply_surface
        apply_surface(box,getattr(self,'_visual_theme','dark'),getattr(self,'_visual_px',17));box.exec()

    def open_details(self,row,column):
        item=self.visible_rows[row]
        box=QMessageBox(self);box.setWindowTitle('Источник выплаты')
        box.setText(f'{item.name}\n{item.day:%d.%m.%Y} · {item.account}\n{item.kind} · {redesign.rub(item.amount)}\n\n{item.note}\n\nИсточник: {item.source_ref}')
        box.setStyleSheet('QMessageBox {background:#172130;} QLabel {color:#edf4ff;} QPushButton {color:#edf4ff;}')
        from ui.horizon import apply_surface
        apply_surface(box,getattr(self,'_visual_theme','dark'),getattr(self,'_visual_px',17));box.exec()


class SnapshotReports(QWidget):
    def __init__(self,today,data):
        super().__init__();self.setWindowTitle('Investments · Ваши данные · Отдельный снимок')
        self.setObjectName('ReportsPreview');self.setStyleSheet('QWidget#ReportsPreview {background:#0d131d;color:#edf4ff;}')
        # This process has no synthetic pages: received marks legacy entries only.
        redesign.STATUSES['received']=('Получено','#2DD4BF')
        preview.STATUSES['received']=('Получено','#2DD4BF')
        redesign.STATUSES['principal']=('Возврат номинала','#C8D0DA')
        preview.STATUSES['principal']=('Возврат номинала','#C8D0DA')
        redesign.STATUSES['announced']=('Сумма известна','#60A5FA')
        preview.STATUSES['announced']=('Сумма известна','#60A5FA')
        layout=QVBoxLayout(self);layout.setContentsMargins(0,12,0,0)
        tabs=QTabBar();tabs.addTab('Доход портфеля');tabs.addTab('Календарь инвестора');tabs.setExpanding(False);tabs.setDrawBase(False)
        tabs.setStyleSheet('QTabBar::tab {background:#172130;color:#aabbcf;padding:12px 24px;margin-left:12px;border-radius:8px;} QTabBar::tab:selected {background:#244852;color:#f2fbff;}')
        self.pages=QStackedWidget();self.pages.addWidget(SnapshotReportPage('income',today,data));self.pages.addWidget(SnapshotReportPage('calendar',today,data))
        tabs.currentChanged.connect(self.pages.setCurrentIndex);layout.addWidget(tabs);layout.addWidget(self.pages,1)
