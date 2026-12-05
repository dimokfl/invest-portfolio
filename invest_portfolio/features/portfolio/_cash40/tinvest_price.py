"""Internal non-monetary informational quarantine. No I/O/raw-unit retention."""
from hashlib import sha256
import json,re
STATE='UNVERIFIED_PRICE_V1'
METRIC_STATE='UNVERIFIED_METRIC_V1'
def is_unverified_price(value):
    return isinstance(value,dict) and value.get('priceState')==STATE

def is_unverified_metric_value(value):
    return is_unverified_price(value) or (isinstance(value,dict) and value.get('metricState')==METRIC_STATE)

def has_unverified_price(operation):
    return is_unverified_price(operation.get('price')) or any(
        is_unverified_price(t.get('price')) for t in (operation.get('tradesInfo') or {}).get('trades',()))

def has_unverified_metric(operation):
    rows=(operation,*(operation.get('tradesInfo') or {}).get('trades',()))
    return any(is_unverified_metric_value(row.get(field)) for row in rows for field in ('price','yield'))

def metric_issue(operation):
    return 'price_unit_unverified' if has_unverified_price(operation) else 'informational_metric_unverified'

def isolate_operation_prices(operation):
    """Trusted transform of price/yield: caller MUST validate entire raw operation."""
    def isolate(value,location,field):
        if not isinstance(value,dict) or re.fullmatch('[A-Za-z]{3}',value.get('currency','')):
            return value
        fingerprint=sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False).encode()).hexdigest()
        result=dict(sourceLocation=location+'.'+field,sourceFingerprint=fingerprint)
        result['priceState' if field=='price' else 'metricState']=STATE if field=='price' else METRIC_STATE
        return result
    def convert(row,location):
        result=dict(row)
        for field in ('price','yield'):
            if field in result:result[field]=isolate(result[field],location,field)
        return result
    result=convert(operation,'operation')
    if result.get('tradesInfo') is not None:
        info=dict(result['tradesInfo'])
        if 'trades' in info:info['trades']=[convert(t,'execution') for t in info['trades']]
        result['tradesInfo']=info
    return result
