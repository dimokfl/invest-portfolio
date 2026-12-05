"""A conventional list anchored below its field, independent of selection."""
from PyQt6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt
from PyQt6.QtGui import QPainterPath, QRegion
from PyQt6.QtWidgets import QComboBox


class BelowComboBox(QComboBox):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.setEditable(False);self.setMaxVisibleItems(10)
        self.view().setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    def showPopup(self):
        if not self.count():
            return
        owner = self
        while owner is not None and not owner.property('companionTheme'):
            owner = owner.parentWidget()
        theme = owner.property('companionTheme') if owner is not None else None
        popup = self.view().window()
        if theme:
            self._style_companion_popup(popup, theme)
        super().showPopup()
        origin = self.mapToGlobal(QPoint(0, self.height()))
        screen = self.screen().availableGeometry()
        width = min(max(self.width(), popup.width()), screen.width())
        x = max(screen.left(), min(origin.x(), screen.right() - width + 1))
        below = max(0, screen.bottom() - origin.y() + 1)
        above = max(0, origin.y() - self.height() - screen.top())
        preferred = popup.height()
        if theme and self.count() > self.maxVisibleItems():
            rows = (self.view().sizeHintForRow(row) for row in range(self.maxVisibleItems()))
            preferred = min(preferred, sum(max(0, row) for row in rows) + 16)
        opens_above = preferred > below and above > below
        height = max(1, min(preferred, above if opens_above else below))
        y = origin.y() - self.height() - height if opens_above else origin.y()
        popup.setGeometry(x, y, width, height)
        if theme:
            self._animate_companion_popup(popup)

    def _style_companion_popup(self, popup, theme):
        from ui.horizon import TOKENS
        colors = TOKENS[theme]
        if popup.property('companionPalette') == theme:
            return
        popup.setProperty('companionPalette', theme)
        popup.setObjectName('CompanionDropdown')
        popup.setStyleSheet(f"""
            QFrame#CompanionDropdown {{ background: {colors['inspector']};
                border: 1px solid {colors['border']}; border-radius: 12px; }}
            QAbstractItemView {{ background: {colors['inspector']}; color: {colors['text']};
                padding: 4px; border: 0; outline: 0; }}
            QAbstractItemView::item {{ padding: 6px 8px; border: 0; border-radius: 6px; }}
            QAbstractItemView::item:selected {{ background: {colors['selected']};
                color: {colors['selected_text']}; }}
        """)

    def _animate_companion_popup(self, popup):
        from ui.horizon_tabs import motion_allowed

        shape = QPainterPath()
        shape.addRoundedRect(QRectF(popup.rect()), 12, 12)
        popup.setMask(QRegion(shape.toFillPolygon().toPolygon()))
        if not hasattr(self, '_fade'):
            self._fade = QPropertyAnimation(popup, b'windowOpacity', self)
            self._fade.setDuration(150)
            self._fade.setEasingCurve(QEasingCurve.Type.OutExpo)
        self._fade.stop()
        if motion_allowed(self):
            self._fade.setStartValue(0.82)
            self._fade.setEndValue(1.0)
            self._fade.start()
        else:
            popup.setWindowOpacity(1.0)

    def hidePopup(self):
        if hasattr(self, '_fade'):
            self._fade.stop()
        super().hidePopup()
        if hasattr(self, '_fade'):
            self.view().window().setWindowOpacity(1.0)
