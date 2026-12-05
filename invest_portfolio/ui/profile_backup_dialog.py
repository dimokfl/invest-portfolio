"""User-facing profile recovery; source edits/refresh are paused by modal ownership."""
from datetime import datetime
from pathlib import Path
import sys

from PyQt6.QtCore import Qt,QThread,pyqtSignal,QProcess,QTimer
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
    QPushButton,QCheckBox,QLineEdit,QFileDialog,QMessageBox,QTableWidget,
    QTableWidgetItem,QAbstractItemView,QHeaderView,QProgressBar)

from runtime.profile_backup import create_profile_backup,verify_profile_backup,restore_profile_backup
from runtime.secrets import SecretProtectionError


class ProfileJob(QThread):
    outcome=pyqtSignal(object)

    def __init__(self,mode,*,data_dir,archive=None,destination=None,without_secrets=False,parent=None):
        super().__init__(parent)
        self.mode=mode;self.data_dir=data_dir;self.archive=archive
        self.destination=destination;self.without_secrets=without_secrets

    def run(self):
        try:
            if self.mode=='create':check=create_profile_backup(self.data_dir,self.destination)
            elif self.mode=='verify':check=verify_profile_backup(self.archive,without_secrets=self.without_secrets)
            elif self.mode=='restore':check=restore_profile_backup(self.archive,self.destination,without_secrets=self.without_secrets)
            else:raise ValueError('Unknown operation')
            result={'ok':True,'mode':self.mode,'tables':check.tables,
                    'without_secrets':check.secrets_removed,'destination':self.destination}
        except SecretProtectionError:
            result={'ok':False,'reason':'secrets'}
        except FileExistsError:
            result={'ok':False,'reason':'exists'}
        except Exception:
            # Never forward exception strings, settings or credentials to widgets.
            result={'ok':False,'reason':'failed'}
        self.outcome.emit(result)


class ProfileBackupDialog(QDialog):
    def __init__(self,context,parent=None):
        super().__init__(parent)
        self.context=context;self._worker=None;self.last_result=None;self.last_restored_path=None
        self._archive=None
        self.setWindowTitle('Резервные копии профиля');self.resize(850,540)
        layout=QVBoxLayout(self)
        automatic=bool(context.settings.get('backup_on_startup',True))
        header=QLabel('Автоматическое копирование при запуске: '+('включено' if automatic else 'выключено'))
        header.setStyleSheet('font-weight:600;font-size:15px;');layout.addWidget(header)
        hint=QLabel('Ручная копия — на крайний случай. В архив входят база и сохранённые настройки. '
                    'Несохранённые изменения настроек не включаются. Токены защищены учётной записью Windows; '
                    'сама база в архиве не зашифрована.')
        hint.setWordWrap(True);layout.addWidget(hint)
        self.table=QTableWidget(0,3);self.table.setHorizontalHeaderLabels(['Дата файла','Размер','Архив'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selection_changed);layout.addWidget(self.table,1)
        self.archive_label=QLabel('Выберите копию из списка или откройте архив из другой папки.')
        self.archive_label.setWordWrap(True);layout.addWidget(self.archive_label)
        row=QHBoxLayout()
        self.create_button=QPushButton('Создать копию сейчас')
        self.choose_button=QPushButton('Выбрать архив…')
        self.verify_button=QPushButton('Проверить')
        self.restore_button=QPushButton('Восстановить…')
        for button,handler in [(self.create_button,self._create_clicked),(self.choose_button,self._choose_clicked),
                               (self.verify_button,self._verify_clicked),(self.restore_button,self._restore_clicked)]:
            row.addWidget(button);button.clicked.connect(handler)
        layout.addLayout(row)
        self.progress=QProgressBar();self.progress.setRange(0,1);self.progress.setTextVisible(False)
        self.progress.setFixedHeight(12);layout.addWidget(self.progress)
        self.status=QLabel('Готово.');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.preview_checkbox=QCheckBox('Открыть восстановленный профиль сначала без записи и без сети')
        self.preview_checkbox.setChecked(True);layout.addWidget(self.preview_checkbox)
        note=QLabel('Восстановление создаёт новую папку. Текущий профиль не заменяется. '
                    'Восстановленный профиль можно открыть ниже в отдельном окне.')
        note.setWordWrap(True);layout.addWidget(note)
        bottom=QHBoxLayout()
        folder=QPushButton('Папка копий');folder.clicked.connect(self._open_backup_folder);bottom.addWidget(folder)
        self.open_button=QPushButton('Открыть восстановленный профиль');self.open_button.clicked.connect(self._open_restored)
        bottom.addWidget(self.open_button);bottom.addStretch()
        close=QPushButton('Закрыть');close.clicked.connect(self.reject);bottom.addWidget(close)
        layout.addLayout(bottom)
        self._refresh_list();self._set_busy(False)
        if context.config.read_only:self.status.setText('Просмотр без записи: создание и восстановление здесь отключены.')

    def _refresh_list(self):
        self.table.setRowCount(0)
        try:files=sorted(self.context.config.backup_dir.glob('*.ipprofile'),reverse=True)
        except OSError:files=[]
        for path in files:
            try:
                if not path.is_file() or path.is_symlink():continue
                stat=path.stat()
            except OSError:continue
            row=self.table.rowCount();self.table.insertRow(row)
            values=[datetime.fromtimestamp(stat.st_mtime).strftime('%d.%m.%Y %H:%M'),f'{stat.st_size/1024:.1f} КБ',path.name]
            for col,value in enumerate(values):self.table.setItem(row,col,QTableWidgetItem(value))
            self.table.item(row,0).setData(Qt.ItemDataRole.UserRole,str(path))
        self.table.resizeColumnToContents(0);self.table.resizeColumnToContents(1)

    def _selection_changed(self):
        row=self.table.currentRow()
        if row>=0 and self.table.item(row,0):
            self._archive=Path(self.table.item(row,0).data(Qt.ItemDataRole.UserRole))
            self.archive_label.setText(str(self._archive))
        self._set_busy(self._worker is not None)

    def _set_busy(self,busy):
        writable=not self.context.config.read_only
        self.create_button.setEnabled(not busy and writable)
        self.choose_button.setEnabled(not busy);self.table.setEnabled(not busy)
        self.verify_button.setEnabled(not busy and self._archive is not None)
        self.restore_button.setEnabled(not busy and writable and self._archive is not None)
        self.open_button.setEnabled(not busy and self.last_restored_path is not None)
        self.preview_checkbox.setEnabled(not busy)
        self.progress.setRange(0,0 if busy else 1);self.progress.setValue(0)

    def _create_clicked(self):
        name=f'profile_{self.context.clock.now():%Y%m%d_%H%M%S_%f}.ipprofile'
        path,_=QFileDialog.getSaveFileName(self,'Новая копия профиля',str(self.context.config.backup_dir/name),
                                         'Профиль (*.ipprofile)',options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            if not path.lower().endswith('.ipprofile'):path+='.ipprofile'
            self._start_job('create',destination=Path(path))

    def _choose_clicked(self):
        path,_=QFileDialog.getOpenFileName(self,'Выбрать копию профиля',str(self.context.config.backup_dir),'Профиль (*.ipprofile)')
        if path:
            self.table.clearSelection();self._archive=Path(path);self.archive_label.setText(path);self._set_busy(False)

    def _verify_clicked(self):
        if self._archive:self._start_job('verify',archive=self._archive)

    def _restore_clicked(self):
        if not self._archive:return
        options=QDialog(self);options.setWindowTitle('Восстановление в новую папку');options.resize(630,230)
        layout=QVBoxLayout(options)
        text=QLabel('Укажите новую папку: существующие профили не перезаписываются. '
                    'Без токенов можно восстановить данные после смены Windows; подключения потребуется настроить заново.')
        text.setWordWrap(True);layout.addWidget(text)
        target=QLineEdit(str(self.context.config.data_dir.parent/'recovered_profiles'/f'profile_{self.context.clock.now():%Y%m%d_%H%M%S}'))
        row=QHBoxLayout();row.addWidget(target)
        browse=QPushButton('Выбрать место…');row.addWidget(browse);layout.addLayout(row)
        def choose_parent():
            path=QFileDialog.getExistingDirectory(options,'Выбрать родительскую папку',str(Path(target.text()).parent))
            if path:target.setText(str(Path(path)/f'profile_{self.context.clock.now():%Y%m%d_%H%M%S}'))
        browse.clicked.connect(choose_parent)
        without=QCheckBox('Восстановить без токенов и выключить сетевые обновления');layout.addWidget(without)
        buttons=QHBoxLayout();buttons.addStretch()
        cancel=QPushButton('Отмена');cancel.clicked.connect(options.reject);buttons.addWidget(cancel)
        restore=QPushButton('Восстановить');restore.clicked.connect(options.accept);buttons.addWidget(restore);layout.addLayout(buttons)
        if options.exec()==QDialog.DialogCode.Accepted:
            if not target.text().strip():return
            self._start_job('restore',archive=self._archive,destination=Path(target.text().strip()),without_secrets=without.isChecked())

    def _start_job(self,mode,*,archive=None,destination=None,without_secrets=False):
        if self._worker is not None:return False
        if self.context.config.read_only and mode in ('create','restore'):
            QMessageBox.warning(self,'Профиль','Текущий запуск открыт без записи.');return False
        self.last_result=None;self._set_busy(True);self.status.setText('Выполняется операция. Пожалуйста, дождитесь завершения…')
        worker=ProfileJob(mode,data_dir=self.context.config.data_dir,archive=archive,destination=destination,
                          without_secrets=without_secrets,parent=self)
        self._worker=worker;worker.outcome.connect(self._receive_result);worker.finished.connect(self._finished);worker.start()
        return True

    def _receive_result(self,result):self.last_result=result

    def _finished(self):
        worker=self._worker;self._worker=None
        if worker is not None:worker.deleteLater()
        result=self.last_result or {'ok':False,'reason':'failed'}
        self._refresh_list()
        if result['ok']:
            mode=result['mode']
            if mode=='restore':
                self.last_restored_path=Path(result['destination'])
                text='Профиль восстановлен в новую папку. Его можно открыть отдельной кнопкой.'
                if result['without_secrets']:text+=' Токены удалены, обновления отключены.'
            elif mode=='create':
                self._archive=Path(result['destination'])
                self.archive_label.setText(str(self._archive))
                text='Полная копия профиля создана и проверена.'
            else:text=f"Архив проверен: {result['tables']} таблиц. Настройки и токены доступны."
            self.status.setText(text)
        else:
            reason=result.get('reason')
            text=({'exists':'Назначение уже существует. Выберите новое имя файла или новую папку.',
                   'secrets':'Токены недоступны этой учётной записи Windows. Для восстановления только данных явно выберите «без токенов».'}
                  .get(reason,'Операция не выполнена. Проверьте архив и доступ к папке. Существующий профиль не заменён.'))
            self.status.setText(text);QMessageBox.warning(self,'Резервные копии',text)
        self._set_busy(False)

    def _open_restored(self):
        if self._worker is not None or self.last_restored_path is None:return
        args=['--data-dir',str(self.last_restored_path)]
        if self.preview_checkbox.isChecked():args+=['--offline','--read-only']
        root=Path(__file__).resolve().parents[1]
        if not getattr(sys,'frozen',False):args=[str(root/'main.py'),*args]
        ok,_=QProcess.startDetached(sys.executable,args,str(root))
        if not ok:QMessageBox.warning(self,'Профиль','Не удалось открыть отдельное окно приложения.')

    def _open_backup_folder(self):
        folder=self.context.config.backup_dir
        if folder.is_dir():QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:QMessageBox.information(self,'Копии','Папка появится после первого автоматического копирования.')

    def reject(self):
        if self._worker is not None:
            self.status.setText('Дождитесь завершения операции перед закрытием.');return
        super().reject()

    def closeEvent(self,event):
        if self._worker is not None:event.ignore()
        else:super().closeEvent(event)


def show_profile_backups(parent,context):
    window=parent.window()
    if getattr(window,'_market_refresh_worker',None) is not None:
        QMessageBox.information(parent,'Резервные копии','Сейчас обновляются цены. Дождитесь окончания обновления и откройте копии снова.')
        return
    if getattr(window,'_profile_operation_active',False):return
    window._profile_operation_active=True
    try:ProfileBackupDialog(context,window).exec()
    finally:
        window._profile_operation_active=False
        if getattr(window,'_profile_refresh_pending',False):
            window._profile_refresh_pending=False
            QTimer.singleShot(0,window._start_market_refresh)
