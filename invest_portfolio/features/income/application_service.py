"""Application boundary for the existing read-only income snapshot."""
import json
from zoneinfo import ZoneInfo

from features.fx_rates import load_book, profile_fx_path
from features.income.snapshot_data import SnapshotData
from features.income.valuation import profile_valuations


class IncomeApplicationService:
    """Assemble the current profile snapshot for desktop income presentations.

    This service deliberately delegates all existing projection and calculation
    rules to ``SnapshotData`` and its domain helpers. It owns only the current
    read path and keeps Qt widgets out of that boundary.
    """

    def __init__(self, context):
        self.context = context

    def load_snapshot(self):
        config = self.context.config
        today = self.context.clock.now().astimezone(ZoneInfo(config.timezone)).date()
        data_dir = config.data_dir
        coupon_cache_path = data_dir / 'income-cache' / 'last-paid-coupons.json'
        try:
            payload = json.loads(coupon_cache_path.read_text(encoding='utf8'))
            paid_references = payload['rows'] if payload['schema'] == 1 and isinstance(payload['rows'], list) else []
        except (OSError, ValueError, KeyError, TypeError):
            paid_references = []

        data = SnapshotData(
            config.db_path,
            today,
            coupon_cache_path=data_dir / 'income-cache' / 'income-public-cache.sqlite3',
            allow_application_db=True,
            fx_book=load_book(profile_fx_path(data_dir), as_of=today),
            paid_references=paid_references,
            history_cache_path=data_dir / 'income-cache' / 'income-history-cache.sqlite3',
        )
        data.valuation_bases = profile_valuations(config.db_path, data.statement_sources, data.fx_book)
        return data
