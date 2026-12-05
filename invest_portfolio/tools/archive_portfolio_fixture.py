"""Render the released Companion widgets on a temporary, synthetic profile."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QToolButton


ROOT = Path(__file__).resolve().parent


def money(units, currency="rub"):
    return {"currency": currency, "units": str(units), "nano": 0}


def check_portfolio_state(app, window, page):
    """Exercise the existing controls on the synthetic feed and switch appearance."""
    window.resize(1920, 1080)
    app.setActiveWindow(window)
    page.asset_tabs.setCurrentIndex(1)
    page.search.setText("DEMO")
    page.search.setFocus()
    page.search.setSelection(1, 2)
    page.positions.sortItems(0, Qt.SortOrder.DescendingOrder)
    page.positions.setCurrentItem(page.positions.topLevelItem(1))
    page.position_tabs.setCurrentIndex(1)
    app.processEvents()
    scroll = page.positions.horizontalScrollBar()
    scroll.setValue(min(90, scroll.maximum()))

    def state():
        item = page.positions.currentItem()
        return (window.current_screen, page.asset_tabs.currentIndex(), page.position_state.currentData(),
                page.density.currentData(), page.search.text(), page.search.selectedText(), page.search.hasFocus(),
                tuple(item.text(column) for column in range(page.positions.columnCount())),
                page.position_tabs.currentIndex(), page.positions.header().sortIndicatorOrder(), scroll.value())

    before = state()
    if not page.search.hasFocus():
        raise RuntimeError("Search must have keyboard focus before switching theme")
    window.restore_appearance("light", "archive")
    app.processEvents()
    after = state()
    if before != after:
        raise RuntimeError(f"Theme transition changed native controls: {before!r} -> {after!r}")
    print("Verified route, asset class, state, registry mode, search text and selection, position, dossier tab, sort, scroll")


def portfolio_layout(window, page):
    widgets = {
        "header": window.global_header, "rail": window.side, "hub_mark": window.global_mark,
        "investments_mark": window.global_modules[1][0], "rail_mark": window.rail_mark,
        "title": page.title, "asset_tabs": page.asset_tabs, "status": page.position_state,
        "density": page.density, "search": page.search, "source": page.source,
        "summary": page.shelf_title.parentWidget(), "cash": page.cash_pins,
        "register": page.positions, "register_viewport": page.positions.viewport(),
        "dossier": page.position_detail, "dossier_title": page.position_title,
        "dossier_tabs": page.position_tabs, "trades": page.trades, "trades_viewport": page.trades.viewport(),
    }
    bounds = {}
    for name, widget in widgets.items():
        point = widget.mapTo(window, QPoint())
        bounds[name] = [point.x(), point.y(), widget.width(), widget.height()]
    return bounds


def check_funds(app, window, page, mode, width, height):
    tabs = page.asset_tabs
    funds = next(index for index, (kind, _, _) in enumerate(page.asset_choices) if kind == "etf")
    window.resize(width, height)
    window.restore_appearance(mode, "archive")
    page.search.clear()
    page.position_tabs.setCurrentIndex(0)
    tabs.setCurrentIndex(0)
    app.processEvents()
    handle = window.windowHandle()

    def click(widget, point):
        QTest.mouseClick(handle, Qt.MouseButton.LeftButton, pos=widget.mapTo(window, point))
        app.processEvents()

    def unobscured(index):
        visible = tabs.rect()
        for button in tabs.findChildren(QToolButton):
            if button.isVisible() and button.x() > visible.left():
                visible.setRight(min(visible.right(), button.x() - 1))
        return visible.contains(tabs.tabRect(index))

    def verify_funds(method):
        rows = page.positions
        tickers = {
            rows.topLevelItem(row).text(column)
            for row in range(rows.topLevelItemCount())
            for column in range(rows.columnCount())
        }
        if (tabs.currentIndex() != funds or not unobscured(funds)
                or rows.topLevelItemCount() != 2 or not {"DEMO03", "DEMO08"}.issubset(tickers)
                or page.position_title.text() not in {"DEMO03", "DEMO08"}):
            raise RuntimeError(f"{mode} / {method}: fund tab, register or dossier did not match the fixture")
        if width == 1120 and not window.grab().save(str(ROOT / f"funds-{mode}-{method}-1120.png")):
            raise RuntimeError(f"Cannot save {mode} / {method} screenshot")

    if width == 1120 and not unobscured(funds):
        right = next(button for button in tabs.findChildren(QToolButton)
                     if button.isVisible() and button.arrowType() == Qt.ArrowType.RightArrow)
        for _ in range(tabs.count()):
            if unobscured(funds):
                break
            click(right, right.rect().center())
    elif not unobscured(funds):
        raise RuntimeError(f"{mode}: Funds should be visible at {width}x{height}")
    click(tabs, tabs.tabRect(funds).center())
    verify_funds("mouse")

    tabs.setCurrentIndex(0)
    app.setActiveWindow(window)
    page.search.setFocus()
    app.processEvents()
    focus_path = []
    for _ in range(12):
        if tabs.hasFocus():
            break
        focus = app.focusWidget()
        if focus is None:
            break
        focus_path.append(focus.objectName() or type(focus).__name__)
        QTest.keyClick(focus, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    if not tabs.hasFocus():
        raise RuntimeError(f"{mode}: keyboard focus did not reach the asset tab bar: {focus_path}")
    for _ in range(funds):
        QTest.keyClick(tabs, Qt.Key.Key_Right)
    app.processEvents()
    if not tabs.hasFocus():
        raise RuntimeError(f"{mode}: asset tab bar lost keyboard focus on selection")
    verify_funds("keyboard")
    tabs.setCurrentIndex(0)
    print(f"{mode} {width}x{height}: mouse and keyboard opened Funds, fully visible, 2 ETF positions, matching dossier")


def save_details(mode, pixmap, window, page):
    reference = QImage(str(ROOT / f"reference-control-{mode}.png"))
    dossier = page.position_detail.geometry()
    top = page.position_detail.mapTo(window, QPoint(0, 0))
    left, y = top.x(), top.y()
    bottom = y + dossier.height()
    crops = (
        ("spine", QRect(0, 56, 75, 94), QRect(0, 48, 75, 94)),
        ("top", QRect(left - 10, y - 17, 222, 90), QRect(809, 156, 222, 90)),
        ("bottom", QRect(left - 10, bottom - 60, 222, 81), QRect(809, 499, 222, 81)),
    )
    result = pixmap.toImage()
    for label, result_rect, reference_rect in crops:
        result.copy(result_rect).save(str(ROOT / f"detail-{mode}-{label}-desktop.png"))
        if not reference.isNull():
            reference.copy(reference_rect).save(str(ROOT / f"detail-{mode}-{label}-reference.png"))
    if not reference.isNull():
        save_review_pair(mode, reference, result)


def save_review_pair(mode, reference, result):
    width, inset, gap = 900, 18, 18
    photos = [
        ("Эталон · студийный пилот JARVIS 10", reference),
        ("Desktop · Archive после правок", result),
    ]
    scaled = [(caption, photo.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation))
              for caption, photo in photos]
    height = 55 + max(photo.height() for _, photo in scaled) + inset
    pair = QImage(2 * width + 2 * inset + gap, height, QImage.Format.Format_RGB32)
    pair.fill(QColor("#f2e7d7" if mode == "light" else "#2d2420"))
    with QPainter(pair) as painter:
        painter.setFont(QFont("Segoe UI", 13))
        painter.setPen(QColor("#3b281f" if mode == "light" else "#f3dfc8"))
        for column, (caption, photo) in enumerate(scaled):
            x = inset + column * (width + gap)
            painter.drawText(x, 34, caption)
            painter.drawImage(x, 55, photo)
    if not pair.save(str(ROOT / f"review-{mode}.png")):
        raise RuntimeError(f"Cannot save {mode} comparison")


def save_tongue_review():
    columns = (("Эталон", "detail-{mode}-top-reference.png"),
               ("До правки", "before-tongue/detail-{mode}-top-desktop.png"),
               ("После правки", "detail-{mode}-top-desktop.png"))
    modes = (("Светлая тема", "light"), ("Тёмная тема", "dark"))
    width, height, gap = 444, 180, 14
    result = QImage(3 * width + 4 * gap, 2 * height + 114, QImage.Format.Format_RGB32)
    result.fill(QColor("#f3e8d9"))
    with QPainter(result) as painter:
        painter.setFont(QFont("Segoe UI", 12))
        painter.setPen(QColor("#3b281f"))
        for row, (theme, mode) in enumerate(modes):
            y = 44 + row * (height + 50)
            painter.drawText(gap, y - 23, theme)
            for column, (caption, name) in enumerate(columns):
                crop = QImage(str(ROOT / name.format(mode=mode)))
                if crop.isNull():
                    raise RuntimeError(f"Missing crop {name.format(mode=mode)}")
                x = gap + column * (width + gap)
                painter.drawText(x, y - 4, caption)
                painter.drawImage(x, y, crop.scaled(width, height))
    if not result.save(str(ROOT / "review-dossier-tongue.png")):
        raise RuntimeError("Cannot save dossier tongue comparison")


class PreviewBroker:
    def accounts(self):
        return [{"id": "demo-a", "name": "Учебный счёт А"},
                {"id": "demo-b", "name": "Учебный счёт Б"}]

    def projection(self, key):
        sample = [
            ("DEMO01", "Северный маяк", "bond", 10, 980, 950),
            ("DEMO02", "Станция Вектор", "share", 12, 480, 460),
            ("DEMO03", "Фонд Горизонт", "etf", 8, 1540, 1490),
            ("DEMO04", "Линия Восток", "bond", 20, 1020, 1000),
            ("DEMO05", "Мастерская Сфера", "share", 50, 165, 177),
            ("DEMO06", "Орбита", "bond", 24, 1030, 1002),
            ("DEMO07", "Студия Контур", "share", 18, 690, 650),
            ("DEMO08", "Фонд Резерв", "etf", 15, 1200, 1160),
        ]
        positions, operations = [], []
        for index, (ticker, name, kind, count, price, entry) in enumerate(sample):
            if index % 2 != (key == "demo-b"):
                continue
            uid = f"synthetic-{ticker.lower()}"
            positions.append(dict(ticker=ticker, name=name, instrumentType=kind, instrumentUid=uid,
                                  quantity={"units": str(count)}, currentPrice=money(price),
                                  averagePositionPrice=money(entry)))
            operation = dict(instrumentUid=uid, ticker=ticker, state="OPERATION_STATE_EXECUTED",
                             date="2026-11-22T11:00:00+00:00")
            operations.append(dict(operation, type="OPERATION_TYPE_BUY",
                                   payment=money(-count * entry), quantity=str(count)))
            if kind == "bond":
                operations.append(dict(operation, type="OPERATION_TYPE_COUPON",
                                       date="2026-11-25T11:00:00+00:00", payment=money(count * 12)))
        total = sum(int(row["quantity"]["units"]) * int(row["currentPrice"]["units"]) for row in positions)
        return dict(fetched_at="2026-11-29T08:00:00+00:00", pagination_complete=True,
                    identity_quarantine=[], portfolio=dict(totalAmountPortfolio=money(total), positions=positions),
                    operations=operations, positions={"money": [money(14500 if key == "demo-a" else 38000)]})

    def refresh(self, progress):
        return [(row["name"], True) for row in self.accounts()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--check-narrow", action="store_true")
    args = parser.parse_args()
    if not args.live:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path.insert(0, str(args.source.resolve()))
    from database import Database
    from runtime.bootstrap import build_context
    from runtime.config import RuntimeConfig
    from ui.companion_home import LiveQuotes
    from ui.companion_window import CompanionWindow

    LiveQuotes.start = lambda self: None
    LiveQuotes.positions_changed = lambda self: None
    app = QApplication([])
    app.setStyle("Fusion")
    for name in ("segoeui.ttf", "segoeuib.ttf", "cambria.ttc", "cambriab.ttf", "georgia.ttf", "georgiab.ttf"):
        QFontDatabase.addApplicationFont(str(Path("C:/Windows/Fonts") / name))
    app.setFont(QFont("Segoe UI", 10))
    with TemporaryDirectory(prefix="archive-design-preview-") as temp:
        profile = Path(temp)
        Database(profile / "portfolio.db", initialize=True)
        context = build_context(RuntimeConfig(profile, offline=True, read_only=True))
        window_class = CompanionWindow
        if not args.baseline:
            from archive_skin import skin_window
            window_class = skin_window(CompanionWindow)
        window = window_class(context, managed_broker=PreviewBroker(), allow_archive=False)
        window.profile_note.setText("Демонстрационный профиль\nСинтетические данные")
        window.setWindowTitle("Investments Companion · Archive / дизайн")
        window.resize(1920, 1080)
        window.show()
        window._show_screen("portfolio")
        page = window.bank_workspace
        app.processEvents()
        positions = page.positions
        if positions.topLevelItemCount():
            positions.setCurrentItem(positions.topLevelItem(0))
        if args.live:
            result = app.exec()
            sip.delete(window)
            return result
        layouts = {}
        for mode in ("light", "dark"):
            window.restore_appearance(mode, "companion")
            for width, height in ((1920, 1080), (1120, 700)):
                window.resize(width, height)
                app.processEvents()
                filename = f"{'companion' if args.baseline else 'archive'}-{mode}-{width}.png"
                pixmap = window.grab()
                if not pixmap.save(str(ROOT / filename)):
                    raise RuntimeError(f"Cannot save {filename}")
                if not args.baseline and width == 1920:
                    save_details(mode, pixmap, window, page)
                if not args.baseline:
                    layouts[f"{mode}-{width}"] = portfolio_layout(window, page)
                print(filename, pixmap.width(), pixmap.height(), f"{positions.topLevelItemCount()} rows")
        try:
            if not args.baseline:
                (ROOT / "layout.json").write_text(json.dumps(layouts, indent=2) + "\n", encoding="utf-8")
                if (ROOT / "before-tongue").is_dir():
                    save_tongue_review()
                check_portfolio_state(app, window, page)
                if args.check_narrow:
                    for mode in ("light", "dark"):
                        for width, height in ((1920, 1080), (1120, 700)):
                            check_funds(app, window, page, mode, width, height)
        finally:
            window.close()
            sip.delete(window)
            app.processEvents()
        return 0


if __name__ == "__main__":
    sys.exit(main())
