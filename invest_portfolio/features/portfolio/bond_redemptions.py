"""Audited bullet redemption overlay; original trades are never rewritten."""
from decimal import Decimal,InvalidOperation
from datetime import date
import json,re
from features.portfolio.recovery import fingerprint,ledger,digest,encoded

def _amount(value):
    try:n=Decimal(str(value))
    except (InvalidOperation,ValueError):raise ValueError('Invalid redemption amount') from None
    if not n.is_finite() or n<0:raise ValueError('Invalid redemption amount')
    return n

def validate(conn,p):
    if p.get('version')!=1 or not re.fullmatch('[0-9a-f]{64}',str(p.get('source_sha256',''))):raise ValueError('Missing source identity')
    asset,ops,payments=ledger(conn,'bond',p['asset_id'])
    if asset.get('currency_type','RUB') not in ('RUB','SUR'):raise ValueError('RUB redemption required')
    if fingerprint(asset,ops,payments)!=p['fingerprint'] or asset['ticker']!=p['code']:raise ValueError('Source ledger changed')
    if not conn.execute('SELECT 1 FROM accounts WHERE id=?',(p['account_id'],)).fetchone():raise ValueError('Missing account')
    relevant=[o for o in ops if o.get('account_id')==p['account_id']]
    qty=sum((Decimal(str(o['quantity'])) for o in relevant),Decimal(0))
    if qty<=0 or qty!=_amount(p['quantity']) or qty!=qty.to_integral_value() or _amount(p['closing'])!=0:raise ValueError('Position does not reconcile')
    nominal=_amount(p['nominal'])
    if nominal<=0 or nominal!=_amount(asset['nominal_rub']):raise ValueError('Nominal mismatch')
    seen=set();total=Decimal(0);last=None
    for event in p['events']:
        day=date.fromisoformat(event['day']);value=_amount(event['amount'])
        if value<=0 or value!=value.quantize(Decimal('.01')) or event['row'] in seen:raise ValueError('Invalid source cash row')
        if any(date.fromisoformat(o['operation_date'])>=day for o in relevant):raise ValueError('Trades after redemption cash need reconciliation')
        seen.add(event['row']);total+=value;last=max(last,day) if last else day
    if total!=qty*nominal or last is None:raise ValueError('Full principal repayment not confirmed')
    return last.isoformat(),total,qty

def read_redemptions(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='portfolio_bond_redemptions'").fetchone():return []
    result=[]
    for payload,checksum in conn.execute('SELECT payload,digest FROM portfolio_bond_redemptions'):
        p=json.loads(payload)
        if digest(p)!=checksum:raise ValueError('Redemption proof changed')
        day,total,qty=validate(conn,p)
        pair=p['asset_id']+p['account_id'];identity=pair*(pair+1)//2+p['account_id']
        result.append(dict(id=-700000000-identity,bond_id=p['asset_id'],account_id=p['account_id'],operation_date=day,
             price=str(total/qty),quantity=-int(qty),nkd='0',commission='0',total_amount=str(total),clean_amount=str(total),
             operation_kind='redemption',source_ref={'sha256':p['source_sha256'],'events':p['events'],'position_row':p['source_position_row']}))
    return result

def install(conn,p):
    if conn.in_transaction:raise ValueError('Idle connection required')
    conn.execute('BEGIN IMMEDIATE')
    try:
        validate(conn,p)
        conn.execute('CREATE TABLE IF NOT EXISTS portfolio_bond_redemptions(asset_id INTEGER,account_id INTEGER,payload TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(asset_id,account_id))')
        old=conn.execute('SELECT payload,digest FROM portfolio_bond_redemptions WHERE asset_id=? AND account_id=?',(p['asset_id'],p['account_id'])).fetchone()
        if old:
            if old[0]!=encoded(p) or old[1]!=digest(p):raise ValueError('Conflicting redemption proof')
            read_redemptions(conn);conn.rollback();return False
        conn.execute('INSERT INTO portfolio_bond_redemptions VALUES(?,?,?,?)',(p['asset_id'],p['account_id'],encoded(p),digest(p)))
        read_redemptions(conn);conn.commit();return True
    except BaseException:conn.rollback();raise
