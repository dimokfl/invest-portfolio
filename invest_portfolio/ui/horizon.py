"""Approved Horizon tokens, 2491aa6. Presentation only, no data/service imports."""
from string import Template
import re

_PAIRS={
 'app':('#0B1B32','#F3F6FC'),'workspace':('#10233E','#F3F6FC'),'nav':('#08182E','#E9EFF8'),
 'inspector':('#142D4C','#FFFFFF'),'secondary':('#193858','#EDF3FC'),'field':('#102845','#FFFFFF'),
 'text':('#E5EFFF','#152D4E'),'data':('#C5D8F2','#233F63'),'muted':('#A1B9D8','#526985'),
 'border':('#385A80','#9BAFCA'),'divider':('#2C4B6D','#C5D2E3'),'accent':('#87B8FF','#245AC5'),
 'row':('#102846','#FFFFFF'),'alternate':('#142E4F','#F2F6FC'),'hover':('#214B76','#E1EBFC'),
 'selected':('#254F85','#D6E5FF'),'selected_text':('#FFFFFF','#123D82'),'header':('#1B3D66','#DFE9F9'),
 'trade_tab':('#214C7B','#D7E7FF'),'trade_text':('#A8CEFF','#174F9B'),
 'payment_tab':('#214C7B','#D7E7FF'),'payment_text':('#A8CEFF','#174F9B'),
 'positive':('#A6DFCA','#086548'),'negative':('#FFB0BF','#B32E49'),
 'trade_row':('#142E4E','#FFFFFF'),'trade_alternate':('#193858','#EDF4FF'),
 'trade_group':('#234B74','#E0EBFC'),'trade_header':('#23588C','#CFDEF5'),'trade_line':('#426E9B','#92AFD6'),
 'payment_row':('#142E4E','#FFFFFF'),'payment_alternate':('#193858','#EDF4FF'),
 'payment_group':('#234B74','#E0EBFC'),'payment_header':('#23588C','#CFDEF5'),'payment_line':('#426E9B','#92AFD6'),
}
TOKENS={key:{name:pair[index] for name,pair in _PAIRS.items()} for index,key in enumerate(('horizon','horizon_light'))}


# Product-specific Horizon 2.0 appearance map. Legacy `horizon` themes retain
# their original tokens; the family themes move the existing role names onto
# the approved light-glass / graphite surfaces without changing their meaning.
_FAMILY_ROLE_PAIRS={
    'nav':('#E7ECEF','#26394F'),'inspector':('#F8FAFA','#3F546B'),
    'secondary':('#EEF2F3','#394E63'),'field':('#FBFCFC','#30465C'),
    'text':('#1D3958','#EFF5FD'),'data':('#355473','#DCE7F5'),
    'muted':('#59718B','#B8C9DF'),'border':('#CDD8E2','#71849A'),
    'divider':('#D5DEE6','#60758A'),'accent':('#2F68D8','#99BBFF'),
    'row':('#F8FAFA','#3F546B'),'alternate':('#EFF3F5','#394E63'),
    'hover':('#E8EFF5','#49647E'),'selected':('#DFEAF8','#4A6381'),
    'selected_text':('#1A4782','#FFFFFF'),'header':('#E9EFF2','#3B526A'),
    'trade_tab':('#DFEAF8','#49647E'),'trade_text':('#2F68D8','#DCE7F5'),
    'payment_tab':('#DFEAF8','#49647E'),'payment_text':('#2F68D8','#DCE7F5'),
    'positive':('#086548','#A6DFCA'),'negative':('#B32E49','#FFB0BF'),
    'trade_row':('#F8FAFA','#3F546B'),'trade_alternate':('#EEF2F3','#394E63'),
    'trade_group':('#E5EBEF','#49647E'),'trade_header':('#DCE6EC','#3B526A'),
    'trade_line':('#CDD8E2','#71849A'),'payment_row':('#F8FAFA','#3F546B'),
    'payment_alternate':('#EEF2F3','#394E63'),'payment_group':('#E5EBEF','#49647E'),
    'payment_header':('#DCE6EC','#3B526A'),'payment_line':('#CDD8E2','#71849A'),
}
for _theme,_index in (('horizon_family_light',0),('horizon_family',1)):
    _base='horizon_light' if _index==0 else 'horizon'
    TOKENS[_theme]=dict(TOKENS[_base])
    for _role,_pair in _FAMILY_ROLE_PAIRS.items():TOKENS[_theme][_role]=_pair[_index]

from ui.companion import is_archive, is_companion, tokens as companion_tokens
for _theme in ('companion_light','companion','archive_light','archive'):
    _light = _theme.endswith('_light')
    TOKENS[_theme] = companion_tokens(
        TOKENS['horizon_family_light' if _light else 'horizon_family'], _light,
        archive=is_archive(_theme),
    )

def is_family(theme):return theme in ('horizon_family','horizon_family_light') or is_companion(theme)

def is_horizon(theme):return theme in TOKENS


def palette(theme):
    t=TOKENS[theme]
    return dict(bg=t['workspace'],panel=t['row'],alternate=t['alternate'],header=t['header'],text=t['text'],
        muted=t['muted'],border=t['border'],placeholder=t['muted'],selected=t['selected'],selected_text=t['selected_text'],
        accent=t['accent'],hover=t['hover'],sidebar=t['nav'],nav_text=t['data'],nav_disabled=t['muted'],
        nav_selected=t['selected'],positive=t['positive'],negative=t['negative'])


def set_text_font(font,theme,points=13,pixels=17):
    # Qt logical pixels scale with the device ratio; CSS px are not copied as pt.
    if is_horizon(theme):font.setFamily('Segoe UI');font.setPixelSize(pixels if pixels in (16,17,18) else 17)
    else:font.setFamily('Consolas' if theme=='terminal' else 'Segoe UI');font.setPointSize(points)
    return font


_CSS=Template('''
QWidget {font-family:"Segoe UI";font-size:${px}px;color:$text;background:$workspace;}
QMainWindow {background:$app;}
QFrame#Navigation {background:$nav;}
QFrame#Navigation QLabel {font-size:15px;}
QFrame#Navigation QPushButton {font-size:15px;padding:13px 8px;}
QFrame#Navigation QLabel#Brand {color:$text;}
QFrame#Navigation QPushButton:checked {background:$selected;color:$selected_text;border-left:3px solid $accent;}
QLabel#ScreenTitle {font-size:28px;} QLabel#SecurityTitle {font-size:${px}px;font-weight:600;color:$text;}
QLabel#Muted {color:$muted;font-size:15px;}
QComboBox,QLineEdit {background:$field;border:1px solid $border;border-radius:6px;padding:7px 8px;}
QPushButton {border-radius:6px;padding:7px 8px;}
QTabBar::tab {border-radius:5px;padding:7px 12px;border-bottom:3px solid transparent;}
QTabBar::tab:selected {background:$selected;color:$selected_text;border-bottom:3px solid $accent;}
QFrame#PortfolioShelf {background:$secondary;border:1px solid $border;border-radius:16px;}
QFrame#PortfolioShelf QFrame#ShelfMetric,QFrame#PortfolioShelf QLabel {background:transparent;}
QFrame#PortfolioShelf QLabel#ShelfCaption {color:$muted;font-size:15px;}
QFrame#PortfolioShelf QLabel#ShelfValue {font-size:22px;font-weight:600;color:$text;}
QFrame#PortfolioShelf QLabel#ShelfValue[compactAmount="true"] {font-size:18px;}
QFrame#PortfolioShelf QLabel#ShelfPrimary {font-size:22px;font-weight:600;color:$text;}
QWidget#PositionDetails {background:$inspector;border:1px solid $border;border-radius:7px;}
QWidget#PositionDetails QLabel {background:transparent;}
QWidget#PositionDetails QScrollArea,QWidget#PositionSummary {background:$inspector;}
QWidget#PositionSummary QLabel {font-size:${px}px;background:transparent;}
QWidget#PositionSummary QLabel#Muted {font-size:15px;}
QTreeWidget,QTableWidget {background:$row;alternate-background-color:$alternate;color:$data;border:1px solid $border;border-radius:7px;font-size:${px}px;selection-background-color:$selected;selection-color:$selected_text;}
QTreeWidget::item,QTableWidget::item {padding:5px 6px;min-height:0;}
QTreeWidget::item:hover,QTableWidget::item:hover {background:$hover;}
QHeaderView::section {background:$header;color:$data;font-size:16px;padding:6px;border-bottom:1px solid $divider;}
QWidget#PositionDetails QTabBar::tab {border-radius:0;margin:0;border:1px solid $border;border-bottom:3px solid transparent;}
QWidget#PositionDetails QTabBar::tab:first {background:$trade_tab;color:$trade_text;}
QWidget#PositionDetails QTabBar::tab:middle {background:$payment_tab;color:$payment_text;}
QWidget#PositionDetails[compactLedger="true"] QTabBar::tab:last {background:$payment_tab;color:$payment_text;}
QWidget#PositionDetails QTabBar::tab:selected {background:$selected;color:$selected_text;border-bottom:3px solid $accent;font-weight:700;}
QWidget#PositionDetails QTabWidget::pane {border:0;top:-1px;background:$inspector;}
QWidget#PositionDetails QScrollBar:vertical {background:$inspector;width:12px;margin:0 0 0 3px;}
QWidget#PositionDetails QScrollBar::handle:vertical {background:$border;min-height:24px;border-radius:0;}
QFrame#PortfolioShelf QFrame#MetricPair {background:transparent;border-right:1px solid $border;}
QFrame#PortfolioShelf QFrame#MetricPair[lastPair="true"] {border-right:0;}
QTreeWidget#TradesLedger {border-radius:0;background:$trade_row;alternate-background-color:$trade_alternate;border:1px solid $trade_line;}
QTreeWidget#TradesLedger QHeaderView::section {background:$trade_header;border-bottom:1px solid $trade_line;font-size:15px;}
QTreeWidget#PaymentsLedger {border-radius:0;background:$payment_row;alternate-background-color:$payment_alternate;border:1px solid $payment_line;}
QTreeWidget#PaymentsLedger QHeaderView::section {background:$payment_header;border-bottom:1px solid $payment_line;font-size:15px;}
''')


def stylesheet(theme,pixels=17):
    css=_CSS.substitute(**TOKENS[theme],px=pixels if pixels in (16,17,18) else 17)
    if is_family(theme):
        backdrop=family_backdrop(theme)
        control='#6E829C' if theme.endswith('_light') else '#6485AC'
        light=theme.endswith('_light')
        surface=('qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FCFDFF,stop:1 #F1F5F8)' if light
                 else 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #40556C,stop:1 #33485F)')
        chrome=('qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FBFDFF,stop:1 #EEF4F9)' if light
                else 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #3C536C,stop:1 #30475E)')
        css+=Template("""
QWidget#PortfolioListPage,QWidget#PortfolioHistoryPage,QWidget#AnalyticsPage,QWidget#FxPage,QWidget#HelpPage {background:BACKDROP;}
QFrame#HorizonHeader {background:CHROME;border-bottom:1px solid $border;}
QFrame#HorizonHeader QLabel {background:transparent;}
QLabel#HorizonWordmark {font-size:19px;font-weight:700;}
QFrame#HorizonHeader QPushButton {font-size:13px;padding:6px 11px;}
QFrame#Navigation {background:CHROME;border-right:1px solid $border;}
QFrame#Navigation QPushButton {font-size:13px;padding:9px 8px;margin:1px 0;border:1px solid transparent;border-radius:9px;}
QFrame#Navigation QPushButton:hover {background:$hover;}
QFrame#Navigation QPushButton:focus {border:1px solid $accent;}
QFrame#Navigation QPushButton:checked {border-left:0;border:1px solid $border;background:$selected;font-weight:600;}
QFrame#Navigation QPushButton[navigationIcon="home"]:checked {border:1px solid transparent;background:transparent;font-weight:400;}
QFrame#Navigation QPushButton[navigationIcon="home"]:focus {border:1px solid $accent;}
QFrame#Navigation QLabel {font-size:12px;}
QLabel#ScreenTitle {font-size:32px;font-weight:600;}
QLabel#Muted {font-size:14px;}
QWidget#PortfolioListPage QLabel#ScreenTitle,QWidget#PortfolioListPage QLabel#Muted,
QWidget#PortfolioHistoryPage QLabel#ScreenTitle,QWidget#AnalyticsPage QLabel,QWidget#AnalyticsPage QTabBar,
QWidget#AccountFunding QLabel,QWidget#AccountNavigation,QWidget#AccountNavigation QTabBar,
QWidget#AccountFunding,QTabBar#AssetClassTabs,QWidget#PortfolioPositionList {background:transparent;}
QFrame#PortfolioShelf {background:SURFACE;border:1px solid $border;border-radius:18px;}
QTabBar#AssetClassTabs::tab {padding:8px 12px 11px;}
QTabBar#AssetClassTabs::tab:hover {background:$hover;}
QTabBar#AssetClassTabs::tab:selected {background:$selected;border:1px solid $border;}
QFrame#PortfolioShelf QLabel#ShelfCaption {font-size:14px;color:$muted;}
QFrame#PortfolioShelf QLabel#ShelfValue {font-size:23px;font-weight:600;}
QFrame#PortfolioShelf QLabel#ShelfPrimary {font-size:27px;font-weight:650;}
QFrame#PortfolioShelf QLabel#ShelfValue[compactAmount="true"] {font-size:18px;}
QFrame#PortfolioShelf QLabel#ShelfValue[financialTone="positive"],QFrame#PortfolioShelf QLabel#ShelfPrimary[financialTone="positive"] {color:$positive;}
QFrame#PortfolioShelf QLabel#ShelfValue[financialTone="negative"],QFrame#PortfolioShelf QLabel#ShelfPrimary[financialTone="negative"] {color:$negative;}
QFrame#PortfolioShelf QFrame#ShelfMetric[metric_key="total"] QLabel#ShelfCaption {color:$text;font-weight:600;}
QFrame#PortfolioShelf QFrame#ShelfMetric[counterMetric="true"] QLabel#ShelfValue {font-size:18px;color:$muted;}

QFrame#PortfolioShelf QFrame#MetricPair {border-right:1px solid $divider;}
QFrame#PortfolioShelf QFrame#MetricPair[lastPair="true"] {border-right:0;}
QTabBar::tab {padding:8px 12px;margin-right:6px;border:1px solid transparent;border-radius:7px;}
QTabBar::tab:selected {background:$selected;border:1px solid $border;}
QTreeWidget#PortfolioTable {background:$inspector;alternate-background-color:$inspector;border-radius:10px;border:1px solid $border;}
QTreeWidget#PortfolioTable::item {padding:4px 7px;border-bottom:1px solid $divider;}
QTreeWidget#PortfolioTable QHeaderView::section {background:$field;color:$muted;font-size:14px;font-weight:600;border:0;border-bottom:1px solid $border;padding:7px;}
QWidget#PositionDetails {border-radius:10px;background:$inspector;}
QWidget#PositionDetails QLabel#SecurityTitle {font-size:20px;font-weight:600;}
QWidget#PositionDetails QLabel#IdentitySubtitle {font-size:13px;color:$muted;}
QWidget#PositionSummary QLabel#Muted {font-size:14px;color:$muted;}
QWidget#PositionDetails QTabBar::tab {border-radius:0;margin:0;padding:9px 12px;border:0;border-bottom:2px solid transparent;}
QWidget#PositionDetails QTabBar::tab:selected {background:$selected;border-bottom:2px solid $accent;}
QTreeWidget#TradesLedger,QTreeWidget#PaymentsLedger {border-radius:0;border:0;border-top:1px solid $border;}
QTreeWidget#TradesLedger::item,QTreeWidget#PaymentsLedger::item {border-bottom:1px solid $divider;padding:4px 7px;}
QWidget#PositionDetails QTabBar::tab {padding:7px 11px;}
QTabBar#AccountSections::tab {border:0;border-radius:0;border-bottom:2px solid transparent;margin:0;padding:7px 12px;background:transparent;}
QTabBar#AccountSections::tab:selected {color:$accent;border-bottom:2px solid $accent;background:transparent;font-weight:600;}
QTreeWidget#CashLedger {background:$inspector;alternate-background-color:$alternate;border:1px solid $border;border-radius:8px;}
QTreeWidget#CashLedger::item {padding:5px 7px;border-bottom:1px solid $divider;}
QTreeWidget#CashLedger QHeaderView::section {background:$field;color:$muted;border:0;border-bottom:1px solid $border;font-size:14px;padding:7px;}
QWidget#PositionSummary QLabel#SummaryCaption {font-size:14px;color:$muted;border-bottom:1px solid $divider;padding:2px 0;}
QWidget#PositionSummary QLabel#SummaryValue {border-bottom:1px solid $divider;padding:2px 0;}
QWidget#PositionDetails QTabWidget {background:$inspector;border:0;}
QWidget#PositionDetails QTabWidget::pane {top:0;border:0;background:$inspector;}
QWidget#PositionDetails QTabBar {background:$inspector;border:0;}
QWidget#PositionDetails QScrollBar:vertical,QTreeWidget#PortfolioTable QScrollBar:vertical {background:$inspector;width:11px;margin:0;border:0;}
QWidget#PositionDetails QScrollBar::handle:vertical,QTreeWidget#PortfolioTable QScrollBar::handle:vertical {background:$border;min-height:28px;border-radius:4px;}
QWidget#PositionDetails QScrollBar::add-line:vertical,QWidget#PositionDetails QScrollBar::sub-line:vertical,QTreeWidget#PortfolioTable QScrollBar::add-line:vertical,QTreeWidget#PortfolioTable QScrollBar::sub-line:vertical {height:0;border:0;}
QWidget#PositionDetails QAbstractScrollArea::corner,QTreeWidget#PortfolioTable QAbstractScrollArea::corner {background:$inspector;border:0;}
QTreeWidget#PortfolioTable,QTreeWidget#CashLedger {border-radius:0;border:1px solid $border;}
QTreeWidget#PortfolioTable {border-radius:10px;}
QTreeWidget#PortfolioTable::item:hover:!selected {background:$hover;}
QTreeWidget#PortfolioTable::item:focus {outline:0;}
QTreeWidget#PortfolioTable::item:selected,QTreeWidget#PortfolioTable::item:selected:!active {background:$selected;color:$selected_text;}
QTreeWidget#CashLedger::item:selected,QTreeWidget#CashLedger::item:selected:!active {background:$selected;color:$selected_text;}
QTreeWidget#CashLedger::item:hover:!selected {background:$hover;}

QTreeWidget#PortfolioTable QHeaderView,QTreeWidget#CashLedger QHeaderView {background:$field;border:0;}
QWidget#PositionDetails QTabBar::tab:first {border-top-left-radius:7px;}
QWidget#PositionDetails QTabBar::tab:middle,QWidget#PositionDetails QTabBar::tab:last {border-top-right-radius:7px;}



QTreeWidget#TradesLedger QHeaderView::section,QTreeWidget#PaymentsLedger QHeaderView::section {background:$field;color:$muted;border-bottom:1px solid $divider;padding:5px 7px;}

""").substitute(**TOKENS[theme]).replace('BACKDROP',backdrop).replace('SURFACE',surface).replace('CHROME',chrome)

        css+='\nQComboBox,QLineEdit {border:1px solid '+control+';} QLabel#ScreenEmblem,QLabel#SubjectEmblem {background:transparent;} QLineEdit:focus,QComboBox:focus {border:2px solid '+TOKENS[theme]['accent']+';}'
    if is_companion(theme):
        from ui.companion import stylesheet as companion_stylesheet
        css+=companion_stylesheet(theme,TOKENS[theme])
    return css


def family_backdrop(theme):
    if is_companion(theme):
        from ui.companion import backdrop
        return backdrop(theme)
    if theme.endswith('_light'):
        return 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #D9EAF8,stop:0.49 #F0EAE0,stop:1 #BCD4E3)'
    return 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #34546F,stop:0.50 #4E5353,stop:0.70 #4B4C45,stop:1 #3F657B)'


_OLD_ROLES={
 '#0d131d':'workspace',
 '#e4edf9':'data','#e5edfa':'text','#111b29':'workspace','#172334':'inspector','#223248':'header','#264958':'selected','#33445b':'border','#31586b':'selected',
 '#172130':'inspector','#142b35':'secondary','#2a4d56':'border','#e9eff9':'text','#92a3bb':'muted',
 '#b9dff0':'data','#172a39':'secondary','#29485d':'border','#202e41':'field','#34465f':'border',
 '#dce7f7':'data','#2b4058':'hover','#59b9e4':'accent','#78cefa':'accent','#6a7f98':'muted',
 '#edf4ff':'text','#36526e':'selected','#1b2738':'alternate','#293447':'divider','#2b4563':'selected',
 '#94a8c3':'muted','#263347':'divider','#3c5069':'border','#23344c':'secondary','#f1f6ff':'text',
 '#425e80':'border','#aabbcf':'muted','#304d70':'selected','#f0f6ff':'selected_text','#cad8e9':'data',
 '#285963':'selected','#f4ffff':'selected_text','#6bbbc9':'accent','#73c9d7':'accent',
 '#244852':'selected','#f2fbff':'selected_text',
}


def apply_surface(root,theme,pixels=17):
    """Recolor local legacy QSS reversibly. Never replace widgets or report state."""
    from PyQt6.QtWidgets import QWidget
    from PyQt6.QtGui import QColor
    active=is_horizon(theme);tokens=TOKENS.get(theme,{})
    for widget in (root,*root.findChildren(QWidget)):
        if not hasattr(widget,'_horizon_original_css'):widget._horizon_original_css=widget.styleSheet()
        original=widget._horizon_original_css
        if active:
            css=re.sub(r'#[0-9a-fA-F]{6}',lambda m:tokens.get(_OLD_ROLES.get(m.group().lower(),''),m.group()),original)
            if widget is root:css+=f'\nQWidget {{font-family:"Segoe UI";font-size:{pixels}px;color:{tokens["text"]};}} QLabel#Muted {{color:{tokens["muted"]};font-size:15px;}} QHeaderView::section {{background:{tokens["header"]};color:{tokens["data"]};font-size:15px;}}'
            widget.setStyleSheet(css)
        elif hasattr(widget,'_horizon_applied'):widget.setStyleSheet(original)
        widget._horizon_applied=active
    chart=getattr(root,'chart',None);calendar=getattr(root,'calendar',None)
    for canvas in (chart,calendar):
        if canvas is not None:canvas.visual_colors=tokens;canvas.visual_px=pixels if active else None;canvas.update()
    if calendar is not None:
        from PyQt6.QtGui import QTextCharFormat
        if not hasattr(calendar,'_horizon_header_format'):calendar._horizon_header_format=calendar.headerTextFormat()
        if active:
            fmt=QTextCharFormat(calendar._horizon_header_format);fmt.setBackground(QColor(tokens['header']));fmt.setForeground(QColor(tokens['data']));calendar.setHeaderTextFormat(fmt)
        else:calendar.setHeaderTextFormat(calendar._horizon_header_format)
    if hasattr(root,'visible_rows'):
        from .income.redesign import STATUSES
        status_roles={'received':'positive','waiting':'muted','announced':'accent','estimated':'negative','principal':'muted'}
        for index,row in enumerate(root.visible_rows):
            item=root.table.item(index,2)
            if item:item.setForeground(QColor(tokens[status_roles[row.status]] if active else STATUSES[row.status][1]))
