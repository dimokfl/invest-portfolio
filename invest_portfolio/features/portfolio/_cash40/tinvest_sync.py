"""Isolated source revisions, not the application's financial ledger.

Only completely checked source windows can publish. Bank IDs are never DB keys.
Real payloads are DPAPI sealed before reaching SQLite (including journals).
"""
from pathlib import Path
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import digest as hmac_digest
from collections import Counter
from uuid import uuid4
import json,os,re,sqlite3,stat
from .tinvest_sealed import protect,unprotect

class SyncError(ValueError):pass
def require(condition,code):
    if not condition:raise SyncError(code)
def encode(value):return json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False,separators=(',',':')).encode('ascii')
def stamp(value):
    if isinstance(value,datetime):value=value.isoformat()
    require(type(value) is str and len(value)<=64,'timestamp')
    m=re.fullmatch(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})',value)
    require(m is not None,'timestamp')
    try:base=datetime.fromisoformat(m[1]+m[3]).astimezone(timezone.utc)
    except ValueError:raise SyncError('timestamp') from None
    require(2000<=base.year<=2100,'timestamp')
    return base.strftime('%Y-%m-%dT%H:%M:%S')+'.'+(m[2] or '').ljust(9,'0')+'Z'
class WireTime(datetime):
    """UTC datetime compatibility plus exact RFC3339 query/report serialization.

    Source row ownership is still checked with stamp(), never datetime precision.
    Instances stay inside the worker and do not cross IPC or reach SQLite.
    """
    def isoformat(self,sep='T',timespec='auto'):return self.source_text
    def astimezone(self,tz=None):
        require(tz==timezone.utc,'wire_timezone');return self
def wire_time(value):
    text=stamp(value);d=datetime.fromisoformat(text)
    result=datetime.__new__(WireTime,d.year,d.month,d.day,d.hour,d.minute,d.second,d.microsecond,tzinfo=timezone.utc)
    result.source_text=text;return result
def plan_windows(opened,cutoff,*,recent_boundary=None):
    start,end=stamp(opened),stamp(cutoff);require(start<end,'interval');result=[]
    while start<end:
        d=datetime.fromisoformat(start);year=d.year+(d.month==12);month=1 if d.month==12 else d.month+1
        boundary=stamp(datetime(year,month,1,tzinfo=timezone.utc));stop=min(end,boundary)
        if recent_boundary and start < recent_boundary < stop:
            stop = recent_boundary
        result.append((start,stop,stop==end));start=stop
    require(len(result)<=1212,'history_limit')
    return tuple(reversed(result))

def checked_directory(root):
    root=Path(root)
    require(root.is_absolute() and not str(root).startswith(('\\\\','//')),'profile_path')
    for part in [root,*root.parents]:
        if part.exists():
            s=part.lstat()
            require(not part.is_symlink() and not getattr(s,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT,'profile_reparse')
    # Exact component check prevents opening an app database or unmarked folder.
    require(root.name not in ('invest_portfolio','runtime','.git'),'profile_path')
    return root

class Store:
    def __init__(self,root,*,environment,read_only=False):
        require(environment in ('synthetic','real'),'environment')
        require(type(read_only) is bool,'readonly');self.read_only=read_only
        self.root=checked_directory(root);self.environment=environment;self.db=None
        new=not self.root.exists()
        require(not read_only or not new,'profile_missing')
        if new:self.root.mkdir(parents=True)
        existing=list(self.root.iterdir());path=self.root/'source-sync.sqlite'
        require(not read_only or bool(existing),'profile_missing')
        require(not existing or path.is_file(),'unmarked_profile')
        for p in existing:
            require(p.name in ('source-sync.sqlite','source-sync.sqlite-journal') and not p.is_symlink() and p.stat().st_nlink==1 and not getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT,'profile_file')
        if existing:
            # Refusal must not change a foreign DB, its journal mode or schema.
            try:
                probe=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,isolation_level=None)
                try:
                    probe.execute('PRAGMA trusted_schema=OFF');probe.execute('PRAGMA query_only=ON')
                    require(probe.execute('PRAGMA application_id').fetchone()[0]==0x49465331,'profile_schema')
                    objects=probe.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                    require(set(objects)=={('table',t) for t in ('config','accounts','runs','revisions','jobs','active','heads','staged_holdings')},'profile_schema')
                    cfg=probe.execute('SELECT version,environment FROM config').fetchall()
                    require(cfg==[(1,environment)],'profile_environment')
                finally:probe.close()
            except sqlite3.Error:raise SyncError('profile_schema') from None
        self.db=sqlite3.connect(path.as_uri()+'?mode=ro' if read_only else str(path),uri=read_only,timeout=2,isolation_level=None)
        self.db.execute('PRAGMA trusted_schema=OFF')
        if read_only:self.db.execute('PRAGMA query_only=ON')
        else:
            self.db.execute('PRAGMA foreign_keys=ON');self.db.execute('PRAGMA journal_mode=DELETE');self.db.execute('PRAGMA synchronous=FULL')
        try:
            if not existing:
                key=os.urandom(32);sealed=protect(key,b'InvestFolio.sync.v1.key') if environment=='real' else key
                self.db.executescript('''BEGIN IMMEDIATE;
                PRAGMA application_id=1229345585;
                CREATE TABLE config(version INTEGER NOT NULL,environment TEXT NOT NULL,key BLOB NOT NULL);
                CREATE TABLE accounts(tag TEXT PRIMARY KEY,payload BLOB NOT NULL);
                CREATE TABLE runs(id TEXT PRIMARY KEY,tag TEXT NOT NULL,origin TEXT NOT NULL,target TEXT NOT NULL,base INTEGER NOT NULL,status TEXT NOT NULL,created TEXT NOT NULL);
                CREATE TABLE revisions(id TEXT PRIMARY KEY,tag TEXT NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,last INTEGER NOT NULL,digest BLOB NOT NULL,payload BLOB NOT NULL);
                CREATE TABLE jobs(run TEXT NOT NULL REFERENCES runs(id),ordinal INTEGER NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,last INTEGER NOT NULL,revision TEXT REFERENCES revisions(id),receipt BLOB,PRIMARY KEY(run,ordinal));
                CREATE TABLE active(tag TEXT NOT NULL,start TEXT NOT NULL,revision TEXT NOT NULL REFERENCES revisions(id),PRIMARY KEY(tag,start));
                CREATE TABLE heads(tag TEXT PRIMARY KEY,generation INTEGER NOT NULL,run TEXT NOT NULL REFERENCES runs(id),origin TEXT NOT NULL,target TEXT NOT NULL,holdings BLOB NOT NULL);
                CREATE TABLE staged_holdings(run TEXT PRIMARY KEY REFERENCES runs(id),payload BLOB NOT NULL);
                ''')
                self.db.execute('INSERT INTO config VALUES(1,?,?)',(environment,sealed))
                self.db.execute('COMMIT')
            config=self.db.execute('SELECT version,environment,key FROM config').fetchall()
            require(len(config)==1 and config[0][:2]==(1,environment),'profile_schema')
            self.key=unprotect(config[0][2],b'InvestFolio.sync.v1.key') if environment=='real' else config[0][2]
            require(len(self.key)==32,'profile_key')
        except Exception:
            self.close();raise
    def close(self):
        if self.db is not None:self.db.close();self.db=None
        self.key=None
    def _check(self):
        checked_directory(self.root)
        for name in ('source-sync.sqlite','source-sync.sqlite-journal'):
            p=self.root/name
            if p.exists():require(not p.is_symlink() and p.stat().st_nlink==1 and not getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT,'profile_file')
    def _tag(self,account):
        require(type(account) is str and 0<len(account)<=256,'account')
        return hmac_digest(self.key,account.encode(),'sha256').hex()
    def _seal(self,value,context):
        b=encode(value);return protect(b,context.encode()) if self.environment=='real' else b
    def _unseal(self,value,context):
        b=unprotect(value,context.encode()) if self.environment=='real' else value
        try:return json.loads(b)
        except (ValueError,TypeError):raise SyncError('stored_payload') from None
    def _tx(self,action):
        require(not self.read_only,'readonly')
        self._check();self.db.execute('BEGIN IMMEDIATE')
        try:
            result=action();self.db.execute('COMMIT');return result
        except BaseException:
            self.db.execute('ROLLBACK');raise
    def checkpoint(self,account):
        row=self.db.execute('SELECT generation,run,origin,target FROM heads WHERE tag=?',(self._tag(account),)).fetchone()
        return None if row is None else dict(generation=row[0],run=row[1],origin=row[2],target=row[3],api_history_only=True,full_financial_acceptance=False)

    def portfolio_observations(self, account):
        """Read only valuations from already-published, encrypted holdings."""
        from ..bank_view import bank_money

        tag = self._tag(account)
        rows = self.db.execute("""
            SELECT h.payload FROM runs r JOIN staged_holdings h ON r.id = h.run
            WHERE r.tag = ? AND r.status = 'published' ORDER BY r.target
        """, (tag,))
        observations = []
        for (payload,) in rows:
            try:
                holdings = self._unseal(payload, 'holdings:' + tag)
                raw = holdings['portfolio'].get('totalAmountPortfolio')
                currency, value = bank_money(raw)
                at = (holdings.get('finalization') or {}).get('portfolio_at') or holdings.get('fetched_at')
                if currency == 'RUB' and value is not None:
                    observations.append((stamp(at), str(value)))
            except (KeyError, TypeError, ValueError, OSError):
                continue
        return observations
    def bound_account(self):
        rows=self.db.execute('SELECT tag,payload FROM accounts').fetchall();require(len(rows)<=1,'account_scope')
        if not rows:return None
        tag,payload=rows[0];value=self._unseal(payload,'account:'+tag)
        require(isinstance(value,dict) and set(value)=={'id','origin'} and self._tag(value['id'])==tag,'account_scope')
        stamp(value['origin']);return value
    def resume(self,account):
        tag=self._tag(account);h=self.checkpoint(account)
        row=self.db.execute("SELECT id FROM runs WHERE tag=? AND base=? AND status='staging' ORDER BY created DESC,id DESC LIMIT 1",(tag,h['generation'] if h else 0)).fetchone()
        return row[0] if row else None
    def begin(self,account,opened,cutoff,*,fresh=False,incremental=False):
        tag=self._tag(account);origin,target=stamp(opened),stamp(cutoff)
        require(origin < target,'interval')
        def action():
            tags={r[0] for r in self.db.execute('SELECT DISTINCT tag FROM runs')};require(not tags or tags=={tag},'account_scope')
            head=self.checkpoint(account);require(not head or head['origin']==origin and head['target']<=target,'history_scope')
            run=self.resume(account)
            if run and not fresh:
                row=self._run(run);require(row[2]==origin and row[3]==target,'resume_cutoff');return run
            run=uuid4().hex;self.db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?)',(run,tag,origin,target,head['generation'] if head else 0,'staging',datetime.now(timezone.utc).isoformat()))
            self.db.execute('INSERT OR REPLACE INTO accounts VALUES(?,?)',(tag,self._seal(dict(id=account,origin=origin),'account:'+tag)))
            prefix = []
            start = origin
            recent_boundary = None
            if incremental:
                overlap_day = datetime.fromisoformat(target) - timedelta(days=2)
                recent_boundary = stamp((overlap_day - timedelta(days=overlap_day.weekday())).replace(
                    hour=0, minute=0, second=0, microsecond=0))
                if head:
                    overlap = stamp(datetime.fromisoformat(head['target']) - timedelta(days=2))
                    prefix = self._reuse_history_prefix(account, head['run'], run, origin, overlap)
                    if prefix:
                        start = prefix[-1][1]
            windows = plan_windows(start,target,recent_boundary=recent_boundary)
            require(len(windows) + len(prefix) <= 4096, 'history_limit')
            self.db.executemany('INSERT INTO jobs VALUES(?,?,?,?,?,?,?)',
                                ((run,i,*w,None,None) for i,w in enumerate(windows)))
            self.db.executemany('INSERT INTO jobs VALUES(?,?,?,?,?,?,?)',
                                ((run,i,*job) for i,job in enumerate(prefix,len(windows))))
            return run
        return self._tx(action)

    def _reuse_history_prefix(self, account, previous, run, origin, through):
        """Reuse checked payloads and attest their receipt for the new publication."""
        from .tinvest_history import safe_history_report
        tag = self._tag(account)
        jobs = self.db.execute(
            'SELECT j.start,j.end,j.last,j.revision,j.receipt FROM jobs j '
            'JOIN active a ON a.tag=? AND a.start=j.start AND a.revision=j.revision '
            'WHERE j.run=? AND j.end<=? AND j.last=0 ORDER BY j.start',
            (tag, previous, through),
        )
        prefix = []
        expected = origin
        for start,end,last,revision,sealed in jobs:
            if start != expected:
                break
            saved = self._unseal(sealed,'receipt:'+tag+':'+previous)
            report = saved['report']
            if report.get('schema') == 3:
                period = tuple(datetime.fromisoformat(value) for value in (start,end))
                require(safe_history_report(report,period=period,account=account,run=previous,origin=origin)
                        and report['ready_for_history'], 'receipt_invalid')
                report['scope']['run'] = run
            prefix.append((start,end,last,revision,self._seal(saved,'receipt:'+tag+':'+run)))
            expected = end
        return prefix
    def _run(self,run):
        row=self.db.execute('SELECT id,tag,origin,target,base,status FROM runs WHERE id=?',(run,)).fetchone();require(row is not None,'run');return row
    def pending(self,run):
        require(self._run(run)[5]=='staging','run_state')
        return [tuple(r) for r in self.db.execute('SELECT start,end,last FROM jobs WHERE run=? AND revision IS NULL ORDER BY ordinal',(run,))]
    def split_pending(self,run,window):
        start,end,last=window
        a,b=map(datetime.fromisoformat,(start,end))
        require((b-a).total_seconds()>=2,'minimum_window')
        middle=stamp(a+(b-a)/2);require(start<middle<end,'minimum_window')
        def action():
            require(self._run(run)[5]=='staging','run_state')
            jobs=self.db.execute('SELECT start,end,last,revision,receipt FROM jobs WHERE run=? ORDER BY ordinal',(run,)).fetchall()
            require(len(jobs)<4096,'history_limit');found=False;replaced=[]
            for job in jobs:
                if tuple(job[:3])==tuple(window):
                    require(job[3] is None,'already_staged');found=True
                    replaced.extend(((middle,end,last,None,None),(start,middle,0,None,None)))
                else:replaced.append(job)
            require(found,'window_scope');self.db.execute('DELETE FROM jobs WHERE run=?',(run,))
            self.db.executemany('INSERT INTO jobs VALUES(?,?,?,?,?,?,?)',((run,i,*job) for i,job in enumerate(replaced)))
        return self._tx(action)
    def stage_history(self,run,window,snapshot,*,epoch):
        return self.stage(run,window,snapshot,_history_epoch=epoch)
    def stage(self,run,window,snapshot,*,_history_epoch=None):
        from .tinvest_diagnostics import safe_report
        from .tinvest_readonly import validate_balances
        row=self._run(run);tag=row[1];start,end,last=window
        history=_history_epoch is not None
        require(row[5]=='staging','run_state')
        allowed={'account_id','portfolio','positions','operations','identity_quarantine','source_occurrences','fetched_at','received_operation_rows','partial_snapshot','full_financial_acceptance','diagnostic_report','request_started_at','operations_cutoff','atomic_snapshot','pagination_complete','metric_profile'}
        require(isinstance(snapshot,dict) and snapshot.keys()<=allowed,'snapshot_shape')
        require(self._tag(snapshot.get('account_id'))==tag,'account_scope')
        report=snapshot.get('diagnostic_report');period=tuple(datetime.fromisoformat(x) for x in (start,end))
        if history:
            from .tinvest_history import safe_history_report
            require(safe_history_report(report,period=period,account=snapshot.get('account_id'),run=run,epoch=_history_epoch,origin=row[2]) and report['ready_for_history'],'incomplete')
            require('portfolio' not in snapshot and 'positions' not in snapshot,'history_shape')
        else:require(safe_report(report,period=period) and report['ready_for_snapshot'],'incomplete')
        require(stamp(report['request']['from'])==start and stamp(report['request']['to'])==end,'wire_scope')
        require(snapshot.get('full_financial_acceptance') is False,'financial_flag')
        occurrences=snapshot.get('source_occurrences');require(type(occurrences) in (list,tuple) and len(occurrences)==report['coverage']['operation_rows_examined']<=10000,'occurrences')
        if not history:validate_balances(snapshot['portfolio'],snapshot['positions'],allow_valuation_markers=True)
        records=[];coordinates=set()
        from .tinvest_semantic_profile import safe_profile
        for occurrence in occurrences:
            require(isinstance(occurrence,dict) and set(occurrence)=={'page','row','operation','metric_profile'} and safe_profile(occurrence['metric_profile']),'occurrence_shape')
            p,n=occurrence['page'],occurrence['row'];require(type(p) is int and 1<=p<=100 and type(n) is int and 1<=n<=10000 and (p,n) not in coordinates,'coordinates');coordinates.add((p,n))
            operation=checked_record(occurrence['operation'],snapshot['account_id']);at=stamp(operation['date']);require(start<=at<=end,'timestamp_scope')
            records.append(dict(page=p,row=n,operation=operation,owned=bool(at<end or last),metric_profile=occurrence['metric_profile']))
        fetched=stamp(snapshot['fetched_at'])
        holdings={k:snapshot[k] for k in ('portfolio','positions')} if not history else dict(portfolio={},positions={})
        holdings['fetched_at']=fetched
        # Drop account echoes before sealing; profile tag is local keyed HMAC.
        holdings={**holdings,'portfolio':{k:v for k,v in holdings['portfolio'].items() if k!='accountId'},'positions':{k:v for k,v in holdings['positions'].items() if k!='accountId'}}
        payload=dict(records=records);signature=encode(sorted(encode(dict(operation=r['operation'],metric_profile=r['metric_profile'])).decode() for r in records))
        digest=hmac_digest(self.key,signature,'sha256')
        def action():
            require(self._run(run)[5]=='staging','run_state')
            job=self.db.execute('SELECT ordinal FROM jobs WHERE run=? AND start=? AND end=? AND last=?',(run,start,end,int(last))).fetchone();require(job is not None,'window_scope')
            previous=self.db.execute('SELECT id FROM revisions WHERE tag=? AND start=? AND end=? AND last=? AND digest=?',(tag,start,end,int(last),digest)).fetchone()
            revision=previous[0] if previous else uuid4().hex
            if not previous:self.db.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?,?)',(revision,tag,start,end,int(last),digest,self._seal(payload,'revision:'+tag+':'+revision)))
            self.db.execute('UPDATE jobs SET revision=?,receipt=? WHERE run=? AND ordinal=?',(revision,self._seal(dict(report=report,fetched_at=fetched),'receipt:'+tag+':'+run),run,job[0]))
            if history:self.db.execute('DELETE FROM staged_holdings WHERE run=?',(run,))
            if not history:
                old=self.db.execute('SELECT payload FROM staged_holdings WHERE run=?',(run,)).fetchone()
                if not old or self._unseal(old[0],'holdings:'+tag)['fetched_at']<=fetched:
                    self.db.execute('INSERT OR REPLACE INTO staged_holdings VALUES(?,?)',(run,self._seal(holdings,'holdings:'+tag)))
        return self._tx(action)
    def stage_finalization(self,run,bundle,*,epoch,evening_closes=None,future_quotes=None,payout_schedules=None,
                           derivative_specs=None):
        row=self._run(run);tag=row[1]
        require(row[5]=='staging' and not self.pending(run),'incomplete')
        require(safe_finalization(bundle,run=run,origin=row[2],target=row[3],epoch=epoch),'finalization')
        require(self._tag(bundle['account_id'])==tag,'account_scope')
        holdings={k:{a:b for a,b in bundle[k].items() if a!='accountId'} for k in ('portfolio','positions')}
        if bundle['schema']==4:holdings['withdrawal_limits']=bundle['withdrawal_limits']
        if evening_closes:
            holdings['evening_closes'] = evening_closes
        if future_quotes:
            holdings['future_quotes'] = future_quotes
        if payout_schedules:
            holdings['payout_schedules'] = payout_schedules
        if derivative_specs:
            holdings['derivative_specs'] = derivative_specs
        holdings.update(fetched_at=stamp(bundle['completed_at']),finalization={k:v for k,v in bundle.items() if k not in ('portfolio','positions','account_id','withdrawal_limits')})
        def action():
            require(self._run(run)[5]=='staging' and not self.pending(run),'incomplete')
            self.db.execute('INSERT OR REPLACE INTO staged_holdings VALUES(?,?)',(run,self._seal(holdings,'holdings:'+tag)))
        return self._tx(action)
    def projection(self,account,*,run=None):
        tag=self._tag(account)
        if run:
            row=self._run(run);require(row[1]==tag and not self.pending(run),'incomplete')
            query='SELECT r.id,r.payload FROM jobs j JOIN revisions r ON r.id=j.revision WHERE j.run=? ORDER BY j.start';args=(run,)
            h=self.db.execute('SELECT payload FROM staged_holdings WHERE run=?',(run,)).fetchone()
        else:
            query='SELECT r.id,r.payload FROM active a JOIN revisions r ON r.id=a.revision WHERE a.tag=? ORDER BY a.start';args=(tag,)
            h=self.db.execute('SELECT holdings FROM heads WHERE tag=?',(tag,)).fetchone()
        records=[]
        from .tinvest_semantic_profile import Profile,KEYS
        profile=Profile()
        for revision,payload in self.db.execute(query,args):
            data=self._unseal(payload,'revision:'+tag+':'+revision)
            for r in data['records']:
                if not r['owned']:continue
                records.append(dict(page=r['page'],row=r['row'],operation=r['operation']))
                for e in r['metric_profile']['entries']:
                    key=tuple(e[k] for k in KEYS)
                    if key not in profile.counts and len(profile.counts)>=512:profile.truncated=True;continue
                    total=profile.counts[key]+e['count'];profile.counts[key]=min(total,10000)
                    if total>10000:profile.truncated=True
                profile.truncated|=r['metric_profile']['truncated']
        holdings=self._unseal(h[0],'holdings:'+tag) if h else dict(portfolio={},positions={},fetched_at=None)
        operations=[];quarantine=[];seen=Counter(r['operation'].get('id') for r in records)
        from .tinvest_identity import anonymous_occurrence
        for r in records:
            op=r['operation']
            if not op.get('id') or seen[op['id']]>1:
                # A repeated source ID is an identity ambiguity, never extra confirmed cash.
                q=anonymous_occurrence(op,op,r['page'],r['row'])
                if op.get('id'):q['reason']='duplicate_source_id'
                quarantine.append(q)
            else:operations.append(op)
        from .tinvest_coverage import derive
        proof=derive(self,account,run=run,owned_rows=len(records))
        from .tinvest_withdrawal import withdrawal_projection
        final=holdings.get('finalization') or {}
        if 'withdrawal_limits' in holdings or final.get('schema')==4:
            cash_run=run or self.checkpoint(account)['run'];cash_row=self._run(cash_run)
            require(final.get('schema')==4 and 'withdrawal_limits' in holdings,'cash_proof')
            bundle=dict(final,account_id=account,portfolio=holdings['portfolio'],positions=holdings['positions'],withdrawal_limits=holdings['withdrawal_limits'])
            require(safe_finalization(bundle,run=cash_run,origin=cash_row[2],target=cash_row[3]),'cash_proof')
        cash=withdrawal_projection(holdings.get('withdrawal_limits'),observed_at=(holdings.get('finalization') or {}).get('withdrawal_at'))
        return dict(account_id=account,**holdings,cash_availability=cash,operations=operations,identity_quarantine=quarantine,source_occurrences=records,metric_profile=profile.report(),history_coverage=proof,pagination_complete=proof['complete'],received_operation_rows=len(records),partial_snapshot=True,full_financial_acceptance=False)
    def publish(self,run,*,before_commit=None,preserve_executed=False):
        row=self._run(run);tag=row[1]
        def action():
            row=self._run(run);require(row[5]=='staging' and not self.pending(run),'incomplete')
            old=self.db.execute('SELECT generation,target FROM heads WHERE tag=?',(tag,)).fetchone()
            require((old[0] if old else 0)==row[4] and (not old or old[1]<=row[3]),'stale_commit')
            if old and preserve_executed:
                self._require_previous_executed(tag, run)
            h=self.db.execute('SELECT payload FROM staged_holdings WHERE run=?',(run,)).fetchone();require(h is not None,'holdings')
            schemas=[self._unseal(receipt,'receipt:'+tag+':'+run)['report']['schema'] for (receipt,) in self.db.execute('SELECT receipt FROM jobs WHERE run=?',(run,))]
            holdings=self._unseal(h[0],'holdings:'+tag)
            if 3 in schemas or (holdings.get('finalization') or {}).get('schema')==4 or 'withdrawal_limits' in holdings:
                proof=holdings.get('finalization',{})
                account=self.bound_account()['id']
                bundle=dict(proof,account_id=account,portfolio=holdings['portfolio'],positions=holdings['positions'])
                if proof.get('schema')==4:bundle['withdrawal_limits']=holdings.get('withdrawal_limits')
                require(safe_finalization(bundle,run=run,origin=row[2],target=row[3]),'finalization')
                from .tinvest_coverage import derive
                # Revalidate all receipts/source ownership before changing the head.
                count=0
                for revision,payload in self.db.execute('SELECT r.id,r.payload FROM jobs j JOIN revisions r ON r.id=j.revision WHERE j.run=?',(run,)):
                    count+=sum(r['owned'] for r in self._unseal(payload,'revision:'+tag+':'+revision)['records'])
                require(derive(self,account,run=run,owned_rows=count)['complete'],'history_proof')
            self.db.execute('DELETE FROM active WHERE tag=?',(tag,))
            self.db.execute('INSERT INTO active SELECT ?,start,revision FROM jobs WHERE run=?',(tag,run))
            self.db.execute('INSERT OR REPLACE INTO heads VALUES(?,?,?,?,?,?)',(tag,row[4]+1,run,row[2],row[3],h[0]))
            self.db.execute("UPDATE runs SET status='published' WHERE id=?",(run,))
            if before_commit:before_commit()
        return self._tx(action)

    def _require_previous_executed(self, tag, run):
        """Reject a replacement with unaccounted-for disappearances or duplicates."""
        old = {r[0] for r in self.db.execute('SELECT revision FROM active WHERE tag=?', (tag,))}
        new = {r[0] for r in self.db.execute('SELECT revision FROM jobs WHERE run=?', (run,))}

        def identities(revisions):
            all_rows, executed = Counter(), Counter()
            for revision in revisions:
                sealed, = self.db.execute('SELECT payload FROM revisions WHERE id=?', (revision,)).fetchone()
                for record in self._unseal(sealed, 'revision:'+tag+':'+revision)['records']:
                    operation = record['operation']
                    if record['owned'] and operation.get('id'):
                        all_rows[operation['id']] += 1
                        if operation.get('state') == 'OPERATION_STATE_EXECUTED':
                            executed[operation['id']] += 1
            return all_rows, executed

        prefix, prefix_executed = identities(old & new)
        previous, previous_executed = identities(old - new)
        incoming, _ = identities(new - old)
        require(all(incoming[identity] >= count for identity, count in previous_executed.items())
                and all(prefix[identity] + count <= max(1, prefix[identity] + previous[identity])
                        for identity, count in incoming.items()
                        if identity in prefix_executed or identity in previous_executed),
                'executed_history_changed')
    def cancel(self,run):
        def action():
            require(self._run(run)[5]=='staging','run_state');self.db.execute("UPDATE runs SET status='canceled' WHERE id=?",(run,))
        self._tx(action)
    def revision_count(self):return self.db.execute('SELECT count(*) FROM revisions').fetchone()[0]

def safe_finalization(bundle,*,run,origin,target,epoch=None):
    from .tinvest_history import safe_scope
    from .tinvest_readonly import validate_balances
    try:
        expected={'schema','account_id','scope','history_target','portfolio','positions','started_at','portfolio_at','positions_at','completed_at','full_financial_acceptance'}
        if type(bundle) is not dict or type(bundle.get('schema')) is not int or bundle['schema'] not in (3,4):return False
        extended=bundle['schema']==4
        if extended:expected|={'withdrawal_limits','withdrawal_at','verified_at','post_scope'}
        if set(bundle)!=expected or bundle['full_financial_acceptance'] is not False:return False
        if not safe_scope(bundle['scope'],account=bundle['account_id'],run=run,epoch=epoch,origin=origin) or stamp(bundle['history_target'])!=stamp(target):return False
        order=('started_at','portfolio_at','positions_at')+(('withdrawal_at','verified_at') if extended else ())+('completed_at',)
        times=[stamp(bundle[k]) for k in order]
        if not stamp(target)<=times[0] or times!=sorted(times):return False
        if (datetime.fromisoformat(times[-1])-datetime.fromisoformat(times[0])).total_seconds()>50:return False
        for k in ('portfolio','positions'):
            if type(bundle[k]) is not dict or bundle[k].get('accountId',bundle['account_id'])!=bundle['account_id']:return False
        validate_balances(bundle['portfolio'],bundle['positions'],allow_valuation_markers=True)
        if extended:
            from .tinvest_withdrawal import validate_withdrawal_limits
            validate_withdrawal_limits(bundle['withdrawal_limits'])
            if not safe_scope(bundle['post_scope'],account=bundle['account_id'],run=run,epoch=bundle['scope']['epoch'],origin=origin):return False
            if bundle['post_scope']['segment']==bundle['scope']['segment']:return False
        return True
    except Exception:return False

def checked_record(operation,account):
    """Revalidate typed envelopes; validation-only placeholders never reach storage."""
    from copy import deepcopy
    from .tinvest_readonly import validate_operation
    from .tinvest_price import STATE,METRIC_STATE,is_unverified_metric_value
    from .tinvest_identity import CHILD,ANONYMOUS
    require(isinstance(operation,dict),'operation')
    raw=deepcopy(operation);identity=raw.pop('identityState',None);require(identity in (None,CHILD,ANONYMOUS),'identity')
    require(raw.get('brokerAccountId',account)==account,'account_scope')
    rows=[(raw,'operation')]+[(t,'execution') for t in (raw.get('tradesInfo') or {}).get('trades',())]
    for r,location in rows:
        for field in ('price','yield'):
            v=r.get(field)
            if is_unverified_metric_value(v):
                key='priceState' if field=='price' else 'metricState'
                require(set(v)=={key,'sourceLocation','sourceFingerprint'} and v[key]==(STATE if field=='price' else METRIC_STATE) and v['sourceLocation']==location+'.'+field and type(v['sourceFingerprint']) is str and re.fullmatch('[a-f0-9]{64}',v['sourceFingerprint']),'metric_envelope')
                r[field]=dict(units='0',nano=0,currency='rub')
    try:validate_operation(raw,quarantine_price_units=True,quarantine_identity=True)
    except Exception:raise SyncError('operation_schema') from None
    # No arbitrary broker text, account echoes or transient cursors on disk.
    from .tinvest_identity import mark_child_identity
    return mark_child_identity({k:v for k,v in operation.items() if k not in ('description','name','brokerAccountId','cursor')})
