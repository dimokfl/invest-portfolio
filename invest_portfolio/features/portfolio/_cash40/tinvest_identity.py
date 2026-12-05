"""Unverified source identity occurrences; no synthetic broker IDs or I/O."""
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json,re
ANONYMOUS='UNVERIFIED_OPERATION_ID_V1'
CHILD='UNVERIFIED_CHILD_ID_V1'
def is_identity_unverified(operation):
    return operation.get('identityState') in (ANONYMOUS,CHILD)
def snapshot_identity_unverified(snapshot):
    return bool(snapshot.get('identity_quarantine')) or any(is_identity_unverified(op) for op in snapshot.get('operations',()))
def mark_child_identity(operation):
    result=dict(operation)
    if any(isinstance(c.get('instrumentUid'),str) and not c['instrumentUid'].strip() for c in result.get('childOperations') or ()):
        result['identityState']=CHILD
    return result

def anonymous_occurrence(source,operation,page,row):
    fingerprint=sha256(json.dumps(source,sort_keys=True,ensure_ascii=True,allow_nan=False).encode()).hexdigest()
    return dict(identityState=ANONYMOUS,reason='missing_id' if 'id' not in source else 'empty_id',sourceFingerprint=fingerprint,
                sourcePage=page,sourceRow=row,operation=dict(operation,identityState=ANONYMOUS))
def _at(value):
    at=value if isinstance(value,datetime) else datetime.fromisoformat(value.replace('Z','+00:00'))
    if at.utcoffset() is None:raise ValueError('Quarantine timezone unknown')
    return at

def merge_quarantine(previous,incoming,start,end,*,previous_interval=None):
    """Closed response bounds match reader; preserves all occurrences; it does NOT prove bank dedup."""
    start,end=_at(start),_at(end)
    if end<=start or len(previous)>10000 or len(incoming)>10000:raise ValueError('Quarantine bounds')
    def checked(rows):
        result=[]
        for q in rows:
            if not isinstance(q,dict) or set(q)!={'identityState','reason','sourceFingerprint','sourcePage','sourceRow','operation'}:raise ValueError('Quarantine shape')
            if q['identityState']!=ANONYMOUS or q['reason'] not in ('missing_id','empty_id') or type(q['sourceFingerprint']) is not str or not re.fullmatch('[0-9a-f]{64}',q['sourceFingerprint']):raise ValueError('Quarantine provenance')
            if type(q['sourcePage']) is not int or not 1<=q['sourcePage']<=100 or type(q['sourceRow']) is not int or not 1<=q['sourceRow']<=10000:raise ValueError('Quarantine coordinates')
            if not isinstance(q['operation'],dict) or q['operation'].get('identityState')!=ANONYMOUS:raise ValueError('Quarantine operation')
            result.append((q,_at(q['operation']['date'])))
        return result
    old=checked(previous);new=checked(incoming)
    if any(not start<=at<=end for q,at in new):raise ValueError('Quarantine interval')
    old_start,old_end=(start,end) if previous_interval is None else tuple(_at(v) for v in previous_interval)
    if old_end<=old_start:raise ValueError('Previous quarantine interval')
    overlap_start,overlap_end=max(start,old_start),min(end,old_end)
    old_counts=Counter(q['sourceFingerprint'] for q,at in old if overlap_start<=at<=overlap_end)
    new_counts=Counter(q['sourceFingerprint'] for q,at in new if overlap_start<=at<=overlap_end)
    if (old or previous_interval is not None) and old_counts!=new_counts:raise ValueError('Unverified occurrences changed, grew or shrank in overlap')
    return [q for q,at in old if not start<=at<=end]+[q for q,at in new]
