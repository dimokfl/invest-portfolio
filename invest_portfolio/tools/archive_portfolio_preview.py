"""Windows preview of the approved Archive skin on the 2.1.72-beta portfolio."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import traceback

from PyQt6 import sip
from PyQt6.QtCore import QSettings, QStandardPaths, QTimer
from PyQt6.QtGui import QFont, QFontDatabase, QIcon
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from tools import archive_portfolio_fixture as preview
from database import Database
from runtime.bootstrap import build_context
from runtime.config import RuntimeConfig
from ui.companion_home import LiveQuotes
from ui.archive_portfolio import ArchivePortfolioWindow


class DemoQuotes(LiveQuotes):
    def start(self):
        pass

    def positions_changed(self):
        pass


def inspect_window(app, window, evidence):
    page = window.bank_workspace
    evidence.mkdir(parents=True, exist_ok=True)
    preview.ROOT = evidence
    assert window._appearance == "companion" and not window.archive_ground.isVisible()
    checks = {"default_appearance": window._appearance}
    window._show_screen("settings")
    window.appearance_select.setCurrentIndex(window.appearance_select.findData("companion"))
    assert window._appearance == "companion"
    window.appearance_select.setCurrentIndex(window.appearance_select.findData("archive"))
    window._show_screen("portfolio")
    assert window._appearance == "archive" and window.archive_ground.isVisible()
    checks["archive_selected_from_settings"] = True
    for mode in ("light", "dark"):
        window.mode_buttons[mode].click()
        for width, height in ((1920, 1080), (1120, 700)):
            window.resize(width, height)
            page.asset_tabs.setCurrentIndex(0)
            page.positions.setCurrentItem(next(page.positions.topLevelItem(index)
                                               for index in range(page.positions.topLevelItemCount())
                                               if any(page.positions.topLevelItem(index).text(column) == "DEMO01"
                                                      for column in range(page.positions.columnCount()))))
            page.position_tabs.setCurrentIndex(0)
            QTest.qWait(150)
            assert (window.width(), window.height()) == (width, height)
            shot = window.grab()
            assert shot.save(str(evidence / f"archive-{mode}-{width}x{height}.png"))
            screen = window.screen()
            checks[f"{mode}-{width}x{height}"] = {
                "pixels": [shot.width(), shot.height()],
                "client": [window.width(), window.height()],
                "device_pixel_ratio": window.devicePixelRatio(),
                "logical_dpi": screen.logicalDotsPerInch(),
                "screen": [screen.geometry().width(), screen.geometry().height()],
                "rows": page.positions.topLevelItemCount(),
                "platform": app.platformName(),
                "route": window.current_screen,
                "dossier": page.position_title.text(),
            }
            preview.check_funds(app, window, page, mode, width, height)
            checks[f"{mode}-{width}x{height}"]["funds_mouse_keyboard"] = True
    preview.check_portfolio_state(app, window, page)
    checks["theme_transition_preserved_context"] = True
    window.mode_buttons["dark"].click()
    window.window_mode_store.sync()
    checks["persisted"] = {
        "mode": window.window_mode_store.value("appearance/mode"),
        "appearance": window.window_mode_store.value("appearance/family"),
    }
    assert checks["persisted"] == {"appearance": "archive", "mode": "dark"}
    return checks


def run(version, evidence=None, verify_restart=False):
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Investments Archive Portfolio Preview")
    app.setApplicationVersion(version)
    app.setStyle("Fusion")
    for name in ("segoeui.ttf", "segoeuib.ttf", "cambria.ttc", "cambriab.ttf", "georgia.ttf", "georgiab.ttf"):
        QFontDatabase.addApplicationFont(str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name))
    app.setFont(QFont("Segoe UI", 10))
    import ui.companion

    app.setWindowIcon(QIcon(str(ui.companion.ARCHIVE_ASSETS / "investments.ico")))
    with TemporaryDirectory(prefix="investments-archive-demo-") as temp:
        profile = Path(temp)
        Database(profile / "portfolio.db", initialize=True)
        context = build_context(RuntimeConfig(profile, offline=True, read_only=True))
        import ui.companion_reports

        ui.companion_reports.LiveQuotes = DemoQuotes
        window = ArchivePortfolioWindow(context, managed_broker=preview.PreviewBroker(), public_logos=False)
        if evidence:
            prefs = evidence / "preview-window.ini"
        else:
            folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
            prefs = Path(folder) / "portfolio-preview.ini"
        window.window_mode_store = QSettings(str(prefs), QSettings.Format.IniFormat)
        window.restore_appearance()
        window.profile_note.setText("Демонстрационный профиль\nСинтетические данные")
        window.setWindowTitle(f"Investments Companion {version} · Портфель (демо)")
        window.statusBar().showMessage("Демонстрационные данные · локальная проверка")
        window.show_startup()
        window._show_screen("portfolio")

        def run_checks():
            evidence.mkdir(parents=True, exist_ok=True)
            dest = evidence / ("restart.json" if verify_restart else "verification.json")
            try:
                if verify_restart:
                    assert window._appearance == "archive" and window._active_mode() == "dark"
                    result = {"appearance": window._appearance, "mode": window._active_mode(),
                              "route": window.current_screen, "dpi": window.screen().logicalDotsPerInch()}
                else:
                    result = inspect_window(app, window, evidence)
                dest.write_text(json.dumps({"ok": True, "version": version, **result}, indent=2), encoding="utf-8")
                app.exit(0)
            except Exception:
                dest.write_text(json.dumps({"ok": False, "error": traceback.format_exc()}, indent=2), encoding="utf-8")
                app.exit(1)

        if evidence:
            QTimer.singleShot(350, run_checks)
        result = app.exec()
        app.processEvents()
        window.close()
        sip.delete(window)
        app.processEvents()
        return result
