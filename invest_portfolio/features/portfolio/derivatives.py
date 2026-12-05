"""Closed derivatives: reconcile actual premium cash, clearing margin and charged fees."""
from collections import defaultdict
from datetime import date,timedelta
from decimal import Decimal,InvalidOperation
import hashlib,json

ZERO=Decimal(0)


def money(value):
    try:n=Decimal(str(value))
    except (InvalidOperation,ValueError,TypeError):raise ValueError('Missing monetary source value')
    if not n.is_finite():raise ValueError('Nonfinite source value')
    return n


def ref(row):return row['account']+'/'+row['file']+'!'+str(row['row'])


def reconcile_derivatives(source):
    trades=[t for t in source['trades'] if t.get('mode') in ('SPBOPT','SPBFUT')]
    groups=defaultdict(list);expected=defaultdict(lambda:[ZERO,ZERO,ZERO]);seen=set()
    for t in trades:
        if t['key'] in seen:raise ValueError('Duplicate derivative trade')
        seen.add(t['key'])
        q=money(t['quantity']);gross=money(t['gross']);fee=money(t['brokerFee'])
        if q<=0 or q!=q.to_integral_value() or min(gross,fee)<0:raise ValueError('Invalid trade values')
        if t['currency']!='RUB' or fee and t['feeCurrency']!='RUB':raise ValueError('Unsupported settlement/fee currency')
        if not t.get('settlement') or t['type'] not in ('Покупка','Продажа'):raise ValueError('Unsettled/unknown operation')
        groups[(t['account'],t['code'])].append(t)
        bucket=expected[(t['account'],t['file'],t['settlement'])]
        if t['mode']=='SPBOPT':bucket[0 if t['type']=='Продажа' else 1]+=gross
        bucket[2]+=fee
    actual=defaultdict(lambda:[ZERO,ZERO,ZERO]);margin_cash=defaultdict(list);cash_seen=set();cash_refs=defaultdict(list)
    for c in source['cash']:
        op=c['operation'];premium=op=='Покупка/продажа (ПФИ)';fee=op=='Комиссия за сделку (ПФИ)';vm=op.startswith('Вариационная маржа')
        if not (premium or fee or vm):continue
        identity=(c['account'],c['file'],c['row'])
        if identity in cash_seen:raise ValueError('Duplicate derivative cash event')
        cash_seen.add(identity)
        credit=money(c['credit']);debit=money(c['debit'])
        if c['currency']!='RUB' or min(credit,debit)<0:raise ValueError('Invalid cash currency/amount')
        key=(c['account'],c['file'],c['day']);cash_refs[key].append(ref(c))
        if premium:actual[key][0]+=credit;actual[key][1]+=debit
        elif fee:actual[key][2]+=debit-credit
        else:
            if not c.get('code'):raise ValueError('Unattributed variation margin')
            margin_cash[(c['account'],c['file'],c['day'],c['code'])].append(c)
    for key in expected.keys()|actual.keys():
        if expected[key]!=actual[key]:raise ValueError('Premium/commission cash mismatch: '+str(key))
    proofs={};used_margin=set()
    for (account,code),ts in groups.items():
        modes={t['mode'] for t in ts}
        if len(modes)!=1:raise ValueError('Ambiguous contract mode')
        mode=next(iter(modes));positions=sorted([p for p in source['positions'] if p['account']==account and p['code']==code],key=lambda p:p['end'])
        if not positions or money(positions[0]['opening'])!=0 or money(positions[-1]['closing'])!=0 or money(positions[-1].get('planned','0'))!=0:
            raise ValueError('Incomplete closed position boundary')
        if positions[0]['start']>min(t['day'] for t in ts) or positions[-1]['end']<max(t['settlement'] for t in ts):raise ValueError('Position coverage missing')
        signed=lambda t:money(t['quantity'])*(1 if t['type']=='Покупка' else -1)
        if sum((signed(t) for t in ts),ZERO)!=0:raise ValueError('Contract is not closed')
        previous_end=None;previous_closing=ZERO;covered=[]
        for position in positions:
            first=date.fromisoformat(position['start']);last=date.fromisoformat(position['end'])
            if first>last or previous_end is not None and first!=previous_end+timedelta(days=1):raise ValueError('Position report gap or overlap')
            opening=money(position['opening']);closing=money(position['closing'])
            if opening!=previous_closing:raise ValueError('Inconsistent intermediate opening position')
            period=[t for t in ts if position['start']<=t['settlement']<=position['end']]
            incoming=sum((money(t['quantity']) for t in period if t['type']=='Покупка'),ZERO)
            outgoing=sum((money(t['quantity']) for t in period if t['type']=='Продажа'),ZERO)
            if incoming!=money(position['incoming']) or outgoing!=money(position['outgoing']) or opening+incoming-outgoing!=closing:
                raise ValueError('Position turnover/trades mismatch')
            covered.extend(t['key'] for t in period);previous_end=last;previous_closing=closing
        if len(covered)!=len(ts) or len(set(covered))!=len(ts):raise ValueError('Trades outside position coverage')
        fees=sum((money(t['brokerFee']) for t in ts),ZERO);events=[]
        if mode=='SPBOPT':
            if any(m['account']==account and m['code']==code for m in source['margin']):raise ValueError('Margined option unsupported')
            gross=sum((money(t['gross'])*(1 if t['type']=='Продажа' else -1) for t in ts),ZERO)
        else:
            margins=sorted([m for m in source['margin'] if m['account']==account and m['code']==code],key=lambda m:m['day'])
            settled=defaultdict(lambda:ZERO)
            for t in ts:settled[t['settlement']]+=signed(t)
            previous=ZERO;days=set()
            for m in margins:
                day=m['day'];key=(account,m['file'],day,code)
                if day in days or money(m['opening'])!=previous:raise ValueError('Broken clearing position chain')
                days.add(day)
                closing=money(m['closing'])
                if previous+settled[day]!=closing:raise ValueError('Clearing/trade quantity mismatch')
                rows=margin_cash[key]
                if len(rows)!=1 or money(rows[0]['credit'])-money(rows[0]['debit'])!=money(m['margin']):raise ValueError('Variation margin cash mismatch')
                used_margin.add(key);previous=closing
                events.append(dict(day=day,amount=str(money(m['margin'])),currency='RUB',source_ref=ref(m),cash_ref=ref(rows[0])))
            if not margins or previous!=0 or not set(settled)<=days:raise ValueError('Incomplete clearing history')
            gross=sum((money(m['amount']) for m in events),ZERO)
        proofs[(account,code)]=dict(version=1,method='option_premium_cash' if mode=='SPBOPT' else 'future_variation_margin',currency='RUB',
            fees=str(fees),gross=str(gross),before_tax=str(gross-fees),margin=events,
            from_date=positions[0]['start'],through=positions[-1]['end'],trade_refs=[ref(t) for t in ts],
            cash_refs=sorted({v for t in ts for v in cash_refs[(account,t['file'],t['settlement'])]}),closed=True,cash_reconciled=True,positions_reconciled=True)
    if set(margin_cash)!=used_margin:raise ValueError('Unmatched variation margin cash')
    return proofs


def ledger_digest(operations):
    # Bind money, quantity, chronology, execution markers and account attribution.
    payload=json.dumps(operations,ensure_ascii=True,sort_keys=True,separators=(',',':'),default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def bind_audit(proof,operations):return {**proof,'ledger_digest':ledger_digest(operations)}


def closed_derivative_result(leg):
    audit=leg.get('raw',{}).get('_derivative_audit',{});ops=leg.get('operations',[])
    try:
        if audit.get('version')!=1 or not audit.get('closed') or not audit.get('cash_reconciled') or not audit.get('positions_reconciled') or audit.get('currency')!='RUB' or audit.get('ledger_digest')!=ledger_digest(ops):return None
        if not ops or sum((money(o['quantity']) for o in ops),ZERO)!=0:return None
        fees=sum((money(o['commission']) for o in ops),ZERO)
        if fees!=money(audit['fees']):return None
        if audit['method']=='option_premium_cash':gross=sum((money(o['total_amount'])*(1 if money(o['quantity'])<0 else -1) for o in ops),ZERO)
        elif audit['method']=='future_variation_margin':gross=sum((money(e['amount']) for e in audit['margin']),ZERO)
        else:return None
        if gross!=money(audit['gross']) or gross-fees!=money(audit['before_tax']):return None
        return gross-fees
    except (ValueError,KeyError,TypeError):return None
