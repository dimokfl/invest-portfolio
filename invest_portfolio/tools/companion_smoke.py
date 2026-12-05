"""Explicit packaged-runtime check, never a substitute for native acceptance."""
import hashlib
import json
import sys
from PyQt6.QtCore import QTimer


def schedule_smoke(app, window, report):
    errors = []
    previous = sys.excepthook
    sys.excepthook = lambda typ, value, tb: errors.append(typ.__name__)
    before = hashlib.sha256(window.context.config.db_path.read_bytes()).hexdigest()

    def check():
        stages = []
        try:
            for mode in ('light', 'dark'):
                window._set_mode(mode)
                for key in ('overview', 'portfolio', 'accounts', 'calendar', 'income', 'analytics'):
                    window._show_screen(key)
                    app.processEvents()
                    stages.append(f'{mode}:{key}')
            window._show_screen('portfolio')
            after = hashlib.sha256(window.context.config.db_path.read_bytes()).hexdigest()
            if before != after or errors:
                raise RuntimeError('Read-only or Qt callback check failed')
            result = {'ok': True, 'stages': stages, 'database_unchanged': True, 'offline': window.context.config.offline, 'read_only': window.context.config.read_only}
        except Exception as exc:
            result = {'ok': False, 'stages': stages, 'error_type': type(exc).__name__, 'callback_errors': errors}
        finally:
            sys.excepthook = previous
        report.write_text(json.dumps(result, indent=2), encoding='utf8')
        app.exit(0 if result['ok'] else 1)
    QTimer.singleShot(800, check)
