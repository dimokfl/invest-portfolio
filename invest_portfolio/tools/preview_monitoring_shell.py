"""Explicit isolated-data entry point for the first owner review."""
import argparse,sys
from pathlib import Path
import json
from tempfile import TemporaryDirectory

if __package__ in (None,''):sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    parser=argparse.ArgumentParser(description='Новая оболочка на отдельной копии данных')
    parser.add_argument('--data-dir',type=Path,required=True)
    parser.add_argument('--public-rates',action='store_true',help='Автоматические курсы ЦБ на временной копии профиля, без брокерских подключений')
    parser.add_argument('--public-logos',action='store_true',help='Только публичные логотипы в кеше отдельной копии; брокерская сеть остаётся отключена')
    parser.add_argument('--legacy',action='store_true',help='Исходный интерфейс на отдельной копии для сравнения')
    parser.add_argument('--capture',type=Path,help='Снимок открытого окна для просмотра')
    from ui.monitoring_theme import THEME_NAMES
    parser.add_argument('--theme',choices=list(THEME_NAMES),help='Начальная тема предпросмотра; оригинальные настройки не изменяются')
    parser.add_argument('--kind',choices=['all','bond','stock','fund','option','future'],default='all')
    parser.add_argument('--screen',choices=['portfolio','accounts','income','calendar','fx','analytics'],default='portfolio')
    parser.add_argument('--state',choices=['current','closed','all'],default='current')
    parser.add_argument('--ticker',help='Бумага, выбранная при открытии')
    args=parser.parse_args(argv)
    temporary=None
    data_dir=args.data_dir.resolve()
    if args.legacy or args.public_rates:
        # Enforce isolation here too, even for direct command-line invocation.
        from runtime.backup import create_snapshot
        temporary=TemporaryDirectory(prefix='investments-legacy-comparison-')
        cloned=Path(temporary.name)
        create_snapshot(data_dir/'portfolio.db',cloned/'portfolio.db')
        preferences={'auto_refresh_on_startup':False,'_auto_refresh_migration_version':1,'backup_on_startup':False}
        if (data_dir/'settings.json').exists():
            stored=json.loads((data_dir/'settings.json').read_text(encoding='utf-8-sig'))
            for key in ('theme','font_family','font_value_size'):
                if key in stored:preferences[key]=stored[key]
        (cloned/'settings.json').write_text(json.dumps(preferences,ensure_ascii=False),encoding='utf8')
        if args.public_rates and not args.legacy:
            import shutil
            for relative in ('market-cache/cbr-rates.json','income-cache/income-public-cache.sqlite3','income-cache/last-paid-coupons.json','income-cache/income-history-cache.sqlite3'):
                source=data_dir/relative
                if source.is_file():
                    target=cloned/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
        data_dir=cloned
    from runtime.config import RuntimeConfig
    from runtime.bootstrap import build_context,initialize_context
    context=initialize_context(build_context(RuntimeConfig(data_dir,offline=not(args.public_rates and not args.legacy),read_only=not(args.legacy or args.public_rates))))
    if args.theme and not args.legacy:context.settings.set('monitoring_theme',args.theme)
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtGui import QFont
    from PyQt6.QtCore import QTimer
    app=QApplication([sys.argv[0]]);app.setStyle('Fusion');app.setFont(QFont('Segoe UI',10))
    if args.legacy:
        from ui.main_window import MainWindow
        from ui.styles import build_qss
        app.setStyleSheet(build_qss(theme_name=context.settings.get('theme','classic')))
        window=MainWindow(context=context);window.setWindowTitle('Исходный интерфейс · отдельная копия для сравнения')
    else:
        from ui.monitoring_shell import MonitoringShell
        from ui.companion import is_companion
        if is_companion(context.settings.get('monitoring_theme','')):
            from ui.companion_window import CompanionWindow
            window=CompanionWindow(context,initial_kind=args.kind,initial_ticker=args.ticker,public_logos=args.public_logos)
        else:
            window=MonitoringShell(context,initial_kind=args.kind,initial_ticker=args.ticker,public_logos=args.public_logos)
        window.portfolio.state.setCurrentIndex(window.portfolio.state.findData(args.state))
        window._show_screen(args.screen)
    window.show() if args.legacy else window.show_startup()
    if args.capture:QTimer.singleShot(700,lambda:window.grab().save(str(args.capture)))
    try:return app.exec()
    finally:
        if temporary is not None:temporary.cleanup()


if __name__=='__main__':raise SystemExit(main())
