"""Offline Companion entry point; existing profile is always read-only."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

VERSION = '2.1.104-beta'


def parse_window_size(value):
    try:
        width, height = map(int, value.lower().split('x'))
        if not 1120 <= width <= 7680 or not 630 <= height <= 4320:
            raise ValueError()
        return width, height
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError('Размер окна: ширинаxвысота, минимум 1120x630.') from None


def snapshot_status(database, timezone):
    stamp = datetime.fromtimestamp(Path(database).stat().st_mtime, ZoneInfo(timezone)).strftime('%d.%m.%Y %H:%M UTC%z')
    return f'Только просмотр · котировки не обновляются · файл: {stamp}'


def open_context(profile, *, ledger_path=None):
    profile = Path(profile).expanduser().resolve()
    if not (ledger_path or profile / 'portfolio.db').is_file():
        raise FileNotFoundError('Выберите папку, содержащую portfolio.db.')
    from runtime.config import RuntimeConfig
    from runtime.bootstrap import build_context, initialize_context
    context = initialize_context(build_context(RuntimeConfig(profile, offline=True, read_only=True, ledger_path=ledger_path)))
    return context


def restart_application(executable, arguments):
    return subprocess.Popen([str(executable), *arguments],
                            env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'})


def install_machine_update(executable, version):
    from ctypes import windll
    from runtime.companion_update import apply_package, find_package, install_root
    from runtime.companion_windows import machine_root
    try:
        root = install_root(executable, VERSION)
        if root != machine_root() or not windll.shell32.IsUserAnAdmin():
            return 1
        package = find_package(root, VERSION)
        if package is None or package.version != version:
            return 1
        apply_package(root, VERSION, package)
    except (BadZipFile, KeyError, OSError, ValueError):
        return 1
    return 0


def main(argv=None):
    launch_args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description='Companion — мониторинг сохранённого портфеля')
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--new-profile', type=Path, help='Создать новый пустой профиль')
    parser.add_argument('--theme', choices=['light', 'dark', 'system'])
    parser.add_argument('--appearance', choices=['companion', 'archive'])
    parser.add_argument('--window-size', type=parse_window_size, help='Начальный размер окна, например 1120x700')
    parser.add_argument('--broker-module-root', type=Path, help='Папка с проверенным модулем Т-Инвестиций')
    parser.add_argument('--managed-broker', action='store_true', help='Сохранённые подключения Т-Инвестиций')
    parser.add_argument('--logo-cache-dir', type=Path, help='Папка кеша публичных логотипов эмитентов')
    parser.add_argument('--broker-data-dir', type=Path, help='Отдельный профиль с сохранёнными подключениями')
    start_page = parser.add_mutually_exclusive_group()
    start_page.add_argument('--open-broker', action='store_true', help='Открыть настройки подключения Т-Инвестиций')
    start_page.add_argument('--open-portfolio', action='store_true', help='Открыть Портфель при запуске')
    start_page.add_argument('--open-income', action='store_true', help='Открыть Доход на год вперёд при запуске')
    start_page.add_argument('--open-monthly', action='store_true', help='Открыть стоимость портфеля по месяцам')
    parser.add_argument('--legacy', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--smoke-report', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--run-this-version', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--install-machine-update', help=argparse.SUPPRESS)
    parser.add_argument('--archive-demo', action='store_true', help='Открыть учебный портфель')
    parser.add_argument('--archive-evidence', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--verify-archive-restart', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(launch_args)
    if args.archive_demo:
        from tools.archive_portfolio_preview import run
        return run(VERSION, args.archive_evidence, args.verify_archive_restart)
    machine = False
    if getattr(sys, 'frozen', False):
        from runtime.companion_update import install_root
        from runtime.companion_windows import machine_root, profile_folder
        executable = Path(sys.executable)
        if args.install_machine_update is not None:
            return install_machine_update(executable, args.install_machine_update)
        machine = install_root(executable, VERSION) == machine_root()
        if machine and not (args.data_dir or args.new_profile or args.legacy):
            profile = profile_folder()
            if (profile / 'portfolio.db').is_file():
                args.data_dir = profile
            else:
                args.new_profile = profile
        if machine and not args.legacy:
            args.managed_broker = True
            if args.broker_module_root is None:
                args.broker_module_root = executable.parent
    if args.new_profile and args.data_dir:
        parser.error('Укажите либо --new-profile, либо --data-dir.')
    if args.managed_broker and args.broker_module_root is None:
        parser.error('--managed-broker требует --broker-module-root')
    if args.broker_data_dir and not args.managed_broker:
        parser.error('--broker-data-dir требует --managed-broker')
    if args.legacy:
        if args.data_dir is None:
            parser.error('--legacy requires --data-dir')
        from tools.preview_monitoring_shell import main as legacy_main
        return legacy_main(['--data-dir', str(args.data_dir), '--legacy'])
    from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from PyQt6.QtGui import QDesktopServices, QFont, QFontDatabase, QIcon
    from PyQt6.QtCore import QSettings, QStandardPaths, QTimer, QUrl
    app = QApplication([sys.argv[0]])
    app.setApplicationName('Investments Companion')
    app.setApplicationVersion(VERSION)
    from ui.companion import ARCHIVE_ASSETS
    app.setWindowIcon(QIcon(str(ARCHIVE_ASSETS / 'investments.ico')))
    app.setStyle('Fusion')
    # Register Windows fonts explicitly: offscreen Qt and packaged native Qt
    # must render the same Cyrillic text and currency signs.
    for name in ('segoeui.ttf', 'segoeuib.ttf', 'segoeuis.ttf'):
        font_path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / name
        if font_path.is_file():
            QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont('Segoe UI', 10))
    update_root = pending = None
    if getattr(sys, 'frozen', False) and not args.smoke_report:
        from runtime.companion_install import plain
        from runtime.companion_update import active_version, apply_package, find_package, install_root, installed_executable, restore_version
        update_root = install_root(Path(sys.executable), VERSION)
        if update_root is not None and not args.run_this_version:
            try:
                active = active_version(update_root)
                if active != VERSION:
                    restart_application(installed_executable(update_root, active), launch_args)
                    return 0
            except (OSError, ValueError) as error:
                QMessageBox.warning(None, 'Обновление программы', str(error))
                update_root = None
    profile = args.new_profile or args.data_dir
    if profile is None:
        selected, _ = QFileDialog.getOpenFileName(None, 'Открыть сохранённый портфель — только просмотр', '', 'База портфеля (portfolio.db)')
        if not selected:
            return 0
        profile = Path(selected).parent
    try:
        broker_profile_only = (machine and args.managed_broker and not args.broker_data_dir
                               and Path(profile).resolve() == profile_folder().resolve())
        if broker_profile_only:
            from runtime.companion_profile import prepare_broker_profile
            ledger = prepare_broker_profile(Path(profile))
        else:
            ledger = None
        if args.new_profile and not broker_profile_only:
            from tools.init_empty_profile import main as init_profile
            init_profile(['--data-dir', str(profile)])
        context = open_context(profile, ledger_path=ledger)
        broker = None
        if args.managed_broker:
            from functools import partial
            from features.portfolio.managed_broker import ManagedBroker, checked_transport
            broker_profile = args.broker_data_dir.resolve(strict=True) if args.broker_data_dir else context.config.data_dir
            if args.broker_data_dir and not (broker_profile / 'broker-accounts' / 'connections.sqlite').is_file():
                raise FileNotFoundError('В выбранном профиле нет сохранённых подключений.')
            broker = ManagedBroker(broker_profile, partial(checked_transport, args.broker_module_root))
        from ui.archive_portfolio import ArchivePortfolioWindow
        logo_cache = args.logo_cache_dir
        if broker is not None and logo_cache is None:
            local = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
            logo_cache = Path(local) / 'Investments Companion' / 'public-cache' / 'issuer-logos'
        window = ArchivePortfolioWindow(context, broker_module_root=args.broker_module_root, managed_broker=broker,
                                 broker_only=broker_profile_only,
                                 allow_archive=True,
                                 public_logos=broker is not None, logo_cache_dir=logo_cache)
        window.setWindowIcon(app.windowIcon())
        if update_root is not None:
            def check_update():
                nonlocal pending
                try:
                    package = find_package(update_root, VERSION)
                except (OSError, ValueError) as error:
                    QMessageBox.warning(window, 'Обновление программы', str(error))
                    return
                if package is None:
                    QMessageBox.information(window, 'Обновление программы',
                                            f'Установлена версия {VERSION}. В папке Update нет нового пакета с файлом SHA-256.')
                    return
                answer = QMessageBox.question(
                    window, 'Обновление программы',
                    f'Найдена версия {package.version}. Установить её и перезапустить Companion?\n\n'
                    'Подтверждайте только пакет из доверенного источника.',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
                )
                if answer == QMessageBox.StandardButton.Yes and window.close():
                    pending = package

            def open_update_folder():
                try:
                    folder = plain(update_root / 'Update')
                    folder.mkdir(exist_ok=True)
                    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                        raise OSError('Не удалось открыть папку Update.')
                except (OSError, ValueError) as error:
                    QMessageBox.warning(window, 'Обновление программы', str(error))

            window.software_update = check_update, open_update_folder
        if not args.smoke_report and not args.window_size and getattr(sys, 'frozen', False):
            local = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
            if broker is None:
                from hashlib import sha256
                profile_key = sha256(str(profile.resolve()).casefold().encode('utf8')).hexdigest()
                window_filename = f'window-{profile_key}.ini'
            else:
                window_filename = 'window.ini'
            preferences = Path(local) / 'Investments Companion' / window_filename
            window.window_mode_store = QSettings(str(preferences), QSettings.Format.IniFormat)
        window.restore_appearance(args.theme, args.appearance)
        title_source = ('Т-Банк' if broker_profile_only else 'Т-Банк и прежний учёт') if broker else 'сохранённый портфель'
        window.setWindowTitle(f'Investments Companion {VERSION} · {title_source}')
        message = ('Т-Банк · автообновление при открытом приложении' if broker else
                   snapshot_status(context.config.db_path, context.config.timezone))
        window.statusBar().showMessage(message)
        window.statusBar().setToolTip(str(context.config.data_dir))
        window.show_startup()
        if args.window_size:
            window.showNormal()
            window.resize(*args.window_size)
        empty_machine_profile = machine and broker is not None and not broker.accounts()
        if args.open_broker or (empty_machine_profile and not args.smoke_report):
            window._show_screen('broker')
            if empty_machine_profile and window.managed_panel is not None:
                QTimer.singleShot(0, window.managed_panel.add_account)
        elif args.open_portfolio:
            window._show_screen('portfolio')
        elif args.open_income:
            window._show_screen('income')
            period = window.income_page.year_filter
            period.setCurrentIndex(period.findData('forward'))
        elif args.open_monthly:
            window._show_reports(report='bank:monthly' if broker else 'growth')
            if broker:
                period = window.extra_reports.bank_view.period
                period.setCurrentIndex(period.findData('all'))
    except Exception:
        if args.smoke_report:
            args.smoke_report.write_text('{"ok":false,"stage":"startup"}', encoding='utf8')
            return 1
        QMessageBox.critical(None, 'Не удалось открыть портфель', 'Проверьте, что выбран файл portfolio.db из совместимой сохранённой копии Investments. Данные не изменены. Закройте окно и выберите другую копию при следующем запуске.')
        return 1
    if args.smoke_report:
        from tools.companion_smoke import schedule_smoke
        schedule_smoke(app, window, args.smoke_report)
    elif broker is not None:
        window.enable_broker_auto_refresh()
        if broker_profile_only:
            window.fx_page.enable_public_refresh()
    result = app.exec()
    from PyQt6.QtCore import QEvent
    window.close()
    window.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if pending is not None:
        args_for_restart = [*launch_args]
        if args.new_profile:
            args_for_restart = [
                arg.replace('--new-profile', '--data-dir', 1)
                if arg == '--new-profile' or arg.startswith('--new-profile=') else arg
                for arg in args_for_restart
            ]
        if not any(arg in ('--data-dir', '--new-profile') or arg.startswith(('--data-dir=', '--new-profile='))
                   for arg in launch_args):
            args_for_restart.extend(('--data-dir', str(profile)))
        args_for_restart = [arg for arg in args_for_restart if arg != '--run-this-version']
        try:
            if machine:
                from runtime.companion_windows import elevate_and_wait
                updater_status = elevate_and_wait(Path(sys.executable), ['--install-machine-update', pending.version])
                if updater_status:
                    raise OSError(f'Windows не установила пакет обновления (код {updater_status}).')
                executable = installed_executable(update_root, pending.version)
            else:
                executable = apply_package(update_root, VERSION, pending)
            try:
                child = restart_application(executable, args_for_restart)
                try:
                    if child.wait(timeout=3) != 0:
                        raise OSError('Новая версия завершилась с ошибкой при запуске.')
                except subprocess.TimeoutExpired:
                    pass
            except OSError:
                if not machine:
                    restore_version(update_root, pending.version, VERSION)
                else:
                    args_for_restart.append('--run-this-version')
                raise
        except (BadZipFile, KeyError, OSError, ValueError) as error:
            QMessageBox.warning(None, 'Обновление программы', f'Обновление не завершено.\n\n{error}')
            restart_application(sys.executable, args_for_restart)
    return result


if __name__ == '__main__':
    raise SystemExit(main())

