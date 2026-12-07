"""Two-sheet Excel report with cached native chart data."""
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
import os
import re

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, NumData, NumVal, StrData, StrRef, StrVal
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


SUMMARY_COLUMNS = ('Категория', 'Валюта', 'Сумма')


def report_filename(title, now=None):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', title)
    text = ' '.join(text.split())[:90].rstrip(' .') or 'Инвестиции'
    stamp = (now or datetime.now()).strftime('%Y-%m-%d_%H-%M-%S-%f')[:-3]
    return f'Отчёт — {text} — {stamp}.xlsx'


def _text(cell, value):
    cell.value = value
    cell.data_type = 's'


def _table(sheet, headers, rows, *, header=1):
    for column, caption in enumerate(headers, 1):
        cell = sheet.cell(header, column, caption)
        cell.fill = PatternFill('solid', fgColor='244839')
        cell.font = Font(bold=True, color='FFFFFF')
        cell.alignment = Alignment(wrap_text=True, vertical='center')
        values = [caption]
        for index, row in enumerate(rows, header + 1):
            value = row[column - 1]
            cell = sheet.cell(index, column, value)
            values.append('' if value is None else str(value))
            if isinstance(value, str):
                _text(cell, value)
            elif isinstance(value, date):
                cell.number_format = 'dd.mm.yyyy'
            elif hasattr(value, 'as_tuple'):
                cell.number_format = '#,##0.00########'
            if (index - header) % 2 == 0:
                cell.fill = PatternFill('solid', fgColor='EFF4F1')
        sheet.column_dimensions[get_column_letter(column)].width = min(52, max(15, max(map(len, values)) + 3))
    sheet.row_dimensions[header].height = 28
    sheet.freeze_panes = f'B{header+1}'
    sheet.auto_filter.ref = f'A{header}:{get_column_letter(len(headers))}{header+len(rows)}'


def _chart(sheet, title, labels, values, temporal, anchor, *, chart_index=0):
    chart = LineChart() if temporal else BarChart()
    if not temporal:
        chart.type = 'col' if len(labels) <= 18 else 'bar'
    chart.title = title
    chart.width, chart.height = 22, 11
    chart.display_blanks = 'gap'
    if len(values) == 1:
        chart.legend = None
    stride = 2
    for pair, (name, data) in enumerate(values):
        col = 28 + 8 * chart_index + stride * pair
        sheet.cell(1, col+1, name)
        for index, (label, value) in enumerate(zip(labels, data, strict=True), 2):
            _text(sheet.cell(index, col), label)
            sheet.cell(index, col+1, value)
        chart.add_data(Reference(sheet, min_col=col+1, min_row=1, max_row=len(labels)+1), titles_from_data=True)
        series = chart.series[-1]
        series.cat = AxDataSource(strRef=StrRef(
            f=str(Reference(sheet, min_col=col, min_row=2, max_row=len(labels)+1)),
            strCache=StrData(ptCount=len(labels), pt=[StrVal(idx=i,v=label) for i,label in enumerate(labels)])))
        series.val.numRef.numCache = NumData(
            formatCode='General', ptCount=len(data),
            pt=[NumVal(idx=i,v=float(value)) for i,value in enumerate(data) if value is not None])
        if temporal:
            series.graphicalProperties.line.solidFill = ('326653', 'A16B3D', '526487')[pair % 3]
        else:
            series.graphicalProperties.solidFill = '326653'
        for index in (col, col+1):
            sheet.column_dimensions[get_column_letter(index)].hidden = True
    chart.visible_cells_only = False
    sheet.add_chart(chart, anchor)


def export_report(path, title, caption, summary, details, *, columns=SUMMARY_COLUMNS,
                  detail_columns=('Категория', 'Инструмент', 'Тикер', 'Счёт', 'Валюта', 'Сумма', 'Дата'),
                  chart_columns=None, temporal=False):
    summary, details = list(summary), list(details)
    workbook = Workbook()
    main = workbook.active
    main.title = 'Отчёт'
    main.sheet_view.showGridLines = False
    main.merge_cells('A1:F1')
    _text(main['A1'], title)
    main['A1'].font = Font(name='Segoe UI', size=19, bold=True, color='214737')
    main.row_dimensions[1].height = 34
    main.merge_cells('A2:F2')
    _text(main['A2'], caption)
    main['A2'].alignment = Alignment(wrap_text=True, vertical='center')
    main.row_dimensions[2].height = 48
    _table(main, columns, summary, header=4)
    detail = workbook.create_sheet('Детализация')
    _table(detail, detail_columns, details)
    if chart_columns and summary:
        labels = [row[0].strftime('%m.%Y') if isinstance(row[0], date) else str(row[0]) for row in summary]
        values = [(caption, [row[index-1] for row in summary]) for index, caption in chart_columns]
        _chart(main, title, labels, values, temporal, 'H4')
    elif columns[:3] == SUMMARY_COLUMNS:
        amounts = [row[:3] for row in summary]
        units = sorted({unit for _, unit, value in amounts if value is not None})
        for index, unit in enumerate(units):
            groups = [(str(label), value) for label, currency, value in amounts if currency == unit]
            _chart(main, f'{title} · {unit}', [label for label, _ in groups],
                   [(unit, [value for _, value in groups])], temporal, f'H{4 + index * 23}', chart_index=index)
    destination = Path(path)
    with NamedTemporaryFile(dir=destination.parent, suffix='.xlsx', delete=False) as stream:
        temporary = Path(stream.name)
    try:
        workbook.save(temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
