"""Small shared palette for the new monitoring shell; dark is the default."""
from string import Template
from ui.horizon import palette as horizon_palette,is_horizon,stylesheet as horizon_stylesheet

PALETTES={
 'dark':{'bg':'#111720','panel':'#18212d','alternate':'#1c2735','header':'#223044',
         'text':'#e5edf8','muted':'#acbad0','border':'#34445a','placeholder':'#91a1b9',
         'selected':'#294c75','selected_text':'#f1f6ff','accent':'#90bcff','hover':'#25364d',
         'sidebar':'#0d141e','nav_text':'#b7c7de','nav_disabled':'#7e8fa8','nav_selected':'#254a77',
         'positive':'#91c4ff','negative':'#f4b777'},
 'light':{'bg':'#f4f6f9','panel':'#ffffff','alternate':'#f5f8fc','header':'#eaf0f7',
          'text':'#19283e','muted':'#586d88','border':'#cdd8e7','placeholder':'#6f8097',
          'selected':'#dceaff','selected_text':'#15355d','accent':'#205da9','hover':'#e8f0fb',
          'sidebar':'#142239','nav_text':'#c8d7ec','nav_disabled':'#8c9db6','nav_selected':'#284f85',
          'positive':'#155aa9','negative':'#a95410'},
}

_CSS=Template('''
QWidget {font-family:"Segoe UI";font-size:10pt;color:$text;background:$bg;}
QFrame#Navigation {background:$sidebar;border:0;}
QFrame#Navigation QLabel {background:transparent;color:$nav_text;}
QFrame#Navigation QLabel#Brand {font-size:19pt;font-weight:700;color:#f1f5fb;padding:12px 8px;}
QFrame#Navigation QPushButton {background:transparent;color:$nav_text;border:0;text-align:left;padding:13px 16px;border-radius:4px;}
QFrame#Navigation QPushButton:checked {background:$nav_selected;color:#ffffff;font-weight:600;}
QFrame#Navigation QPushButton:disabled {color:$nav_disabled;}
QLabel#ScreenTitle {font-size:25pt;font-weight:700;}
QLabel#Muted {color:$muted;}
QLabel#Badge {background:$header;color:$accent;border-radius:4px;padding:8px 12px;}
QFrame#SummaryCard {background:$panel;border:1px solid $border;border-radius:5px;}
QFrame#SummaryCard QLabel {background:transparent;}
QLabel#CardValue {font-size:22pt;font-weight:650;}
QComboBox,QLineEdit {background:$panel;border:1px solid $border;border-radius:4px;padding:9px;min-height:20px;selection-background-color:$selected;selection-color:$selected_text;}
QLineEdit {placeholder-text-color:$placeholder;}
QComboBox::drop-down {border:0;width:24px;}
QComboBox QAbstractItemView {background:$panel;color:$text;border:1px solid $border;selection-background-color:$selected;selection-color:$selected_text;}
QPushButton {background:$panel;border:1px solid $border;border-radius:4px;padding:9px 12px;}
QPushButton:hover {background:$hover;}
QPushButton:disabled {color:$placeholder;}
QTabBar::tab {background:transparent;color:$muted;padding:12px 17px;border-bottom:3px solid transparent;}
QTabBar::tab:selected {color:$accent;border-bottom:3px solid $accent;font-weight:600;}
QTreeWidget {background:$panel;alternate-background-color:$alternate;border:1px solid $border;border-radius:4px;selection-background-color:$selected;selection-color:$selected_text;}
QTreeWidget::item {padding:9px 5px;}
QHeaderView::section {background:$header;color:$muted;border:0;border-bottom:1px solid $border;padding:10px 5px;font-weight:600;}
QPlainTextEdit {background:$panel;border:1px solid $border;border-radius:4px;padding:12px;selection-background-color:$selected;selection-color:$selected_text;}
QTabWidget::pane {border:1px solid $border;background:$panel;}
QWidget#PositionDetails QTabBar::tab {padding:6px 12px;}
QToolTip {background:$header;color:$text;border:1px solid $border;padding:5px;}
QSplitter::handle {background:transparent;width:12px;}
QScrollBar:vertical {background:$panel;width:11px;margin:0;}
QScrollBar:horizontal {background:$panel;height:11px;margin:0;}
QScrollBar::handle:vertical {background:$border;min-height:24px;border-radius:4px;}
QScrollBar::handle:horizontal {background:$border;min-width:24px;border-radius:4px;}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
''')


THEME_NAMES={'dark':'Базовая тёмная','light':'Светлая','terminal':'Терминал · крупный',
             'contour':'Контур · командный пульт','atlas':'Атлас · карточки активов','dossier':'Досье · обзор бумаги'}

def _dark_variant(bg,panel,alternate,header,text,muted,border,accent,selected,sidebar):
    return {**PALETTES['dark'],'bg':bg,'panel':panel,'alternate':alternate,'header':header,
            'text':text,'muted':muted,'border':border,'accent':accent,'selected':selected,'sidebar':sidebar,
            'nav_selected':selected,'hover':header,'placeholder':muted,'nav_text':muted,
            'nav_disabled':muted,'selected_text':text,'positive':'#9bc7ff','negative':'#ffc18a'}


PALETTES.update({
 'terminal':_dark_variant('#090d0d','#0e1718','#122021','#193031','#e3f7f4','#a6c8c3','#426863','#8de4d5','#20423e','#060909'),
 'contour':_dark_variant('#111418','#181e25','#181e25','#28323e','#f0f6fd','#b4c4d5','#4d6178','#b8ddff','#294761','#0b1016'),
 'atlas':_dark_variant('#11101a','#222033','#222033','#302c46','#f4f0ff','#c7bada','#685b85','#d0b8ff','#44365f','#0c0b13'),
 'dossier':_dark_variant('#171713','#20211b','#27291f','#343828','#f6f5e9','#c7cbb4','#6c7454','#d6e3a4','#39472c','#10110d'),
})

_SHELF=Template("""
QFrame#PortfolioShelf {background:$panel;border:1px solid $border;border-radius:14px;}
QFrame#PortfolioShelf QFrame#ShelfMetric,QFrame#PortfolioShelf QLabel {background:transparent;}
QFrame#PortfolioShelf QLabel#ShelfCaption {font-size:10pt;color:$muted;}
QFrame#PortfolioShelf QLabel#ShelfValue {font-size:17pt;font-weight:600;color:$text;}
QFrame#PortfolioShelf QLabel#ShelfPrimary {font-size:21pt;font-weight:600;color:$text;}
""")

_EXTRA=Template("""
QComboBox:focus,QLineEdit:focus,QPushButton:focus {border:1px solid $accent;}
QLabel#SecurityTitle {font-size:14pt;font-weight:650;color:$accent;}
QWidget#PositionSummary QLabel,QFrame#ResultTile QLabel,QFrame#MetricTile QLabel,QFrame#DossierBand QLabel {background:transparent;}
QLabel#ResultCaption {font-size:10pt;color:$muted;}
QLabel#ResultValue {font-size:21pt;font-weight:650;color:$text;}
QFrame#MetricTile {background:$panel;border:1px solid $border;border-radius:10px;}
QLabel#MetricValue {font-size:22pt;font-weight:650;color:$accent;}
QLabel#MetricCaption {font-size:10pt;color:$muted;}
QFrame#ResultTile {background:$panel;border:1px solid $border;border-radius:8px;}
QFrame#TopNavigation {background:$sidebar;border-bottom:1px solid $border;}
QFrame#TopNavigation QLabel#Brand {font-size:18pt;font-weight:700;color:$accent;}
QFrame#TopNavigation QPushButton {border:0;background:transparent;}
QFrame#TopNavigation QPushButton:checked {background:$selected;color:$text;}
QFrame#DossierBand {background:$panel;border-top:2px solid $accent;border-bottom:1px solid $border;}
QWidget#PositionSummary {background:transparent;}
""")

_SKINS={
 'terminal':"""
QWidget {font-size:12pt;}
QTreeWidget,QHeaderView::section {font-family:"Consolas";font-size:12pt;}
QTreeWidget::item {padding:10px 7px;}
QHeaderView::section {padding:11px 7px;border-right:1px solid $border;}
QComboBox,QLineEdit,QPushButton,QTreeWidget {border-radius:0;}
QFrame#Navigation QPushButton {font-size:11pt;border-radius:0;padding:13px 14px;}
QFrame#Navigation QLabel {font-size:10pt;}
QLabel#ScreenTitle {font-size:30pt;}
QTabBar::tab {padding:10px 16px;border:1px solid transparent;border-radius:0;}
QTabBar::tab:selected {background:$header;border:1px solid $accent;}
QWidget#PositionSummary {border:1px solid $accent;}
""",
 'contour':"""
QWidget {font-size:11pt;}
QLabel#ScreenTitle {font-size:29pt;font-weight:650;}
QComboBox,QLineEdit,QPushButton {border-radius:3px;}
QTreeWidget {border-radius:0;gridline-color:$border;}
QTreeWidget::item {padding:10px 8px;border-bottom:1px solid $border;}
QHeaderView::section {font-size:10pt;border-right:1px solid $border;}
QTreeWidget#PortfolioTable {border-left:3px solid $accent;}
QTabBar::tab {border-radius:0;border:0;padding:10px 20px;}
QTabBar::tab:selected {background:$selected;border-bottom:3px solid $accent;}
QFrame#ResultTile {border-radius:0;border-left:3px solid $accent;}
""",
 'atlas':"""
QWidget {font-size:11pt;}
QLabel#ScreenTitle {font-size:33pt;font-weight:650;}
QComboBox,QLineEdit,QPushButton {border-radius:14px;padding:10px;}
QFrame#Navigation QPushButton {border-radius:12px;padding:14px 12px;}
QFrame#Navigation QPushButton:checked {border-left:3px solid $accent;}
QTreeWidget#PortfolioTable {border:0;background:$bg;border-radius:0;}
QTreeWidget#PortfolioTable::item {background:$panel;border-top:1px solid $border;border-bottom:8px solid $bg;padding:12px 8px;}
QTreeWidget#PortfolioTable::item:selected {background:$selected;border-top:1px solid $accent;}
QTreeWidget#PortfolioTable QHeaderView::section {background:$bg;border:0;padding:10px 8px;}
QTabBar::tab {border:0;border-radius:15px;padding:11px 18px;}
QTabBar::tab:selected {background:$header;border:0;}
QWidget#PositionSummary {border:1px solid $border;border-radius:14px;}
QFrame#ResultTile {border-radius:12px;}
QLabel#SecurityTitle {font-size:17pt;}
""",
 'dossier':"""
QWidget {font-size:11pt;}
QLabel#ScreenTitle {font-family:"Georgia";font-size:32pt;font-weight:400;}
QLabel#SecurityTitle {font-family:"Georgia";font-size:22pt;font-weight:400;}
QComboBox,QLineEdit,QPushButton {border-radius:2px;}
QFrame#Navigation QPushButton {border-radius:0;padding:13px 14px;}
QFrame#Navigation QPushButton:checked {border-left:3px solid $accent;}
QTreeWidget#PortfolioTable {border:0;border-top:2px solid $accent;border-radius:0;}
QTreeWidget#PortfolioTable::item {padding:13px 8px;border-bottom:1px solid $border;}
QHeaderView::section {background:$bg;border-bottom:1px solid $accent;font-weight:650;}
QTabBar::tab {border-radius:0;padding:10px 18px;}
QTabBar::tab:selected {border-bottom:2px solid $accent;}
QFrame#ResultTile {border:0;border-left:1px solid $border;border-radius:0;}
QLabel#ResultValue {font-size:22pt;}
""",
}


PALETTES.update({key:horizon_palette(key) for key in ('horizon','horizon_light','horizon_family','horizon_family_light')})
PALETTES.update({key:horizon_palette(key) for key in ('companion_light','companion','archive_light','archive')})
THEME_NAMES.update({'companion_light':'Companion · светлая','companion':'Companion · тёмная',
                    'archive_light':'Archive · светлая','archive':'Archive · тёмная'})
THEME_NAMES.update({'horizon':'ГоризонтСтарый','horizon_light':'ГоризонтСтарый · светлый','horizon_family':'Горизонт','horizon_family_light':'Горизонт · светлый'})

def stylesheet(theme,points=13):
    if is_horizon(theme):return _CSS.substitute(PALETTES[theme])+_SHELF.substitute(PALETTES[theme])+_EXTRA.substitute(PALETTES[theme])+horizon_stylesheet(theme,points)
    colors=PALETTES.get(theme,PALETTES['dark']);base=_CSS.substitute(colors)+_SHELF.substitute(colors)
    styled=base if theme not in _SKINS else base+_EXTRA.substitute(colors)+Template(_SKINS[theme]).substitute(colors)
    points=points if points in (12,13,14,16) else 13
    return styled+f'\nQWidget {{font-size:{points}pt;}} QTreeWidget,QHeaderView::section,QWidget#PositionSummary QLabel {{font-size:{points}pt;}} QTreeWidget::item {{min-height:28px;}}'
