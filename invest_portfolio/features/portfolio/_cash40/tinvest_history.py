"""History-only receipt. No invented account/holdings responses or all-four flag."""
import re,json
from hashlib import sha256
from datetime import datetime
from . import tinvest_readonly as api
from .tinvest_diagnostics import Collector,ScanStop,paths,SHAPES,EXTRA_REASONS
from .tinvest_semantic_profile import safe_profile

FLAGS=('operations_terminal','all_received_examined','stopped_early','issues_truncated')
COUNTS=('operations_pages_decoded','operations_pages_examined','operation_rows_examined')
HEX32=re.compile('[a-f0-9]{32}')
def scope_proof(account,opened,run,segment,epoch):
    from .tinvest_sync import stamp
    if type(account) is not str or not 0<len(account)<=256:raise ValueError('scope')
    value=dict(schema=1,account_digest=sha256(account.encode()).hexdigest(),origin=stamp(opened),run=run,segment=segment,epoch=epoch)
    if not safe_scope(value):raise ValueError('scope')
    return value

def safe_scope(value,*,account=None,run=None,epoch=None,origin=None):
    from .tinvest_sync import stamp
    try:
        if type(value) is not dict or set(value)!={'schema','account_digest','origin','run','segment','epoch'}:return False
        if type(value['schema']) is not int or value['schema']!=1:return False
        if type(value['account_digest']) is not str or not re.fullmatch('[a-f0-9]{64}',value['account_digest']):return False
        if any(type(value[k]) is not str or not HEX32.fullmatch(value[k]) for k in ('run','segment','epoch')):return False
        if stamp(value['origin'])!=value['origin']:return False
        return ((account is None or value['account_digest']==sha256(account.encode()).hexdigest()) and
                (run is None or value['run']==run) and (epoch is None or value['epoch']==epoch) and
                (origin is None or value['origin']==stamp(origin)))
    except Exception:return False

def safe_history_report(value,*,period=None,account=None,run=None,epoch=None,origin=None):
    try:
        if type(value) is not dict or set(value)!={'schema','scope','request','coverage','issues','metric_profile','ready_for_history','full_financial_acceptance'}:return False
        if type(value['schema']) is not int or value['schema']!=3 or value['full_financial_acceptance'] is not False or type(value['ready_for_history']) is not bool:return False
        if not safe_scope(value['scope'],account=account,run=run,epoch=epoch,origin=origin) or not safe_profile(value['metric_profile']):return False
        r=value['request']
        if type(r) is not dict or set(r)!={'nonce','from','to'} or type(r['nonce']) is not str or not HEX32.fullmatch(r['nonce']):return False
        if any(type(r[k]) is not str or len(r[k])>64 for k in ('from','to')):return False
        a,b=(datetime.fromisoformat(r[k]) for k in ('from','to'))
        if a.utcoffset() is None or b.utcoffset() is None or a>=b or period is not None and (a,b)!=tuple(period):return False
        c=value['coverage']
        if type(c) is not dict or set(c)!=set(FLAGS+COUNTS):return False
        if any(type(c[k]) is not bool for k in FLAGS) or any(type(c[k]) is not int or not 0<=c[k]<=10000 for k in COUNTS):return False
        if c['operations_pages_decoded']>100 or c['operations_pages_examined']>c['operations_pages_decoded']:return False
        complete=bool(c['operations_terminal'] and c['operations_pages_decoded']>0 and c['operations_pages_decoded']==c['operations_pages_examined'] and not c['stopped_early'] and not c['issues_truncated'])
        if c['all_received_examined']!=complete:return False
        issues=value['issues']
        if type(issues) is not list or len(issues)>256:return False
        for i in issues:
            if type(i) is not dict or set(i)!={'path','reason','shape','severity','count'}:return False
            if i['path'] not in paths(api) or i['reason'] not in api.DIAGNOSTIC_REASONS|EXTRA_REASONS or i['shape'] not in SHAPES or i['severity'] not in ('block','warning') or type(i['count']) is not int or not 1<=i['count']<=1000000:return False
        return not value['ready_for_history'] or complete and not any(i['severity']=='block' for i in issues)
    except Exception:return False

def collect_history(reader,account,start,end,scope):
    if not safe_scope(scope,account=account):raise api.BrokerScopeError('History scope unavailable')
    c=Collector(reader,start,end,api);c.account=account
    reader._diagnostic_collector=c;original=reader._read;seen_pages=set();result=None
    def read(method,body):
        if method!='OperationsService/GetOperationsByCursor':raise api.BrokerScopeError('History method outside scope')
        page=original(method,body)
        if page.keys() - {'items','hasNext','nextCursor'}:c.stop('operations.page','field')
        items=page.get('items',[])
        if type(items) is not list:c.stop('operations.page.items','type')
        digest=sha256(json.dumps(sorted(json.dumps(x,sort_keys=True,allow_nan=False) for x in items)).encode()).digest()
        if items and digest in seen_pages:c.stop('operations.page','pagination')
        seen_pages.add(digest)
        for item in items:c.operation(item)
        c.coverage['operations_pages_examined']+=1
        return page
    reader._read=read
    try:
        result=reader._operations(account,start,end,{}, {})
        c.coverage['operations_terminal']=True
    except api.BrokerReadError as e:
        c.add('staging',api.safe_diagnostic(reader.diagnostic_stage,e).split(':')[1]);c.coverage['stopped_early']=True
    except ScanStop:c.coverage['stopped_early']=True
    except Exception:
        c.add('staging','unknown');c.coverage['stopped_early']=True
    finally:
        reader._read=original;reader._diagnostic_collector=None
    coverage={k:c.coverage[k] for k in FLAGS+COUNTS}
    coverage['all_received_examined']=bool(coverage['operations_terminal'] and coverage['operations_pages_decoded']>0 and coverage['operations_pages_decoded']==coverage['operations_pages_examined'] and not coverage['stopped_early'] and not coverage['issues_truncated'])
    issues=[dict(path=p,reason=r,shape=s,severity=v,count=n) for (p,r,s,v),n in sorted(c.counts.items())]
    ready=bool(result is not None and coverage['all_received_examined'] and not any(i['severity']=='block' for i in issues))
    report=dict(schema=3,scope=dict(scope),request=dict(c.request),coverage=coverage,issues=issues,metric_profile=c.profile.report(),ready_for_history=ready,full_financial_acceptance=False)
    if not safe_history_report(report,account=account,period=(start,end)):raise api.BrokerResponseError('Invalid history proof',code='incomplete')
    if not ready:return dict(diagnostic_only=True,diagnostic_report=report)
    result={k:v for k,v in result.items() if k not in ('portfolio','positions')}
    result['diagnostic_report']=report
    return result
