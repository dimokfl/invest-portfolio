"""Source-backed option ledger overlay. No contract multiplier or P&L inference."""
import hashlib,json,re
from collections import defaultdict
from decimal import Decimal
from features.portfolio.recovery import validate_currencies


def build_option_history(source,account_map):
    contracts={(r['account'],r['code']):r for r in source['derivatives'] if r['class']=='Опционы'}
    grouped=defaultdict(list);seen=set()
    for t in source['trades']:
        if (t['account'],t['code']) not in contracts or t.get('mode')!='SPBOPT':continue
        if t['key'] in seen:raise ValueError('Duplicate source trade')
        seen.add(t['key']);grouped[(t['account'],t['code'])].append(t)
    assets=[];operations=[];next_op=1
    for index,((account,code),trades) in enumerate(sorted(grouped.items()),1):
        if account not in account_map:raise ValueError('Unmapped broker account')
        currency=validate_currencies(trades)
        if currency!='RUB':raise ValueError('Option currency needs reconciliation')
        trades=sorted(trades,key=lambda t:(t['day'],t.get('time',''),t['row']))
        positions=sorted([p for p in source['positions'] if p['code']==code and p['account']==account],key=lambda p:p['end'])
        if not positions or positions[0]['start']>trades[0]['day'] or positions[-1]['end']<trades[-1]['day']:
            raise ValueError('Position coverage missing')
        if Decimal(positions[0]['opening'])!=0 or Decimal(positions[-1]['closing'])!=0:
            raise ValueError('Only verified closed option cycles supported')
        quantity=0
        for t in trades:
            q=Decimal(t['quantity']);gross=Decimal(t['gross']);fee=Decimal(t['brokerFee']);price=Decimal(t['price'])
            if not all(v.is_finite() for v in (q,gross,fee,price)) or q<=0 or q!=q.to_integral_value() or min(gross,fee,price)<0:
                raise ValueError('Invalid source money/quantity')
            if t['type'] not in ('Покупка','Продажа'):raise ValueError('Unknown trade direction')
            signed=int(q)*(1 if t['type']=='Покупка' else -1);quantity+=signed
            operations.append(dict(id=next_op,option_id=-index,account_id=account_map[account],operation_date=t['day']+'T'+t.get('time','00:00:00'),
                quantity=signed,price=t['price'],commission=t['brokerFee'],total_amount=t['gross'],source_ref=t['file']+'!'+str(t['row']),source_key=t['key'],currency=currency))
            next_op+=1
        if quantity!=0:raise ValueError('Trades do not reconcile to closed broker position')
        labels={m.group(0) for t in trades for m in re.finditer(r'\b(?:PUT|CALL)\b',t.get('name','').upper())}
        if len(labels)>1:raise ValueError('Conflicting option types')
        assets.append(dict(id=-index,ticker=code,base_asset=contracts[(account,code)]['name'],name=trades[0].get('name') or code,
            option_type=next(iter(labels),'Не указан'),direction=trades[0]['type'],is_archived=1,_source_history=True,
            _source_asof=positions[-1]['end']))
    return dict(version=1,assets=assets,operations=operations)


def read_option_history(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='portfolio_option_history' AND type='table'").fetchone():return [],[]
    rows=conn.execute('SELECT payload,digest FROM portfolio_option_history').fetchall()
    if len(rows)!=1:raise ValueError('Invalid option history snapshot')
    payload,digest=rows[0]
    if hashlib.sha256(payload.encode('utf8')).hexdigest()!=digest:raise ValueError('Option source digest mismatch')
    data=json.loads(payload)
    if data.get('version')!=1:raise ValueError('Unsupported option history version')
    return data['assets'],data['operations']
