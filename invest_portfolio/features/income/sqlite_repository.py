"""Transactional SQLite adapter. Caller supplies the connection and data scope."""
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from enum import Enum
import hashlib
import json
from uuid import UUID, uuid4

from persistence.migrations import execute_script
from shared.money import Money, CurrencyMismatch
from shared.quality import Coverage
from .models import IncomeEvent, Entitlement, Settlement, DateWindow, DatePrecision, Certainty, require_uuid, require_text
from .repository import IncomeDataset, SourceUpsertResult, SourceLink
from .schema import SQL, SQL_V2, SCHEMA_VERSION


def initialize_income_schema(conn, *, script=SQL):
    if conn.in_transaction:
        raise ValueError('Schema activation requires its own transaction')
    conn.execute('PRAGMA foreign_keys=ON')
    migrations=((1,SQL),(2,SQL_V2)) if script==SQL else ((1,script),)
    checksums={v:hashlib.sha256(text.encode('utf-8')).hexdigest() for v,text in migrations}
    conn.execute('BEGIN IMMEDIATE')
    try:
        exists=conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='income_schema_meta'").fetchone()
        recorded=dict(conn.execute('SELECT version,checksum FROM income_schema_meta')) if exists else {}
        if sorted(recorded)!=list(range(1,len(recorded)+1)):
            raise ValueError('Income schema migration history is incomplete')
        if any(checksums.get(v)!=checksum for v,checksum in recorded.items()):
            raise ValueError('Income schema version/checksum mismatch')
        for version,text in migrations:
            if version not in recorded:
                execute_script(conn,text)
                conn.execute('INSERT INTO income_schema_meta VALUES(?,?)',(version,checksums[version]))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _json_default(value):
    if isinstance(value,(UUID,Decimal)):
        return str(value)
    if isinstance(value,date):
        return value.isoformat()
    if isinstance(value,Enum):
        return value.value
    raise TypeError(type(value).__name__)


def encode(value):
    return json.dumps(asdict(value),default=_json_default,sort_keys=True,separators=(',',':'))


def _money(value):
    return Money(Decimal(value['amount']),value['currency']) if value is not None else None


def decode_event(payload):
    v=json.loads(payload); w=v['schedule']
    return IncomeEvent(UUID(v['event_id']),UUID(v['instrument_id']),v['kind'],
        DateWindow(date.fromisoformat(w['start']) if w['start'] else None,
                   date.fromisoformat(w['end_exclusive']) if w['end_exclusive'] else None,
                   DatePrecision(w['precision'])),Certainty(v['certainty']),v['revision'])


def decode_right(payload):
    v=json.loads(payload)
    return Entitlement(UUID(v['id']),UUID(v['event_id']),UUID(v['account_id']),
        Decimal(v['quantity']) if v['quantity'] is not None else None,
        date.fromisoformat(v['quantity_as_of']) if v['quantity_as_of'] else None,_money(v['gross']),v['basis'])


def decode_settlement(payload):
    v=json.loads(payload)
    return Settlement(UUID(v['id']),UUID(v['entitlement_id']),date.fromisoformat(v['credited_on']),
        _money(v['gross']),_money(v['tax']),_money(v['net']),v['source_ref'],
        UUID(v['correction_of']) if v['correction_of'] else None)


class SqliteIncomeRepository:
    def __init__(self,conn):
        self.conn=conn
        if conn.in_transaction:
            raise ValueError('Repository requires an idle connection')
        conn.execute('PRAGMA foreign_keys=ON')
        if conn.execute('PRAGMA foreign_keys').fetchone()[0]!=1:
            raise ValueError('Foreign keys must be enabled')

    def initialize_schema(self):
        initialize_income_schema(self.conn)

    @contextmanager
    def transaction(self):
        if self.conn.in_transaction:
            raise ValueError('Repository transaction cannot be nested')
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def bind_account(self,provider,account_ref,account_id):
        require_text(provider,'provider'); require_text(account_ref,'account_ref'); require_uuid(account_id,'account_id')
        with self.transaction():
            existing=self.conn.execute('SELECT account_id FROM income_account_aliases WHERE provider=? AND account_ref=?',(provider,account_ref)).fetchone()
            if existing and existing[0]!=str(account_id):
                raise ValueError('Account alias already belongs to another account')
            self.conn.execute('INSERT OR IGNORE INTO income_accounts VALUES(?)',(str(account_id),))
            self.conn.execute('INSERT OR IGNORE INTO income_account_aliases VALUES(?,?,?)',(provider,account_ref,str(account_id)))

    def _source(self,record):
        found=self.conn.execute('SELECT id,source_hash,payload_ref FROM income_source_records WHERE provider=? AND account_ref=? AND external_id=? AND revision=?',(*record.key,record.revision)).fetchone()
        if found:
            if found[1]!=record.source_hash:
                raise ValueError('Conflicting contents for the same source revision')
            return SourceUpsertResult(found[0],False)
        identity=str(uuid4())
        self.conn.execute('INSERT INTO income_source_records VALUES(?,?,?,?,?,?,?,?)',
            (identity,*record.key,record.revision,record.payload_ref,record.source_hash,record.received_at.isoformat()))
        return SourceUpsertResult(identity,True)

    def upsert_source_record(self,record):
        with self.transaction():
            return self._source(record)

    def _account(self,record):
        row=self.conn.execute('SELECT account_id FROM income_account_aliases WHERE provider=? AND account_ref=?',(record.provider,record.account_ref)).fetchone()
        if row is None:
            raise ValueError('Source account needs an explicit account binding')
        return row[0]

    def _link(self,record,source_id,settlement_id,evidence_ref):
        require_text(evidence_ref,'evidence_ref')
        row=self.conn.execute('SELECT e.account_id FROM income_settlements s JOIN income_entitlements e ON e.id=s.entitlement_id WHERE s.id=?',(str(settlement_id),)).fetchone()
        if row is None or row[0]!=self._account(record):
            raise ValueError('Source and settlement must belong to the same bound account')
        existing=self.conn.execute('SELECT settlement_id FROM income_source_links WHERE source_id=?',(source_id,)).fetchone()
        if existing and existing[0]!=str(settlement_id):
            raise ValueError('Source is already linked to another settlement')
        self.conn.execute('INSERT OR IGNORE INTO income_source_links VALUES(?,?,?)',(source_id,str(settlement_id),evidence_ref))

    def link_source(self,record,settlement_id,evidence_ref):
        require_uuid(settlement_id,'settlement_id')
        with self.transaction():
            result=self._source(record)
            self._link(record,result.record_id,settlement_id,evidence_ref)
            return result

    def _write_event(self,source,event):
        event_json=encode(event)
        linked=self.conn.execute('SELECT event_id,revision FROM income_event_source_links WHERE source_id=?',(source.record_id,)).fetchone()
        if linked:
            historical=self.conn.execute('SELECT payload FROM income_event_history WHERE event_id=? AND revision=?',tuple(linked)).fetchone()
            if tuple(linked)!=(str(event.event_id),event.revision) or historical is None or historical[0]!=event_json:
                raise ValueError('Same source revision cannot change event identity or contents')
            return
        old=self.conn.execute('SELECT revision,payload FROM income_events WHERE id=?',(str(event.event_id),)).fetchone()
        if old:
            previous=decode_event(old[1])
            if previous.instrument_id!=event.instrument_id or previous.kind!=event.kind:
                raise ValueError('Event identity cannot change instrument or kind')
            if event.revision<=old[0]:
                history=self.conn.execute('SELECT payload FROM income_event_history WHERE event_id=? AND revision=?',(str(event.event_id),event.revision)).fetchone()
                if history is None or history[0]!=event_json:
                    raise ValueError('Event revision is stale or conflicting')
        self.conn.execute('INSERT OR IGNORE INTO income_instruments VALUES(?)',(str(event.instrument_id),))
        if old is None:
            self.conn.execute('INSERT INTO income_events VALUES(?,?,?,?)',(str(event.event_id),str(event.instrument_id),event.revision,event_json))
        elif event.revision>old[0]:
            self.conn.execute('UPDATE income_events SET revision=?,payload=? WHERE id=?',(event.revision,event_json,str(event.event_id)))
        self.conn.execute('INSERT OR IGNORE INTO income_event_history VALUES(?,?,?,?)',(str(event.event_id),event.revision,event_json,source.record_id))
        self.conn.execute('INSERT INTO income_event_source_links VALUES(?,?,?)',(source.record_id,str(event.event_id),event.revision))

    def save_market_event(self,record,event):
        with self.transaction():
            source=self._source(record)
            self._write_event(source,event)
            return source

    def save_entitlement(self,record,event,right):
        return self.save_bundle(record,event,right,None)

    def save_bundle(self,record,event,right,settlement, *, legacy_mapping=None):
        if right.event_id!=event.event_id or (settlement is not None and settlement.entitlement_id!=right.id):
            raise ValueError('Bundle relationships do not match')
        with self.transaction():
            source=self._source(record)
            linked_right=self.conn.execute('SELECT entitlement_id FROM income_entitlement_source_links WHERE source_id=?',(source.record_id,)).fetchone()
            if linked_right and linked_right[0]!=str(right.id):
                raise ValueError('Same source revision cannot create another entitlement')
            if self._account(record)!=str(right.account_id):
                raise ValueError('Source and entitlement accounts differ')
            event_json=encode(event); right_json=encode(right); settlement_json=encode(settlement) if settlement is not None else None
            if legacy_mapping is not None:
                table,row_id,raw_payload=legacy_mapping
                if (settlement is None or record.provider!='legacy' or table!='payments'
                        or hashlib.sha256(raw_payload.encode('utf-8')).hexdigest()!=record.source_hash):
                    raise ValueError('Legacy mapping must preserve the matching raw source payload')
            existing_link=self.conn.execute('SELECT settlement_id FROM income_source_links WHERE source_id=?',(source.record_id,)).fetchone()
            if existing_link:
                history=self.conn.execute('SELECT payload FROM income_event_history WHERE event_id=? AND revision=?',(str(event.event_id),event.revision)).fetchone()
                old_right=self.conn.execute('SELECT payload FROM income_entitlement_history WHERE entitlement_id=? AND source_id=?',(str(right.id),source.record_id)).fetchone()
                old_payment=self.conn.execute('SELECT payload FROM income_settlements WHERE id=?',(str(settlement.id),)).fetchone() if settlement is not None else None
                if (not history or history[0]!=event_json or not old_right or old_right[0]!=right_json
                        or (settlement is not None and (existing_link[0]!=str(settlement.id) or not old_payment or old_payment[0]!=settlement_json))):
                    raise ValueError('Same source revision cannot change normalized facts')
                return source
            if settlement is None and not source.inserted:
                historical_right=self.conn.execute('SELECT payload FROM income_entitlement_history WHERE entitlement_id=? AND source_id=?',(str(right.id),source.record_id)).fetchone()
                historical_event=self.conn.execute('SELECT payload FROM income_event_history WHERE event_id=? AND revision=?',(str(event.event_id),event.revision)).fetchone()
                if historical_right:
                    if historical_right[0]!=right_json or not historical_event or historical_event[0]!=event_json:
                        raise ValueError('Same source revision cannot change normalized facts')
                    return source
            self._write_event(source,event)
            previous=self.conn.execute('SELECT payload FROM income_entitlements WHERE id=?',(str(right.id),)).fetchone()
            current_amounts=(right.gross,) if settlement is None else (right.gross,settlement.gross,settlement.tax,settlement.net)
            currencies={v.currency for v in current_amounts if v is not None}
            if previous:
                prior_right=decode_right(previous[0])
                if prior_right.gross is not None:
                    currencies.add(prior_right.gross.currency)
            for historical in self.conn.execute('SELECT payload FROM income_settlements WHERE entitlement_id=?',(str(right.id),)):
                existing_payment=decode_settlement(historical[0])
                currencies.update(v.currency for v in (existing_payment.gross,existing_payment.tax,existing_payment.net) if v is not None)
            if len(currencies)>1:
                raise CurrencyMismatch('An entitlement and all of its historical settlements must use the same currency')
            if previous:
                prior=decode_right(previous[0])
                if prior.event_id!=right.event_id or prior.account_id!=right.account_id:
                    raise ValueError('Entitlement identity cannot move between events/accounts')
                if previous[0]!=right_json:
                    history=self.conn.execute('SELECT payload FROM income_entitlement_history WHERE entitlement_id=? AND source_id=?',(str(right.id),source.record_id)).fetchone()
                    if history:
                        raise ValueError('Changed entitlement requires a new source revision')
                    self.conn.execute('UPDATE income_entitlements SET payload=? WHERE id=?',(right_json,str(right.id)))
            else:
                self.conn.execute('INSERT INTO income_entitlements VALUES(?,?,?,?)',(str(right.id),str(right.event_id),str(right.account_id),right_json))
            self.conn.execute('INSERT OR IGNORE INTO income_entitlement_history VALUES(?,?,?)',(str(right.id),source.record_id,right_json))
            self.conn.execute('INSERT OR IGNORE INTO income_entitlement_source_links VALUES(?,?)',(source.record_id,str(right.id)))
            if settlement is None:
                return source
            if settlement.correction_of:
                prior=self.conn.execute('SELECT entitlement_id,payload FROM income_settlements WHERE id=?',(str(settlement.correction_of),)).fetchone()
                if prior is None or prior[0]!=str(right.id):
                    raise ValueError('Correction must reference an existing settlement of the same entitlement')
                original=decode_settlement(prior[1])
                original_currency=next(v.currency for v in (original.gross,original.tax,original.net) if v is not None)
                correction_currency=next(v.currency for v in (settlement.gross,settlement.tax,settlement.net) if v is not None)
                if original_currency!=correction_currency:
                    raise CurrencyMismatch('Correction currency must match original')
            if right.gross:
                for amount in (settlement.gross,settlement.tax,settlement.net):
                    if amount and amount.currency!=right.gross.currency:
                        raise CurrencyMismatch('Entitlement and settlement currency differ')
            previous=self.conn.execute('SELECT payload FROM income_settlements WHERE id=?',(str(settlement.id),)).fetchone()
            if previous and previous[0]!=settlement_json:
                raise ValueError('Settlements are immutable; add an explicit correction')
            self.conn.execute('INSERT OR IGNORE INTO income_settlements VALUES(?,?,?,?,?)',
                (str(settlement.id),str(right.id),str(settlement.correction_of) if settlement.correction_of else None,settlement_json,source.record_id))
            self._link(record,source.record_id,settlement.id,settlement.source_ref)
            if legacy_mapping is not None:
                table,row_id,raw_payload=legacy_mapping
                self.conn.execute('INSERT INTO income_legacy_map VALUES(?,?,?,?,?,?)',
                    (table,str(row_id),record.source_hash,source.record_id,str(settlement.id),raw_payload))
            return source

    def load_dataset(self,query):
        # Read the complete related graph atomically, then apply coarse filters.
        # Amount/status/date selection is applied once by the projection service.
        if self.conn.in_transaction:
            raise ValueError('Dataset requires its own read snapshot')
        self.conn.execute('BEGIN')
        try:
            events=tuple(decode_event(r[0]) for r in self.conn.execute('SELECT payload FROM income_events ORDER BY id'))
            rights=tuple(decode_right(r[0]) for r in self.conn.execute('SELECT payload FROM income_entitlements ORDER BY id'))
            settlements=tuple(decode_settlement(r[0]) for r in self.conn.execute('SELECT payload FROM income_settlements ORDER BY id'))
            links=tuple(SourceLink(r[0],r[1],r[2],UUID(r[3]),r[4]) for r in self.conn.execute('SELECT r.provider,r.account_ref,r.external_id,l.settlement_id,l.evidence_ref FROM income_source_links l JOIN income_source_records r ON r.id=l.source_id ORDER BY r.id'))
            self.conn.commit()
        except BaseException:
            self.conn.rollback(); raise
        events=tuple(e for e in events if (query.include_unverified or e.certainty is not Certainty.UNVERIFIED)
            and (not query.instrument_ids or e.instrument_id in query.instrument_ids)
            and (not query.event_kinds or e.kind in query.event_kinds)
            and (not query.certainties or e.certainty in query.certainties))
        event_ids={e.event_id for e in events}
        rights=tuple(r for r in rights if r.event_id in event_ids and (not query.account_ids or r.account_id in query.account_ids))
        right_ids={r.id for r in rights}; used_events={r.event_id for r in rights}
        events=tuple(e for e in events if e.event_id in used_events)
        settlements=tuple(s for s in settlements if s.entitlement_id in right_ids)
        ids={s.id for s in settlements}; links=tuple(l for l in links if l.settlement_id in ids)
        revision=hashlib.sha256((''.join(encode(x) for x in (*events,*rights,*settlements,*links))).encode('utf-8')).hexdigest()
        return IncomeDataset(events,rights,settlements,revision,Coverage.UNKNOWN,links)
