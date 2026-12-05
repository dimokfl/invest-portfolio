"""Additive, transactional recovery of missing RUB bond purchases from statements.

The caller verifies the original statement hash before applying a reviewed plan.
No source documents or private plans are shipped with the application.
"""
from decimal import Decimal, InvalidOperation
from datetime import date
import hashlib
import json
import re


def encoded(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))


def digest(value):
    return hashlib.sha256(encoded(value).encode('utf8')).hexdigest()


def amount(value):
    try:v=Decimal(str(value))
    except (InvalidOperation,ValueError):raise ValueError('Invalid amount') from None
    if not v.is_finite() or v<0:raise ValueError('Invalid amount')
    return v


def validate(plan):
    if plan.get('version')!=1 or not re.fullmatch('[0-9a-f]{64}',str(plan.get('source_sha256',''))):
        raise ValueError('Unsupported plan or missing source hash')
    end=date.fromisoformat(plan['through']);seen=set();tickers=set()
    if not plan.get('account') or not plan.get('assets'):raise ValueError('Empty recovery')
    for asset in plan['assets']:
        ticker=asset['ticker']
        if not re.fullmatch('[A-Z]{2}[A-Z0-9]{10}',ticker) or ticker in tickers or not asset['name']:
            raise ValueError('Ambiguous bond identity')
        tickers.add(ticker)
        if asset.get('bond_type') not in (None,'Корп'):raise ValueError('Unsupported bond classification')
        if amount(asset['opening'])!=0 or not asset['operations']:raise ValueError('Only missing positions with zero opening are supported')
        qty=Decimal(0)
        for op in asset['operations']:
            key=op['key'];q=amount(op['quantity'])
            if not re.fullmatch('[0-9a-f]{64}',key) or key in seen or not isinstance(op['row'],int) or op['row']<1:
                raise ValueError('Duplicate or invalid source row')
            seen.add(key)
            if q<=0 or q!=q.to_integral_value():raise ValueError('Purchase quantity must be a positive integer')
            if not date.fromisoformat(op['day'])<=date.fromisoformat(op['settlement'])<=end:
                raise ValueError('Operation outside reconciled statement')
            if op['currency']!='RUB':raise ValueError('Only verified RUB operations are supported')
            clean=amount(op['clean']);nkd=amount(op['nkd']);gross=amount(op['gross']);fee=amount(op['commission'])
            if clean<=0 or clean+nkd!=gross:raise ValueError('Gross does not reconcile with clean amount and NKD')
            if any(v!=v.quantize(Decimal('.01')) for v in (clean,nkd,gross,fee)):
                raise ValueError('Statement amounts must be exact kopecks')
            qty+=q
        if qty!=amount(asset['closing']):raise ValueError('Closing position mismatch')


def _row(conn,table,key):
    cursor=conn.execute('SELECT * FROM '+table+' WHERE id=?',(key,));row=cursor.fetchone()
    return dict(zip([d[0] for d in cursor.description],row)) if row else None


def read_operations(conn):
    tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if '_bond_recovery_operations' not in tables:return {}
    result={}
    for op_id,asset_id,account_id,ticker,stored,proof in conn.execute('SELECT operation_id,asset_id,account_id,ticker,stored,proof FROM _bond_recovery_operations'):
        raw=_row(conn,'bond_operations',op_id);asset=_row(conn,'bonds',asset_id)
        if raw is None or raw!=json.loads(stored) or asset is None or asset['ticker']!=ticker or raw['bond_id']!=asset_id or raw['account_id']!=account_id:
            raise ValueError('Recovered operation changed; evidence needs reconciliation')
        result[op_id]=json.loads(proof)
    return result


def install(conn,plan):
    """Apply a reviewed source plan atomically. Existing positions are never overwritten."""
    validate(plan)
    if conn.in_transaction:raise ValueError('Recovery requires an idle connection')
    conn.execute('PRAGMA foreign_keys=ON');conn.execute('BEGIN IMMEDIATE')
    try:
        accounts=list(conn.execute('SELECT id FROM accounts WHERE name=?',(plan['account'],)))
        if len(accounts)!=1:raise ValueError('Registered account not uniquely resolved')
        account_id=accounts[0][0];run=digest(plan)
        conn.execute('CREATE TABLE IF NOT EXISTS _bond_recovery_runs(id TEXT PRIMARY KEY,plan TEXT NOT NULL)')
        conn.execute('''CREATE TABLE IF NOT EXISTS _bond_recovery_operations(
            operation_id INTEGER PRIMARY KEY REFERENCES bond_operations(id),asset_id INTEGER NOT NULL REFERENCES bonds(id),
            account_id INTEGER NOT NULL REFERENCES accounts(id),ticker TEXT NOT NULL,run_id TEXT NOT NULL REFERENCES _bond_recovery_runs(id),
            source_key TEXT NOT NULL UNIQUE,stored TEXT NOT NULL,proof TEXT NOT NULL)''')
        existing=conn.execute('SELECT plan FROM _bond_recovery_runs WHERE id=?',(run,)).fetchone()
        if existing:
            if existing[0]!=encoded(plan):raise ValueError('Recovery identity conflict')
            read_operations(conn)
            expected=sum(len(a['operations']) for a in plan['assets'])
            if conn.execute('SELECT COUNT(*) FROM _bond_recovery_operations WHERE run_id=?',(run,)).fetchone()[0]!=expected:
                raise ValueError('Incomplete recovery evidence')
            conn.rollback();return False
        read_operations(conn)
        # Check all conflicts before the first asset is inserted.
        for a in plan['assets']:
            if conn.execute('SELECT 1 FROM bonds WHERE upper(ticker)=upper(?)',(a['ticker'],)).fetchone():
                raise ValueError('Bond already exists; explicit reconciliation is required')
        conn.execute('INSERT INTO _bond_recovery_runs VALUES(?,?)',(run,encoded(plan)))
        for a in plan['assets']:
            asset_id=conn.execute('''INSERT INTO bonds(ticker,account,name,currency_type,coupon_type,amortization,offer,bond_type,coupon_frequency,coupon_rub,coupon_currency,nominal_rub,nominal_currency)
                VALUES(?,?,?,'RUB',NULL,NULL,NULL,?,NULL,NULL,NULL,NULL,NULL)''',(a['ticker'],plan['account'],a['name'],a.get('bond_type'))).lastrowid
            for op in a['operations']:
                q=amount(op['quantity']);clean=amount(op['clean']);total=amount(op['gross'])+amount(op['commission'])
                op_id=conn.execute('''INSERT INTO bond_operations(bond_id,account_id,operation_date,price,quantity,nkd,commission,total_amount)
                    VALUES(?,?,?,?,?,?,?,?)''',(asset_id,account_id,op['day'],float(clean/q),int(q),float(amount(op['nkd'])),float(amount(op['commission'])),float(total))).lastrowid
                proof={'clean_amount':op['clean'],'nkd':op['nkd'],'commission':op['commission'],'total_amount':str(total),
                       'source_ref':{'sha256':plan['source_sha256'],'row':op['row'],'key':op['key'],'settlement':op['settlement']}}
                conn.execute('INSERT INTO _bond_recovery_operations VALUES(?,?,?,?,?,?,?,?)',
                    (op_id,asset_id,account_id,a['ticker'],run,op['key'],encoded(_row(conn,'bond_operations',op_id)),encoded(proof)))
        read_operations(conn);conn.commit();return True
    except BaseException:
        conn.rollback();raise
