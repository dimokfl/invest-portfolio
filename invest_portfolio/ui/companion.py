"""Companion appearance adapted from the JARVIS10 desktop reference series.

Only presentation lives here. Amounts and report scope belong to the existing
portfolio and income services.
"""
from pathlib import Path
from string import Template

ARCHIVE_ASSETS = Path(__file__).resolve().parents[1] / 'assets'


ROLE_PAIRS = {
    'app': ('#F9F3EC', '#123729'),
    'workspace': ('#F9F3EC', '#123729'),
    'nav': ('#EEEEDD', '#213E2E'),
    'inspector': ('#FFFAF5', '#274332'),
    'secondary': ('#EDE8D4', '#3A5036'),
    'field': ('#FBF6ED', '#173A2B'),
    'text': ('#173B2B', '#F8F3E6'),
    'data': ('#3F5041', '#DFE5CF'),
    'muted': ('#5C6556', '#D0D5BE'),
    'border': ('#DCD4C3', '#697658'),
    'divider': ('#E4DDCB', '#4D634B'),
    'accent': ('#697A36', '#D5DF99'),
    'row': ('#FFFAF5', '#274332'),
    'alternate': ('#F5EFE5', '#2D4834'),
    'hover': ('#EAEBD8', '#3D563A'),
    'selected': ('#ECE8CF', '#4F6039'),
    'selected_text': ('#173B2B', '#F8F3E6'),
    'header': ('#EDE8D8', '#314C37'),
    'positive': ('#145729', '#BAF1BC'),
    'negative': ('#A51D21', '#FFC9C9'),
}

ARCHIVE_ROLE_PAIRS = {
    'app': ('#E8D8C4', '#332724'),
    'workspace': ('#E8DBCE', '#352D29'),
    'nav': ('#EDDECF', '#44201F'),
    'inspector': ('#EFE3D6', '#3B332F'),
    'secondary': ('#E8D4BE', '#47382F'),
    'field': ('#F1E6DA', '#322B26'),
    'text': ('#2B2019', '#F3E6D2'),
    'data': ('#503528', '#E8D5BF'),
    'muted': ('#6D5241', '#CBB39D'),
    'border': ('#BEA48D', '#887364'),
    'divider': ('#D1BAA5', '#605247'),
    'accent': ('#7B1728', '#E2B18A'),
    'row': ('#F0E4D8', '#3B332F'),
    'alternate': ('#EADBCD', '#413731'),
    'hover': ('#E9D5C0', '#563D37'),
    'selected': ('#E4C6C0', '#63373A'),
    'selected_text': ('#411C24', '#FFF0D9'),
    'header': ('#E6D6C7', '#473B33'),
    'positive': ('#145729', '#BAF1BC'),
    'negative': ROLE_PAIRS['negative'],
}


def is_archive(theme):
    return theme in ('archive', 'archive_light')


def is_companion(theme):
    return theme in ('companion', 'companion_light') or is_archive(theme)


def tokens(base, light, *, archive=False):
    result = dict(base)
    index = 0 if light else 1
    roles = ARCHIVE_ROLE_PAIRS if archive else ROLE_PAIRS
    result.update({key: pair[index] for key, pair in roles.items()})
    for prefix in ('trade', 'payment'):
        for suffix, role in (
            ('tab', 'secondary'), ('text', 'accent'), ('row', 'row'),
            ('alternate', 'alternate'), ('group', 'secondary'),
            ('header', 'header'), ('line', 'border'),
        ):
            result[prefix + '_' + suffix] = result[role]
    return result


def backdrop(theme):
    if is_archive(theme):
        return ('qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #EEE3D8,stop:0.26 #E8DBCE,stop:1 #DED0C3)'
                if theme.endswith('_light') else
                'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #3C322C,stop:0.30 #352D29,stop:1 #2E2825)')
    if theme.endswith('_light'):
        return 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #F9F3EC,stop:0.55 #FCF2E7,stop:1 #F3EDE4)'
    return 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #254C38,stop:0.55 #123729,stop:1 #0D2C20)'


def series_colors(theme):
    if is_archive(theme):
        return (['#883D4B', '#AB6B45', '#747B64', '#887080', '#A28B54']
                if theme.endswith('_light')
                else ['#D29A9D', '#E1A672', '#ADB792', '#B49AAD', '#D4BB79'])
    return (['#697A36', '#B96F4D', '#438679', '#8D709F', '#A54F5C']
            if theme.endswith('_light')
            else ['#D5DF99', '#F0B590', '#8EC5B1', '#C4ABCF', '#E8A7AD'])


def stylesheet(theme, colors):
    warm, warm_ink = ('#A45C3C','#FFF9ED') if theme.endswith('_light') else ('#C68A65','#0A2015')
    if is_archive(theme):
        warm, warm_ink = archive_label_colors(theme)
    base = Template("""
QWidget#PortfolioListPage,QWidget#PortfolioHistoryPage,QWidget#AnalyticsPage,
QWidget#FxPage,QWidget#HelpPage {background:BACKDROP;}
QFrame#HorizonHeader {background:$nav;border-bottom:1px solid $border;}
QFrame#HorizonHeader QLabel#HorizonWordmark {font-size:21px;color:$text;}
QFrame#Navigation {background:$nav;border-right:1px solid $border;}
QFrame#Navigation QPushButton {padding:10px 10px;border-radius:10px;font-size:14px;}
QFrame#Navigation QPushButton:checked {background:WARM;color:WARMINK;border:1px solid $border;}
QFrame#Navigation QPushButton[navigationIcon="home"]:checked {background:transparent;border:1px solid transparent;}
QFrame#HorizonHeader QPushButton {border-radius:14px;color:$text;background:$secondary;border:1px solid $border;padding:6px 15px;}
QLabel#ScreenTitle {font-size:30px;color:$text;}
QFrame#PortfolioShelf {background:$inspector;border:1px solid $border;border-radius:16px;}
QFrame#PortfolioShelf QLabel#ShelfPrimary,QFrame#PortfolioShelf QLabel#ShelfValue {font-size:23px;}
QFrame#PortfolioShelf QLabel#ShelfCaption {font-size:13px;}
QComboBox,QLineEdit {background:$field;color:$text;border:1px solid $border;border-radius:10px;padding:7px 10px;}
QComboBox:hover,QLineEdit:hover,QPushButton:hover {border-color:$accent;}
QComboBox:focus,QLineEdit:focus,QPushButton:focus {border:2px solid $accent;}
QPushButton {background:$field;color:$text;border:1px solid $border;border-radius:9px;padding:7px 10px;}
QPushButton:disabled {color:$muted;background:$secondary;}
QTabBar {background:transparent;}
QTabBar::tab {color:$muted;border:1px solid transparent;border-radius:9px;padding:8px 14px;}
QTabBar::tab:selected {background:$secondary;color:$text;border:1px solid $border;}
QTabBar#AssetClassTabs::tab:selected {background:$secondary;color:$text;border:1px solid $border;}
QTreeWidget,QTableWidget {border-radius:0;}
QTreeWidget#PortfolioTable,QTreeWidget#CashLedger {background:$inspector;border:1px solid $border;border-radius:0;}
QWidget#PositionDetails {background:$inspector;border:1px solid $border;border-radius:12px;}
QWidget#PositionDetails QLabel {background:transparent;}
QWidget#PositionDetails QTabBar::tab:selected {background:$secondary;border-bottom:2px solid $accent;}
QLabel#CompanionContext {background:transparent;color:$muted;font-size:13px;}
""").substitute(colors).replace('BACKDROP', backdrop(theme)).replace('WARMINK',warm_ink).replace('WARM',warm)
    if theme == 'companion':
        # Leave layout widgets and labels on the window canvas. Interactive
        # controls, cards and tables keep their more specific surface styles.
        base = ('QWidget {background:transparent;}\n'
                'QDialog,QMenu,QStatusBar {background:' + colors['workspace'] + ';}\n'
                + base)
        base += (
            'QWidget#PortfolioListPage,QWidget#PortfolioHistoryPage,QWidget#AnalyticsPage,'
            'QWidget#FxPage,QWidget#HelpPage {background:transparent;}'
        )
    if not is_archive(theme):
        return base
    return base + Template("""
QWidget {font-family:Cambria;}
QLabel#ScreenTitle {font-size:32px;font-weight:700;color:HEADING;}
QHeaderView::section {
    background:$header;border:0;border-bottom:1px solid $border;border-right:1px solid $divider;
}
QComboBox,QLineEdit,QPushButton,QTabBar::tab {border-radius:6px;}
QPushButton:checked,QTabBar::tab:selected,QTabBar#AssetClassTabs::tab:selected {
    background:ARCHIVE_BUTTON;color:ARCHIVE_INK;border:1px solid $border;
}
QFrame#PortfolioShelf,QWidget#PositionDetails {border-radius:8px;}
""").substitute(colors).replace('HEADING', archive_heading(theme)).replace(
        'ARCHIVE_BUTTON', archive_button(theme)).replace('ARCHIVE_INK', warm_ink)


def archive_label_colors(theme):
    return ('#852D38', '#FFF1E1') if theme.endswith('_light') else ('#E5B893', '#351D14')


def archive_heading(theme):
    return '#761525' if theme.endswith('_light') else ARCHIVE_ROLE_PAIRS['text'][1]


def archive_button(theme):
    if theme.endswith('_light'):
        return 'qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #973C46,stop:1 #6E1728)'
    return 'qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #E8BF9A,stop:1 #CC956B)'


def archive_material(theme):
    name = 'archive-paper.png' if theme.endswith('_light') else 'archive-leather.png'
    return (ARCHIVE_ASSETS / name).as_posix()


def botanical_pixmap(theme):
    """Small native vector motif from the botanical Companion vocabulary."""
    from PyQt6.QtCore import QByteArray, Qt, QRectF
    from PyQt6.QtGui import QPainter, QPixmap
    from PyQt6.QtSvg import QSvgRenderer
    source = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 90">
      <path d="M-15 92Q30 10 114 90" fill="#DEC2A0"/>
      <path d="M20 92Q91 41 165 92" fill="#9BA875"/>
      <path d="M93 87Q102 45 116 14" fill="none" stroke="#87924E" stroke-width="1.5"/>
      <path d="M103 57Q69 59 79 31Q101 32 103 57" fill="#A4AD76"/>
      <path d="M108 44Q136 46 135 22Q112 24 108 44" fill="#87924E"/>
      <path d="M98 77Q72 79 67 57Q90 54 98 77" fill="#BAC28F"/>
      <path d="M115 28Q109 6 126 3Q131 18 115 28" fill="#C2C891"/>
    </svg>'''
    if is_archive(theme):
        brass = b'#88623D' if theme.endswith('_light') else b'#D4A575'
        source = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 90">
          <g fill="none" stroke="BRASS" stroke-width="1.4">
            <path d="M17 67h126M37 75h86M51 26l29-10 29 10v28L80 64 51 54z"/>
            <path d="M56 30l24 8 24-8M80 38v21M62 40l12 4m-12 2l12 4m12-6l12-4m-12 10l12-4"/>
            <circle cx="17" cy="67" r="2"/><circle cx="143" cy="67" r="2"/>
          </g>
        </svg>'''.replace(b'BRASS', brass)
    renderer = QSvgRenderer(QByteArray(source))
    pixmap = QPixmap(160,90)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setOpacity(0.8 if theme.endswith('_light') else 0.65)
    renderer.render(painter,QRectF(0,0,160,90))
    painter.end()
    return pixmap
