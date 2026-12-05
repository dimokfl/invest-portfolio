"""Optional principal layer; the period-report contract keeps it outside income."""
from dataclasses import replace
from ui.account_labels import account_label
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QTableWidgetItem
from . import redesign


def apply_principal_layer(page,rows):
    from features.income.report_contract import build_income_period_report
    request=replace(page.period_report.request,include_principal=True,as_of=page.today)
    report=build_income_period_report(page.all_rows,request,principal_rows=rows)
    page.period_report=report
    combined=(*report.chart_rows,*report.principal_rows)
    page.chart.rows=combined;page.chart.monthly_series=report.monthly_series;page.chart.update()
    page.calendar.rows=combined;page.calendar.updateCells()
    page.visible_rows=report.detail_rows;page.selected_total=report.detail_income_total
    if page.report_kind=='income':page.range_hint.setText('Денежные поступления, тыс. ₽ · возврат номинала отдельно от дохода')
    page.subtotal_label.setText(page.subtotal_label.text().replace(' записей',' записей дохода',1)+' · возврат номинала: '+redesign.rub(report.detail_principal_total)+' (вне дохода)')
    page.table.setRowCount(len(page.visible_rows))
    for index,row in enumerate(page.visible_rows):
        label=redesign.STATUSES[row.status][0]
        if row.status=='principal':label+=' · факт' if row.day<=page.today else ' · прогноз'
        values=(row.day.strftime('%d.%m'),row.name+'\n'+row.kind+' · '+account_label(row.account),label,redesign.rub(row.amount).replace(' ₽',''))
        for column,value in enumerate(values):
            item=QTableWidgetItem(value);item.setToolTip(row.note)
            if column==2:item.setForeground(QColor(redesign.STATUSES[row.status][1]))
            if column==3:item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
            page.table.setItem(index,column,item)
