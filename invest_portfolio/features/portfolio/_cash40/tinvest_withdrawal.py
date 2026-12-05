"""Typed GetWithdrawLimits source, no inferred subtraction or purchasing power."""
from .tinvest_readonly import BrokerResponseError,validate_decimal,validate_int

METHOD='OperationsService/GetWithdrawLimits'
FIELDS=('money','blocked','blockedGuarantee')

def validate_withdrawal_limits(response):
    if type(response) is not dict or not response.keys()<=set(FIELDS):
        raise BrokerResponseError('Invalid withdrawal limits envelope',code='field')
    count=0
    for field in FIELDS:
        rows=response.get(field,[])
        if type(rows) is not list:raise BrokerResponseError('Invalid withdrawal limits array',code='type')
        count+=len(rows)
        if count>1024:raise BrokerResponseError('Withdrawal limits size exceeded',code='limit')
        seen=set()
        for row in rows:
            if type(row) is not dict:raise BrokerResponseError('Invalid withdrawal money',code='number_shape')
            validate_decimal(row,money=True)
            code=row.get('currency')
            # Zero with absent currency cannot be assigned to a guessed currency.
            if type(code) is not str or len(code)!=3 or not code.isascii() or not code.isalpha():
                raise BrokerResponseError('Invalid withdrawal currency',code='number_currency')
            code=code.upper()
            if code in seen:raise BrokerResponseError('Duplicate withdrawal currency',code='identity')
            seen.add(code)

def canonical_money(value):
    return dict(currency=value['currency'].upper(),units=str(validate_int(value.get('units',0))),
                nano=validate_int(value.get('nano',0),-999999999,999999999))

def withdrawal_projection(response,*,observed_at=None):
    if response is None:
        return dict(schema=1,source='GetWithdrawLimits',status='NOT_RECEIVED',observed_at=None,currencies=[],
                    basis='GET_WITHDRAW_LIMITS_MONEY_AS_RETURNED',full_financial_acceptance=False)
    validate_withdrawal_limits(response)
    from .tinvest_sync import stamp
    at=stamp(observed_at)
    groups={field:{r['currency'].upper():canonical_money(r) for r in response.get(field,[])} for field in FIELDS}
    currencies=sorted(set().union(*(set(g) for g in groups.values())))
    result=[]
    for currency in currencies:
        balance,blocked,guarantee=(groups[k].get(currency) for k in FIELDS)
        negative=any(v is not None and (int(v['units'])<0 or v['nano']<0) for v in (blocked,guarantee))
        result.append(dict(currency=currency,reported_balance=balance,blocked=blocked,blocked_guarantee=guarantee,
                           balance_status='SOURCE_REPORTED' if balance is not None else 'NOT_LISTED',
                           blocked_status='SOURCE_REPORTED' if blocked is not None else 'NOT_LISTED',
                           guarantee_status='SOURCE_REPORTED' if guarantee is not None else 'NOT_LISTED',
                           net_available=None,net_available_status='NOT_DERIVED',
                           issues=['NEGATIVE_SOURCE_BLOCK'] if negative else []))
    return dict(schema=1,source='GetWithdrawLimits',status='SOURCE_REPORTED',observed_at=at,currencies=result,
                basis='GET_WITHDRAW_LIMITS_MONEY_AS_RETURNED',full_financial_acceptance=False)

def source_amount(value):
    if value is None:return 'не указано банком'
    signed=int(value['units'])*1000000000+value['nano'];whole,fraction=divmod(abs(signed),1000000000)
    text=('-' if signed<0 else '')+str(whole)
    if fraction:text+='.'+str(fraction).zfill(9).rstrip('0')
    return text+' '+value['currency']

def format_withdrawal(response,*,observed_at=None):
    p=withdrawal_projection(response,observed_at=observed_at)
    lines=['Остатки и ГО · отдельный ответ GetWithdrawLimits']
    if p['status']=='NOT_RECEIVED':return '\n'.join(lines+['Не получено в этом снимке. Отсутствие данных не означает нулевое ГО.'])
    lines.append('Время получения, UTC: '+p['observed_at'])
    if not p['currencies']:lines.append('Банк не перечислил валюты в этом ответе; нули не подставлялись.')
    for r in p['currencies']:
        lines.extend((r['currency']+':','Остаток по GetWithdrawLimits: '+source_amount(r['reported_balance']),
                      'Заблокировано по GetWithdrawLimits: '+source_amount(r['blocked']),
                      'ГО фьючерсов: '+source_amount(r['blocked_guarantee'])))
        if r['issues']:lines.append('Есть отрицательная блокировка в источнике; смысл требует проверки.')
    lines.extend(('Полностью свободные средства не рассчитаны: блокировки повторно не вычитались.',
                  'Это ответ банка по указанному методу и времени, не гарантия исполнения вывода или лимит покупки.'))
    return '\n'.join(lines)
