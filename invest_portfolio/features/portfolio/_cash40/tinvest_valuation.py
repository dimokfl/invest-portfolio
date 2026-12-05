"""Explicit nonnumeric quarantine for unsupported holding price currencies only."""
from copy import deepcopy
from hashlib import sha256
import json,re
STATE='UNVERIFIED_HOLDING_CURRENCY_V1'
FIELDS=frozenset(('averagePositionPrice','averagePositionPriceFifo','currentPrice'))

def safe_valuation_marker(value,field):
    return (field in FIELDS and type(value) is dict
        and set(value)=={'valuationState','sourceField','sourceFingerprint'}
        and value['valuationState']==STATE and value['sourceField']==field
        and type(value['sourceFingerprint']) is str
        and re.fullmatch('[0-9a-f]{64}',value['sourceFingerprint']) is not None)

def isolate_portfolio_valuations(portfolio):
    """Validate raw prices before replacing unknown units; never accept raw markers."""
    from .tinvest_readonly import validate_decimal,validate_balances,BrokerReadError
    result=deepcopy(portfolio)
    for section in ('positions','virtualPositions'):
        rows=result.get(section,[])
        if not isinstance(rows,list):continue # Full core envelope validation below.
        for row in rows:
            if not isinstance(row,dict):continue
            for field in FIELDS:
                if field not in row:continue
                value=row[field]
                try:validate_decimal(value,money=True,allow_zero_currency=True,field=field)
                except BrokerReadError as error:
                    currency=value.get('currency') if type(value) is dict else None
                    if (error.diagnostic_reason!='number_currency' or type(currency) is not str
                            or not 1<=len(currency)<=32 or not all(33<=ord(c)<=126 for c in currency)):
                        raise
                    row[field]=dict(valuationState=STATE,sourceField=field,
                        sourceFingerprint=sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False).encode()).hexdigest())
    validate_balances(result,{},allow_valuation_markers=True)
    return result

def valuation_issues(portfolio):
    """Derived status only; position index preserves location without guessing identity."""
    return [dict(section=section,index=index,field=field,state=STATE)
        for section in ('positions','virtualPositions')
        for index,row in enumerate(portfolio.get(section,[]))
        for field in sorted(FIELDS) if safe_valuation_marker(row.get(field),field)]

def confirmed_valuation(value,field):
    """Consumers must not coerce an unknown price into numeric zero."""
    from .tinvest_readonly import validate_decimal
    if safe_valuation_marker(value,field):return None
    validate_decimal(value,money=True,field=field)
    return value
