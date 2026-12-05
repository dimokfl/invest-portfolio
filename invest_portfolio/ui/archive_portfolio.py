"""Archive surfaces painted behind the existing 2.1.70-beta controls."""
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPointF, QRectF, QSizeF, Qt, QTimer
from PyQt6.QtGui import QColor, QBrush, QIcon, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import QSizePolicy, QWidget


ASSETS = Path(__file__).resolve().parents[1] / "assets" / "archive-portfolio"
PALETTES = {
    "light": dict(ink="#2d1c13", muted="#6e5446", line="#c7af95", paper="#efe3d2",
                  control="#f4e8d8", select="#e4c7c0", accent="#721e2c",
                  rail_ink="#402820",
                  rim="#c4a98b", edge="#d3bfab", highlight="#fff5e6"),
    "dark": dict(ink="#f2e2ce", muted="#c6af99", line="#786353", paper="#3c322c",
                 control="#493b31", select="#674c49", accent="#f1ddbb",
                 rail_ink="#f5e1c8",
                 rim="#816950", edge="#514137", highlight="#ac8f70"),
}


def gradient(x1, y1, x2, y2, stops):
    result = QLinearGradient(x1, y1, x2, y2)
    for position, color in stops:
        result.setColorAt(position, QColor(color))
    return result


def folder_paths(left, top, width, height, shoulder, tongue_top):
    """One front contour and one rear tongue, from studio-seamless surfaces.jsx."""
    right, bottom = left + width, top + height
    shoulder = left + min(shoulder, width * .71)
    front = QPainterPath()
    front.moveTo(left + 8, top)
    front.lineTo(shoulder, top)
    front.quadTo(shoulder + 5, top, shoulder + 8, top + 5)
    front.quadTo(shoulder + 11, top + 10, shoulder + 15, top + 10)
    front.lineTo(right - 8, top + 10)
    front.quadTo(right, top + 10, right, top + 18)
    front.lineTo(right, bottom - 8)
    front.quadTo(right, bottom, right - 8, bottom)
    front.lineTo(left + 8, bottom)
    front.quadTo(left, bottom, left, bottom - 8)
    front.lineTo(left, top + 8)
    front.quadTo(left, top, left + 8, top)
    front.closeSubpath()
    rear = QPainterPath()
    rear.moveTo(left + 4, top + 8)
    rear.lineTo(left + 13, tongue_top + 4)
    rear.quadTo(left + 15, tongue_top, left + 21, tongue_top)
    rear.lineTo(shoulder - 9, tongue_top)
    rear.quadTo(shoulder - 3, tongue_top, shoulder, tongue_top + 5)
    rear.lineTo(shoulder + 9, top + 16)
    rear.lineTo(left + 4, top + 16)
    rear.closeSubpath()
    return front, rear


class ArchiveGround(QWidget):
    def __init__(self, host, window):
        super().__init__(host)
        self.window = window
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(host.rect())
        host.installEventFilter(self)
        self.lower()
        self.mode = "light"
        self.assets = {}
        for mode in PALETTES:
            self.assets[mode] = {name: QPixmap(str(ASSETS / f"{mode}-{name}.png"))
                                 for name in ("continuous-spine", "leaf", "tab-hide", "leather", "pin")}
        self.show()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            if watched is self.parentWidget():
                self.setGeometry(watched.rect())
            self.update()
        return False

    def widget_bounds(self, widget):
        origin = widget.mapTo(self.parentWidget(), widget.rect().topLeft())
        return QRectF(QPointF(origin), QSizeF(widget.size()))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        tokens = PALETTES[self.mode]
        assets = self.assets[self.mode]
        painter.fillRect(self.rect(), QColor("#351117" if self.mode == "dark" else "#82614c"))
        painter.fillRect(self.rect(), QBrush(assets["leather"]))
        if not hasattr(self.window, "bank_workspace"):
            return
        page = self.window.bank_workspace
        document = self.parentWidget().findChild(QWidget, "CpDocumentStack")
        if document is None:
            return
        bounds = self.widget_bounds(document)
        self.draw_folder(painter, bounds.adjusted(-7, -4, 4, 2), 186, tokens, assets, pin=True)
        if page is not None and page.screen == "portfolio" and page.position_detail.isVisible():
            dossier = self.widget_bounds(page.position_detail)
            summary = self.widget_bounds(page.shelf_title.parentWidget())
            viewport = self.widget_bounds(self.window.bank_scroll.viewport())
            painter.save()
            painter.setClipRect(bounds.intersected(viewport))
            # The rear tab lives between the shelf and the title. Starting the
            # cap above the shelf hides both shoulders under its opaque panel.
            face = dossier.adjusted(0, 6, 0, -3)
            self.draw_folder(painter, face, 126, tokens, assets, pin=True, file=True,
                             tongue_limit=summary.bottom() + .5)
            painter.restore()

    def draw_folder(self, painter, bounds, shoulder, colors, assets, pin=False, *, file=False, tongue_limit=None):
        if bounds.width() < 40 or bounds.height() < 26:
            return
        x, y = bounds.x(), bounds.y()
        tongue_top = y - 18 if tongue_limit is None else max(y - 18, tongue_limit)
        front, rear = folder_paths(x, y, bounds.width(), bounds.height(), shoulder, tongue_top)
        dark = self.mode == "dark"
        painter.setPen(Qt.PenStyle.NoPen)
        for offset, alpha in ((8, 12), (6, 24), (4, 42), (2, 52)) if file else ((6, 23), (4, 23), (2, 23)):
            shadow = QColor(12, 6, 4, alpha + (10 if dark else 0))
            painter.fillPath(front.translated(1, offset), shadow)
        rim = gradient(x, y - 2, x, y + 27, [
            (0, "#b39880" if dark else "#fff1dc"), (.24, "#987357" if dark else "#e6d4bc"),
            (1, "#342722" if dark else "#b59d81")])
        painter.setPen(QPen(QColor(colors["rim"]), .6))
        painter.setBrush(QBrush(rim))
        painter.drawRoundedRect(QRectF(x + 4, y - 3, bounds.width() - 4, 34), 7, 7)
        tab = gradient(x, y, x + shoulder, y, [
            (0, "#bc9067" if dark else "#872c40"), (.22, "#cfaa83" if dark else "#722338"),
            (1, "#866247" if dark else "#c6ac8d")])
        painter.fillPath(rear, QBrush(tab))
        painter.save()
        painter.setBrushOrigin(round(x), round(tongue_top))
        painter.setOpacity(.88 if dark else .38)
        painter.fillPath(rear, QBrush(assets["tab-hide"]))
        painter.restore()
        painter.strokePath(rear, QPen(QColor(colors["rim"]), .75))
        if file:
            bottom = bounds.bottom()
            foot = front.translated(0, 4).subtracted(front)
            grain_edge = gradient(x, bottom, x, bottom + 4, [
                (0, "#957859" if dark else "#cfb495"),
                (.45, "#755b46" if dark else "#b49777"),
                (1, "#302219" if dark else "#866850"),
            ])
            painter.fillPath(foot, QBrush(grain_edge))
        else:
            painter.fillPath(front.translated(0, 2), QColor(colors["edge"]))
        painter.fillPath(front, QColor(colors["paper"]))
        painter.save()
        painter.setBrushOrigin(round(x), round(y))
        painter.fillPath(front, QBrush(assets["leaf"]))
        painter.restore()
        painter.strokePath(front, QPen(QColor(colors["highlight"]), 1))
        if not file:
            painter.strokePath(front.translated(0, 1.5), QPen(QColor(colors["edge"]), .7))
        if pin:
            pixmap = assets["pin"]
            pin_bounds = QRectF(x + 4, y + 1, 9, 9) if file else QRectF(x + 4, y + 3, 13, 14)
            painter.drawPixmap(pin_bounds, pixmap, QRectF(pixmap.rect()))

class ArchiveSpine(QWidget):
    def __init__(self, host, ground):
        super().__init__(host)
        self.ground = ground
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(0, 0, 38, host.height())
        host.installEventFilter(self)
        self.show()
        self.raise_()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self.setFixedHeight(watched.height())
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        texture = self.ground.assets[self.ground.mode]["continuous-spine"]
        ratio = painter.device().devicePixelRatioF()
        align = lambda value: round(value * ratio) / ratio
        width = align(38)
        top = align(width * 127 / 40)
        foot_at = align(self.height() - width * 75 / 40)
        for source, destination in (
            (QRectF(0, 0, 40, 127), QRectF(0, 0, width, top)),
            (QRectF(0, 127, 40, 461), QRectF(0, top, width, foot_at - top)),
            (QRectF(0, 588, 40, 75), QRectF(0, foot_at, width, self.height() - foot_at)),
        ):
            painter.drawPixmap(destination, texture, source)


def chrome(mode):
    c = PALETTES[mode]
    rail_art = (ASSETS / f"{mode}-rail.png").as_posix()
    active, active_ink = selection_brush(mode), selection_ink(mode)
    return f"""
    QWidget#CpWindowCanvas {{ background: transparent; }}
    QWidget#CpBody, QWidget#CpDocumentStack, QStackedWidget,
    QScrollArea#CpReportScroll, QWidget#ArchivePreviewViewport, QWidget#ArchivePreviewPage,
    QWidget#ArchivePositionPage, QWidget#ArchiveTreeViewport {{
        background: transparent; border-color: transparent;
    }}
    QFrame#CpGlobalHeader, QFrame#CpRail {{
        background-color: #52262a; background-image: url("{rail_art}");
        border-color: #9a735c; border-radius: 7px;
    }}
    QFrame#CpRail QLabel, QFrame#CpGlobalHeader QLabel, QFrame#CpGlobalHeader QPushButton,
    QPushButton#CpNavButton, QPushButton#CpClassicLink {{
        color: {c["rail_ink"]}; font-family: Cambria; background-color: transparent;
    }}
    QLabel#CpBrand {{ color: {c["rail_ink"]}; font-family: Georgia; font-weight: bold; }}
    QLabel#CpRailTitle {{ color: {c["rail_ink"]}; font-family: Georgia; }}
    QLabel#CpThemeName, QLabel#CpProfileNote {{ color: {c["rail_ink"]}; }}
    QFrame#CpGlobalHeader QPushButton#CpMode {{ border-radius: 8px; }}
    QFrame#CpActiveModule, QPushButton#CpNavButton:checked, QPushButton#CpMode:checked {{
        background: {active}; color: {active_ink}; border-color: #ac7765;
    }}
    QFrame#CpActiveModule QLabel {{ color: {active_ink}; }}
    QFrame#CpModeGroup {{ background-color: transparent; border-color: #9a735c; }}
    QPushButton#CpNavButton:hover:!checked, QPushButton#CpClassicLink:hover {{
        background-color: {"#724044" if mode == "dark" else "#e1c7ac"};
    }}
    QWidget#ArchivePreviewPage QLabel {{
        background-color: transparent; color: {c["ink"]}; font-family: Cambria;
    }}
    QWidget#ArchivePreviewPage QLabel#Muted, QWidget#ArchivePreviewPage QLabel#CpBankCaption {{
        color: {c["muted"]}; font-family: Segoe UI;
    }}
    QWidget#ArchivePreviewPage QLabel#ScreenTitle,
    QWidget#ArchivePreviewPage QLabel#CpConnectionTitle {{
        color: {c["accent"]}; font-family: Georgia; font-weight: bold;
    }}
    QWidget#ArchivePreviewPage QFrame#CpBankDossier {{
        background: transparent; border-color: transparent;
    }}
    QWidget#ArchivePreviewPage QFrame#CpBankRegister, QWidget#ArchivePreviewPage QFrame#CpBankSummary {{
        background: transparent; border-color: {c["line"]}; border-radius: 8px;
    }}
    QWidget#ArchivePreviewPage QFrame#CpCashPins {{
        background-color: {c["control"]}; border-color: {c["line"]};
    }}
    QWidget#ArchivePreviewPage QComboBox, QWidget#ArchivePreviewPage QLineEdit,
    QFrame#CpRail QComboBox {{
        color: {c["ink"]}; background-color: {c["control"]}; border-color: {c["line"]};
        selection-background-color: {c["select"]}; selection-color: {c["ink"]};
    }}
    QWidget#ArchivePreviewPage QLineEdit:focus, QWidget#ArchivePreviewPage QComboBox:focus {{
        border-color: {c["accent"]};
    }}
    QWidget#ArchivePreviewPage QTreeWidget {{
        color: {c["ink"]}; background-color: transparent; alternate-background-color: transparent;
        gridline-color: {c["line"]}; border-color: {c["line"]};
        selection-background-color: {c["select"]}; selection-color: {c["ink"]}; font-family: Cambria;
    }}
    QWidget#ArchivePreviewPage QHeaderView::section {{
        color: {c["ink"]}; background-color: {c["control"]}; border-color: {c["line"]};
        font-family: Cambria; font-weight: bold;
    }}
    QWidget#ArchivePreviewPage QTreeWidget::item:selected {{
        color: {c["ink"]}; background-color: {c["select"]};
    }}
    QWidget#ArchivePreviewPage QTabWidget::pane {{
        background-color: transparent; border-color: {c["line"]};
    }}
    QWidget#ArchivePreviewPage QTabBar::tab {{
        color: {c["ink"]}; background-color: {c["control"]};
        border-color: {c["line"]}; font-family: Cambria;
    }}
    QWidget#ArchivePreviewPage QTabBar::tab:selected {{
        color: {active_ink}; background: {active}; border-color: #ac7765;
    }}
    QWidget#ArchivePreviewPage QScrollBar::handle:horizontal,
    QWidget#ArchivePreviewPage QScrollBar::handle:vertical {{ background-color: {c["rim"]}; }}
    QScrollBar::handle:horizontal, QScrollBar::handle:vertical {{
        background-color: {c["rim"]};
    }}
    QScrollBar:horizontal, QScrollBar:vertical {{
        background-color: {c["paper"]};
    }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background-color: {c["paper"]};
    }}
    """


def selection_brush(mode):
    stops = "#eac7a0,stop:1 #c89972" if mode == "dark" else "#8a3442,stop:1 #651a24"
    return f"qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {stops})"


def selection_ink(mode):
    return "#2f1c14" if mode == "dark" else "#fff1df"


def native_portfolio_style(mode):
    c = PALETTES[mode]
    alt = "#4b3b33" if mode == "dark" else "#e6d9ca"
    surface = "#42372f" if mode == "dark" else "#f3e7d9"
    positive = "#bdd09c" if mode == "dark" else "#36562e"
    negative = "#f1b29d" if mode == "dark" else "#8b342c"
    return f"""
    QFrame#CpBankSummary {{
        background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {c["control"]},stop:1 {surface});
        border-color:{c["line"]};
    }}
    QFrame#CpBankRegister {{ background:transparent; border-color:{c["line"]}; }}
    QFrame#CpBankDossier {{ background:transparent; border-color:transparent; }}
    QFrame#CpCashPins {{ background:{c["control"]}; }}
    QFrame#CpBankSummary QLabel, QFrame#CpCashPins QLabel {{ color:{c["ink"]}; }}
    QFrame#CpBankSummary QLabel#CpBankCaption, QLabel#CpBankDelta {{ color:{c["muted"]}; }}
    QLabel#CpBankFigure {{ font-family:Cambria; font-weight:bold; }}
    QLabel#CpBankDelta[tone="positive"] {{ color:{positive}; }}
    QLabel#CpBankDelta[tone="negative"] {{ color:{negative}; }}
    QWidget#ArchivePositionPage, QWidget#ArchiveTreeViewport {{ background:transparent; }}
    QTreeWidget#BankTable, QTreeWidget#CpBankPositions {{
        background:transparent; alternate-background-color:{alt}; border-color:{c["line"]};
        color:{c["ink"]}; selection-color:{c["ink"]}; selection-background-color:{c["select"]};
    }}
    QFrame#CpBankDossier QTreeWidget#BankTable, QFrame#CpBankDossier QTabWidget::pane {{
        border-color: transparent;
    }}
    QTreeWidget#BankTable::item, QTreeWidget#CpBankPositions::item {{
        border-color:{c["line"]};
    }}
    QTreeWidget#BankTable QHeaderView::section, QTreeWidget#CpBankPositions QHeaderView::section {{
        background:{c["control"]}; color:{c["ink"]}; border-color:{c["line"]};
    }}
    QTreeWidget#CpBankPositions QHeaderView::section:checked {{
        background:{c["select"]};
    }}
    QTabBar#AssetClassTabs::tab {{
        background:{c["control"]}; color:{c["ink"]}; border-color:{c["line"]};
    }}
    QTabBar#AssetClassTabs::tab:selected {{
        background:{selection_brush(mode)}; color:{selection_ink(mode)};
    }}
    QTabBar#AssetClassTabs::tab:selected:focus {{
        border-color: {"#ffe6bd" if mode == "dark" else "#ffce95"};
    }}
    QTabBar#AssetClassTabs QToolButton {{
        color:{c["ink"]}; background:{c["control"]}; border-color:{c["line"]};
    }}
    """


def skin_window(base):
    class ArchivePreview(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.base_stack_policy = self.screens.sizePolicy()
            self.archive_ground = ArchiveGround(self.centralWidget(), self)
            self.design_spine = ArchiveSpine(self.centralWidget(), self.archive_ground)
            self._sync_design_skin()

        def _design_active(self, theme=None):
            if theme is None:
                theme = self.portfolio.theme.currentData()
            return (getattr(self, "current_screen", None) == "portfolio"
                    and getattr(self, "managed_broker", None) is not None
                    and theme in ("archive", "archive_light"))

        def _sync_archive_chrome(self, *_):
            if self._design_active():
                appearance = self._appearance
                self._appearance = "companion"
                try:
                    super()._sync_archive_chrome()
                finally:
                    self._appearance = appearance
            else:
                super()._sync_archive_chrome()

        def _window_stylesheet(self, theme):
            if not self._design_active(theme):
                return super()._window_stylesheet(theme)
            light = theme.endswith("_light")
            base_theme = "companion_light" if light else "companion"
            mode = "light" if light else "dark"
            colors = PALETTES[mode]
            status = (
                f"QStatusBar {{background:{colors['paper']};color:{colors['ink']};}}"
                f"QStatusBar QToolButton {{background:{colors['control']};color:{colors['ink']};"
                f"border:1px solid {colors['line']};padding:4px;}}"
            )
            return super()._window_stylesheet(base_theme) + chrome(mode) + status

        def resizeEvent(self, event):
            super().resizeEvent(event)
            if hasattr(self, "archive_ground") and self._design_active():
                self.botanical.setVisible(event.size().width() >= 1400 and event.size().height() >= 720)

        def _show_screen(self, key):
            was_active = hasattr(self, "archive_ground") and self._design_active()
            super()._show_screen(key)
            if hasattr(self, "archive_ground") and was_active != self._design_active():
                self._change_theme(self.portfolio.theme.currentData(), persist=False)

        def _change_theme(self, theme, persist=True):
            bars = []
            page = getattr(self, "bank_workspace", None)
            if page is not None and page.screen == "portfolio" and self.current_screen == "portfolio":
                for area in (self.bank_scroll, page.positions, page.trades, page.receipts):
                    for bar in (area.horizontalScrollBar(), area.verticalScrollBar()):
                        bars.append((bar, bar.value()))
            super()._change_theme(theme, persist)
            if hasattr(self, "archive_ground"):
                self._sync_design_skin()
            if bars:
                def restore_scroll():
                    for scrollbar, value in bars:
                        if not sip.isdeleted(scrollbar):
                            scrollbar.setValue(value)
                QTimer.singleShot(0, restore_scroll)

        def _show_bank_workspace(self, key):
            super()._show_bank_workspace(key)
            if key == "portfolio" and self.bank_workspace.objectName() != "ArchivePreviewPage":
                page = self.bank_workspace
                page.setObjectName("ArchivePreviewPage")
                page.pages[1].setObjectName("ArchivePositionPage")
                self.bank_scroll.viewport().setObjectName("ArchivePreviewViewport")
                viewports = [table.viewport() for table in (page.positions, page.trades, page.receipts)]
                for viewport in viewports:
                    viewport.setObjectName("ArchiveTreeViewport")
                for widget in (page, page.pages[1], self.bank_scroll.viewport(), *viewports):
                    widget.setAutoFillBackground(False)
                page.emblem.setMinimumSize(46, 46)
                page.asset_tabs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                if not getattr(page, "_archive_hooks", False):
                    page.asset_tabs.currentChanged.connect(self._skin_asset_tab_icons)
                    page.position_detail.installEventFilter(self.archive_ground)
                    self.bank_scroll.verticalScrollBar().valueChanged.connect(self.archive_ground.update)
                    page._archive_hooks = True
            self._sync_design_skin()

        def _sync_design_skin(self):
            from ui.companion_art import icon, screen_mark
            from ui.responsive_tables import ReportHeader
            theme = self.portfolio.theme.currentData()
            active = self._design_active(theme)
            self.archive_ground.setVisible(active)
            self.design_spine.setVisible(active)
            if active:
                stack_policy = self.screens.sizePolicy()
                stack_policy.setVerticalPolicy(QSizePolicy.Policy.Ignored)
                self.screens.setSizePolicy(stack_policy)
            else:
                self.screens.setSizePolicy(self.base_stack_policy)
            if not active:
                return
            mode = "light" if theme.endswith("_light") else "dark"
            self.archive_ground.mode = mode
            self.design_spine.update()
            self.theme_name.setText("Archive")
            self.theme_name.setToolTip("Archive")
            self.botanical.clear()
            self.botanical.setVisible(self.width() >= 1400 and self.height() >= 720)
            rail_ink = PALETTES[mode]["rail_ink"]
            self.global_mark.setPixmap(icon("analytics", theme, rail_ink).pixmap(self.global_mark.size()))
            rail_mark = QPixmap(self.rail_mark.size())
            rail_mark.fill(Qt.GlobalColor.transparent)
            with QPainter(rail_mark) as painter:
                painter.drawPixmap(7, 3, icon("portfolio", theme, rail_ink).pixmap(22, 22))
            self.rail_mark.setPixmap(rail_mark)
            for mark, kind, active in self.global_modules:
                glyph = "portfolio" if kind == "sprout" else kind
                ink = selection_ink(mode) if active else rail_ink
                mark.setPixmap(icon(glyph, theme, ink).pixmap(mark.size()))
            for key, button in self.local_buttons.items():
                glyph = "home" if key == "overview" else key
                mark = icon(glyph, theme, PALETTES[mode]["rail_ink"])
                mark.addPixmap(icon(glyph, theme, selection_ink(mode)).pixmap(23, 23),
                               QIcon.Mode.Normal, QIcon.State.On)
                button.setIcon(mark)
            self.setStyleSheet(self._window_stylesheet(theme))
            if self.bank_workspace is not None:
                page = self.bank_workspace
                page.set_theme("companion_light" if mode == "light" else "companion")
                page.setStyleSheet(page.styleSheet() + native_portfolio_style(mode))
                page.emblem.setPixmap(screen_mark("portfolio", "archive_light" if mode == "light" else "archive"))
                for table in (page.positions, page.trades, page.receipts):
                    palette = table.palette()
                    palette.setColor(QPalette.ColorRole.Base, QColor(PALETTES[mode]["paper"]))
                    palette.setColor(QPalette.ColorRole.Window, QColor(PALETTES[mode]["paper"]))
                    table.setPalette(palette)
                self._skin_asset_tab_icons()
                for header in page.findChildren(ReportHeader):
                    header.sort_color = QColor(PALETTES[mode]["ink"])
            self.archive_ground.update()

        def _skin_asset_tab_icons(self, *_):
            if not self._design_active():
                return
            from ui.companion_art import icon
            page = self.bank_workspace
            theme = self.portfolio.theme.currentData()
            mode = self.archive_ground.mode
            for index, (_, _, glyph) in enumerate(page.asset_choices):
                ink = selection_ink(mode) if index == page.asset_tabs.currentIndex() else PALETTES[mode]["ink"]
                page.asset_tabs.setTabIcon(index, icon(glyph, theme, ink))

    return ArchivePreview


from ui.companion_window import CompanionWindow


ArchivePortfolioWindow = skin_window(CompanionWindow)
