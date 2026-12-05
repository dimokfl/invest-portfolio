"""Bounded deterministic schema diagnostics; RAM-only staging, no exports/I/O."""
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
from time import monotonic
from uuid import uuid4
import re,json

TOTALS=('totalAmountPortfolio','totalAmountShares','totalAmountBonds','totalAmountEtf','totalAmountCurrencies','totalAmountFutures','totalAmountOptions','totalAmountSp','totalAmountDfa','totalVarMargin','totalVarMarginSettled','dailyYield','expectedYield','dailyYieldRelative')
P_ARRAYS=('positions','virtualPositions')
I_ARRAYS=('money','blocked','securities','futures','options')
OP='operations.item'; FILL=OP+'.tradesInfo.trades.item'; CHILD=OP+'.childOperations.item'
SHAPES=frozenset(('missing','null','object','array','bool','integer','float','string','checked'))
EXTRA_REASONS=frozenset(('quarantined_metric','quarantined_identity','replay_failed','render_failed'))
COVERAGE_FLAGS=('accounts_decoded','portfolio_decoded','positions_decoded','accounts_checked','portfolio_checked','positions_checked','operations_terminal','all_four_decoded','all_received_examined','stopped_early','issues_truncated')
COVERAGE_COUNTS=('operations_pages_decoded','operations_pages_examined','operation_rows_examined')
class ScanStop(Exception):pass

def shape(v):
    return ('null' if v is None else 'object' if isinstance(v,dict) else 'array' if isinstance(v,list) else
            'bool' if type(v) is bool else 'integer' if type(v) is int else 'float' if type(v) is float else 'string' if isinstance(v,str) else 'checked')
def paths(api):
    result={'ui.render','staging','accounts','portfolio','positions','operations.page','operations.page.items','operations.page.hasNext','operations.page.nextCursor',OP,OP+'.tradesInfo',OP+'.tradesInfo.trades',OP+'.childOperations',FILL,CHILD}
    def field(base,name,numeric=False):
        result.add(base+'.'+name)
        if numeric:result.update(base+'.'+name+'.'+part for part in ('units','nano','currency','sign'))
    for name in TOTALS:field('portfolio',name,True)
    for base,arrays in (('portfolio',P_ARRAYS),('positions',I_ARRAYS)):
        for name in arrays:
            prefix=base+'.'+name;result.update((prefix,prefix+'.item'))
            if name in ('money','blocked'):
                result.update(prefix+'.item.'+part for part in ('units','nano','currency','sign'))
            else:
                for key in api.POSITION_TEXT|api.POSITION_QUOTES|api.POSITION_MONEY|api.POSITION_INTS|api.POSITION_FLAGS|{'blockedLots'}:
                    field(prefix+'.item',key,key in api.POSITION_QUOTES|api.POSITION_MONEY|{'blockedLots'})
    result.add('positions.limitsLoadingInProgress')
    for name in api.OPERATION_TEXT|api.OPERATION_MONEY|api.OPERATION_COUNTS|{'yieldRelative'}:
        field(OP,name,name in api.OPERATION_MONEY|{'yieldRelative'})
    for name in ('num','date','quantity','price','yield','yieldRelative'):field(FILL,name,name in ('price','yield','yieldRelative'))
    field(CHILD,'instrumentUid');field(CHILD,'payment',True)
    return frozenset(result)

class Collector:
    def __init__(self,reader,start,end,api):
        self.api=api;self.reader=reader;self.allowed=paths(api);self.counts=Counter()
        self.request=dict(nonce=uuid4().hex,**{'from':start.isoformat(),'to':end.isoformat()})
        self.coverage={k:False for k in COVERAGE_FLAGS};self.coverage.update({k:0 for k in COVERAGE_COUNTS})
        self.start=start;self.end=end
        from .tinvest_semantic_profile import Profile
        self.profile=Profile()
    def decoded(self,stage):
        if stage in ('accounts','portfolio','positions'):self.coverage[stage+'_decoded']=True
        elif stage=='operations':self.coverage['operations_pages_decoded']+=1
    def add(self,path,reason,kind='checked',severity='block',count=1):
        if path not in self.allowed or reason not in self.api.DIAGNOSTIC_REASONS|EXTRA_REASONS or kind not in SHAPES or severity not in ('block','warning'):
            path,reason,kind,severity='staging','unknown','checked','block'
        key=(path,reason,kind,severity)
        if key not in self.counts and len(self.counts)>=256:self.coverage['issues_truncated']=True;return
        total=self.counts[key]+count
        if total>1000000:self.coverage['issues_truncated']=True
        self.counts[key]=min(total,1000000)
    def call(self,path,function,value=None):
        try:return True,function()
        except self.api.BrokerReadError as error:
            self.add(path,error.diagnostic_reason,shape(value));return False,None
    def budget(self):
        if self.reader._deadline is not None and self.reader._now()>=self.reader._deadline:
            self.add('staging','timeout');raise ScanStop()
    def stop(self,path,reason,kind='checked'):
        self.add(path,reason,kind);raise ScanStop()
    def decimal(self,path,value,*,money=False,zero=False,derived=False,field=None,location=None):
        if value is None:return
        if not isinstance(value,dict):self.add(path,'number_shape',shape(value));return
        allowed={'units','nano','currency'} if money else {'units','nano'}
        if not value.keys()<=allowed:self.add(path,'number_shape','object')
        ok_u,u=self.call(path+'.units',lambda:self.api.validate_int(value.get('units',0),code='number_units'),value.get('units',0))
        ok_n,n=self.call(path+'.nano',lambda:self.api.validate_int(value.get('nano',0),-999999999,999999999,code='number_nano'),value.get('nano',0))
        if ok_u and ok_n and u*n<0:self.add(path+'.sign','number_sign')
        if money:
            probe={k:value[k] for k in ('currency',) if k in value}
            # Independent currency check cannot be hidden by malformed units/nano.
            probe.update(units=u if ok_u else 0,nano=n if ok_n and (not ok_u or u*n>=0) else 0)
            if ok_u and ok_n and u*n<0:probe.update(units=0,nano=0)
            ok,_=self.call(path+'.currency',lambda:self.api.validate_decimal(probe,money=True,allow_zero_currency=zero,field=field,price_location=location,allow_unverified_price=derived),value.get('currency'))
            if ok and derived and not re.fullmatch('[A-Za-z]{3}',value.get('currency','')):
                self.add(path+'.currency','quarantined_metric','missing' if 'currency' not in value else shape(value['currency']),'warning')
    def position(self,row,path,*,portfolio=False,valuation=False):
        self.budget()
        if not isinstance(row,dict):self.add(path,'type',shape(row));return
        ints=set() if portfolio else self.api.POSITION_INTS
        flags=self.api.POSITION_FLAGS|{'blocked'} if portfolio else self.api.POSITION_FLAGS
        quotes=self.api.POSITION_QUOTES|{'blockedLots'} if portfolio else self.api.POSITION_QUOTES
        known=self.api.POSITION_TEXT|quotes|self.api.POSITION_MONEY|ints|flags
        if not row.keys()<=known:self.add(path,'field','object')
        if not any(isinstance(row.get(k),str) and row[k] for k in ('instrumentUid','figi','positionUid')):self.add(path,'identity','object')
        for key in sorted(known):
            if key not in row:continue
            value=row[key];p=path+'.'+key
            if key in quotes|self.api.POSITION_MONEY:
                zero=valuation and key in (self.api.POSITION_MONEY if portfolio else self.api.VIRTUAL_POSITION_MONEY)
                self.decimal(p,value,money=key in self.api.POSITION_MONEY,zero=zero,field=key)
            elif key in ints:self.call(p,lambda:self.api.validate_int(value),value)
            elif key in flags and type(value) is not bool:self.add(p,'type',shape(value))
            elif key in self.api.POSITION_TEXT and not isinstance(value,str):self.add(p,'type',shape(value))
    def balances(self,data,base):
        arrays=P_ARRAYS if base=='portfolio' else I_ARRAYS
        known=set(TOTALS)|set(arrays)|{'accountId'} if base=='portfolio' else set(arrays)|{'accountId','limitsLoadingInProgress'}
        if not data.keys()<=known:self.add(base,'field','object')
        if base=='portfolio':
            for key in TOTALS:
                if key in data:self.decimal(base+'.'+key,data[key],money=key.startswith(('totalAmount','totalVarMargin')) or key=='dailyYield',zero=True,field=key)
        for key in arrays:
            rows=data.get(key,[]);path=base+'.'+key
            if not isinstance(rows,list):self.add(path,'type',shape(rows));continue
            for row in rows:
                self.budget()
                if key in ('money','blocked'):self.decimal(path+'.item',row,money=True,field=key)
                else:self.position(row,path+'.item',portfolio=base=='portfolio' and key=='positions',valuation=key in ('positions','virtualPositions'))
        if base=='positions' and data.get('limitsLoadingInProgress',False) is not False:self.add('positions.limitsLoadingInProgress','incomplete',shape(data.get('limitsLoadingInProgress')))
        self.coverage[base+'_checked']=True
    def operation(self,row):
        self.budget();self.coverage['operation_rows_examined']+=1
        if not isinstance(row,dict):self.add(OP,'identity_operation_entry_type',shape(row));return
        self.profile.observe(row)
        if row.get('brokerAccountId',self.account)!=self.account:self.stop(OP+'.brokerAccountId','scope',shape(row.get('brokerAccountId')))
        known=self.api.OPERATION_TEXT|self.api.OPERATION_MONEY|self.api.OPERATION_COUNTS|{'yieldRelative','tradesInfo','childOperations'}
        if not row.keys()<=known:self.add(OP,'field','object')
        if 'id' not in row or row.get('id')=='':self.add(OP+'.id','quarantined_identity','missing' if 'id' not in row else 'string','warning')
        for key in self.api.OPERATION_MONEY_ORDER:
            self.decimal(OP+'.'+key,row.get(key),money=True,field=key,derived=key in ('price','yield'),location='operationPrice' if key=='price' else None)
        self.decimal(OP+'.yieldRelative',row.get('yieldRelative'))
        for key in sorted(self.api.OPERATION_COUNTS):
            if key in row:self.call(OP+'.'+key,lambda:self.api.validate_int(row[key],0),row[key])
        for key in sorted(self.api.OPERATION_TEXT):
            if key in row and not isinstance(row[key],str):self.add(OP+'.'+key,'type',shape(row[key]))
        if isinstance(row.get('state'),str) and row['state'] not in self.api.OPERATION_STATES:self.add(OP+'.state','type','string')
        if isinstance(row.get('type'),str) and not re.fullmatch('OPERATION_TYPE_[A-Z0-9_]+',row['type']):self.add(OP+'.type','type','string')
        try:
            at=datetime.fromisoformat(row['date'])
            if at.utcoffset() is None or not self.start<=at<=self.end:raise ValueError()
        except (KeyError,TypeError,ValueError):self.add(OP+'.date','timestamp',shape(row.get('date')))
        children=row.get('childOperations')
        if children is not None:
            if not isinstance(children,list):self.add(OP+'.childOperations','child_operations',shape(children))
            else:
                if len(children)>self.api.MAX_CHILDREN_PER_PARENT:self.stop(OP+'.childOperations','limit','array')
                for child in children:
                    self.budget()
                    if not isinstance(child,dict):self.add(CHILD,'child_operations',shape(child));continue
                    if not child.keys()<={'instrumentUid','payment'}:self.add(CHILD,'field','object')
                    if 'instrumentUid' not in child:self.add(CHILD+'.instrumentUid','identity_child_uid_missing','missing')
                    elif not isinstance(child['instrumentUid'],str):self.add(CHILD+'.instrumentUid','identity_child_uid_type',shape(child['instrumentUid']))
                    elif not child['instrumentUid'].strip():
                        if len(child['instrumentUid'])>256:self.stop(CHILD+'.instrumentUid','limit','string')
                        self.add(CHILD+'.instrumentUid','quarantined_identity','string','warning')
                    if not isinstance(child.get('payment'),dict):self.add(CHILD+'.payment','child_operations','missing' if 'payment' not in child else shape(child['payment']))
                    else:self.decimal(CHILD+'.payment',child['payment'],money=True,field='payment')
        info=row.get('tradesInfo')
        if info is not None:
            if not isinstance(info,dict):self.add(OP+'.tradesInfo','type',shape(info));return
            if not info.keys()<={'trades'}:self.add(OP+'.tradesInfo','type','object')
            trades=info.get('trades',[])
            if not isinstance(trades,list):self.add(OP+'.tradesInfo.trades','type',shape(trades));return
            for trade in trades:
                self.budget()
                if not isinstance(trade,dict):self.add(FILL,'field',shape(trade));continue
                if not trade.keys()<={'num','date','quantity','price','yield','yieldRelative'}:self.add(FILL,'field','object')
                for key in ('num','date'):
                    if key in trade and not isinstance(trade[key],str):self.add(FILL+'.'+key,'type',shape(trade[key]))
                if 'quantity' in trade:self.call(FILL+'.quantity',lambda:self.api.validate_int(trade['quantity'],0),trade['quantity'])
                for key in ('price','yield'):self.decimal(FILL+'.'+key,trade.get(key),money=True,derived=True,field=key,location='fillPrice' if key=='price' else None)
                self.decimal(FILL+'.yieldRelative',trade.get('yieldRelative'))
    def report(self,ready=False):
        c=dict(self.coverage)
        c['all_four_decoded']=c['accounts_decoded'] and c['portfolio_decoded'] and c['positions_decoded'] and c['operations_pages_decoded']>0
        c['all_received_examined']=bool(c['all_four_decoded'] and c['accounts_checked'] and c['portfolio_checked'] and c['positions_checked'] and c['operations_terminal'] and c['operations_pages_examined']==c['operations_pages_decoded'] and not c['stopped_early'] and not c['issues_truncated'])
        issues=[dict(path=p,reason=r,shape=s,severity=v,count=n) for (p,r,s,v),n in sorted(self.counts.items())]
        return dict(schema=2,metric_profile=self.profile.report(),request=dict(self.request),coverage=c,issues=issues,ready_for_snapshot=bool(ready and c['all_received_examined'] and not any(i['severity']=='block' for i in issues)),full_financial_acceptance=False)

def collect_snapshot(reader,account,start,end,api):
    c=Collector(reader,start,end,api);c.account=account;reader._diagnostic_collector=c
    staging=[]
    try:
        accounts=reader.accounts();c.coverage['accounts_checked']=True
        if account not in {a['id'] for a in accounts}:c.stop('accounts','scope')
        staging.append(('UsersService/GetAccounts',dict(accounts=list(accounts))))
        for method,base,body in (('OperationsService/GetPortfolio','portfolio',dict(accountId=account,currency='RUB')),('OperationsService/GetPositions','positions',dict(accountId=account))):
            reader.diagnostic_stage=base;data=reader._read(method,body)
            if data.get('accountId',account)!=account:c.stop(base,'scope')
            staging.append((method,data));c.balances(data,base)
        reader.diagnostic_stage='operations';query=dict(accountId=account,**{'from':start.astimezone(timezone.utc).isoformat(),'to':end.astimezone(timezone.utc).isoformat(),'limit':1000})
        cursors=set();page_contents=set();seen={};rows=children=0
        for _ in range(100):
            page=reader._read('OperationsService/GetOperationsByCursor',query);staging.append(('OperationsService/GetOperationsByCursor',page))
            envelope_ok=page.keys()<={'items','hasNext','nextCursor'}
            if not envelope_ok:c.add('operations.page','field','object')
            items=page.get('items',[]);has_next=page.get('hasNext',False)
            if not isinstance(items,list):c.stop('operations.page.items','type',shape(items))
            if type(has_next) is not bool:c.stop('operations.page.hasNext','type',shape(has_next))
            page_hash=sha256(repr(sorted(json.dumps(item,sort_keys=True,ensure_ascii=True,allow_nan=False) for item in items)).encode()).digest()
            if items and page_hash in page_contents:c.stop('operations.page','pagination')
            page_contents.add(page_hash)
            for item in items:
                rows+=1
                if rows>api.MAX_OPERATIONS_PER_SNAPSHOT:c.stop('operations.page','limit')
                c.operation(item)
                if isinstance(item,dict):
                    identity=item.get('id');known=type(identity) is str and bool(identity)
                    child=item.get('childOperations')
                    if (not known or identity not in seen) and isinstance(child,list):children+=len(child)
                    if children>api.MAX_CHILDREN_PER_SNAPSHOT:c.stop('operations.page','limit')
                    if known:
                        digest=sha256(api.operation_signature(item).encode()).digest()
                        if identity in seen and digest!=seen[identity]:c.add(OP+'.id','conflict','string')
                        seen[identity]=digest
            c.coverage['operations_pages_examined']+=1
            if not envelope_ok:raise ScanStop()
            if not has_next:c.coverage['operations_terminal']=True;break
            if not items:c.stop('operations.page.items','pagination','array')
            cursor=page.get('nextCursor')
            if not isinstance(cursor,str) or not cursor or cursor in cursors:c.stop('operations.page.nextCursor','pagination',shape(cursor))
            cursors.add(cursor);query['cursor']=cursor
        else:c.stop('operations.page','pagination')
    except api.BrokerReadError as error:
        code=api.safe_diagnostic(reader.diagnostic_stage,error).split(':')[1]
        c.add('staging',code);c.coverage['stopped_early']=True
    except ScanStop:c.coverage['stopped_early']=True
    except Exception:
        c.add('staging','unknown');c.coverage['stopped_early']=True
    finally:reader._diagnostic_collector=None
    report=c.report()
    if report['coverage']['all_received_examined'] and not any(i['severity']=='block' for i in report['issues']):
        # Replay the unchanged strict v16 path from bounded in-memory replies.
        replay=api.TInvestReader('synthetic-ram-replay',single_account=True,opener=object())
        replies=iter(staging)
        def read(method,body):
            expected,data=next(replies)
            if method!=expected:raise api.BrokerResponseError('RAM replay order mismatch',code='conflict')
            c.budget();return data
        replay._read=read
        try:
            result=replay._snapshot(account,start,end)
            report=c.report(ready=True);result['diagnostic_report']=report
            return result
        except api.BrokerReadError as error:c.add('staging',error.diagnostic_reason);c.coverage['stopped_early']=True
        except ScanStop:c.coverage['stopped_early']=True
        except Exception:
            c.add('staging','replay_failed');c.coverage['stopped_early']=True
    return dict(diagnostic_only=True,diagnostic_report=c.report())

def safe_report(value,period=None):
    from . import tinvest_readonly as api
    if not isinstance(value,dict) or type(value.get('schema')) is not int or value['schema'] not in (1,2):return False
    expected={'schema','request','coverage','issues','ready_for_snapshot','full_financial_acceptance'}
    if value['schema']==2:
        from .tinvest_semantic_profile import safe_profile
        expected.add('metric_profile')
        if not safe_profile(value.get('metric_profile')):return False
    if set(value)!=expected:return False
    if type(value['ready_for_snapshot']) is not bool or value['full_financial_acceptance'] is not False:return False
    request=value['request']
    if not isinstance(request,dict) or set(request)!={'nonce','from','to'} or type(request['nonce']) is not str or not re.fullmatch('[0-9a-f]{32}',request['nonce']):return False
    try:
        if any(type(request[k]) is not str or len(request[k])>64 for k in ('from','to')):return False
        start,end=(datetime.fromisoformat(request[k]) for k in ('from','to'))
        if start.utcoffset() is None or end.utcoffset() is None or end<=start:return False
        if period is not None and (start,end)!=tuple(period):return False
    except (ValueError,TypeError):return False
    c=value['coverage']
    if not isinstance(c,dict) or set(c)!=set(COVERAGE_FLAGS+COVERAGE_COUNTS):return False
    if any(type(c[k]) is not bool for k in COVERAGE_FLAGS):return False
    if any(type(c[k]) is not int or not 0<=c[k]<=10000 for k in COVERAGE_COUNTS):return False
    expected_four=c['accounts_decoded'] and c['portfolio_decoded'] and c['positions_decoded'] and c['operations_pages_decoded']>0
    expected_examined=bool(expected_four and c['accounts_checked'] and c['portfolio_checked'] and c['positions_checked'] and c['operations_terminal'] and c['operations_pages_examined']==c['operations_pages_decoded'] and not c['stopped_early'] and not c['issues_truncated'])
    if c['all_four_decoded']!=expected_four or c['all_received_examined']!=expected_examined:return False
    if c['operations_pages_decoded']>100 or c['operations_pages_examined']>c['operations_pages_decoded']:return False
    if c['operations_terminal'] and not c['operations_pages_decoded']:return False
    if any(c[k+'_checked'] and not c[k+'_decoded'] for k in ('accounts','portfolio','positions')):return False
    issues=value['issues']
    if not isinstance(issues,list) or len(issues)>256:return False
    allowed=paths(api)
    for issue in issues:
        if not isinstance(issue,dict) or set(issue)!={'path','reason','shape','severity','count'}:return False
        if type(issue['path']) is not str or issue['path'] not in allowed or type(issue['reason']) is not str or issue['reason'] not in api.DIAGNOSTIC_REASONS|EXTRA_REASONS:return False
        if type(issue['shape']) is not str or issue['shape'] not in SHAPES or issue['severity'] not in ('block','warning') or type(issue['count']) is not int or not 1<=issue['count']<=1000000:return False
    if value['ready_for_snapshot'] and (not expected_examined or any(i['severity']=='block' for i in issues)):return False
    return True

def format_report(report):
    if not safe_report(report):return 'Диагностический отчёт отклонён: неизвестный формат.'
    c=report['coverage'];r=report['request']
    lines=['Диагностика запроса '+r['nonce'][:8]+': '+r['from']+' — '+r['to'],
           'Декодированы все четыре ответа: '+('да' if c['all_four_decoded'] else 'нет'),
           f'Страниц операций получено/проверено: {c["operations_pages_decoded"]}/{c["operations_pages_examined"]}',
           'Конец пагинации подтверждён: '+('да' if c['operations_terminal'] else 'нет'),
           'Обзор полученных данных завершён: '+('да' if c['all_received_examined'] else 'НЕТ — нельзя считать весь ответ проверенным'),
           'Приём снимка разрешён схемой: '+('да' if report['ready_for_snapshot'] else 'НЕТ'),
           'Полная финансовая сверка НЕ подтверждена.']
    lines.extend(f'{i["severity"]} · {i["path"]} · {i["reason"]} · {i["shape"]}: {i["count"]}' for i in report['issues'])
    if report['schema']==2:
        profile=report['metric_profile'];lines.append('Агрегаты неизвестных полей (без сумм и идентификаторов):'+(' НЕПОЛНЫЕ' if profile['truncated'] else ''))
        lines.extend(' · '.join(str(v) for v in entry.values()) for entry in profile['entries'])
    return '\n'.join(lines)
