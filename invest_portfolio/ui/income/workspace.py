"""Income screens embedded in the existing application runtime and sidebar."""
from datetime import datetime,timezone,timedelta
from PyQt6.QtCore import QObject,QTimer
from PyQt6.QtWidgets import QScrollArea,QLabel
from features.income.application_service import IncomeApplicationService
from .snapshot_reports import SnapshotReportPage
from . import redesign,preview

class PageCollection:
    def __init__(self,pages):self.items=pages
    def count(self):return len(self.items)
    def widget(self,index):return self.items[index]

class IncomeScrollPage(QScrollArea):
    income_report=True
    def __init__(self,content):
        super().__init__();self.setWidgetResizable(True);self.setWidget(content)
        self.setStyleSheet('QScrollArea {background:#0d131d;border:0;}')
    def refresh(self):self.widget().refresh()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self.widget(),'shared_shelf'):QTimer.singleShot(0,self.widget().shared_shelf.fit)

class IncomeWorkspace(QObject):
    def set_logo_provider(self,provider):
        for page in self.pages.items:page.logo_provider=provider
        self.refresh_logos()

    def refresh_logos(self):
        from .presentation import apply_payment_branding
        for page in self.pages.items:
            if hasattr(page,'_visual_theme'):apply_payment_branding(page,page._visual_theme)

    def set_visual_theme(self,theme,pixels=17):
        from ui.horizon import apply_surface
        for screen,page in zip(self.screens,self.pages.items):
            page._visual_theme=theme;page._visual_px=pixels
            apply_surface(screen,theme,pixels);apply_surface(page,theme,pixels)
            from ui.metric_shelf import update_income_shelf
            update_income_shelf(page,theme)
            from .presentation import update_income_presentation
            update_income_presentation(page,theme)

    def read_data(self):
        return self.service.load_snapshot()

    def reload_rates(self):
        data=self.read_data();self.data=data
        for page in self.pages.items:page.data=data;page.today=data.today;page.refresh()
        self.show_fx_notice(data)

    def show_fx_notice(self,data):
        text=('Валютные прогнозы: курс ЦБ на '+data.fx_book.effective_date.strftime('%d.%m.%Y') if data.fx_book else 'Валютные прогнозы: сохранённого курса нет')+' · плавающие купоны — по последней выплате на бумагу'
        for label in self.fx_notices:label.setText(text)

    def __init__(self,context,parent,*,enable_auto_refresh=True):
        super().__init__(parent)
        cache=context.config.data_dir/'income-cache'/'income-public-cache.sqlite3'
        self.context=context;self.cache_path=cache;self.service=IncomeApplicationService(context)
        data=self.read_data();self.data=data;today=data.today
        for catalog in (redesign.STATUSES,preview.STATUSES):
            catalog['received']=('Получено','#2DD4BF');catalog['announced']=('Сумма известна','#60A5FA');catalog['principal']=('Возврат номинала','#C8D0DA')
        self.pages=PageCollection([SnapshotReportPage('income',today,data),SnapshotReportPage('calendar',today,data)])
        self.fx_notices=[]
        for page in self.pages.items:
            label=QLabel();label.setWordWrap(True);page.layout().insertWidget(1,label);self.fx_notices.append(label)
        self.show_fx_notice(data)
        self.screens=[IncomeScrollPage(page) for page in self.pages.items]
        if enable_auto_refresh and not context.config.offline and not context.config.read_only:
            cache.parent.mkdir(parents=True,exist_ok=True)
            from .auto_refresh import AutoRefreshController
            self.auto_refresh=AutoRefreshController(self,data,cache)
