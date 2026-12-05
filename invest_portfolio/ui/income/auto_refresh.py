"""Nonblocking refresh controller; last good data stays visible on failure."""
from datetime import datetime,timezone
from pathlib import Path
import threading,time
from PyQt6.QtCore import QObject,QTimer,pyqtSignal
from PyQt6.QtWidgets import QLabel
from features.income.auto_refresh import due_codes,refresh_codes
from features.income.snapshot_data import SnapshotData

class AutoRefreshController(QObject):
    progress=pyqtSignal(int,int)
    finished=pyqtSignal(int,int)
    def __init__(self,reports,data,cache_path):
        super().__init__(reports);self.reports=reports;self.data=data;self.path=Path(cache_path);self.busy=False;self.retry_at=0
        self.labels=[]
        for index in range(reports.pages.count()):
            page=reports.pages.widget(index);label=QLabel('Графики MOEX: автоматическое обновление включено');label.setWordWrap(True);label.setObjectName('Muted')
            page.layout().insertWidget(1,label);self.labels.append(label)
        self.progress.connect(self.on_progress);self.finished.connect(self.on_finished)
        self.timer=QTimer(self);self.timer.setInterval(60000);self.timer.timeout.connect(self.check);self.timer.start();QTimer.singleShot(500,self.check)
    def show_status(self,text):
        for label in self.labels:label.setText(text)
    def check(self):
        if self.busy or time.monotonic()<self.retry_at:return
        codes=due_codes(self.data,datetime.now(timezone.utc))
        if not codes:
            self.show_status('Графики MOEX актуальны · обновление каждые 6 часов. Остатки счетов — по брокерскому отчёту.');return
        self.busy=True;self.show_status('Обновляем графики MOEX в фоне · сохранённые данные доступны')
        def run():
            try:
                result=refresh_codes(codes,self.path,lambda done,total:self.progress.emit(done,total),fallback_cache=self.data.published_coupon_cache)
            except Exception:result=(0,len(codes))
            try:self.finished.emit(*result)
            except RuntimeError:pass  # The owner may close the window during a network request.
        threading.Thread(target=run,daemon=True,name='income-public-refresh').start()
    def on_progress(self,done,total):self.show_status(f'Обновляем графики MOEX: {done} из {total} · календарь доступен')
    def on_finished(self,success,failed):
        self.busy=False
        try:
            updated=self.reports.read_data() if hasattr(self.reports,'read_data') else SnapshotData(self.data.path,self.data.today,coupon_cache_path=self.path,allow_application_db=self.data.allow_application_db,fx_book=self.data.fx_book,paid_references=self.data.paid_references)
            for index in range(self.reports.pages.count()):
                page=self.reports.pages.widget(index);page.data=updated;page.refresh()
            self.data=updated
        except Exception:
            failed=max(failed,1)
        self.retry_at=time.monotonic()+(900 if failed else 60)
        if failed:self.show_status(f'MOEX: обновлено {success}, не удалось {failed}. Сохранённые графики доступны; повтор через 15 минут.')
        else:self.show_status(f'Графики MOEX обновлены: {success} · следующие изменения проверим автоматически. Остатки — по отчёту.')
