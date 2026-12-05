"""Owner-selected compact portfolio fields and deterministic saved-ledger metrics.

No tax estimates, derivative multipliers or missing currencies are invented.
"""
from features.portfolio.derivatives import closed_derivative_result
from decimal import Decimal, InvalidOperation
from datetime import date

ZERO=Decimal(0)
TAB_ORDER=('all','bond','stock','option','future','fund')


def number(value):
    if value is None or value=='':return None
    try:
        result=Decimal(str(value).replace(',','.').replace('%','').strip())
        return result if result.is_finite() else None
    except (InvalidOperation,ValueError):return None


def columns_for(kind):
    first=[('ordinal','№'),('name',{'fund':'Фонд','option':'Опцион','future':'Фьючерс'}.get(kind,'Бумага')),('accounts','Счёт')]
    extra={
        'bond':[('maturity_years','Погашение, лет'),('rating','Рейтинг'),('coupon_rub','Купон, ₽'),('coupon_percent','Купон, %')],
        'option':[('option_type','Тип'),('direction','Вид')],
        'future':[('expiry_date','Экспирация'),('direction','Вид')],
    }
    return first+extra.get(kind,[])+[('qty','Количество'),('share','Доля, %'),('avg','Средняя покупки'),('price','Текущая цена'),('cost','Стоимость покупки'),('delta','Дельта, ₽'),('percent','Дельта, %')]


def share_percent(cost,all_costs):
    if cost is None or any(v is None for v in all_costs):return None
    total=sum((abs(v) for v in all_costs),ZERO)
    return abs(cost)/total*100 if total else ZERO


def operation_metrics(operations,derivative=False,*,on_close=None):
    """Weighted clean basis; opening/closing commissions follow closed quantity.

    For a derivative, a stored legacy total has ambiguous fee and multiplier
    semantics. Refuse to claim a verified monetary result from it.
    """
    qty=basis=fee_basis=realized=nkd=redemption=ZERO
    valid=True;nkd_valid=True
    for op in sorted(operations,key=lambda o:(str(o.get('operation_date','')),o.get('id',0))):
        q=number(op.get('quantity'))
        if q==ZERO:continue
        price=number(op.get('price'));fee=number(op.get('commission'))
        accrued=number(op.get('nkd'))
        if accrued is None:nkd_valid=False
        elif q is not None:nkd+=abs(accrued)*(1 if q<0 else -1)
        if q is None or price is None or fee is None or price<0 or fee<0:
            valid=False;continue
        if not q:continue
        if 'clean_amount' in op:
            clean=number(op['clean_amount'])
            if clean is None or clean<0:valid=False;continue
            price=clean/abs(q)
        if not qty or (qty>0)==(q>0):
            basis+=number(op['clean_amount']) if 'clean_amount' in op else abs(q)*price;fee_basis+=fee;qty+=q;continue
        closed=min(abs(q),abs(qty));average=basis/abs(qty)
        opening_fee=fee_basis*closed/abs(qty);closing_fee=fee*closed/abs(q)
        closed_result=(price-average)*(1 if qty>0 else -1)*closed-opening_fee-closing_fee
        if on_close is not None:
            on_close(op, closed_result)
        if op.get('operation_kind')=='redemption':redemption+=closed_result
        else:realized+=closed_result
        basis-=average*closed;fee_basis-=opening_fee
        old_sign=1 if qty>0 else -1
        qty+=q
        if qty and (qty>0)!=(old_sign>0):
            basis=abs(qty)*price;fee_basis=fee-closing_fee
        elif not qty:basis=fee_basis=ZERO
    known_quantity=sum((number(o.get('quantity')) for o in operations if number(o.get('quantity')) is not None),ZERO)
    return {'qty':known_quantity,'avg':basis/abs(qty) if qty and valid else None,
            'cost':basis if valid and not derivative else None,
            'realized':realized if valid and not derivative else None,
            'nkd_cash':nkd if nkd_valid else None,
            'open_commission':fee_basis if valid and not derivative else None,
            'redemption_result':redemption if valid and not derivative else None}


def lifetime_result(row,payments):
    legs=row.get('detail_legs',row['legs'])
    measures=[operation_metrics(leg['operations'],row['kind'] in ('option','future')) for leg in legs]
    trades=[closed_derivative_result(leg) for leg in legs] if row['kind'] in ('option','future') else [m['realized'] for m in measures]
    trade=sum(trades,ZERO) if all(v is not None for v in trades) else None
    amounts=[];unsupported=False
    for payment in payments:
        kind=str(payment.get('payment_type','')).strip().casefold()
        if kind in ('купон','купоны','coupon','дивиденд','дивиденды','дивидент','dividend'):
            amounts.append(number(payment.get('amount')))
        elif kind.startswith('налог') or kind=='tax':
            continue  # Deliberately excluded from the owner-selected pre-tax report.
        else:unsupported=True
    paid=sum(amounts,ZERO) if all(v is not None for v in amounts) and not unsupported and not row.get('receipt_problem') else None
    accrued=[m['nkd_cash'] for m in measures]
    nkd=sum(accrued,ZERO) if row['kind']=='bond' and all(v is not None for v in accrued) else ZERO if row['kind']!='bond' else None
    financing=ZERO;seen=set()
    if row['kind']=='fund':
        for leg in legs:
            key=(leg.get('raw',{}).get('id'),leg.get('account_id'))
            if key in seen:continue
            seen.add(key)
            for pair in leg.get('raw',{}).get('_currency_evidence',{}).get('financing',[]):
                if pair['account_id']==leg.get('account_id'):financing+=Decimal(pair['amount'])
    open_fees=ZERO if row['kind'] in ('option','future') else sum((m['open_commission'] for m in measures),ZERO) if all(m['open_commission'] is not None for m in measures) else None
    redemptions=sum((m['redemption_result'] for m in measures),ZERO) if row['kind']=='bond' and all(m['redemption_result'] is not None for m in measures) else ZERO
    before=trade+paid+nkd+financing+redemptions-open_fees if all(v is not None for v in (trade,paid,nkd,open_fees)) and not unsupported else None
    blockers=[]
    if trade is None:blockers.append('Не подтверждён денежный результат операций/параметры контракта')
    if paid is None:blockers.append(row.get('receipt_problem') or 'Отсутствуют суммы выплат')
    if nkd is None:blockers.append('Отсутствует НКД операций')
    if unsupported:blockers.append('Не распознан состав денежных выплат')
    if row['kind']=='bond' and any(leg.get('raw',{}).get('amortization') and not principal_cleared(leg,payments) for leg in legs):
        before=None;blockers.append('Нужны фактические амортизации и сверка себестоимости')
    return {'trade':trade,'paid':paid,'financing':financing,'open_commission':open_fees,'redemption_result':redemptions,'before_tax':before,'net':None,'blockers':blockers,
            'reason':('; '.join(blockers)+'. Расчёт до налога.' if blockers else
                      'Результат до налога по сохранённым операциям; для подтверждённых производных — премии или маржа минус фактически удержанные комиссии за сделки. Общие расходы счёта учитываются отдельно. Налоговый расчёт — отдельный этап; полнота истории требует сверки.')}



def scoped_payments(row,accounts):
    scope=row.get('account_scope')
    if scope is None:return row.get('payments',[]),False
    aliases={'ОСН':'Основной','АКЦИИ':'Акционный','ИИС':'ИИС'}
    names={str(a['name']).casefold():a['id'] for a in accounts}
    result=[];unknown=False
    for payment in row.get('payments',[]):
        raw=str(payment.get('account') or '').strip()
        account=names.get(aliases.get(raw.upper(),raw).casefold())
        if account is None:unknown=True
        elif account==scope:result.append(payment)
    return result,unknown


def summarize_results(rows,accounts):
    """Add only known RUB figures; retain explicit excluded counts and causes."""
    values={key:[] for key in ('trade','paid','before_tax')}
    excluded={key:[] for key in values}
    for row in rows:
        payments,unmapped=scoped_payments(row,accounts)
        result=lifetime_result(row,payments)
        for key in values:
            why=[]
            if (row.get('result_unit') or row.get('unit'))!='RUB':why.append('Не указана валюта цен/операций')
            if unmapped and key in ('paid','before_tax'):why.append('Не подтверждена привязка выплат к счёту')
            if result[key] is None:why.extend(result['blockers'] or ['Нет суммы'])
            if why:excluded[key].append({'name':row.get('name','Бумага'),'reasons':sorted(set(why))})
            else:values[key].append(result[key])
    return {key:{'amount':sum(values[key],ZERO) if values[key] or not rows else None,
                 'included':len(values[key]),'excluded':len(excluded[key]),'complete':not excluded[key],
                 'details':excluded[key]} for key in values}


def principal_cleared(leg,payments):
    audit=leg.get('raw',{}).get('_principal_audit',{})
    if audit.get('status')!='verified_none' or audit.get('event_count',0)!=0:return False
    try:
        first=date.fromisoformat(audit['from']);last=date.fromisoformat(audit['through'])
        days=[date.fromisoformat(str(o['operation_date'])[:10]) for o in leg['operations'] if number(o.get('quantity'))!=0]
        days += [date.fromisoformat(str(p['payment_date'])[:10]) for p in payments]
        return bool(days) and first<=min(days)<=max(days)<=last
    except (KeyError,TypeError,ValueError):return False
