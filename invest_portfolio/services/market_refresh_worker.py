"""Фоновое обновление рыночных цен без блокировки GUI."""
from datetime import datetime

from PyQt6.QtCore import QThread, pyqtSignal
from services.http_client import request_scope
from services.http_policy import RefreshCancelled, source_circuit


class MarketRefreshWorker(QThread):
    result_ready = pyqtSignal(dict)

    def __init__(self, parent=None, *, service):
        super().__init__(parent)
        self.service = service

    def run(self):
        started_at = datetime.now().astimezone().isoformat(timespec='seconds')
        sources = set()
        try:
            with request_scope(cancelled=self.isInterruptionRequested) as sources:
                result = self.service.refresh_market_prices()
        except RefreshCancelled:
            result = {'components': {}, 'updated': 0, 'failed': 0,
                      'total': 0, 'cancelled': True}
        except Exception as exc:
            result = {
                'components': {}, 'updated': 0, 'failed': 1, 'total': 1,
                'error_type': type(exc).__name__,
            }
        result['cancelled'] = bool(result.get('cancelled') or self.isInterruptionRequested())
        result['network_health'] = {
            host: state for host, state in source_circuit.snapshot().items()
            if host in sources
        }
        result['started_at'] = started_at
        result['completed_at'] = datetime.now().astimezone().isoformat(timespec='seconds')
        self.result_ready.emit(result)
