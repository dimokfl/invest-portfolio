"""Finite aggregate questions, never an inferred unit/identity/financial acceptance."""
from collections import Counter
import re
TYPES=frozenset('BUY SELL BUY_CARD INPUT OUTPUT BROKER_FEE SERVICE_FEE MARGIN_FEE COUPON DIVIDEND TAX TAX_DIVIDEND TAX_COUPON BOND_REPAYMENT BOND_REPAYMENT_FULL ACCRUING_VARMARGIN WRITING_OFF_VARMARGIN DELIVERY_BUY DELIVERY_SELL OVERNIGHT REPO REPO_HOLD REPO_REFUND INPUT_SECURITIES OUTPUT_SECURITIES'.split())
STATES=frozenset(('OPERATION_STATE_UNSPECIFIED','OPERATION_STATE_EXECUTED','OPERATION_STATE_CANCELED','OPERATION_STATE_PROGRESS'))
DOMAINS=dict(role={'parent','fill','child'},field={'price','yield','payment'},number={'zero','nonzero','invalid','absent'},
    unit={'absent','empty','blank','iso_shape','known_unit','other','invalid'},type=TYPES|{'other','absent'},state=STATES|{'other','absent'},
    instrument={'absent','present','invalid'},instrument_class={'share','bond','currency','futures','option','etf','sp','other','absent'},
    quantity={'absent','present','invalid'},trade={'absent','present','invalid'},uid={'na','absent','empty','blank','same_parent','distinct','invalid'})
KEYS=tuple(DOMAINS)
def presence(row,key):return 'absent' if key not in row or row[key] in (None,'') else 'present' if type(row[key]) in (str,int) else 'invalid'
def number(value):
    from .tinvest_readonly import validate_int
    if value is None:return 'absent'
    if not isinstance(value,dict):return 'invalid'
    try:
        u=validate_int(value.get('units',0));n=validate_int(value.get('nano',0),-999999999,999999999)
        if u*n<0:return 'invalid'
        return 'nonzero' if u or n else 'zero'
    except Exception:return 'invalid'
def unit(value):
    if not isinstance(value,dict):return 'invalid'
    if 'currency' not in value:return 'absent'
    v=value['currency']
    if not isinstance(v,str):return 'invalid'
    if v=='':return 'empty'
    if not v.strip():return 'blank'
    if v in ('%','percent','pt','points'):return 'known_unit'
    if re.fullmatch('[A-Za-z]{3}',v):return 'iso_shape'
    return 'other'
class Profile:
    def __init__(self):self.counts=Counter();self.truncated=False
    def observe(self,parent):
        if not isinstance(parent,dict):return
        info=parent.get('tradesInfo');trades=info.get('trades',[]) if isinstance(info,dict) else []
        trade='present' if isinstance(trades,list) and trades else 'absent' if isinstance(trades,list) else 'invalid'
        t=parent.get('type');kind=t.removeprefix('OPERATION_TYPE_') if isinstance(t,str) else None
        shared=dict(type=kind if kind in TYPES else 'absent' if t is None else 'other',
            state=parent.get('state') if isinstance(parent.get('state'),str) and parent['state'] in STATES else 'absent' if 'state' not in parent else 'other',
            instrument=presence(parent,'instrumentUid'),instrument_class=parent.get('instrumentType') if isinstance(parent.get('instrumentType'),str) and parent['instrumentType'] in DOMAINS['instrument_class'] else 'absent' if 'instrumentType' not in parent else 'other',
            quantity=presence(parent,'quantityDone'),trade=trade,uid='na')
        def add(row,role,field,uid='na'):
            v=row.get(field);entry=dict(shared,role=role,field=field,number=number(v),unit=unit(v),uid=uid)
            key=tuple(entry[k] for k in KEYS)
            if key not in self.counts and len(self.counts)>=512:self.truncated=True;return
            if self.counts[key]>=10000:self.truncated=True;return
            self.counts[key]+=1
        for field in ('price','yield'):
            if field in parent and unit(parent[field])!='iso_shape':add(parent,'parent',field)
        children=parent.get('childOperations')
        for child in children if isinstance(children,list) else ():
            if not isinstance(child,dict):continue
            v=child.get('instrumentUid');uid=('absent' if 'instrumentUid' not in child else 'invalid' if not isinstance(v,str) else 'empty' if not v else 'blank' if not v.strip() else 'same_parent' if v==parent.get('instrumentUid') else 'distinct')
            if uid not in ('same_parent','distinct'):add(child,'child','payment',uid)
        if isinstance(trades,list):
            for row in trades:
                if isinstance(row,dict):
                    for field in ('price','yield'):
                        if field in row and unit(row[field])!='iso_shape':add(row,'fill',field)
    def report(self):return dict(schema=1,truncated=self.truncated,entries=[dict(zip(KEYS,key),count=value) for key,value in sorted(self.counts.items())])
def safe_profile(v):
    if not isinstance(v,dict) or set(v)!={'schema','truncated','entries'} or type(v['schema']) is not int or v['schema']!=1 or type(v['truncated']) is not bool or not isinstance(v['entries'],list) or len(v['entries'])>512:return False
    seen=set()
    for e in v['entries']:
        if not isinstance(e,dict) or set(e)!=set(KEYS)|{'count'} or any(type(e[k]) is not str or e[k] not in DOMAINS[k] for k in KEYS) or type(e['count']) is not int or not 1<=e['count']<=10000:return False
        key=tuple(e[k] for k in KEYS)
        if key in seen:return False
        seen.add(key)
    return True
