"""Native tabs with a short moving selection marker for pointer input."""
import sys

from PyQt6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QStyle, QTabBar


def motion_allowed(widget):
    if not widget.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration):
        return False
    if sys.platform == 'win32':
        from ctypes import byref, windll
        from ctypes.wintypes import BOOL
        enabled = BOOL()
        if windll.user32.SystemParametersInfoW(0x1042, 0, byref(enabled), 0):
            return bool(enabled.value)
    return True


class HorizonTabs(QTabBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('AssetClassTabs')
        self._marker_color = QColor()
        self._pointer = False
        self._previous_index = -1
        self._movement = QVariantAnimation(self)
        self._movement.setDuration(150)
        self._movement.setEasingCurve(QEasingCurve.Type.OutExpo)
        self._movement.valueChanged.connect(lambda _: self.update())
        self.currentChanged.connect(self._move_marker)

    def set_marker_color(self, color):
        self._movement.stop()
        self._marker_color = QColor(color) if color else QColor()
        self.update()

    def _marker(self, index):
        if index < 0:
            return QRectF()
        rect = self.tabRect(index)
        return QRectF(rect.left() + 10, rect.bottom() - 3, max(0, rect.width() - 20), 2)

    def _move_marker(self, index):
        previous = self._movement.currentValue() if self._movement.state() == QVariantAnimation.State.Running else self._marker(self._previous_index)
        self._movement.stop()
        self._previous_index = index
        if self._pointer and self._marker_color.isValid() and not previous.isEmpty() and motion_allowed(self):
            self._movement.setStartValue(previous)
            self._movement.setEndValue(self._marker(index))
            self._movement.start()
        self.update()

    def mousePressEvent(self, event):
        self._pointer = True
        try:
            super().mousePressEvent(event)
        finally:
            self._pointer = False

    def resizeEvent(self, event):
        self._movement.stop()
        super().resizeEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._marker_color.isValid():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._marker_color)
            marker = self._movement.currentValue() if self._movement.state() == QVariantAnimation.State.Running else self._marker(self.currentIndex())
            painter.drawRoundedRect(marker, 1, 1)
