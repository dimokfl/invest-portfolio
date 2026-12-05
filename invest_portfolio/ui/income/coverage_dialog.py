"""Owner-facing explanation of the assumptions and omissions in a forecast."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QDialog,QVBoxLayout,QLabel,QLineEdit,QTableWidget,QTableWidgetItem,QHeaderView,QDialogButtonBox,QCheckBox,QTabWidget
from features.income.coverage import forecast_coverage

class ForecastCoverageDialog(QDialog):
    def __init__(self,data,account=None,kind=None,parent=None,period_start=None,period_end=None):
        super().__init__(parent);self.setWindowTitle('Покрытие прогноза');self.resize(1120,640)
        self.setStyleSheet('QDialog {background:#111b29;} QLabel,QCheckBox {color:#e5edfa;} QLineEdit,QTableWidget {background:#172334;color:#e5edfa;selection-background-color:#264958;} QHeaderView::section {background:#223248;color:#e5edfa;padding:8px;} QPushButton {padding:8px 16px;} QTabWidget::pane {border:1px solid #33445b;} QTabBar::tab {background:#223248;color:#e5edfa;padding:9px;} QTabBar::tab:selected {background:#31586b;}')
        self.rows=forecast_coverage(data,account,kind)
        layout=QVBoxLayout(self)
        included=sum(row.included for row in self.rows)
        title=QLabel(f'В сценарий включено {included} из {len(self.rows)} позиций с положительным остатком')
        title.setStyleSheet('font-size:19px;font-weight:600;');title.setWordWrap(True);layout.addWidget(title)
        note=QLabel('Это охват позиций по счетам, а не доля стоимости портфеля. Опубликованные суммы и расчётные оценки различаются в календаре. Дата и сумма могут измениться; отсутствие прогноза не означает нулевой доход. Перечень относится к текущим остаткам, независимо от выбранного периода отчёта.')
        note.setWordWrap(True);layout.addWidget(note)
        self.search=QLineEdit();self.search.setPlaceholderText('Поиск по активу, счёту или причине');layout.addWidget(self.search)
        self.only_missing=QCheckBox('Показать только позиции без прогноза');layout.addWidget(self.only_missing)
        self.table=QTableWidget(len(self.rows),7)
        self.table.setHorizontalHeaderLabels(['Актив','Счёт','Выплата','Статус','Метод / причина','Количество','Остатки на'])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);self.table.setWordWrap(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        for index,row in enumerate(self.rows):
            values=[row.name,row.account,row.kind,'Оценка' if row.included else 'Нет прогноза',row.method+'\n'+row.reason,str(row.quantity),row.position_date.strftime('%d.%m.%Y') if row.position_date else 'Старый учёт']
            for column,value in enumerate(values):
                item=QTableWidgetItem(value);item.setToolTip(value)
                if column==3:item.setForeground(QColor('#65d4c6' if row.included else '#e4bb78'))
                self.table.setItem(index,column,item)
        header=self.table.horizontalHeader();header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);header.setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
        self.table.resizeRowsToContents()
        self.tabs=QTabWidget();self.tabs.addTab(self.table,'Позиции')
        unknown=[row for row in getattr(data,'published_unknown',()) if (account is None or row['account']==account) and (kind is None or kind=='Купон') and (period_start is None or row['day']>=period_start) and (period_end is None or row['day']<period_end)]
        self.unknown_rows=unknown
        self.unknown_table=QTableWidget(len(unknown),4)
        self.unknown_table.setHorizontalHeaderLabels(['Дата по графику','Актив','Счёт','Почему не входит в сумму'])
        self.unknown_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);self.unknown_table.verticalHeader().setVisible(False)
        for index,row in enumerate(sorted(unknown,key=lambda row:(row['day'],row['name'],row['account']))):
            for column,value in enumerate((row['day'].strftime('%d.%m.%Y'),row['name'],row['account'],row['reason'])):
                item=QTableWidgetItem(value);item.setToolTip(row['source']+'\nЗагружено: '+row['fetched_at']);self.unknown_table.setItem(index,column,item)
        self.unknown_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.unknown_table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.unknown_table,f'Не включены в сумму: {len(unknown)}')
        if period_start and period_end:self.tabs.setTabToolTip(1,f'Период: {period_start:%d.%m.%Y} — {period_end:%d.%m.%Y} (конец не включён). Эти даты не участвуют в гистограмме и среднем доходе.')
        layout.addWidget(self.tabs,1)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.search.textChanged.connect(self.apply_filter);self.only_missing.toggled.connect(self.apply_filter)
    def apply_filter(self,*args):
        text=self.search.text().casefold().strip()
        for index,row in enumerate(self.rows):
            haystack=' '.join((row.name,row.account,row.kind,row.method,row.reason)).casefold()
            self.table.setRowHidden(index,(self.only_missing.isChecked() and row.included) or text not in haystack)
        for index in range(self.unknown_table.rowCount()):
            haystack=' '.join(self.unknown_table.item(index,col).text() for col in range(4)).casefold()
            self.unknown_table.setRowHidden(index,text not in haystack)
