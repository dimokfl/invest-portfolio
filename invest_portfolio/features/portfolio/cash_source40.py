"""Presentation-only reader for the reviewed module40 encrypted profile.

No token, transport, SQLite writes, dynamic imports, or account-name matching.
"""
from pathlib import Path
from hashlib import sha256
from zoneinfo import ZoneInfo
from .cash_balances import CashBalance,money,currency
from .daily_valuations import stamp


class CashLinkError(ValueError):pass


def conflicting_links(links):
    """One encrypted source and bank identity may belong to only one local account."""
    import ntpath
    owners={}
    if not isinstance(links,dict):return set()
    for local,link in links.items():
        if not isinstance(link,dict):continue
        for field in ('identity_sha256','profile'):
            value=link.get(field)
            if not isinstance(value,str) or not value:continue
            # Lexical normalization only: never resolve a path or contact a share.
            value=ntpath.normcase(ntpath.normpath(value)) if field=='profile' else value.lower()
            owners.setdefault((field,value),set()).add(str(local))
    return set().union(*(group for group in owners.values() if len(group)>1))


def read_projection(profile,expected,*,store_factory=None,fingerprint=False):
    if store_factory is None:
        from ._cash40.tinvest_sync import Store
        store_factory=Store
    store=store_factory(Path(profile),environment='real',read_only=True)
    try:
        store.db.execute('BEGIN')
        bound=store.bound_account()
        identity=bound.get('id') if bound else None
        if not isinstance(identity,str):raise CashLinkError('Unmapped cash source')
        actual=sha256(identity.encode()).hexdigest() if fingerprint else identity
        if actual!=expected:raise CashLinkError('Cash source binding mismatch')
        head=store.checkpoint(identity)
        if head is None:return None,None
        generation=head['generation']
        if type(generation) is not int or generation<1:raise ValueError('Invalid cash generation')
        snap=store.projection(identity)
        if snap.get('account_id',identity)!=identity:raise ValueError('Cash source account mismatch')
        return generation,snap['cash_availability']
    finally:store.close()


def convert_projection(data,account,generation,now,zone):
    if data.get('schema')!=1 or data.get('source')!='GetWithdrawLimits' or data.get('basis')!='GET_WITHDRAW_LIMITS_MONEY_AS_RETURNED':raise ValueError('Unknown cash basis')
    if data.get('status')=='NOT_RECEIVED':return []
    if data.get('status')!='SOURCE_REPORTED':raise ValueError('Unknown cash status')
    at=stamp(data['observed_at'])
    if at>now:raise ValueError('Future cash source')
    entries=data['currencies']
    if not isinstance(entries,list) or len(entries)>1024:raise ValueError('Invalid cash currencies')
    result=[];seen=set()
    for entry in entries:
        code=currency(entry['currency'])
        if not code or code in seen:raise ValueError('Invalid cash currency')
        seen.add(code);amounts=[]
        for key,status in (('reported_balance','balance_status'),('blocked','blocked_status'),('blocked_guarantee','guarantee_status')):
            raw=entry.get(key);state=entry.get(status)
            if raw is None:
                if state!='NOT_LISTED':raise ValueError('Missing source field')
                amounts.append(None)
            else:
                if state!='SOURCE_REPORTED':raise ValueError('Unverified source field')
                actual,amount=money(raw)
                if actual!=code:raise ValueError('Cash currency mismatch')
                amounts.append(amount)
        if entry.get('net_available') is not None or entry.get('net_available_status')!='NOT_DERIVED':raise ValueError('Unreviewed availability formula')
        reported,blocked,guarantee=amounts
        note='Сохранённый ответ GetWithdrawLimits, поколение '+str(generation)+'. Остаток банка, блокировки и ГО — отдельные исходные значения; свободная сумма и покупательная способность не рассчитывались. Время получения клиентом, не время банка.'
        result.append(CashBalance(account,code,None,blocked,None,at.astimezone(ZoneInfo(zone)).isoformat(),'Т-Инвестиции · GetWithdrawLimits',note,guarantee,reported,generation))
    return result or [CashBalance(account,'—',None,None,None,at.astimezone(ZoneInfo(zone)).isoformat(),'Т-Инвестиции · GetWithdrawLimits','Банк не перечислил валюты. Это не означает нулевые остатки или ГО.',generation=generation)]


def load_link(link,account,now,zone):
    if not isinstance(link,dict) or set(link)!={'profile','identity_sha256'}:raise ValueError('Unmapped cash source')
    expected=link['identity_sha256']
    if not isinstance(expected,str) or len(expected)!=64:raise ValueError('Invalid cash linkage')
    generation,data=read_projection(link['profile'],expected,fingerprint=True)
    return convert_projection(data,account,generation,now,zone) if data is not None else []


def preserve_last_source(previous,current):
    """Do not replace a received generation with report fallback on read failure."""
    old={};new={}
    for row in previous:
        if row.generation is not None:old.setdefault(row.account_id,[]).append(row)
    for row in current:new.setdefault(row.account_id,[]).append(row)
    retained=False
    for account,rows in old.items():
        candidate=new.get(account,[])
        if any(not row.binding_valid for row in candidate):continue
        generation=max((r.generation or 0 for r in candidate),default=0)
        if generation<rows[0].generation:
            new[account]=rows;retained=True
    return [row for rows in new.values() for row in rows],retained
