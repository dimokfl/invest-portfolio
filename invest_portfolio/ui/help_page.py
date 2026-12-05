"""User-facing keyboard reference. Add every new explicit shortcut here."""
from PyQt6.QtCore import Qt,pyqtSignal
from PyQt6.QtGui import QShortcut,QKeySequence
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QScrollArea,QFrame,
                            QTabWidget,QTreeWidget,QTreeWidgetItem,QSplitter)
from ui.monitoring_theme import PALETTES

# group, canonical keys, action, scope. Kept independent from user data.
SHORTCUTS=(
 ('Общие',('F1',),'Открыть справку','В любом разделе новой оболочки'),
 ('Общие',('Tab','Shift+Tab'),'Перейти к следующему или предыдущему элементу','Поля, кнопки и другие доступные элементы окна'),
 ('Поиск',('Ctrl+F',),'Перейти в поиск и выделить текущий текст','Счета: текущая вкладка; Справка: поиск команды'),
 ('Поиск',('Escape',),'Очистить поисковый текст','Когда курсор в поле поиска; остальные фильтры сохраняются'),
 ('Таблицы',('Ctrl+C',),'Копировать выбранную строку','Позиции Портфеля и Счетов; вводы и выводы. Только видимые столбцы'),
 ('Таблицы',('Ctrl+Shift+C',),'Копировать строку вместе с заголовками','Те же таблицы; табуляция разделяет столбцы для вставки в Excel'),
 ('Таблицы',('Enter',),'Открыть источник выбранной операции','Таблица вводов и выводов в Счетах'),
 ('Счета: годовой график',('Up','Down'),'Выбрать соседний год','Когда фокус на графике движения денег'),
 ('Счета: годовой график',('Home','End'),'Выбрать первый или последний год','График движения денег; выбранный год становится виден внутри графика'),
 ('Счета: годовой график',('Enter','Space'),'Применить выбранный год','Когда фокус на графике движения денег'),
 ('Счета: годовой график',('Escape',),'Вернуть «Все годы»','Когда фокус на графике; поиск и тип операции сохраняются'),
 ('Доход портфеля',('Left','Right'),'Перейти к соседнему столбику месяца','Когда фокус на гистограмме выплат'),
 ('Доход портфеля',('Enter','Space'),'Показать выплаты выбранного месяца','Когда фокус на гистограмме выплат'),
 ('Календарь инвестора',('Left','Right','Up','Down'),'Выбрать соседнюю дату в текущем месяце','В сетке календаря; вверх и вниз перемещают на неделю. Месяцы меняются кнопками'),
 ('Календарь инвестора',('Enter','Space'),'Показать выплаты выбранного дня','Когда фокус на сетке календаря'),
)
KEY_LABELS={'Escape':'Esc','Space':'Пробел','Up':'↑','Down':'↓','Left':'←','Right':'→'}
BUILD_LABEL = 'Сборка от 5 декабря 2026'

# Раздел, заголовок, описание, подпись ссылки, маршрут.
LESSONS = (
    ('Начало работы', 'Для чего нужен Companion',
     'Companion показывает историю и текущее состояние инвестиционных счетов. Снимки Т-Банка сохраняются на компьютере, поэтому их можно открыть без интернета. Приложение читает данные и не выставляет заявки.',
     'Открыть Главную', 'overview'),
    ('Начало работы', 'Подключить счёт Т-Банка',
     'В «Настройки → Подключения» нажмите «Добавить счёт». Введите токен Т‑Инвестиций с доступом на чтение и выберите счёт, который брокер вернул по токену. Для каждого следующего счёта повторите подключение.',
     'Открыть Подключения', 'broker'),
    ('Начало работы', 'Обновить данные и проверить свежесть',
     'Кнопка «Обновить» запрашивает данные всех подключённых счетов. В окне обновления виден результат по каждому счёту. После ошибки можно повторить загрузку отдельно. Если снимок старше двух часов, Companion при открытом окне проверяет его в фоне. Время на кнопке считается по самому старому доступному снимку. Наведите указатель, чтобы увидеть даты по счетам.',
     'Проверить подключения', 'broker'),
    ('Начало работы', 'Светлая и тёмная темы',
     'Переключатель вверху окна меняет светлый и тёмный режимы. Дополнительные варианты оформления доступны в «Настройки → Окно».',
     'Открыть Настройки', 'settings'),
    ('Экраны', 'Главная',
     'Здесь видны чистые пополнения, операционная прибыль, выплаты, история оценки портфеля, структура активов и ближайшие события. Даты снимков помогут проверить, на какой момент собран итог.',
     'Открыть Главную', 'overview'),
    ('Экраны', 'Счета',
     'Выберите один счёт или все сразу. «Обзор счетов» показывает оценку и состав активов, «Позиции счёта» — бумаги, «Пополнения и выводы» — движение денег за выбранный период.',
     'Открыть Счета', 'accounts'),
    ('Экраны', 'Портфель',
     'Отфильтруйте позиции по классу или счёту и найдите инструмент по названию или тикеру. Выберите строку, чтобы открыть досье бумаги.',
     'Открыть Портфель', 'portfolio'),
    ('Экраны', 'Доход',
     'Сравнивайте выплаченные купоны и дивиденды по месяцам. Выберите календарный год или «На год вперёд». Будущие объявленные выплаты и прогноз дивидендов показаны отдельно. Нажмите на месяц, чтобы раскрыть его выплаты.',
     'Открыть Доход', 'income'),
    ('Экраны', 'Календарь',
     'Выберите дату, чтобы посмотреть полученные и ожидаемые выплаты. Дата зачисления прошедшей выплаты берётся из операции брокера. Будущие даты могут меняться.',
     'Открыть Календарь', 'calendar'),
    ('Экраны', 'Курсы валют',
     'Выберите дату для таблицы официальных курсов Банка России. Рядом доступна история валютных пар. Если курс на дату недоступен, Companion сообщает об этом в разделе.',
     'Открыть Курсы валют', 'fx'),
    ('Отчёты', 'Какие есть отчёты',
     '«Структура портфеля» группирует открытые активы. «Облигации» разбивает выпуски по купону, оферте и амортизации. «История стоимости» показывает оценки по датам. «Доход» разбирает выплаты, «Результат торговли» — сделки и маржу, «Деньги и расходы» — пополнения, комиссии и налоги. Доступные отчёты можно выгрузить кнопкой «В Excel».',
     'Открыть Отчёты', 'analytics'),
    ('Отчёты', 'История и результат по бумаге',
     'Откройте «Отчёты → Результат торговли → История и результат по бумаге». Начните вводить название или тикер, выберите инструмент и счёт. В отчёте видны сделки, выплаты и итог по известным данным, в том числе по закрытым позициям.',
     'Открыть отчёт по бумаге', 'report:instrument_history'),
    ('Отчёты', 'Тепловая карта',
     'Выберите счёт, класс активов и режим изменения «За день» или «С покупки». Площадь плитки зависит от оценки позиции. Позиции без подтверждённой оценки перечислены под картой.',
     'Открыть Тепловую карту', 'report:heatmap'),
    ('Обслуживание', 'Обновить или восстановить приложение',
     'Обновление программы проверяется в «Настройки → Окно». Для обновления положите ZIP и файл .zip.sha256 в папку обновлений и нажмите «Проверить обновление программы». Резервный установщик ставит программу, а локальный профиль хранится отдельно.',
     'Открыть Настройки', 'settings'),
)


class TrainingPage(QWidget):
    route_requested = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Найти в справке, например «отчёт по бумаге»')
        self.search.setAccessibleName('Поиск по обучению')
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        split = QSplitter()
        layout.addWidget(split, 1)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName('Темы обучения')
        split.addWidget(self.tree)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        split.addWidget(scroll)
        split.setSizes([280, 720])
        detail = QWidget()
        panel = QVBoxLayout(detail)
        self.title = QLabel()
        self.title.setObjectName('ScreenTitle')
        self.body = QLabel()
        for label in (self.title, self.body):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            panel.addWidget(label)
        self.link = QPushButton()
        self.link.clicked.connect(self.open_selected)
        panel.addWidget(self.link, alignment=Qt.AlignmentFlag.AlignLeft)
        panel.addStretch()
        scroll.setWidget(detail)
        self.search.textChanged.connect(self.populate)
        self.tree.currentItemChanged.connect(self.show_lesson)
        self.populate()

    def populate(self):
        tokens = self.search.text().casefold().replace('ё', 'е').split()
        tokens = [word for word in tokens if word not in {'как', 'где', 'мне', 'показать', 'посмотреть', 'в'}]
        self.tree.clear()
        groups = {}
        first = None
        for index, (section, heading, description, caption, _) in enumerate(LESSONS):
            searchable = ' '.join((section, heading, description, caption)).casefold().replace('ё', 'е')
            if not all(word in searchable for word in tokens):
                continue
            if section not in groups:
                groups[section] = QTreeWidgetItem(self.tree, [section])
                group = groups[section]
                group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            item = QTreeWidgetItem(groups[section], [heading])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            first = first or item
        if first is not None:
            if tokens:
                self.tree.expandAll()
            else:
                first.parent().setExpanded(True)
            self.tree.setCurrentItem(first)
        else:
            self.show_lesson(None)

    def show_lesson(self, item, _=None):
        index = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        self.link.setVisible(index is not None)
        if index is None:
            self.title.setText('Темы не найдены')
            self.body.setText('Попробуйте название экрана, отчёта или действия.')
            return
        _, title, body, caption, _ = LESSONS[index]
        self.title.setText(title)
        self.body.setText(body)
        self.link.setText(caption)

    def open_selected(self):
        item = self.tree.currentItem()
        index = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if index is not None:
            self.route_requested.emit(LESSONS[index][4])

class HelpPage(QWidget):
    back_requested=pyqtSignal()
    route_requested=pyqtSignal(str)

    def __init__(self,parent=None,*,training=False):
        super().__init__(parent);self.setObjectName('HelpPage');layout=QVBoxLayout(self);layout.setContentsMargins(26,20,26,18);layout.setSpacing(9)
        heading=QHBoxLayout();title=QLabel('Справка');title.setObjectName('ScreenTitle');heading.addWidget(title);heading.addStretch()
        self.back_button=QPushButton('Вернуться');self.back_button.clicked.connect(self.back_requested);heading.addWidget(self.back_button);layout.addLayout(heading)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        shortcuts = QWidget()
        self.tabs.addTab(shortcuts,'Горячие клавиши')
        self.training = TrainingPage() if training else None
        if self.training is not None:
            self.training.route_requested.connect(self.route_requested)
            self.tabs.addTab(self.training,'Обучение')
            build = QLabel(BUILD_LABEL)
            build.setObjectName('Muted')
            layout.addWidget(build)
        layout=QVBoxLayout(shortcuts)
        intro=QLabel('Сочетания клавиш зависят от активного поля или графика.');intro.setObjectName('Muted');intro.setWordWrap(True);layout.addWidget(intro)
        self.search=QLineEdit();self.search.setPlaceholderText('Найти команду или раздел, например Ctrl+C или календарь');self.search.setClearButtonEnabled(True);layout.addWidget(self.search)
        self.count=QLabel();self.count.setObjectName('Muted');layout.addWidget(self.count)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setFrameShape(QFrame.Shape.NoFrame);layout.addWidget(self.scroll,1)
        content=QWidget();stack=QVBoxLayout(content);stack.setContentsMargins(0,0,10,0);stack.setSpacing(8);self._rows=[];self._groups={}
        for group,keys,action,scope in SHORTCUTS:
            if group not in self._groups:
                card=QFrame();card.setObjectName('PortfolioShelf');box=QVBoxLayout(card);box.setContentsMargins(12,8,12,8);box.setSpacing(4)
                label=QLabel(group);label.setStyleSheet('background:transparent;font-size:16px;font-weight:600;');box.addWidget(label);stack.addWidget(card);self._groups[group]=card
            card=self._groups[group];row=QWidget();row.setStyleSheet('background:transparent;');line=QHBoxLayout(row);line.setContentsMargins(0,2,0,2);line.setSpacing(12)
            key=QLabel(' / '.join(KEY_LABELS.get(k,k) for k in keys));key.setObjectName('ShortcutKey');key.setMinimumWidth(150);key.setMaximumWidth(160);key.setWordWrap(True);key.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter);line.addWidget(key)
            description=QLabel(action);description.setWordWrap(True);line.addWidget(description,4)
            where=QLabel(scope);where.setObjectName('Muted');where.setWordWrap(True);line.addWidget(where,5);card.layout().addWidget(row);self._rows.append((group,keys,action,scope,row))
        self.empty=QLabel('Команды не найдены. Измените поиск или нажмите Esc в поле поиска.');self.empty.setObjectName('Muted');self.empty.setWordWrap(True);stack.addWidget(self.empty);stack.addStretch();self.scroll.setWidget(content)
        self.search.textChanged.connect(self._filter)
        self.find_shortcut=QShortcut(QKeySequence(QKeySequence.StandardKey.Find),self);self.find_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);self.find_shortcut.activated.connect(self.focus_search)
        self.clear_shortcut=QShortcut(QKeySequence('Escape'),self.search);self.clear_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut);self.clear_shortcut.activated.connect(self.search.clear)
        self._filter()
    def focus_search(self):
        field = self.training.search if self.training is not None and self.tabs.currentWidget() is self.training else self.search
        field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        field.selectAll()
    def visible_commands(self):return sum(not row.isHidden() for *_,row in self._rows)
    def _filter(self,*_):
        query=''.join(self.search.text().casefold().split());groups=set()
        for group,keys,action,scope,row in self._rows:
            match=query in ''.join((group+' '+' '.join(keys)+' '+' '.join(KEY_LABELS.get(k,k) for k in keys)+' '+action+' '+scope).casefold().split());row.setVisible(match)
            if match:groups.add(group)
        for group,card in self._groups.items():card.setVisible(group in groups)
        total=self.visible_commands();self.count.setText('Команды: '+str(total)+' из '+str(len(SHORTCUTS)));self.empty.setVisible(not total)
    def set_theme(self,theme):
        colors=PALETTES[theme];self.setStyleSheet('QLabel#ShortcutKey {background:'+colors['header']+';color:'+colors['text']+';border:1px solid '+colors['border']+';border-radius:4px;padding:4px;}')
