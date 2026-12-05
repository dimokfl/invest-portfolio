"""Conservative crosswalk resolution and an explicit legacy snapshot mapper."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from uuid import UUID, uuid5

from shared.money import Money
from .models import IncomeEvent, Entitlement, Settlement, DateWindow, DatePrecision, Certainty
from .repository import SourceRecord

LEGACY_NAMESPACE=UUID('2b5c97e3-0749-41b7-863a-2c5604e6fd89')

@dataclass(frozen=True)
class ReconciliationIssue:
    code: str
    reason: str

@dataclass(frozen=True)
class ReconciliationResult:
    settlement_id: UUID | None
    issue: ReconciliationIssue | None


def reconcile(record,dataset):
    candidates={link.settlement_id for link in dataset.source_links
                if (link.provider,link.account_ref,link.external_id)==record.key}
    if len(candidates)==1:
        return ReconciliationResult(next(iter(candidates)),None)
    code='ambiguous_crosswalk' if candidates else 'missing_crosswalk'
    return ReconciliationResult(None,ReconciliationIssue(code,'An explicit source crosswalk is required; ticker/name matching is not evidence'))

@dataclass(frozen=True)
class LegacyMappingReport:
    imported: int
    unchanged: int
    issues: int


def migrate_legacy_payments(conn, *, currency_by_asset=None):
    """Explicit only. Caller must supply a disposable snapshot, never startup.

    Legacy asset/account UUIDs have their own namespace and never resolve to
    broker instruments by ticker. Derived amount_after_tax is preserved solely
    in the raw legacy payload, not as actual tax or actual net.
    """
    from .sqlite_repository import SqliteIncomeRepository
    from uuid import uuid4
    repo=SqliteIncomeRepository(conn)
    repo.initialize_schema()
    cursor=conn.execute('SELECT * FROM payments ORDER BY id')
    names=[c[0] for c in cursor.description]
    rows=[dict(zip(names,row)) for row in cursor.fetchall()]
    imported=unchanged=issues=0
    for row in rows:
        payload=json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(',',':'))
        checksum=hashlib.sha256(payload.encode('utf-8')).hexdigest()
        row_id=str(row['id'])
        previous=conn.execute("SELECT source_hash FROM income_legacy_map WHERE table_name='payments' AND row_id=?",(row_id,)).fetchone()
        if previous:
            if previous[0]==checksum:
                unchanged+=1
            else:
                with repo.transaction():
                    conn.execute('INSERT INTO income_issues(id,code,details) VALUES(?,?,?)',
                        (str(uuid4()),'legacy_row_changed','payments:'+row_id))
                issues+=1
            continue
        try:
            day=date.fromisoformat(row['payment_date'])
            currency=(currency_by_asset or {}).get((row['asset_type'],row['asset_id']))
            if currency is None:
                raise ValueError('Missing verified currency mapping')
            gross=Money(Decimal(str(row['amount'])),currency)
            if gross.amount<0:
                raise ValueError('Negative legacy row needs explicit correction evidence')
            account_ref='legacy:'+str(row.get('account') or ('unknown-row:'+row_id))
            account_id=uuid5(LEGACY_NAMESPACE,account_ref)
            event_id=uuid5(LEGACY_NAMESPACE,'payment:'+row_id)
            instrument_id=uuid5(LEGACY_NAMESPACE,str(row['asset_type'])+':'+str(row['asset_id']))
            right_id=uuid5(LEGACY_NAMESPACE,'right:'+row_id)
            settlement_id=uuid5(LEGACY_NAMESPACE,'settlement:'+row_id)
            record=SourceRecord('legacy',account_ref,'payments:'+row_id,checksum,
                'legacy:payments:'+row_id,checksum,datetime.now(timezone.utc))
            event=IncomeEvent(event_id,instrument_id,row['payment_type'],
                DateWindow(day,day+timedelta(days=1),DatePrecision.DAY),Certainty.UNVERIFIED,1)
            right=Entitlement(right_id,event_id,account_id,None,None,gross,'legacy REAL approximate; not broker-reconciled; currency from explicit mapping')
            settlement=Settlement(settlement_id,right_id,day,gross,None,None,'legacy:payments:'+row_id)
            repo.bind_account('legacy',account_ref,account_id)
            repo.save_bundle(record,event,right,settlement,
                legacy_mapping=('payments',row_id,payload))
            imported+=1
        except (ValueError,TypeError,KeyError,OverflowError) as error:
            with repo.transaction():
                conn.execute('INSERT INTO income_issues(id,code,details) VALUES(?,?,?)',
                    (str(uuid4()),'legacy_unmapped','payments:'+row_id+':'+type(error).__name__))
            issues+=1
    return LegacyMappingReport(imported,unchanged,issues)
