"""Portfolio-independent public reference store. Never opens financial databases."""
from pathlib import Path
from functools import lru_cache
from datetime import datetime,timezone,timedelta
import json,re,sqlite3,hashlib,time
from contextlib import closing,contextmanager
from features.public_logo_sources import official_logos,allowed_logo_url

SECONDARY='https://r-insight.ru/_ssr/load-more?search=&offset=0&pageSize=10000'
MOEX='https://iss.moex.com/iss/securities.json?engine=stock&is_trading=1&iss.meta=off&limit=100&start='
ASSETS=Path(__file__).resolve().parents[1]/'assets'

def parse_secondary(payload):
    rows=payload.get('bonds');total=payload.get('total')
    if payload.get('success') is not True or payload.get('hasMore') is not False or not isinstance(rows,list) or not rows or total!=len(rows) or len(rows)>50000:raise ValueError('Incomplete public catalog')
    result=[];seen={}
    for row in rows:
        code=str(row.get('secid') or '');isin=str(row.get('isin') or '');inn=str(row.get('emitent_inn') or '').strip();title=str(row.get('emitent_title') or '').strip();source_id=str(row.get('emitter_id') or '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',code):raise ValueError('Invalid security identifier')
        if not re.fullmatch(r'\d{10}|\d{12}',inn):inn=None
        key='inn:'+inn if inn else 'rinsight:'+source_id if re.fullmatch(r'\d{1,20}',source_id) else None
        if not title:title='Наименование эмитента не опубликовано'
        if key is None:inn=None
        logo=None;path=str(row.get('logo_path') or '').split('?')[0]
        if inn and path=='/logos/'+inn+'.png':logo='https://r-insight.ru'+path
        value=dict(secid=code,isin=isin,issuer_key=key,inn=inn,title=title[:500],logo_url=logo, instrument_name=str(row.get('name') or '').strip()[:160])
        if code in seen and seen[code]!=value:raise ValueError('Conflicting security identity')
        if code not in seen:result.append(value);seen[code]=value
    return result

def collect_moex(fetch):
    result=[];seen=set();start=0
    for _ in range(2000):
        block=fetch(start)['securities'];columns=block['columns'];data=block['data']
        if not {'secid','emitent_id','emitent_title'}.issubset(columns) or not isinstance(data,list):raise ValueError('Invalid ISS schema')
        if not data:
            if not result:raise ValueError('Empty ISS snapshot')
            return result
        for values in data:
            if len(values)!=len(columns):raise ValueError('Malformed ISS row')
            row=dict(zip(columns,values));code=str(row.get('secid') or '')
            if not code or code in seen:raise ValueError('Repeated ISS page/security')
            seen.add(code);result.append(row)
        start+=len(data)
        if len(result)>200000:raise ValueError('ISS size limit')
    raise ValueError('ISS pagination limit')

@lru_cache(maxsize=1)
def seed_rows():
    data=json.loads((ASSETS/'issuer-directory-seed.json').read_text(encoding='utf8'))
    return parse_secondary(dict(success=True,hasMore=False,total=data['total'],bonds=data['bonds']))

def _with_art(row):
    if row is None:return None
    row=dict(row);official=official_logos().get(row.get('inn'))
    if official:row.update(alternate_url=row.get('logo_url'),logo_url=official['url'],logo_page=official['page_url'],art_review='official-reviewed')
    else:row.update(logo_page=SECONDARY,art_review='secondary-sourced')
    if not allowed_logo_url(row.get('logo_url')):row['logo_url']=None
    return row

@lru_cache(maxsize=1)
def _seed_index():
    index={}
    for row in seed_rows():
        for key in (row['secid'],row['isin']):
            if key:
                if key in index and index[key] is not None and index[key]['issuer_key']!=row['issuer_key']:index[key]=None
                elif key not in index:index[key]=row
    return index

def bundled_instrument_name(code):
    row = _seed_index().get(code)
    return row.get('instrument_name') if row else None


def bundled_lookup(code):
    row=_seed_index().get(code)
    return _with_art(row) if row and row.get('issuer_key') else None

class DirectoryStore:
    def __init__(self,path):
        self._index={};self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS issuers(issuer_key TEXT PRIMARY KEY,inn TEXT,title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS securities(provider TEXT,secid TEXT,isin TEXT,issuer_key TEXT,logo_url TEXT,active INTEGER,PRIMARY KEY(provider,secid));
CREATE INDEX IF NOT EXISTS issuer_isin ON securities(isin);
CREATE INDEX IF NOT EXISTS issuer_secid ON securities(secid);
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS snapshots(provider TEXT PRIMARY KEY,source TEXT,fetched_at TEXT,sha256 TEXT,records INTEGER);''')
        self._reload_index()
    @contextmanager
    def _connect(self):
        c=sqlite3.connect(self.path,timeout=2);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()
    def _import(self,rows,provider,source,digest,fetched_at=None):
        now=fetched_at or datetime.now(timezone.utc).isoformat()
        with self._connect() as c:
            c.execute('UPDATE securities SET active=0 WHERE provider=?',(provider,))
            for row in rows:
                if row['issuer_key'] is not None:
                    if provider=='moex':c.execute('INSERT INTO issuers VALUES(?,?,?) ON CONFLICT(issuer_key) DO UPDATE SET title=excluded.title',(row['issuer_key'],row.get('inn'),row['title']))
                    else:c.execute("INSERT INTO issuers VALUES(?,?,?) ON CONFLICT(issuer_key) DO UPDATE SET title=CASE WHEN EXISTS(SELECT 1 FROM securities WHERE provider='moex' AND issuer_key=excluded.issuer_key) THEN issuers.title ELSE excluded.title END",(row['issuer_key'],row.get('inn'),row['title']))
                c.execute('INSERT INTO securities VALUES(?,?,?,?,?,1) ON CONFLICT(provider,secid) DO UPDATE SET isin=excluded.isin,issuer_key=excluded.issuer_key,logo_url=excluded.logo_url,active=1',(provider,row['secid'],row.get('isin'),row['issuer_key'],row.get('logo_url')))
            c.execute('INSERT OR REPLACE INTO snapshots VALUES(?,?,?,?,?)',(provider,source,now,digest,len(rows)))
        self._reload_index()
    def replace_secondary(self,payload):
        rows=parse_secondary(payload);self._import(rows,'rinsight',SECONDARY,hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest())
    def ensure_seed(self):
        with self._connect() as c:exists=c.execute("SELECT 1 FROM snapshots WHERE provider='rinsight'").fetchone()
        if not exists:
            seed=json.loads((ASSETS/'issuer-directory-seed.json').read_text(encoding='utf8'))
            self._import(seed_rows(),'rinsight',SECONDARY,seed['raw_sha256'],seed['fetched_at']+'T00:00:00+00:00')
    def _reload_index(self):
        # Build away from the paint path; one atomic reference swap after commit.
        with self._connect() as c:
            rows=[dict(r) for r in c.execute('SELECT s.*,i.inn,i.title FROM securities s JOIN issuers i USING(issuer_key) WHERE active=1')]
        groups={};art={}
        for row in rows:
            if row['provider']=='rinsight' and row.get('logo_url'):art.setdefault(row['issuer_key'],row['logo_url'])
            for code in (row['secid'],row['isin']):
                if code:groups.setdefault(code,[]).append(row)
        index={}
        for code,values in groups.items():
            primary=[r for r in values if r['provider']=='moex'];values=primary or values
            if len({r['issuer_key'] for r in values})!=1:continue
            row=dict(values[0]);row['logo_url']=row.get('logo_url') or art.get(row['issuer_key']);index[code]=row
        self._index=index
    def lookup(self,code):return _with_art(self._index.get(code))
    def status(self):
        with self._connect() as c:
            return dict(issuers=c.execute('SELECT count(*) FROM issuers').fetchone()[0],securities=c.execute('SELECT count(*) FROM securities WHERE active=1').fetchone()[0],historical_securities=c.execute('SELECT count(*) FROM securities').fetchone()[0],unlinked_securities=c.execute('SELECT count(*) FROM securities WHERE active=1 AND issuer_key IS NULL').fetchone()[0],moex_complete=False,iss_snapshot_complete=bool(c.execute("SELECT 1 FROM snapshots WHERE provider='moex'").fetchone()),scope='traded stock-engine reference; full listing/suspended/history unverified')
    def _json(self,session,url,cancelled=lambda:False):
        if cancelled():raise InterruptedError('Reference refresh cancelled')
        started=time.monotonic()
        with closing(session.get(url,timeout=(3,5),verify=True,allow_redirects=False,stream=True)) as response:
            if response.status_code!=200 or 'application/json' not in response.headers.get('Content-Type',''):raise ValueError('Public reference unavailable')
            data=bytearray()
            for chunk in response.iter_content(chunk_size=1):
                data.extend(chunk)
                if cancelled() or len(data)>12*1024*1024 or time.monotonic()-started>45:raise ValueError('Public reference limit')
            return json.loads(data)
    def refresh(self,cancelled=lambda:False):
        """One scheduled attempt/hour; successful provider snapshots last a day."""
        import requests
        now=datetime.now(timezone.utc)
        with self._connect() as c:
            row=c.execute("SELECT value FROM state WHERE key='last_attempt'").fetchone()
            if row:
                try:
                    if now-datetime.fromisoformat(row[0])<timedelta(hours=1):return
                except ValueError:pass
            c.execute("INSERT OR REPLACE INTO state VALUES('last_attempt',?)",(now.isoformat(),))
            recent={r['provider'] for r in c.execute('SELECT * FROM snapshots') if now-datetime.fromisoformat(r['fetched_at'])<timedelta(days=1)}
        errors=[]
        with requests.Session() as session:
            session.trust_env=False
            if 'moex' not in recent:
                try:
                    rows=collect_moex(lambda start:self._json(session,MOEX+str(start),cancelled));mapped=[]
                    for r in rows:
                        identity=str(r.get('emitent_id') or '');inn=str(r.get('emitent_inn') or '')
                        if not identity.isdigit() or identity=='0' or not r.get('emitent_title'):
                            mapped.append(dict(secid=r['secid'],isin=r.get('isin'),issuer_key=None,inn=None,title='Не установлен'));continue
                        key='inn:'+inn if re.fullmatch(r'\d{10}|\d{12}',inn) else 'moex:'+identity
                        mapped.append(dict(secid=r['secid'],isin=r.get('isin'),issuer_key=key,inn=inn or None,title=r['emitent_title']))
                    if not mapped:raise ValueError('No identifiable ISS issuers')
                    self._import(mapped,'moex',MOEX,hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest())
                except (requests.RequestException,ValueError,OSError,KeyError,TypeError) as error:errors.append('moex:'+type(error).__name__)
            if 'rinsight' not in recent:
                try:self.replace_secondary(self._json(session,SECONDARY,cancelled))
                except (requests.RequestException,ValueError,OSError,KeyError,TypeError) as error:errors.append('rinsight:'+type(error).__name__)
        with self._connect() as c:c.execute("INSERT OR REPLACE INTO state VALUES('last_errors',?)",(json.dumps(errors),))
