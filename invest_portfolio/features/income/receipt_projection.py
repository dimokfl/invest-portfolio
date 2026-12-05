"""Shared actual-only view, reusing the calendar's source reconciliation rules."""
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo
from .snapshot_data import SnapshotData


@dataclass(frozen=True)
class ReceiptProjection:
    payments:tuple
    problem_kinds:frozenset
    unassigned:tuple
    missing_positions:tuple
    unattributed:tuple


def project_receipts(path,legacy,known_keys,*,connection=None,today=None):
    from pathlib import Path
    today=today or datetime.now(ZoneInfo('Europe/Astrakhan')).date()
    data=SnapshotData(path,today,allow_application_db=True,history_only=True,connection=connection,
        history_cache_path=Path(path).parent/'income-cache'/'income-history-cache.sqlite3')
    originals={str(row['id']):row for row in legacy};payments=[];unassigned=[];unattributed=[];problems=set(data.receipt_problem_kinds)
    for row in data.history:
        key=(row.asset_type,row.asset_id)
        if row.account_id is None:unattributed.append(row)
        if key not in known_keys:
            unassigned.append(row)
        original=originals.get(str(row.payment_id),{}) if row.source_ref.startswith('legacy:payments:') else {}
        item=dict(original,id=row.payment_id,asset_type=row.asset_type,asset_id=row.asset_id,
            payment_date=row.day.isoformat(),payment_type=original.get('payment_type') or row.kind,
            account=row.account,account_id=row.account_id,amount=str(row.amount),source_ref=row.source_ref,source_note=row.note)
        payments.append(item)
    return ReceiptProjection(tuple(payments),frozenset(problems),tuple(unassigned),tuple(data.unmatched_positions),tuple(unattributed))
