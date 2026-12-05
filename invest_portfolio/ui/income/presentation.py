"""Reversible Horizon presentation for income and investor-calendar screens; no financial formulas."""
from PyQt6.QtCore import Qt,QDate,QSize,QRect
from PyQt6.QtWidgets import QWidget,QFrame,QVBoxLayout,QHBoxLayout,QLabel,QHeaderView,QToolButton,QPushButton,QStyledItemDelegate,QStyle,QStyleOptionViewItem,QApplication
from PyQt6.QtGui import QColor,QTextCharFormat,QIcon,QFont
from ui.horizon import is_family,TOKENS,family_backdrop
from ui.companion import is_companion,series_colors

def update_income_presentation(page,theme):
    if page.report_kind not in ('income','calendar'):return
    active=is_family(theme)
    report_canvas=active and page.report_kind=='income'
    page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,active)
    if hasattr(page,'chart_heading'):page.chart_heading.setVisible(report_canvas)
    if hasattr(page,'composition_panel'):
        if report_canvas and not getattr(page,'_report_canvas_active',False):
            page.main_row.removeWidget(page.list_panel)
            if hasattr(page,'detail_inspector'):
                if not hasattr(page,'_report_detail_container'):
                    page._report_detail_container=QWidget(page);page._report_detail_container.setObjectName('ReportDetailRow')
                    page._report_detail_layout=QHBoxLayout(page._report_detail_container);page._report_detail_layout.setContentsMargins(0,0,0,0);page._report_detail_layout.setSpacing(16)
                page._report_detail_layout.addWidget(page.list_panel,1);page._report_detail_layout.addWidget(page.detail_inspector,0);page.layout().addWidget(page._report_detail_container,1);page._report_detail_container.show();page.detail_inspector.show()
            else:page.layout().addWidget(page.list_panel,1)
            page.composition_panel.show();page._report_canvas_active=True
        elif not report_canvas and getattr(page,'_report_canvas_active',False):
            if hasattr(page,'_report_detail_container'):
                page.layout().removeWidget(page._report_detail_container);page._report_detail_layout.removeWidget(page.list_panel);page._report_detail_layout.removeWidget(page.detail_inspector);page.main_row.addWidget(page.list_panel,6);page.detail_inspector.hide();page._report_detail_container.hide()
            else:page.layout().removeWidget(page.list_panel);page.main_row.addWidget(page.list_panel,6)
            page.composition_panel.hide();page._report_canvas_active=False
        page.composition_chart.rows=tuple(getattr(page,'visible_rows',()))
        result=getattr(page,'period_report',None)
        page.composition_chart.counts_by_status=getattr(result,'detail_counts_by_status',None)
        page.composition_chart.visual_colors=_report_chart_colors(theme) if report_canvas else TOKENS.get(theme,{})
        page.composition_chart.soft_style=report_canvas
        page.composition_chart.update()
        for legend in page.findChildren(QWidget):
            if legend.property('income_legend_status') is not None:
                legend.setVisible(not report_canvas)
    widgets=(page.account_filter,page.kind_filter,page.status_filter,page.history_info,page.coverage_button,page.principal_toggle)
    if not hasattr(page,'_income_original_controls'):
        page.income_empty=QLabel('В выбранном периоде нет выплат по этим фильтрам. Измените счёт, вид выплаты или статус.');page.income_empty.setObjectName('Muted');page.income_empty.setWordWrap(True);page.income_empty.setAlignment(Qt.AlignmentFlag.AlignCenter);page.income_empty.setMinimumHeight(170);page.table.parentWidget().layout().insertWidget(page.table.parentWidget().layout().indexOf(page.table),page.income_empty);page.income_empty.hide()
        page._income_original_controls=page.report_controls.parentWidget()
        page._income_control_positions=[(page.report_controls.indexOf(widget),widget) for widget in widgets]
        page._income_control_bounds={widget:(widget.minimumWidth(),widget.maximumWidth()) for widget in widgets}
        page._income_original_minimum=page.minimumSize();page._income_views_minimum=page.views.minimumSize();page._income_chart_minimum=page.chart.minimumSize()
        page._income_label_bounds=[(label,label.minimumHeight(),label.maximumHeight()) for label in (page.range_hint,page.subtotal_label)]
        page._income_header_bounds=(page.table.horizontalHeader().minimumHeight(),page.table.horizontalHeader().maximumHeight())
        page._income_table_css=page.table.styleSheet();page._income_table_font=page.table.font();page._income_row_height=page.table.verticalHeader().defaultSectionSize()
        page._income_titles=[(label,label.objectName(),label.styleSheet()) for label in page.findChildren(QLabel) if label.text() in ('Доход портфеля','Календарь инвестора')]
        page._income_brands=[label for label in page.findChildren(QLabel) if 'INVESTMENTS' in label.text()]
        page.modern_controls=QFrame();page.modern_controls.setObjectName('ControlBar');box=QVBoxLayout(page.modern_controls);box.setContentsMargins(0,0,0,0);box.setSpacing(8)
        page._income_filters=QHBoxLayout();page._income_filters.setSpacing(8);box.addLayout(page._income_filters)
        page._income_sources=QHBoxLayout();page._income_sources.setSpacing(8);box.addLayout(page._income_sources)
        page.layout().insertWidget(page.layout().indexOf(page._income_original_controls)+1,page.modern_controls)
    if getattr(page,'_income_controls_active',None)!=active:
        for row in (page._income_filters,page._income_sources):
            while row.count():row.takeAt(0)
        if active:
            for widget in widgets:page.report_controls.removeWidget(widget)
            for widget,maximum in ((page.account_filter,270),(page.kind_filter,200),(page.status_filter,300)):
                widget.setMinimumWidth(130);widget.setMaximumWidth(maximum);page._income_filters.addWidget(widget,1);widget.show()
            page._income_filters.addStretch()
            for widget in (page.history_info,page.coverage_button,page.principal_toggle):page._income_sources.addWidget(widget);widget.show()
            page._income_sources.addStretch()
        else:
            for index,widget in sorted(page._income_control_positions,key=lambda entry:entry[0]):
                page._income_filters.removeWidget(widget);page._income_sources.removeWidget(widget);page.report_controls.insertWidget(index,widget)
                minimum,maximum=page._income_control_bounds[widget];widget.setMinimumWidth(minimum);widget.setMaximumWidth(maximum);widget.show()
        page._income_controls_active=active
    page.income_empty.setVisible(active and not page.visible_rows);page.table.setVisible(not active or bool(page.visible_rows))
    page.modern_controls.setVisible(active);page._income_original_controls.setVisible(not active);page.chart.modern_layout=active
    if active:
        if page.range_hint.text().startswith('История за выбранный период не загружена'):
            page.range_hint.setToolTip(page.range_hint.text());page.range_hint.setText('История за период не загружена. Будущие выплаты — прогноз.')
        c=TOKENS[theme];page.setMinimumSize(0,0);page.views.setMinimumHeight(220);page.chart.setMinimumHeight(220)
        for label,_,_ in page._income_label_bounds:label.setMinimumHeight(0);label.setMaximumHeight(16777215)
        for label,_,_ in page._income_titles:label.setObjectName('IncomeScreenTitle');label.setStyleSheet('font-size:32px;font-weight:600;background:transparent;')
        for label in page._income_brands:label.hide()
        for label in page.findChildren(QLabel):
            if label.text().startswith('Валютные прогнозы:'):label.setStyleSheet('background:transparent;font-size:14px;color:'+c['muted']+';')
        page.selection_label.setStyleSheet('background:transparent;font-size:18px;font-weight:600;')
        marker='/* modern-income */';base=page.styleSheet().split(marker)[0]
        canvas_colors=_report_chart_colors(theme) if report_canvas else c
        if report_canvas:
            surface=('#F3F6F8','#FCFDFF','#D2DFEA','#183452','#536A83') if theme.endswith('_light') else ('#33485F','#40556C','#667C94','#EDF4FF','#B6C7DC')
            if is_companion(theme):surface=(c['workspace'],c['inspector'],c['border'],c['text'],c['muted'])
            page.setStyleSheet(base+marker+_report_canvas_stylesheet(surface,theme))
        else:
            backdrop=('QWidget#IncomePreview {background:'+family_backdrop(theme)+';color:'+c['text']+';}' if active else '')
            page.setStyleSheet(base+marker+backdrop+'QFrame#Panel {background:'+c['inspector']+';border:1px solid '+c['border']+';border-radius:12px;} QFrame#ControlBar {background:transparent;border:0;}')
        page.table.setStyleSheet('QTableWidget {background:transparent;font-size:16px;border:0;} QTableWidget::item {padding:6px;border-bottom:1px solid '+c['divider']+';} QTableWidget::item:selected {background:'+c['selected']+';color:'+c['selected_text']+';} QHeaderView::section {background:'+c['header']+';color:'+c['data']+';font-size:14px;font-weight:600;border:0;border-bottom:1px solid '+c['border']+';padding:6px;}')
        page.table.verticalHeader().setDefaultSectionSize(62);page.table.horizontalHeader().setFixedHeight(44)
        page.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        for i,row in enumerate(page.visible_rows):
            if page.table.item(i,0) is not None:page.table.item(i,0).setText(row.day.strftime('%d.%m.%Y'))
    else:
        page.setMinimumSize(page._income_original_minimum);page.views.setMinimumSize(page._income_views_minimum);page.chart.setMinimumSize(page._income_chart_minimum)
        for label,minimum,maximum in page._income_label_bounds:label.setMinimumHeight(minimum);label.setMaximumHeight(maximum)
        for label,name,css in page._income_titles:label.setObjectName(name);label.setStyleSheet(css)
        for label in page._income_brands:label.show()
        page.selection_label.setStyleSheet('');page.table.setStyleSheet(page._income_table_css);page.table.setFont(page._income_table_font);page.table.verticalHeader().setDefaultSectionSize(page._income_row_height)
        minimum,maximum=page._income_header_bounds;page.table.horizontalHeader().setMinimumHeight(minimum);page.table.horizontalHeader().setMaximumHeight(maximum)
        for i,row in enumerate(page.visible_rows):
            if page.table.item(i,0) is not None:page.table.item(i,0).setText(row.day.strftime('%d.%m'))
    apply_payment_branding(page,theme)
    _soft_chart_presentation(page,theme,report_canvas)
    if report_canvas:
        page.chart.visual_colors=canvas_colors
        page.chart.update()
    if page.report_kind=='calendar':_calendar_presentation(page,theme,active)
    page.chart.update()


def _report_chart_colors(theme):
    if is_companion(theme):
        c=TOKENS[theme]
        return dict(text=c['text'],muted=c['muted'],accent=c['accent'],dividend=series_colors(theme)[1],
                    divider=c['divider'],hover=c['hover'],panel=c['inspector'])
    if theme.endswith('_light'):
        return {'text':'#183452','muted':'#536A83','accent':'#3568D4','dividend':'#8762B9','divider':'#D2DFEA','hover':'#E1EBFC','panel':'#FCFDFF'}
    return {'text':'#EDF4FF','muted':'#B6C7DC','accent':'#91B4FF','dividend':'#D4B2FA','divider':'#667C94','hover':'#466888','panel':'#40556C'}


def _report_canvas_stylesheet(surface,theme=None):
    workspace,panel,border,text,muted=surface
    if is_companion(theme):
        c=TOKENS[theme]
        backdrop='background:'+family_backdrop(theme)+';'
        panel_fill=c['inspector'];field=c['field'];accent=c['accent']
    elif workspace=='#F3F6F8':
        backdrop='background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #D7E8F8,stop:0.48 #F3E9D9,stop:1 #BBD3E1);'
        panel_fill='qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FCFDFF,stop:1 #F3F6F8)'
        field='#F8FAFD';accent='#3568D4'
    else:
        backdrop='background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #34536D,stop:0.50 #484E50,stop:0.68 #494B45,stop:1 #416478);'
        panel_fill='qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #40556C,stop:1 #33485F)'
        field='#33485F';accent='#91B4FF'
    return (f'QWidget#IncomePreview {{{backdrop}color:{text};}}'
            'QWidget#IncomeLineCanvas,QStackedWidget#IncomeVisualViews,QWidget#IncomePeriodStrip,QWidget#ReportDetailRow,QCheckBox {background:transparent;}'
            f'QFrame#Hero,QFrame#Card,QFrame#Panel {{background:{panel_fill};border:1px solid {border};border-radius:18px;}}'
            f'QFrame#PaymentInspector {{background:{panel_fill};border:1px solid {border};border-radius:18px;}}'
            f'QLabel#PaymentBadge {{background:{field};color:{accent};border:1px solid {border};border-radius:8px;padding:5px 9px;}}'
            f'QLabel#PaymentTitle {{font-size:17px;font-weight:600;color:{text};}} QLabel#PaymentAmount {{font-size:26px;font-weight:600;color:{text};}} QLabel#PaymentDetailValue {{color:{text};}}'
            f'QFrame#ControlBar {{background:transparent;border:0;}}'
            f'QLabel {{color:{text};background:transparent;}} QLabel#Muted {{color:{muted};}}'
            f'QLabel#Demo {{color:{muted};background:{field};border:1px solid {border};border-radius:10px;padding:7px 12px;}}'
            f'QComboBox,QPushButton {{color:{text};background:{field};border:1px solid {border};border-radius:10px;padding:7px 12px;min-height:20px;}}'
            f'QCheckBox::indicator {{width:13px;height:13px;border:1px solid {muted};border-radius:4px;background:{field};}}'
            f'QCheckBox::indicator:checked {{border:2px solid {accent};background:{accent};}}'
            f'QCheckBox::indicator:hover,QCheckBox::indicator:focus {{border-color:{accent};}}'
            f'QPushButton:hover,QComboBox:hover,QPushButton:focus,QComboBox:focus {{border-color:{accent};}}'
            f'QTableWidget {{background:transparent;color:{text};border:0;selection-background-color:{accent};}}'
            f'QHeaderView::section {{background:transparent;color:{muted};border:0;border-bottom:1px solid {border};padding:8px;}}'
            f'QTableWidget::item {{padding:8px;border-bottom:1px solid {border};}}')


def _calendar_presentation(page,theme,active):
    calendar=page.calendar;calendar.soft_style=active
    if not hasattr(page,'_calendar_original_style'):
        page._calendar_original_style=calendar.styleSheet();page._calendar_original_tooltip=calendar.toolTip()
        page._calendar_weekends={day:QTextCharFormat(calendar.weekdayTextFormat(day)) for day in (Qt.DayOfWeek.Saturday,Qt.DayOfWeek.Sunday)}
        page._calendar_arrows=[]
        for name,text in (('qt_calendar_prevmonth','‹'),('qt_calendar_nextmonth','›')):
            button=calendar.findChild(QToolButton,name)
            if button is not None:page._calendar_arrows.append((button,text,button.icon(),button.text(),button.toolButtonStyle(),button.minimumSize(),button.maximumSize()))
    if active:
        c=TOKENS[theme]
        selected=calendar.selectedDate();month=QDate(calendar.yearShown(),calendar.monthShown(),1)
        if (selected.year(),selected.month())!=(month.year(),month.month()):calendar.setSelectedDate(QDate(month.year(),month.month(),min(selected.day(),month.daysInMonth())))
        calendar.setStyleSheet('QCalendarWidget {background:transparent;border:0;} QCalendarWidget QWidget#qt_calendar_navigationbar {background:transparent;} QCalendarWidget QToolButton {color:'+c['text']+';background:'+c['field']+';border:0;border-radius:6px;padding:5px;font-size:18px;font-weight:600;} QCalendarWidget QToolButton:disabled {color:'+c['text']+';background:transparent;} QCalendarWidget QTableView {background:'+c['inspector']+';color:'+c['text']+';border:0;outline:0;}')
        calendar.setToolTip('Выберите день или два конца диапазона. Диапазон также можно выделить протягиванием мыши. Переход между месяцами — стрелками в углах; соседние даты неактивны.')
        for day,original in page._calendar_weekends.items():
            fmt=QTextCharFormat(original);fmt.setForeground(QColor(c['muted']));calendar.setWeekdayTextFormat(day,fmt)
        for button,text,*_ in page._calendar_arrows:button.setIcon(QIcon());button.setText(text);button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly);button.setFixedSize(34,32)
    else:
        calendar.setStyleSheet(page._calendar_original_style);calendar.setToolTip(page._calendar_original_tooltip)
        for day,original in page._calendar_weekends.items():calendar.setWeekdayTextFormat(day,original)
        for button,_,icon,text,style,minimum,maximum in page._calendar_arrows:button.setIcon(icon);button.setText(text);button.setToolButtonStyle(style);button.setMinimumSize(minimum);button.setMaximumSize(maximum)
    calendar.updateCells()


def _soft_chart_presentation(page,theme,active):
    from .redesign import StatusSwatch,STATUSES,status_color
    page.chart.soft_style=active and page.report_kind=='income'
    if hasattr(page,'composition_chart'):
        page.composition_chart.status_colors=(
            {'received':TOKENS[theme]['positive'],'waiting':series_colors(theme)[1],
             'announced':series_colors(theme)[2],'estimated':series_colors(theme)[3],
             'principal':TOKENS[theme]['muted']} if is_companion(theme) else {})
    page.calendar.status_colors={key:status_color(key,True).name() for key in STATUSES} if active else {}
    for swatch in page.findChildren(StatusSwatch):swatch.soft_style=active;swatch.update()
    if active:
        for i,row in enumerate(page.visible_rows):
            item=page.table.item(i,2)
            if item is not None:item.setForeground(status_color(row.status,True))
    strip=getattr(page,'period_strip',None)
    if strip is not None:
        for button in strip.findChildren(QPushButton):
            if not hasattr(button,'_soft_original_css'):button._soft_original_css=button.styleSheet()
            if active:
                c=TOKENS[theme];padding='6px 0' if button.maximumWidth()==36 else '6px 12px'
                button.setStyleSheet('QPushButton {background:'+c['field']+';color:'+c['muted']+';border:1px solid '+c['border']+';border-radius:15px;padding:'+padding+';} QPushButton:checked {background:'+c['selected']+';color:'+c['selected_text']+';border:1px solid '+c['accent']+';} QPushButton:hover {color:'+c['text']+';border-color:'+c['accent']+';}')
            else:button.setStyleSheet(button._soft_original_css)


class PaymentNameDelegate(QStyledItemDelegate):
    """One name line plus payment/account; identity and amounts stay in the model."""
    def __init__(self,table):
        super().__init__(table);self.theme='horizon_family'
    def paint(self,painter,option,index):
        opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index)
        text=str(index.data(Qt.ItemDataRole.DisplayRole) or '');icon=QIcon(opt.icon);opt.text='';opt.icon=QIcon();opt.state &= ~QStyle.StateFlag.State_HasFocus
        widget=opt.widget;style=widget.style() if widget else QApplication.style()
        painter.save();style.drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,widget);painter.restore()
        painter.save();painter.setClipRect(opt.rect)
        c=TOKENS[self.theme];selected=bool(opt.state & QStyle.StateFlag.State_Selected)
        left=opt.rect.left()+8;size=32
        if not icon.isNull():
            icon.paint(painter,QRect(left,opt.rect.center().y()-size//2,size,size));left+=size+10
        area=QRect(left,opt.rect.top()+8,max(0,opt.rect.right()-left-8),22)
        font=QFont(opt.font);font.setPixelSize(16);font.setWeight(QFont.Weight.DemiBold);painter.setFont(font);painter.setPen(QColor(c['selected_text'] if selected else c['text']))
        lines=text.split('\n',1);name=lines[0];metrics=painter.fontMetrics()
        painter.drawText(area,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,metrics.elidedText(name,Qt.TextElideMode.ElideRight,area.width()))
        if len(lines)>1:
            font.setPixelSize(13);font.setWeight(QFont.Weight.Normal);painter.setFont(font);painter.setPen(QColor(c['selected_text'] if selected else c['muted']));area.translate(0,22);area.setHeight(18)
            painter.drawText(area,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,painter.fontMetrics().elidedText(lines[1],Qt.TextElideMode.ElideRight,area.width()))
        painter.restore()


def apply_payment_branding(page,theme):
    active=is_family(theme)
    if not hasattr(page,'_payment_original_delegate'):
        page._payment_original_delegate=page.table.itemDelegateForColumn(1);page._payment_icon_size=page.table.iconSize()
        page.payment_name_delegate=PaymentNameDelegate(page.table)
    if active:
        page.payment_name_delegate.theme=theme;page.table.setItemDelegateForColumn(1,page.payment_name_delegate);page.table.setIconSize(QSize(32,32))
    else:
        page.table.setItemDelegateForColumn(1,page._payment_original_delegate);page.table.setIconSize(page._payment_icon_size)
    icons={};provider=getattr(page,'logo_provider',None)
    for index,row in enumerate(page.visible_rows):
        item=page.table.item(index,1)
        if item is None:continue
        icon=QIcon()
        if active:
            key=(getattr(row,'asset_type',None),getattr(row,'asset_id',None))
            asset=getattr(page.data,'assets',{}).get(key)
            cache_key=key if asset else ('unresolved',row.name)
            if cache_key not in icons:
                # Never infer an issuer/code from a payment's display name.
                subject=dict(kind=key[0] if asset else None,ticker=(asset.get('_verified_isin') or asset.get('ticker') or '') if asset else '',name=row.name,legs=[dict(raw=asset)] if asset else [])
                if provider is not None:icons[cache_key]=provider.icon(subject,theme)
                else:
                    from ui.company_branding import circular_icon,initials
                    icons[cache_key]=circular_icon(None,initials(row.name),theme)
            icon=icons[cache_key]
        item.setIcon(icon)
    page.table.viewport().update()
