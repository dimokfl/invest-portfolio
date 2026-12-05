"""Explicit, transactional source recovery. Never invoked as a startup writer.

Original fund rows are archived before replacing aggregates with broker fills.
Evidence is bound to the underlying ledger and expires when that ledger changes.
"""
import hashlib,json,sqlite3
from decimal import Decimal

SOURCES={'stock':('stocks','stock_operations','stock_id'),'fund':('funds','fund_operations','fund_id'),'bond':('bonds','bond_operations','bond_id')}


def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)
def digest(value):return hashlib.sha256(encoded(value).encode('utf8')).hexdigest()


def fingerprint(asset,operations,payments):
    stable={k:v for k,v in asset.items() if not (k.startswith('current_price') or k.startswith('manual_price') or k in ('price_source','price_updated_at'))}
    return digest([stable,sorted(operations,key=lambda r:r.get('id',0)),sorted(payments,key=lambda r:r.get('id',0))])


def validate_currencies(trades):
    if not trades:raise ValueError('No direct currency evidence')
    values=set()
    for t in trades:
        currency=t['currency'];price=t['priceCurrency'];fee=Decimal(str(t['brokerFee']))
        if currency!=price or len(currency)!=3 or not currency.isalpha() or not currency.isupper():raise ValueError('Currency conversion or unknown unit needs reconciliation')
        if fee and t.get('feeCurrency')!=currency:raise ValueError('Fee currency not confirmed')
        values.add(currency)
    if len(values)!=1:raise ValueError('Mixed historical currencies')
    return next(iter(values))


def ledger(conn,kind,asset_id):
    table,ops,foreign=SOURCES[kind]
    row=conn.execute('SELECT * FROM '+table+' WHERE id=?',(asset_id,)).fetchone()
    if row is None:raise ValueError('Missing recovery asset')
    operations=[dict(v) for v in conn.execute('SELECT * FROM '+ops+' WHERE '+foreign+'=? ORDER BY id',(asset_id,))]
    payments=[dict(v) for v in conn.execute('SELECT * FROM payments WHERE asset_type=? AND asset_id=? ORDER BY id',(kind,asset_id))]
    return dict(row),operations,payments


def state_hash(conn):
    return digest([fingerprint(*ledger(conn,'fund',v[0])) for v in conn.execute('SELECT id FROM funds ORDER BY id')])


def database_hash(conn):
    tables={v[0] for v in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    state={kind:[fingerprint(*ledger(conn,kind,v[0])) for v in conn.execute('SELECT id FROM '+table+' ORDER BY id')] for kind,(table,_,_) in SOURCES.items()}
    state['accounts']=[dict(v) for v in conn.execute('SELECT * FROM accounts ORDER BY id')] if 'accounts' in tables else []
    return digest(state)


def read_facts(conn):
    result={'currency':{},'principal':{},'fund_operations':{},'invalid':[]}
    tables={v[0] for v in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'portfolio_currency_evidence' not in tables:return result
    for kind,identity,payload in conn.execute('SELECT kind,asset_id,payload FROM portfolio_currency_evidence'):
        p=json.loads(payload)
        try:valid=fingerprint(*ledger(conn,kind,identity))==p['fingerprint']
        except (ValueError,KeyError):valid=False
        if valid:result['currency'][(kind,identity)]=p
        else:result['invalid'].append((kind,identity))
    for identity,payload in conn.execute('SELECT asset_id,payload FROM portfolio_principal_evidence'):
        p=json.loads(payload)
        try:valid=fingerprint(*ledger(conn,'bond',identity))==p['fingerprint']
        except (ValueError,KeyError):valid=False
        if valid:result['principal'][identity]=p
        else:result['invalid'].append(('bond',identity))
    for op_id,payload in conn.execute('SELECT operation_id,payload FROM portfolio_fund_evidence'):
        p=json.loads(payload)
        if ('fund',p['asset_id']) in result['currency']:result['fund_operations'][op_id]=p
    return result


def restore_plan(conn,plan):
    """Caller verifies original source hashes and snapshots target before invoking."""
    if conn.in_transaction:raise ValueError('Idle connection required')
    conn.row_factory=sqlite3.Row
    if plan.get('schema')!=1:raise ValueError('Unknown recovery plan')
    if not isinstance(plan.get('base_hash'),str) or len(plan['base_hash'])!=64:raise ValueError('Source ledger precondition is mandatory')
    run=digest(plan)
    tables={v[0] for v in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'portfolio_recovery_runs' in tables:
        row=conn.execute('SELECT state_hash FROM portfolio_recovery_runs WHERE id=?',(run,)).fetchone()
        if row:
            if row[0]!=state_hash(conn) or read_facts(conn)['invalid']:raise ValueError('Recovered state edited; reconcile before replay')
            return False
    conn.execute('BEGIN IMMEDIATE')
    try:
        if database_hash(conn)!=plan['base_hash']:
            raise ValueError('Recovery plan is stale; source ledger changed before application')
        for sql in [
            'CREATE TABLE IF NOT EXISTS portfolio_recovery_runs(id TEXT PRIMARY KEY,source_hash TEXT NOT NULL,state_hash TEXT NOT NULL,documents TEXT NOT NULL)',
            'CREATE TABLE IF NOT EXISTS portfolio_recovery_archive(run_id TEXT,table_name TEXT,row_key TEXT,payload TEXT,PRIMARY KEY(run_id,table_name,row_key))',
            'CREATE TABLE IF NOT EXISTS portfolio_currency_evidence(kind TEXT,asset_id INTEGER,payload TEXT,PRIMARY KEY(kind,asset_id))',
            'CREATE TABLE IF NOT EXISTS portfolio_principal_evidence(asset_id INTEGER PRIMARY KEY,payload TEXT)',
            'CREATE TABLE IF NOT EXISTS portfolio_fund_evidence(operation_id INTEGER PRIMARY KEY,payload TEXT)',
        ]:conn.execute(sql)
        fund_facts=[]
        for fund in plan['funds']:
            old=conn.execute('SELECT * FROM funds WHERE ticker=?',(fund['ticker'],)).fetchone()
            if old:
                asset_id=old['id'];asset,ops,_=ledger(conn,'fund',asset_id)
                conn.execute('INSERT INTO portfolio_recovery_archive VALUES(?,?,?,?)',(run,'funds',str(asset_id),encoded(asset)))
                for op in ops:conn.execute('INSERT INTO portfolio_recovery_archive VALUES(?,?,?,?)',(run,'fund_operations',str(op['id']),encoded(op)))
                conn.execute('DELETE FROM portfolio_fund_evidence WHERE operation_id IN (SELECT id FROM fund_operations WHERE fund_id=?)',(asset_id,))
                conn.execute('DELETE FROM fund_operations WHERE fund_id=?',(asset_id,))
            else:asset_id=conn.execute('INSERT INTO funds(ticker,name) VALUES(?,?)',(fund['ticker'],fund['name'])).lastrowid
            for op in fund['operations']:
                if op['account_id'] is None:raise ValueError('Unmapped source account')
                q=Decimal(op['quantity']);price=Decimal(op['price']);fee=Decimal(op['commission']);clean=Decimal(op['clean_amount'])
                if not q or q!=q.to_integral_value() or fee<0 or clean<0 or abs(abs(q)*price-clean)>Decimal('.011'):raise ValueError('Unreconciled source consideration')
                op_id=conn.execute('INSERT INTO fund_operations(fund_id,account_id,operation_date,price,quantity,commission,total_amount) VALUES(?,?,?,?,?,?,?)',
                    (asset_id,op['account_id'],op['operation_date'],float(price),int(q),float(fee),float(Decimal(op['total_amount'])))).lastrowid
                conn.execute('INSERT INTO portfolio_fund_evidence VALUES(?,?)',(op_id,encoded({**op,'asset_id':asset_id,'isin':fund['isin'],'source_hash':plan['source_hash']})))
            fund_facts.append({'kind':'fund','asset_id':asset_id,'currency':'RUB','isin':fund['isin'],'source_refs':[op['source_ref'] for op in fund['operations']],'through':fund.get('through'),'financing':fund.get('financing',[])})
        for p in [*plan['currencies'],*fund_facts]:
            p={**p,'source_hash':plan['source_hash'],'fingerprint':fingerprint(*ledger(conn,p['kind'],p['asset_id']))}
            conn.execute('INSERT OR REPLACE INTO portfolio_currency_evidence VALUES(?,?,?)',(p['kind'],p['asset_id'],encoded(p)))
        for p in plan['principal']:
            if p.get('status')!='verified_none' or p.get('event_count')!=0:raise ValueError('Only proven absence recovery is supported')
            p={**p,'source_hash':plan['source_hash'],'fingerprint':fingerprint(*ledger(conn,'bond',p['asset_id']))}
            conn.execute('INSERT OR REPLACE INTO portfolio_principal_evidence VALUES(?,?)',(p['asset_id'],encoded(p)))
        conn.execute('INSERT INTO portfolio_recovery_runs VALUES(?,?,?,?)',(run,plan['source_hash'],state_hash(conn),encoded(plan['documents'])))
        conn.commit();return True
    except BaseException:
        conn.rollback();raise
