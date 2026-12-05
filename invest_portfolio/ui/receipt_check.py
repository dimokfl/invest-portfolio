"""Read-only reconciliation list. No fuzzy assignment or editing buttons."""
from PyQt6.QtWidgets import QDialog,QVBoxLayout,QLabel,QTableWidget,QTableWidgetItem,QHeaderView,QDialogButtonBox
from PyQt6.QtCore import Qt
from pathlib import Path


class ReceiptCheckDialog(QDialog):
    def __init__(self,rows,parent=None,*,positions=()):
        super().__init__(parent);self.setWindowTitle('Сверка фактических выплат');self.resize(1050,520)
        layout=QVBoxLayout(self)
        note=QLabel('Эти поступления включены в сумму полученных выплат. Их связь с бумагой в портфеле ещё не установлена. Результат торговли и общий финансовый результат показаны по сопоставленной части истории.');note.setWordWrap(True);layout.addWidget(note)
        table=QTableWidget(len(rows),6);table.setHorizontalHeaderLabels(['Дата','Бумага','Счёт','Выплата','Сумма, ₽','Источник'])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);table.verticalHeader().hide();table.setAlternatingRowColors(True)
        for i,row in enumerate(sorted(rows,key=lambda r:(r.day,r.name))):
            for col,value in enumerate((row.day.strftime('%d.%m.%Y'),row.name,row.account,row.kind,f'{row.amount:,.2f}'.replace(',',' ').replace('.',','),(Path(row.source_ref.split(' · ')[0]).name+' · '+row.source_ref.split(' · ',1)[1]) if ' · ' in row.source_ref else row.source_ref)):
                item=QTableWidgetItem(value);item.setToolTip(row.note+'\n'+row.source_ref)
                if col==4:item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                table.setItem(i,col,item)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch);table.horizontalHeader().setSectionResizeMode(5,QHeaderView.ResizeMode.Fixed);table.setColumnWidth(5,250)
        layout.addWidget(table,1)
        if positions:
            caption=QLabel('Позиции в отчёте без подтверждённой истории операций в портфеле. Количество относится к дате отчёта; текущая цена ещё не установлена.');caption.setWordWrap(True);layout.addWidget(caption)
            missing=QTableWidget(len(positions),4);missing.setHorizontalHeaderLabels(['Бумага','ISIN','Количество','На дату'])
            missing.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);missing.verticalHeader().hide();missing.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            for i,position in enumerate(positions):
                for col,value in enumerate((position['name'],position['isin'],position['quantity'],position['through'])):
                    item=QTableWidgetItem(str(value));item.setToolTip(str(value));missing.setItem(i,col,item)
            layout.addWidget(missing,1)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть');buttons.rejected.connect(self.reject);layout.addWidget(buttons)
