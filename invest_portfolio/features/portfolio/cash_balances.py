"""Read dated currency balances. A reported balance is not withdrawal buying power."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
from functools import lru_cache
from .daily_valuations import stamp


@dataclass(frozen=True)
class CashBalance:
    account_id:int
    currency:str
    balance:Decimal|None
    blocked:Decimal|None
    available:Decimal|None
    day:str
    source:str
    note:str
    guarantee:Decimal|None=None
    reported:Decimal|None=None
    generation:int|None=None
    binding_valid:bool=True


def decimal(value):
    if value is None or isinstance(value,bool):return None
    try:
        result=Decimal(str(value))
        return result if result.is_finite() else None
    except ArithmeticError:return None


def currency(value):
    code=str(value or '').upper().strip()
    if code=='SUR':code='RUB'
    return code if re.fullmatch('[A-Z]{3}',code) else None


def money(item):
    code=currency(item.get('currency'))
    units=item.get('units');nano=item.get('nano',0)
    if not code or isinstance(units,bool) or isinstance(nano,bool):raise ValueError('Invalid cash amount')
    if str(int(units))!=str(units) or str(int(nano))!=str(nano):raise ValueError('Invalid cash amount')
    units=int(units);nano=int(nano)
    if abs(nano)>=1_000_000_000 or units*nano<0:raise ValueError('Invalid cash amount')
    return code,Decimal(units)+Decimal(nano)/1_000_000_000


@lru_cache(maxsize=32)
def verified_cash_table(path,digest,modified,size):
    """Old cached cash rows mixed sections; prefer the exact verified cash table."""
    source=Path(path)
    if source.suffix.lower()!='.xlsx' or size>32*1024*1024:return None
    if sha256(source.read_bytes()).hexdigest()!=digest:return None
    from openpyxl import load_workbook
    book=load_workbook(source,read_only=True,data_only=True)
    try:
        if len(book.worksheets)!=1 or book.active.title!='broker_rep':return None
        sheet=book.active;sheet.reset_dimensions();active=False;found=False;rows=[];table_count=0
        for row in sheet.iter_rows(max_col=21,values_only=True):
            if str(row[0] or '').strip()=='Валюта' and str(row[10] or '').strip()=='Входящий остаток' and str(row[20] or '').strip()=='Исходящий остаток':
                found=True;active=True;table_count=0;continue
            if not active:continue
            code=currency(row[0])
            if code:rows.append(dict(currency=code,closing=row[20]));table_count+=1;continue
            if table_count or row[0] not in (None,''):active=False
        return tuple(rows) if found and rows else None
    finally:book.close()


def from_statements(runs,account_id,today):
    selected=[run for run in runs if run['account_id']==account_id and run['end']<=today.isoformat()]
    if not selected:return []
    day=max(run['end'] for run in selected);values={};sources={}
    for run in selected:
        if run['end']!=day:continue
        cash=run['records'].get('cash',())
        try:
            source=Path(run['path']);stat=source.stat()
            verified=verified_cash_table(str(source),run['file_hash'],stat.st_mtime_ns,stat.st_size)
            if verified is not None:cash=verified
        except (OSError,ValueError,KeyError,TypeError):pass
        for entry in cash:
            code=currency(entry.get('currency'))
            if not code:continue
            values.setdefault(code,set()).add(decimal(entry.get('closing')))
            sources.setdefault(code,set()).add(Path(run['path']).name)
    result=[]
    for code,amounts in sorted(values.items()):
        amount=next(iter(amounts)) if len(amounts)==1 else None
        note=('Остаток на конец отчёта. Блокировки и ГО не подтверждены; свободная сумма неизвестна.' if amount is not None else 'Остатки источников расходятся или сумма не распознана; нужна сверка.')
        result.append(CashBalance(account_id,code,amount,None,None,day,', '.join(sorted(sources[code])),note))
    return result


def from_snapshot(payload,account_id,remote,today,zone):
    from zoneinfo import ZoneInfo
    if payload.get('schema')!=2 or payload.get('account_id')!=remote:raise ValueError('Cash snapshot binding mismatch')
    at=stamp(payload['fetched_at']).astimezone(ZoneInfo(zone))
    if at.date()>today:raise ValueError('Future cash snapshot')
    positions=payload['positions']
    if positions.get('accountId',remote)!=remote or positions.get('limitsLoadingInProgress',False):raise ValueError('Incomplete positions')
    totals={};blocked={}
    for key,target in (('money',totals),('blocked',blocked)):
        if not isinstance(positions.get(key),list):raise ValueError('Unknown cash/blocked positions')
        for item in positions[key]:
            code,amount=money(item)
            if code in target or (key=='blocked' and amount<0):raise ValueError('Ambiguous cash position')
            target[code]=amount
    result=[]
    for code in sorted(totals.keys()|blocked.keys()):
        result.append(CashBalance(account_id,code,totals.get(code),blocked.get(code,Decimal(0)),None,at.isoformat(),
            'Т-Инвестиции · сохранённые валютные позиции',
            'GetPositions не подтверждает доступный остаток с учётом ГО. Остаток и блокировки показаны отдельно; отрицательный остаток означает задолженность.'))
    return result or [CashBalance(account_id,'—',None,None,None,at.isoformat(),'Т-Инвестиции · сохранённые валютные позиции','В снимке нет валютных строк; свободная сумма не подтверждена.')]


def load_balances(context,accounts,today):
    from features.income.statement_overlay import read_sources
    from features.income.history_cache import load_history_sources
    with closing(sqlite3.connect(context.config.db_path.as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row;runs=read_sources(conn)
    issues=[]
    try:runs+=load_history_sources(context.config.data_dir/'income-cache/income-history-cache.sqlite3',[(a['id'],a['name']) for a in accounts],runs)
    except (OSError,ValueError,KeyError,sqlite3.Error):issues.append('Часть истории отчётов не подтверждена')
    bindings=context.settings.get('tinvest_account_tokens',{})
    links=context.settings.get('tinvest_cash_sources40',{})
    from .cash_source40 import conflicting_links
    conflicts=conflicting_links(links)
    result=[]
    for account in accounts:
        identity=account['id'];rows=from_statements(runs,identity,today)
        binding=bindings.get(str(identity),{}) if isinstance(bindings,dict) else {}
        remote=binding.get('account_id') if isinstance(binding,dict) else None
        if isinstance(remote,str) and remote:
            path=context.config.data_dir/'broker-snapshots'/f'{identity}-{sha256(remote.encode()).hexdigest()}.json'
            try:
                if path.stat().st_size>32*1024*1024:raise ValueError('Cash snapshot too large')
                newer=from_snapshot(json.loads(path.read_text(encoding='utf-8')),identity,remote,today,context.config.timezone)
                # A same-date morning API snapshot cannot supersede a report's
                # closing balance solely because its date matches.
                if newer and (not rows or newer[0].day[:10]>rows[0].day):rows=newer
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError):issues.append('Не удалось подтвердить валютные позиции одного счёта')
        link=links.get(str(identity)) if isinstance(links,dict) else None
        if link:
            from .cash_source40 import load_link,CashLinkError
            try:
                if str(identity) in conflicts:raise CashLinkError('Duplicate cash source mapping')
                newer=load_link(link,identity,context.clock.now(),context.config.timezone)
                if newer and (not rows or newer[0].day[:10]>rows[0].day[:10]):rows=newer
                elif not newer:issues.append('Связанный защищённый источник ещё не содержит нового ответа по деньгам и ГО')
            except CashLinkError:
                duplicate=str(identity) in conflicts
                reason='Один банковский источник привязан к нескольким счетам. Проверьте сопоставление.' if duplicate else 'Счёт защищённого профиля изменился. Нужно заново подтвердить сопоставление.'
                rows=[CashBalance(identity,'—',None,None,None,'','Связь счёта не подтверждена',reason,binding_valid=False)]
                issues.append(reason)
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,sqlite3.Error):issues.append('Защищённый денежный источник не подтверждён; показаны прежние данные с их датой')
        result.extend(rows or [CashBalance(identity,'—',None,None,None,'','Нет источника','Нужен брокерский отчёт с денежными остатками или сохранённое обновление брокера.')])
    return result,issues
