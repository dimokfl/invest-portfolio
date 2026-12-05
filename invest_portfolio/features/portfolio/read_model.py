"""Read-only presentation adapter. Legacy position calculations stay explicit."""
from collections import defaultdict
from decimal import Decimal,InvalidOperation
import sqlite3
from pathlib import Path
from features.portfolio.compact import operation_metrics
from features.portfolio.recovery import read_facts
from features.portfolio.bond_recovery import read_operations as recovered_bond_operations
from features.portfolio.option_history import read_option_history
from features.portfolio.bond_redemptions import read_redemptions
from features.portfolio.derivative_history import read_derivative_history
from shared.instrument_search import prefix_match

KINDS={'bond':'Облигации','stock':'Акции','fund':'Фонды','option':'Опционы','future':'Фьючерсы'}
SOURCES=[('bond','bonds','bond_operations','bond_id'),('stock','stocks','stock_operations','stock_id'),
         ('fund','funds','fund_operations','fund_id'),('option','options','option_operations','option_id'),
         ('future','futures','future_operations','future_id')]


def number(value):
    if value is None or value=='':return None
    try:
        result=Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation,ValueError):return None


def aggregate(legs):
    opened=[leg for leg in legs if leg['qty']!=0]
    qty=sum((leg['qty'] for leg in legs),Decimal(0))
    signs={leg['qty']>0 for leg in opened}
    avg=None
    if opened and len(signs)==1 and all(leg['avg'] is not None for leg in opened):
        avg=sum((abs(leg['qty'])*leg['avg'] for leg in opened),Decimal(0))/sum(abs(leg['qty']) for leg in opened)
    quotes={leg['price'] for leg in opened}
    price=next(iter(quotes)) if len(quotes)==1 and None not in quotes else None
    unit=legs[0]['unit'] if legs and len({leg['unit'] for leg in legs})==1 else None
    value=qty*price if price is not None and unit and len(signs)<=1 else None
    change=(price/avg-1)*100 if price is not None and avg is not None and avg>0 else None
    return {'qty':qty,'avg':avg,'price':price,'unit':unit,'value':value,'change':change,
            'result_unit':legs[0].get('result_unit') if legs and len({leg.get('result_unit') for leg in legs})==1 else None,
            'open':bool(opened),'mixed':len(signs)>1,'history':any(leg['history'] for leg in legs)}


class PortfolioReadModel:
    def __init__(self,path):
        self.path=Path(path).resolve();self.accounts=[];self.groups=[];self.warnings=[]
        self.reload()

    def reload(self):
        conn=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True);conn.row_factory=sqlite3.Row
        try:
            conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
            tables={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.accounts=[dict(row) for row in conn.execute('SELECT * FROM accounts ORDER BY id')] if 'accounts' in tables else []
            facts=read_facts(conn)
            try:bond_proofs=recovered_bond_operations(conn)
            except (ValueError,sqlite3.Error,TypeError,KeyError):
                bond_proofs={};facts['invalid'].append('bond_recovery')
            receipt_problems=set();self.receipt_rows=None;self.source_position_gaps=();self.unassigned_receipts=();self.unattributed_receipts=();self.receipt_problem_kinds=set()
            loaded=[];self.warnings=['Подтверждение источника устарело: нужна повторная сверка'] if facts['invalid'] else []
            payments=[dict(row) for row in conn.execute('SELECT * FROM payments')] if 'payments' in tables else []
            for kind,table,ops_table,foreign in SOURCES:
                if table not in tables or ops_table not in tables:
                    self.warnings.append(f'{KINDS[kind]}: исходные таблицы недоступны');continue
                assets=[dict(row) for row in conn.execute('SELECT * FROM '+table)]
                operations=[dict(row) for row in conn.execute('SELECT * FROM '+ops_table)]
                if kind=='bond':
                    try:operations+=read_redemptions(conn)
                    except (ValueError,KeyError,TypeError):self.warnings.append('Погашение облигации: подтверждение источника требует сверки')
                loaded.append((kind,foreign,assets,operations))
            try:
                audited=read_derivative_history(conn)
            except (ValueError,KeyError,TypeError):
                audited=None;self.warnings.append('Денежный результат производных: источник изменился, нужна сверка')
            if audited is not None:
                excluded={(v['kind'],v['id']) for v in audited['supersedes']}
                loaded=[(kind,foreign,[a for a in assets if (kind,a['id']) not in excluded],
                         [o for o in operations if (kind,o[foreign]) not in excluded]) for kind,foreign,assets,operations in loaded]
                for kind,foreign in [('option','option_id'),('future','future_id')]:
                    loaded.append((kind,foreign,[a for a in audited['assets'] if a['kind']==kind],
                                   [o for o in audited['operations'] if foreign in o]))
            else:
                try:
                    source_assets,source_ops=read_option_history(conn)
                    if source_assets:loaded.append(('option','option_id',source_assets,source_ops))
                except (ValueError,KeyError,TypeError):self.warnings.append('История опционов: источник требует проверки')
            cache=self.path.parent/'income-cache'/'income-history-cache.sqlite3'
            if 'payments' in tables:
                try:
                    from features.income.receipt_projection import project_receipts
                    known={(kind,asset['id']) for kind,foreign,assets,operations in loaded for asset in assets}
                    projection=project_receipts(self.path,payments,known,connection=conn)
                    payments=list(projection.payments);self.receipt_rows=projection.payments;self.unassigned_receipts=projection.unassigned;self.unattributed_receipts=projection.unattributed;receipt_problems=set(projection.problem_kinds)
                    self.source_position_gaps=projection.missing_positions
                    if receipt_problems:self.warnings.append('Не все выплаты связаны с бумагами/счетами: итог требует сверки')
                except (OSError,sqlite3.Error,ValueError,KeyError,TypeError,ArithmeticError):
                    receipt_problems.update(('bond','stock','fund'));self.warnings.append('История фактических выплат недоступна: итог требует сверки')
        finally:conn.close()
        from features.fx_rates import load_book,profile_fx_path
        fx_book=load_book(profile_fx_path(self.path.parent))
        self.receipt_problem_kinds=receipt_problems
        account_names={a['id']:a['name'] for a in self.accounts}
        by_payment=defaultdict(list)
        for payment in payments:by_payment[(payment.get('asset_type'),payment.get('asset_id'))].append(payment)
        groups={}
        for kind,foreign,assets,operations in loaded:
            by_asset=defaultdict(list)
            for op in operations:
                proof=facts['fund_operations'].get(op['id']) if kind=='fund' else bond_proofs.get(op['id']) if kind=='bond' else None
                if proof:
                    op['clean_amount']=proof['clean_amount'];op['commission']=proof['commission'];op['source_ref']=proof['source_ref']
                    if kind=='bond':op['nkd']=proof['nkd'];op['total_amount']=proof['total_amount']
                by_asset[op[foreign]].append(op)
            for asset in assets:
                evidence=facts['currency'].get((kind,asset['id']))
                if evidence:asset['_currency_evidence']=evidence
                principal=facts['principal'].get(asset['id']) if kind=='bond' else None
                if principal:asset['_principal_audit']=principal
                ticker=str(asset.get('ticker') or '').strip()
                identity=ticker.upper() if ticker else 'record:'+str(asset['id'])
                # Contract identity is incomplete in legacy derivatives storage.
                if kind in ('option','future'):identity='record:'+str(asset['id'])
                currency=asset.get('currency_type') if kind=='bond' else None
                key=(kind,identity,currency)
                group=groups.setdefault(key,{'key':key,'kind':kind,'ticker':ticker or '—',
                    'name':asset.get('name') or asset.get('ticker') or asset.get('base_asset') or KINDS[kind],
                    'raw_records':[],'legs':[],'payments':[]})
                if kind in receipt_problems:group['receipt_problem']='Не все фактические выплаты подтверждены или сопоставлены с бумагой и счётом'
                group['raw_records'].append(asset)
                group['payments'].extend(by_payment[(kind,asset['id'])])
                fx_note=''
                if kind=='bond' and fx_book and str(asset.get('currency_type') or '').upper() not in ('RUB','SUR'):
                    native=number(asset.get('nominal_currency'));pct=number(asset.get('current_price_pct'))
                    coupon=number(asset.get('coupon_currency'));currency=asset.get('currency_type')
                    if native is not None and native>0 and pct is not None and pct>0:
                        converted=fx_book.convert(native*pct/100,currency)
                        if converted is not None:
                            asset['current_price_rub']=str(converted)
                            fx_note=' · курс ЦБ '+fx_book.effective_date.isoformat()
                    if coupon is not None and coupon>0:
                        converted=fx_book.convert(coupon,currency)
                        if converted is not None:asset['coupon_rub']=str(converted)
                    if fx_note:asset['_fx_note']=fx_note
                current=number(asset.get('current_price_rub') if kind=='bond' else asset.get('current_price'))
                manual=number(asset.get('manual_price_rub') if kind=='bond' else asset.get('manual_price'))
                if current is not None and current<=0:current=None
                if manual is not None and manual<=0:manual=None
                price=current if current is not None else manual
                source=((str(asset.get('price_source') or 'Сохранённая котировка')+fx_note) if fx_note else asset.get('price_source')) if current is not None else ('Ручная' if manual is not None else None)
                by_account=defaultdict(list)
                for op in by_asset[asset['id']]:by_account[op.get('account_id')].append(op)
                if not by_account:by_account[None]=[]
                for account,ops in by_account.items():
                    clean=operation_metrics(ops,kind in ('option','future'))
                    pos={'qty':clean['qty'],'total_result':clean['realized']}
                    pos['avg_price']=clean['avg']
                    group['legs'].append({'account_id':account,'account_name':account_names.get(account,'Счёт не указан'),
                        'qty':number(pos['qty']) or Decimal(0),'avg':number(pos['avg_price']),
                        'price':price,'unit':'RUB' if kind=='bond' else evidence['currency'] if evidence else None,
                        'result_unit':asset.get('_derivative_audit',{}).get('currency'),
                        'history':bool(ops),'legacy_trading_result':number(pos['total_result']) if ops else None,'quote_source':source,'quote_date':asset.get('price_updated_at'),
                        'raw':asset,'operations':ops})
        self.groups=list(groups.values())

    def receipt_total(self,kind='all',account=None):
        if self.receipt_rows is None:return None
        allowed={'купон','купоны','coupon','дивиденд','дивиденды','дивидент','dividend'}
        rows=[p for p in self.receipt_rows if (kind=='all' or p['asset_type']==kind) and (account is None or p['account_id']==account) and str(p['payment_type']).lower() in allowed]
        pending=[p for p in self.unassigned_receipts if (kind=='all' or p.asset_type==kind) and (account is None or p.account_id==account)]
        unknown=[p for p in self.unattributed_receipts if (kind=='all' or p.asset_type==kind)] if account is not None else []
        pending.extend(p for p in unknown if p not in pending)
        gaps=tuple(g for g in self.source_position_gaps if (kind=='all' or g['kind']==kind) and (account is None or g['account_id']==account))
        return dict(amount=sum((Decimal(p['amount']) for p in rows),Decimal(0)),pending=tuple(pending),gaps=gaps,count=len(rows),complete=not unknown and not any(kind=='all' or k==kind for k in self.receipt_problem_kinds))

    def select(self,kind='all',account=None,state='current',search=''):
        selected=[]
        for base in self.groups:
            if kind!='all' and base['kind']!=kind:continue
            if search and not prefix_match(search, base['name'], base['ticker'],
                                           *(raw.get('isin') for raw in base.get('raw_records', ()))):continue
            legs=[leg for leg in base['legs'] if account is None or leg['account_id']==account]
            if not legs:continue
            if state=='current':legs=[leg for leg in legs if leg['qty']!=0]
            elif state=='closed':legs=[leg for leg in legs if leg['qty']==0 and leg['history']]
            if not legs:continue
            accounts=defaultdict(list)
            for leg in legs:accounts[leg['account_id']].append(leg)
            children=[]
            for key,parts in accounts.items():
                children.append({'name':parts[0]['account_name'],'legs':parts,**aggregate(parts)})
            selected.append({**base,'legs':legs,'account_scope':account,'detail_legs':[leg for leg in base['legs'] if account is None or leg['account_id']==account],
                             'accounts':children,**aggregate(legs)})
        return sorted(selected,key=lambda group:(list(KINDS).index(group['kind']),str(group['name']).casefold()))
