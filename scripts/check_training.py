"""Exercise every guide link and both themes on a separate empty profile."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PyQt6.QtWidgets import QApplication

from tools.companion_release import open_context
from tools.init_empty_profile import main as init_empty_profile
from ui.archive_portfolio import ArchivePortfolioWindow
from ui.help_page import BUILD_LABEL, LESSONS

app = QApplication([])
with TemporaryDirectory(dir=Path(__file__).parent) as temporary:
    profile = Path(temporary) / 'profile'
    assert init_empty_profile(['--data-dir', str(profile)]) == 0
    window = ArchivePortfolioWindow(open_context(profile))
    window.resize(1920, 1080)
    window.show()
    for theme in ('light', 'dark'):
        window._set_mode(theme)
        for key in ('overview', 'accounts', 'portfolio', 'income', 'calendar', 'analytics', 'fx', 'settings', 'help'):
            window._show_screen(key)
            app.processEvents()
            assert window.current_screen == key
        help_page = window.help_page
        assert [help_page.tabs.tabText(i) for i in range(2)] == ['Горячие клавиши', 'Обучение']
        assert BUILD_LABEL == 'Сборка от 5 декабря 2026'
        training = help_page.training
        help_page.tabs.setCurrentWidget(training)
        training.search.setText('Как посмотреть отчет по бумаге')
        assert training.title.text() == 'История и результат по бумаге'
        training.link.click()
        assert window.current_screen == 'analytics'
        assert window.extra_reports.catalog.currentData() == 'instrument_history'
        window._show_screen('help')
        training.search.setText('несуществующая тема')
        assert training.link.isHidden()
        training.search.clear()
        for _, _, _, _, route in LESSONS:
            window._open_help_route(route)
            app.processEvents()
            screen, _, report = route.partition(':')
            if report:
                assert window.current_screen == 'analytics'
                assert window.extra_reports.catalog.currentData() == report
            else:
                assert window.current_screen == screen
    window.close()
    app.processEvents()
print('Companion guide search, 14 links and 9 screens in light and dark: OK.')
