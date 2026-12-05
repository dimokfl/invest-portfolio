"""Small original vector assets for native Companion chrome."""
from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QWidget
from ui.companion import ARCHIVE_ASSETS, ARCHIVE_ROLE_PAIRS, ROLE_PAIRS, is_archive


PATHS = {
    'chevron_down': '<path d="m8 12 8 8 8-8"/>',
    'chevron_right': '<path d="m12 8 8 8-8 8"/>',
    'grid': '<rect x="4" y="4" width="9" height="9" rx="1"/><rect x="21" y="4" width="9" height="9" rx="1"/><rect x="4" y="21" width="9" height="9" rx="1"/><rect x="21" y="21" width="9" height="9" rx="1"/>',
    'bond': '<path d="M7 4h19v25H7Zm5 7h9m-9 5h9m-9 5h5"/><circle cx="25" cy="26" r="5"/>',
    'stock': '<path d="M5 29V9l12-5 12 5v20M11 12v3m0 5v3m7-11v3m0 5v3m6-11v3m0 5v3M3 29h28"/>',
    'fund': '<path d="M3 14h28l-4 16H7ZM9 14l6-10m10 10L19 4M12 20v5m10-5v5"/>',
    'option': '<rect x="3" y="5" width="18" height="17" rx="3"/><rect x="14" y="15" width="17" height="17" rx="3"/><path d="m8 15 4-5 4 5m4 8 4 5 4-5"/>',
    'future': '<rect x="4" y="7" width="25" height="22" rx="3"/><path d="M4 14h25M11 4v6m11-6v6m-5 9v5l5 2"/>',
    'leaf': '<path d="M5 27C1 11 14 4 29 3c0 17-8 24-20 22M5 30l17-19"/>',
    'sprout': '<path d="M16 29V14M16 20C6 21 3 15 3 7c11 0 14 6 13 13Zm0-3C15 7 22 4 30 5c-1 9-5 13-14 12Z"/>',
    'home': '<path d="m4 15 12-10 12 10v13H6V15m6 13V18h8v10"/>',
    'accounts': '<path d="m3 12 13-8 13 8-13 8ZM4 18l12 7 12-7M4 24l12 7 12-7"/>',
    'folder': '<path d="M3 26V8h10l4 4h14l-3 14Zm0 0 4-10h23"/>',
    'portfolio': '<rect x="4" y="10" width="25" height="19" rx="3"/><path d="M12 10V6h9v4M4 18h25m-15 0v4h5v-4"/>',
    'income': '<path d="M5 27V16m8 11V9m8 18V4m7 23V13"/>',
    'calendar': '<rect x="4" y="7" width="25" height="22" rx="3"/><path d="M4 14h25M11 4v6m11-6v6"/>',
    'analytics': '<path d="M16 8Q8 3 3 6v23q7-3 13 1 6-4 13-1V6q-7-3-13 2Zm0 0v22"/>',
    'operations': '<path d="M4 10h24m-6-6 6 6-6 6M28 23H4m6-6-6 6 6 6"/>',
    'refresh': '<path d="M25 9a11 11 0 1 0 2 13M25 4v6h-6"/>',
    'data': '<ellipse cx="16" cy="7" rx="11" ry="4"/><path d="M5 7v18c0 5 22 5 22 0V7M5 15c0 5 22 5 22 0"/>',
    'settings': '<path d="M4 8h24M4 17h24M4 26h24M11 4v8m11 1v8m-11 1v8"/>',
    'help': '<circle cx="16" cy="16" r="12"/><path d="M12 12c0-6 10-6 9 0-1 4-5 3-5 8m0 4h.1"/>',
    'fx': '<path d="M6 9h20M6 23h20m-6-20 6 6-6 6M12 17l-6 6 6 6"/>',
}


def pixmap(source, width, height):
    result = QPixmap(width, height)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(source.encode('utf8'))).render(painter, QRectF(0, 0, width, height))
    painter.end()
    return result


def icon(kind, theme, color=None):
    roles = ARCHIVE_ROLE_PAIRS if is_archive(theme) else ROLE_PAIRS
    ink = color or roles['text'][0 if theme.endswith('_light') else 1]
    source = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 34 34">'
              '<g fill="none" stroke="' + ink + '" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
              + PATHS.get(kind, PATHS['leaf']) + '</g></svg>')
    return QIcon(pixmap(source, 34, 34))


def screen_mark(kind, theme):
    if is_archive(theme):
        roles = ARCHIVE_ROLE_PAIRS
        ink = roles['accent'][0 if theme.endswith('_light') else 1]
        return icon('folder' if kind == 'analytics' else kind, theme, ink).pixmap(48, 48)
    return mascot()


class ArchiveSpine(QWidget):
    """Leather binding and its brass fasteners at the edge of the paper."""

    def __init__(self):
        super().__init__()
        self.setFixedWidth(23)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.material = QPixmap(str(ARCHIVE_ASSETS / 'archive-materials.png'))
        self.dark = False

    def set_dark(self, dark):
        self.dark = dark
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        source_y = 88 if self.dark else 0
        cap = min(43, self.height() // 2)
        bottom = self.height() - cap
        for target_y in range(cap, bottom, 42):
            height = min(42, bottom - target_y)
            painter.drawPixmap(QRectF(0, target_y, self.width(), height), self.material,
                               QRectF(36, source_y, 36, height))
        for target_y, source_x, source_height in ((0, 0, 50), (bottom, 72, 62 if self.dark else 59)):
            painter.drawPixmap(QRectF(0, target_y, self.width(), cap), self.material,
                               QRectF(source_x, source_y, 36, source_height))


class ArchiveChapter(QWidget):
    """The file tab above the active document, outside the working controls."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(12)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.material = QPixmap(str(ARCHIVE_ASSETS / 'archive-materials.png'))
        self.dark = False

    def set_dark(self, dark):
        self.dark = dark
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        metal = '#BA8A60' if self.dark else '#9B7457'
        painter.setPen(QColor(metal))
        painter.drawLine(0, 11, self.width(), 11)
        painter.drawPixmap(QRectF(9, 0, 160, 12), self.material,
                           QRectF(0, 154 if self.dark else 66, 190, 18 if self.dark else 17))


def mascot():
    return pixmap('''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 76 76">
      <defs><radialGradient id="p" cx=".35" cy=".25" r=".8"><stop stop-color="#F7CEAA"/><stop offset="1" stop-color="#C47A53"/></radialGradient></defs>
      <path d="m10 16-5-5m15-1-2-7M6 30l-5-2" fill="none" stroke="#BE744F" stroke-width="3" stroke-linecap="round"/>
      <circle cx="40" cy="43" r="26" fill="url(#p)"/>
      <circle cx="31" cy="40" r="2" fill="#4D382A"/><circle cx="49" cy="36" r="2" fill="#4D382A"/>
      <path d="M33 50q10 7 16-4" fill="none" stroke="#4D382A" stroke-width="2.3" stroke-linecap="round"/>
    </svg>''', 76, 76)
