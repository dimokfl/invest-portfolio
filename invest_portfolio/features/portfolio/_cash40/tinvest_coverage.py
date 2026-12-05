"""Derived source coverage from checked DPAPI receipts, never a stored success flag."""
from datetime import datetime
from .tinvest_diagnostics import safe_report

class InvalidCoverage(ValueError):pass
def check(value,code):
    if not value:raise InvalidCoverage(code)

def derive(store,account,*,run=None,owned_rows=0):
    from .tinvest_sync import stamp
    result=dict(schema=1,complete=False,reason='no_checkpoint',windows=0,pages=0,received_rows=0,owned_rows=0,origin=None,target=None,receipts_valid=False)
    try:
        tag=store._tag(account);published=run is None
        head=store.db.execute('SELECT generation,run,origin,target FROM heads WHERE tag=?',(tag,)).fetchone()
        if published:
            if head is None:return result
            run=head[1]
        row=store._run(run)
        check(row[1]==tag,'scope');check(row[5]==('published' if published else 'staging'),'run_state')
        result.update(origin=row[2],target=row[3]);origin,target=stamp(row[2]),stamp(row[3])
        if published:check(head==(row[4]+1,run,row[2],row[3]),'head_scope')
        jobs=store.db.execute('''SELECT j.start,j.end,j.last,j.revision,j.receipt,r.tag,r.start,r.end,r.last,r.payload
            FROM jobs j LEFT JOIN revisions r ON r.id=j.revision WHERE j.run=? ORDER BY j.start''',(run,)).fetchall()
        check(0<len(jobs)<=4096,'no_windows')
        if published:
            active=store.db.execute('SELECT start,revision FROM active WHERE tag=? ORDER BY start',(tag,)).fetchall()
            check(active==[(j[0],j[3]) for j in jobs],'published_projection_mismatch')
        expected=origin
        for index,(start,end,last,revision,receipt,rtag,rs,re,rl,payload) in enumerate(jobs):
            check(type(start) is str and stamp(start)==start and stamp(end)==end and expected==start and start<end,'window_gap')
            check(last==int(index==len(jobs)-1) and (rtag,rs,re,rl)==(tag,start,end,last),'revision_scope')
            check(receipt is not None and revision is not None and payload is not None,'receipt_missing')
            saved=store._unseal(receipt,'receipt:'+tag+':'+run)
            check(isinstance(saved,dict) and set(saved)=={'report','fetched_at'},'receipt_shape')
            stamp(saved['fetched_at']);report=saved['report']
            period=(datetime.fromisoformat(start),datetime.fromisoformat(end))
            if report.get('schema')==3:
                from .tinvest_history import safe_history_report
                check(safe_history_report(report,period=period,account=account,run=run,origin=origin) and report['ready_for_history'],'receipt_invalid')
            else:check(safe_report(report,period=period) and report['ready_for_snapshot'],'receipt_invalid')
            check(stamp(report['request']['from'])==start and stamp(report['request']['to'])==end,'wire_scope')
            c=report['coverage'];check(c['operations_terminal'] and c['all_received_examined'],'receipt_incomplete')
            data=store._unseal(payload,'revision:'+tag+':'+revision);records=data['records']
            check(len(records)==c['operation_rows_examined'],'row_count')
            for r in records:
                at=stamp(r['operation']['date']);check(start<=at<=end,'source_time_scope')
                check(type(r['owned']) is bool and r['owned']==bool(at<end or last),'ownership')
                if r['owned']:result['owned_rows']+=1
            result['windows']+=1;result['pages']+=c['operations_pages_examined'];result['received_rows']+=len(records)
            expected=end
        check(expected==target,'window_gap');check(result['owned_rows']==owned_rows,'owned_count')
        result.update(complete=True,reason='complete',receipts_valid=True)
    except Exception as error:
        allowed={'scope','run_state','head_scope','no_windows','published_projection_mismatch','window_gap','revision_scope','receipt_missing','receipt_shape','receipt_invalid','wire_scope','receipt_incomplete','row_count','source_time_scope','ownership','owned_count'}
        result['reason']=str(error) if isinstance(error,InvalidCoverage) and str(error) in allowed else 'proof_invalid'
    return result

def coverage_complete(proof):
    """Validate the finite output of the trusted Store reader; no network completeness inference."""
    from .tinvest_sync import stamp
    expected={'schema','complete','reason','windows','pages','received_rows','owned_rows','origin','target','receipts_valid'}
    if not isinstance(proof,dict) or set(proof)!=expected or type(proof['schema']) is not int or proof['schema']!=1:return False
    if proof['complete'] is not True or proof['receipts_valid'] is not True or proof['reason']!='complete':return False
    if any(type(proof[k]) is not int or proof[k]<0 for k in ('windows','pages','received_rows','owned_rows')):return False
    if not 1<=proof['windows']<=4096 or not proof['windows']<=proof['pages']<=proof['windows']*100 or proof['owned_rows']>proof['received_rows']:return False
    try:return stamp(proof['origin'])<stamp(proof['target'])
    except Exception:return False
