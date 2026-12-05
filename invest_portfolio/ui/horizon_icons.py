"""Original local vector illustrations for Horizon preview; no external assets/fonts.

These subject drawings implement the shared visual brief, not a new common canon.
Shapes remain recognizable without color and always accompany the original label.
"""
from functools import lru_cache
from PyQt6.QtCore import QByteArray,Qt,QRectF
from PyQt6.QtGui import QIcon,QPixmap,QPainter
from PyQt6.QtSvg import QSvgRenderer
from ui.horizon import TOKENS

ART={
 'bond':'''<path d="M9 6h12l5 5v17H9z" fill="$purple"/><path d="M21 6v6h5" fill="$paper"/>
 <path d="M12 12h5m-5 4h10m-10 4h7" fill="none" stroke="$ink" stroke-linecap="round"/>
 <circle cx="22" cy="25" r="4" fill="$gold"/><path d="m20 28-1 4 3-1 2 1-1-4" fill="$gold"/>
 <path d="m20.5 25 1 1 2-2" fill="none" stroke="$ink"/>''',
 'stock':'''<path d="M8 29V12l8-5 8 5v17" fill="$blue"/><path d="M22 17h7v12h-7" fill="$blueShade"/>
 <path d="M7 29h23" fill="none" stroke="$ink" stroke-linecap="round"/>
 <path d="M12 14h2v3h-2zm6 0h2v3h-2zm-6 6h2v3h-2zm6 0h2v3h-2z" fill="$ink"/>
 <path d="M15 25h3v4h-3" fill="$paper"/>''',
 'fund':'''<path d="M7 17h23l-3 12H10z" fill="$gold"/><path d="M9 19h19m-15 2 1 6m5-6v6m5-6-1 6" fill="none" stroke="$ink" opacity=".7"/>
 <path d="m12 17 4-9 4 9" fill="$purple"/><path d="m18 17 5-11 4 11" fill="$blue"/>
 <path d="M10 17h18" fill="none" stroke="$ink" stroke-linecap="round"/>''',
 'option':'''<rect x="6" y="8" width="17" height="16" rx="3" fill="$purple"/>
 <rect x="15" y="15" width="15" height="15" rx="3" fill="$coral"/>
 <path d="M11 19v-6m-3 3 3-3 3 3M23 19v6m-3-3 3 3 3-3" fill="none" stroke="$ink" stroke-linecap="round" stroke-linejoin="round"/>''',
 'future':'''<rect x="7" y="8" width="23" height="21" rx="3" fill="$teal"/><path d="M7 14h23M12 6v5m12-5v5" fill="none" stroke="$ink" stroke-linecap="round"/>
 <circle cx="22" cy="24" r="7" fill="$paper"/><path d="M22 20v4l3 2M11 19h4m-4 5h3" fill="none" stroke="$ink" stroke-linecap="round"/>''',
 'portfolio':'''<path d="M13 10V7h10v3" fill="none" stroke="$ink" stroke-width="2"/>
 <rect x="5" y="10" width="26" height="20" rx="4" fill="$blue"/><path d="M5 18q13 6 26 0" fill="none" stroke="$ink"/>
 <rect x="15" y="18" width="6" height="5" rx="1" fill="$gold"/>''',
 'accounts':'''<rect x="7" y="6" width="21" height="15" rx="3" fill="$purple"/>
 <rect x="5" y="12" width="25" height="18" rx="4" fill="$blue"/>
 <path d="M22 18h9v8h-9a4 4 0 0 1 0-8" fill="$gold"/><circle cx="25" cy="22" r="1.2" fill="$ink"/>''',
 'account_bond':'''<rect x="6" y="10" width="25" height="20" rx="4" fill="$blueShade"/>
 <path d="M12 10V7h11v3" fill="none" stroke="$ink" stroke-width="2"/>
 <rect x="11" y="13" width="16" height="13" rx="2" fill="$purple"/><path d="M14 17h9m-9 4h6" fill="none" stroke="$ink"/>
 <circle cx="26" cy="26" r="4" fill="$gold"/>''',
 'account_stock':'''<path d="M12 10V7h12v3" fill="none" stroke="$ink" stroke-width="2"/>
 <rect x="5" y="10" width="27" height="20" rx="4" fill="$blue"/>
 <path d="M11 24v-5m6 5V15m6 9v-8m6 8V13" fill="none" stroke="$paper" stroke-width="2.6"/>
 <path d="M9 26h21" fill="none" stroke="$ink"/>''',
 'account_iis':'''<path d="M18 5 29 9v10q0 8-11 13Q7 27 7 19V9z" fill="$teal"/>
 <path d="m18 11 2 5 6 .4-4.5 3.6 1.5 5.5-5-3-5 3 1.5-5.5L10 16.4l6-.4z" fill="$gold" stroke="$ink" stroke-width=".7"/>''',
 'unknown':'''<path d="M8 9h20v21H8z" fill="$blueShade"/><path d="M14 15c0-6 11-5 9 0-1 3-5 2-5 6" fill="none" stroke="$ink" stroke-width="2.2" stroke-linecap="round"/><circle cx="18" cy="25" r="1.4" fill="$ink"/>''',
}

OUTLINES={
 'leaf':'<path d="M6 25C2 9 15 4 28 4c0 15-6 22-18 20M5 29l16-17"/>',
 'home':'<path d="m5 15 11-9 11 9v11H5zM13 26v-8h6v8"/>',
 'portfolio':'<path d="M4 12h24v15H4zM11 12V7h10v5M4 17h24m-14 0v4h4v-4"/>',
 'accounts':'<rect x="4" y="7" width="24" height="20" rx="3"/><path d="M4 13h24m-18 8h6"/>',
 'income':'<circle cx="13" cy="18" r="8"/><path d="M13 14v8m8-14a7 7 0 0 1 6 10"/>',
 'calendar':'<rect x="5" y="8" width="22" height="19" rx="3"/><path d="M5 14h22M11 6v4m10-4v4m-10 9h3m4 0h3"/>',
 'fx':'<path d="M5 11h22m-5-5 5 5-5 5M27 22H5m5-5-5 5 5 5"/>',
 'analytics':'<path d="M5 25h22M9 21v-5m7 5v-9m7 9V8M7 12l7-5 5 1 7-5"/>',
 'operations':'<path d="M7 8h20M7 16h20M7 24h20M4 8h.1M4 16h.1M4 24h.1"/>',
 'data':'<ellipse cx="16" cy="8" rx="11" ry="4"/><path d="M5 8v15c0 5 22 5 22 0V8M5 15c0 5 22 5 22 0"/>',
 'settings':'<path d="M5 8h22M5 16h22M5 24h22m-15-19v6m8 2v6m-10 2v6"/>',
 'help':'<circle cx="16" cy="16" r="11"/><path d="M13 12c0-4 7-4 7 0 0 3-4 3-4 6m0 4h.1"/>',
}

def account_subject(name):
    value=str(name).casefold()
    if value in ('основной','облигационный'):return 'account_bond'
    if value=='акционный':return 'account_stock'
    if 'иис' in value:return 'account_iis'
    return 'accounts'

def svg_source(kind,theme):
    light=theme.endswith('_light');t=TOKENS[theme]
    colors=dict(ink='#253F64' if light else '#293F64',paper='#F4F7FF' if light else '#E1EBFF',
        purple='#BA9BEA' if light else '#C4ACF7',blue='#6FA7F1' if light else '#8DBDFF',
        blueShade='#8BB7EC' if light else '#6D9ED9',gold='#EDBB58' if light else '#F2C66B',
        teal='#7CC7B6' if light else '#A6DFCA',coral='#E7A1B5' if light else '#FFB0BF')
    body=ART.get(kind,ART['unknown'])
    for key in sorted(colors,key=len,reverse=True):body=body.replace('$'+key,colors[key])
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="36" height="36" viewBox="0 0 36 36">'
        +f'<rect x="1" y="1" width="34" height="34" rx="9" fill="{t["header"]}" opacity=".65"/>'
        +'<ellipse cx="18" cy="30" rx="12" ry="2" fill="#08182E" opacity=".13"/>'
        +body+'</svg>')

def _render(source):
    renderer=QSvgRenderer(QByteArray(source.encode('utf8')))
    if not renderer.isValid():raise ValueError('Invalid local icon SVG')
    icon=QIcon()
    for size in (24,32,48,64,96):
        pixmap=QPixmap(size,size);pixmap.fill(Qt.GlobalColor.transparent)
        painter=QPainter(pixmap);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter,QRectF(0,0,size,size));painter.end();icon.addPixmap(pixmap)
    return icon

@lru_cache(maxsize=96)
def subject_icon(kind,theme):
    from ui.companion import is_companion
    if is_companion(theme):
        from ui.companion_art import icon
        if kind.startswith('account_'):kind='accounts'
        return icon(kind,theme,TOKENS[theme]['accent'])
    return _render(svg_source(kind,theme))

@lru_cache(maxsize=32)
def navigation_icon(kind,theme):
    drawing=OUTLINES.get(kind,OUTLINES['portfolio'])
    return _render('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><g fill="none" stroke="'+TOKENS[theme]['accent']+'" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+drawing+'</g></svg>')
