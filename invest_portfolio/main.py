"""Application entry point. Imports do not open portfolio storage."""
import sys
def main(argv=None):
    from runtime.config import parse_runtime_args
    from runtime.bootstrap import build_context, initialize_context
    context = build_context(parse_runtime_args(argv))
    initialize_context(context)
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtGui import QFont
    from PyQt6.QtCore import QTimer
    from ui.styles import build_qss
    from ui.main_window import MainWindow
    settings = context.settings
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss(
        theme_name=settings.get("theme", "classic"),
        header_size=settings.get("font_header_size", 10),
        value_size=settings.get("font_value_size", 11),
        info_size=settings.get("font_info_size", 11),
        topbar_size=settings.get("font_topbar_size", 10),
        sidebar_size=settings.get("font_sidebar_size", 12),
        result_size=settings.get("font_result_size", 11),
        button_size=settings.get("font_button_size", 11),
        family=settings.get("font_family", "Segoe UI"),
    ))
    app.setFont(QFont(settings.get("font_family", "Segoe UI"), 10))
    window = MainWindow(context=context)
    window.show()
    QTimer.singleShot(0, window.apply_fonts)
    return app.exec()

if __name__ == "__main__":
    raise SystemExit(main())
