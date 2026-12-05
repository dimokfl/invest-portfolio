"""Универсальный экспорт QTableWidget в Excel (.xlsx)."""
import re
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from PyQt6.QtWidgets import QFileDialog, QMessageBox
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, Alignment


class _NoVisibleColumnsError(ValueError):
    pass


def _parse_number(text: str):
    """Строка -> число (int/float) или None, если не получилось.
    Строки с '%' оставляем как есть (проценты), чтобы не терять знак."""
    if not text:
        return None
    s = text.strip()
    if '%' in s:
        return None
    s = s.replace('₽', '').replace(' ', '').replace('\u00a0', '')
    if not s:
        return None
    try:
        value = float(s) if '.' in s else int(s)
        return value if isinstance(value, int) or math.isfinite(value) else None
    except ValueError:
        return None


def _extract_account_name(text: str):
    """Из заголовка '━━━ Счёт: Основной · ... ━━━' вытаскивает 'Основной'."""
    if 'Счёт:' not in text:
        return None
    part = text.split('Счёт:', 1)[1]
    for sep in ('·', '━'):
        if sep in part:
            part = part.split(sep, 1)[0]
    return part.strip()


def _append_values(ws, values):
    """Export displayed strings literally, including '=' and Excel error tokens."""
    cells = []
    for value in values:
        cell = WriteOnlyCell(ws, value=value)
        if isinstance(value, str):
            cell.data_type = 's'
            cell.number_format = '@'
        cells.append(cell)
    ws.append(cells)


def _worksheet_title(name):
    title = re.sub(r'[\\/*?:\[\]]', '_', str(name)).strip().strip("'")
    return (title[:28].rstrip("'") or 'Данные')


def _save_workbook(wb, destination):
    """Replace only after successful serialization and flush in the same folder."""
    destination = Path(destination)
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, prefix='.investments-export-',
                                suffix='.xlsx', delete=False) as stream:
            temporary = Path(stream.name)
            # Own the handle even if workbook serialization raises on Windows.
            wb.save(stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(destination)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # Cleanup must not hide the serialization/replacement failure.
                pass


def _dump_table(ws, table, with_accounts: bool):
    """Пишет в лист ws содержимое QTableWidget."""
    visible_cols = [c for c in range(table.columnCount())
                    if not table.isColumnHidden(c)]
    if not visible_cols:
        raise _NoVisibleColumnsError()

    # Заголовки
    headers = []
    for c in visible_cols:
        it = table.horizontalHeaderItem(c)
        headers.append(it.text() if it else '')
    if with_accounts:
        headers = ['Счёт'] + headers

    _append_values(ws, headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal='center', vertical='center')

    current_account = ''
    for r in range(table.rowCount()):
        first_visible = visible_cols[0]
        colspan = table.columnSpan(r, first_visible)

        # Строка-заголовок блока (спан > 1) — запоминаем счёт и пропускаем
        if with_accounts and colspan > 1:
            it = table.item(r, first_visible)
            text = it.text() if it else ''
            acc = _extract_account_name(text)
            if acc:
                current_account = acc
            continue

        row_data = []
        if with_accounts:
            row_data.append(current_account)
        for c in visible_cols:
            it = table.item(r, c)
            text = it.text() if it else ''
            num = _parse_number(text)
            row_data.append(num if num is not None else text)
        _append_values(ws, row_data)

    # Автоширина столбцов
    for col_idx in range(1, len(headers) + 1):
        letter = ws.cell(row=1, column=col_idx).column_letter
        max_len = len(str(headers[col_idx - 1]))
        for row_idx in range(2, ws.max_row + 1):
            v = ws.cell(row=row_idx, column=col_idx).value
            if v is not None:
                max_len = max(max_len, len(str(v)))
        ws.column_dimensions[letter].width = min(max_len + 3, 55)


def export_page_to_excel(main_table, parent=None,
                         default_name='export',
                         ops_table=None):
    """
    Экспортирует одну или две таблицы в .xlsx.
    main_table — основная таблица страницы (счета/акции/…)
    ops_table  — таблица операций (если есть); выгрузится
                 на второй вкладке с разворотом счёта в отдельный столбец.
    Возвращает True, если файл сохранён.
    """
    path, _ = QFileDialog.getSaveFileName(
        parent, "Экспорт в Excel",
        f"{default_name}.xlsx",
        "Excel (*.xlsx)")
    if not path:
        return False
    if not path.lower().endswith('.xlsx'):
        path += '.xlsx'

    wb = None
    try:
        wb = Workbook()
        ws1 = wb.active
        ws1.title = _worksheet_title(default_name)
        _dump_table(ws1, main_table, with_accounts=False)

        if ops_table is not None and ops_table.rowCount() > 0:
            ws2 = wb.create_sheet('Операции')
            _dump_table(ws2, ops_table, with_accounts=True)

        _save_workbook(wb, path)
    except _NoVisibleColumnsError:
        QMessageBox.warning(parent, 'Экспорт в Excel',
                            'В одной из таблиц нет видимых столбцов. '
                            'Включите хотя бы один столбец. Прежний файл не заменён.')
        return False
    except PermissionError:
        QMessageBox.critical(parent, 'Ошибка экспорта',
                             'Не удалось записать файл. Закройте его в Excel и проверьте '
                             'доступ к выбранной папке. Прежний файл не заменён.')
        return False
    except Exception:
        # Exception text may contain private cell values; do not display it.
        QMessageBox.critical(parent, 'Ошибка экспорта',
                             'Не удалось подготовить или сохранить Excel-файл. Проверьте данные, '
                             'свободное место и доступ к папке. Прежний файл не заменён.')
        return False
    finally:
        if wb is not None:
            wb.close()
    return True
