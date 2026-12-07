"""Public branding only. Never reads broker tokens, balances or financial settings."""
from dataclasses import dataclass
from functools import lru_cache
from datetime import datetime,timezone,timedelta
from pathlib import Path
from io import BytesIO
from contextlib import closing
import hashlib,json,re,tempfile,os,sqlite3,time
from PIL import Image,UnidentifiedImageError

MAX_BYTES=256*1024
HOST='https://invest-brands.cdn-tinkoff.ru/'
PNG=b'\x89PNG\r\n\x1a\n'

@dataclass(frozen=True)
class LogoRequest:
    identity:str
    filename:str
    section:str|None=None
    source_url:str|None=None
    alternate_url:str|None=None
    def __post_init__(self):
        from features.public_logo_sources import allowed_logo_url
        if self.alternate_url is not None and not allowed_logo_url(self.alternate_url):raise ValueError("Unreviewed alternate artwork URL")
        if self.source_url is not None and not allowed_logo_url(self.source_url):raise ValueError("Unreviewed public artwork URL")
        if self.section not in (None,'bonds','stocks','etfs','futures','options'):raise ValueError('Invalid public instrument section')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',self.identity):raise ValueError('Invalid brand identity')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}\.png',self.filename):raise ValueError('Invalid logo filename')
    @property
    def key(self):return hashlib.sha256((self.identity+'|'+self.filename+('|' + self.source_url if self.source_url else '')+('|' + self.alternate_url if self.alternate_url else '')).encode()).hexdigest()
    @property
    def url(self):return self.source_url or HOST+self.filename

def saved_base_asset(dataset, uid):
    if not uid:
        return None
    values = {spec['basicAsset'] for snapshot in getattr(dataset, 'snapshots', {}).values()
              if (spec := snapshot.get('derivative_specs', {}).get(uid, {})).get('basicAsset')}
    return next(iter(values)) if len(values) == 1 else None


def derivative_underlying(row):
    """Resolve artwork using broker specifications and documented contract codes."""
    if row.get('kind') not in ('option', 'future', 'futures'):
        return None
    from features.issuer_brand_catalog import SHARE_LOGO_IDENTITIES, UNDERLYING_BRANDS
    bases = {leg.get('raw', {}).get('base_asset') for leg in row.get('legs', ())}
    if row.get('base_asset'):
        bases.add(row['base_asset'])
    bases.discard(None)
    bases.discard('')
    if len(bases) > 1:
        return None
    base = ' '.join(next(iter(bases), '').split())
    if code := UNDERLYING_BRANDS.get(base):
        return {'name': base, 'ticker': code, 'kind': 'stock'}
    code = base.removeprefix('Акции ').split(' ', 1)[0].upper()
    if code in SHARE_LOGO_IDENTITIES:
        return {'name': base, 'ticker': code, 'kind': 'stock'}
    ticker = str(row.get('ticker') or '').strip().upper()
    if base.casefold() in ('spdr s&p 500 etf trust', 'spdr sp500 etf trust', 'spy', 'фиксинг мосбиржи spy etf') or (
            not base and re.fullmatch(r'(?:SF[HMUZ]\d{1,2}|SPYF(?:-\d{1,2}\.\d{2})?|SP500F)', ticker)):
        return {'name': 'SPDR S&P 500 ETF Trust', 'ticker': 'SPY', 'kind': 'fund',
                'isin': 'US78462F1030', 'badge': 'SPY'}
    if base.casefold() in ('индекс мосбиржи', 'индекс мосбиржи (мини)', 'imoex', 'micex') or (
            not base and re.fullmatch(r'(?:IMOEXF|MXI(?:-\d{1,2}\.\d{2})?|MM[HMUZ]\d{1,2})', ticker)):
        return {'name': 'Индекс МосБиржи', 'ticker': 'MOEX', 'kind': 'stock', 'badge': 'МБ'}
    if base.casefold() in ('s&p 500', 'индекс s&p 500', 'spx'):
        return {'name': 'S&P 500', 'kind': 'index', 'badge': '500'}
    return None


def request_for_row(row,directory=None):
    row = derivative_underlying(row) or row
    from features.issuer_brand_catalog import SHARE_LOGO_IDENTITIES
    ticker = str(row.get('ticker') or '').upper()
    candidates=[row.get('isin'), SHARE_LOGO_IDENTITIES.get(ticker) if row.get('kind') == 'stock' else None, ticker]
    for leg in row.get('legs',()):
        raw=leg.get('raw',{});candidates.extend((raw.get('_verified_isin'),raw.get('_currency_evidence',{}).get('isin')))
    code=next((str(c).upper() for c in candidates if c and re.fullmatch(r'[A-Z]{2}[A-Z0-9]{10}',str(c).upper())),None)
    if code is None and row.get('kind') in ('bond','stock','fund') and re.fullmatch(r'[A-Z][A-Z0-9_-]{0,29}',str(row.get('ticker','')).upper()):code=str(row['ticker']).upper()
    if code in reviewed_artwork():return LogoRequest(code,code+'x160.png')
    names={str(leg.get('raw',{}).get('brand',{}).get('logoName')) for leg in row.get('legs',()) if isinstance(leg.get('raw',{}).get('brand'),dict) and leg['raw']['brand'].get('logoName')}
    from features.issuer_brand_catalog import VERIFIED_BRANDS,VERIFIED_ISSUER_BRANDS
    from features.issuer_directory import bundled_lookup
    reference=directory.lookup(code) if directory and code else bundled_lookup(code) if code else None
    reviewed_issuer='issuer_'+str(reference.get('inn') or '') if reference else None
    if reviewed_issuer in reviewed_artwork():return LogoRequest(reviewed_issuer,'issuer.png')
    issuer_brand=VERIFIED_ISSUER_BRANDS.get(reference.get('inn')) if reference else None
    verified=VERIFIED_BRANDS.get(code) or issuer_brand
    if reference and reference.get('logo_url') and (reference.get('art_review')=='official-reviewed' or not verified):
        identity='issuer_'+(reference.get('inn') or reference['issuer_key'].replace(':','_'))
        return LogoRequest(identity,'issuer.png',source_url=reference['logo_url'],alternate_url=reference.get('alternate_url'))
    filename=verified[0] if verified else code+'x160.png' if code else None
    if len(names)==1:
        name=next(iter(names))
        if re.fullmatch(r'[A-Za-z0-9_-]{1,80}\.png',name):filename=re.sub(r'x[0-9]{2,3}$','',name[:-4])+'x160.png'
    if filename is None:return None
    if filename.startswith('https://'):return LogoRequest(code,'issuer.png',source_url=filename)
    section={'bond':'bonds','stock':'stocks','fund':'etfs','future':'futures','option':'options'}.get(row.get('kind')) if code else None
    alternate='https://mybroker.storage.bcs.ru/FinInstrumentLogo/'+code+'.png' if section and code and re.fullmatch(r'[A-Z]{2}[A-Z0-9]{10}',code) and code not in VERIFIED_BRANDS else None
    return LogoRequest(code or 'brand_'+hashlib.sha256(filename.encode()).hexdigest(),filename,section,alternate_url=alternate)

def normalize_png(data):
    if len(data)>MAX_BYTES or not data.startswith(PNG):raise ValueError('Logo is not bounded PNG')
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format!='PNG' or not(16<=image.width<=1024 and 16<=image.height<=1024):raise ValueError('Invalid logo dimensions')
            image.load();result=image.convert('RGBA');result.thumbnail((192,192),Image.Resampling.LANCZOS)
            out=BytesIO();result.save(out,format='PNG');return out.getvalue()
    except (OSError,UnidentifiedImageError,Image.DecompressionBombError) as error:raise ValueError('Invalid logo pixels') from error

REVIEWED_ART_MANIFEST=Path(__file__).resolve().parents[1]/'assets'/'reviewed-issuer-art.json'

@lru_cache(maxsize=1)
def reviewed_artwork():
    """Explicit local ISIN/INN bindings; no ticker or name-based inference."""
    result={}
    allowed={'reviewed-logos/'+name+'.png' for name in ('ozon','spbe','lqdt','nvtk','mtss','lkoh','moex','phor','sofl','alrs','astr','sber','chmf','rosn','irao','posi','magn','sngs','reni')}
    try:
        if REVIEWED_ART_MANIFEST.stat().st_size>128*1024:return result
        manifest=json.loads(REVIEWED_ART_MANIFEST.read_text(encoding='utf8'))
        by_identity=manifest.get('by_identity',{});by_issuer=manifest.get('by_issuer',{})
        if manifest.get('schema')!=1 or not isinstance(by_identity,dict) or not isinstance(by_issuer,dict):return result
        if len(by_identity)+len(by_issuer)>128:return result
        entries=list(by_identity.items())
        for inn,record in by_issuer.items():
            if isinstance(inn,str) and re.fullmatch(r'\d{10}|\d{12}',inn) and isinstance(record,dict) and record.get('inn')==inn:
                entries.append(('issuer_'+inn,record))
    except (OSError,ValueError,TypeError,KeyError):return result
    for identity,record in entries:
        try:
            if not re.fullmatch(r'(?:[A-Z]{2}[A-Z0-9]{10}|issuer_(?:\d{10}|\d{12}))',identity):continue
            if record['path'] not in allowed:continue
            path=REVIEWED_ART_MANIFEST.parent/record['path']
            if path.is_symlink() or path.stat().st_size>MAX_BYTES:continue
            data=path.read_bytes()
            if hashlib.sha256(data).hexdigest()!=record['sha256']:continue
            normalize_png(data)
            date=datetime.fromisoformat(record['reviewed_at']).replace(tzinfo=timezone.utc)
            result[identity]=dict(image=data,refresh=False,retry_at=datetime.max.replace(tzinfo=timezone.utc),source=record['source_url'],fetched_at=date.isoformat(),origin='reviewed-bundled')
        except (OSError,ValueError,TypeError,KeyError):continue
    return result


class LogoCache:
    def __init__(self,folder,*,database=False):
        from features.logo_metadata import MetadataResolver
        self.folder=Path(folder);self.resolver=MetadataResolver()
        self.database = self.folder / 'logos.sqlite3' if database else None
        self._saved_reviewed = set()
    def image_path(self,request):return self.folder/(request.key+'.png')
    def _meta_path(self,request):return self.folder/(request.key+'.json')
    def load(self,request,now):
        bundled=reviewed_artwork().get(request.identity)
        if bundled is not None:
            if self.database is not None and request.key not in self._saved_reviewed:
                meta = dict(schema=1, key=request.key, identity=request.identity, url=request.url,
                            resolved_url=bundled['source'], fetched_at=bundled['fetched_at'],
                            retry_at=bundled['retry_at'].isoformat(),
                            sha256=hashlib.sha256(bundled['image']).hexdigest(), state='reviewed')
                if self._save_database(request, meta, bundled['image']):
                    self._saved_reviewed.add(request.key)
            return dict(bundled)
        try:
            record = self._load_database(request)
            meta, data = record if record is not None else (
                json.loads(self._meta_path(request).read_text(encoding='utf8')), None)
            if meta['schema']!=1 or meta['key']!=request.key or meta['url']!=request.url:raise ValueError('Logo cache identity mismatch')
            retry=datetime.fromisoformat(meta['retry_at']);fetched=datetime.fromisoformat(meta['fetched_at'])
            if retry.utcoffset() is None or fetched.utcoffset() is None:raise ValueError('Unzoned logo cache')
            if meta.get('sha256'):
                if record is None:
                    path=self.image_path(request)
                    if path.stat().st_size>MAX_BYTES:raise ValueError('Oversized cached logo')
                    data=path.read_bytes()
                if not data or len(data)>MAX_BYTES or not data.startswith(PNG) or hashlib.sha256(data).hexdigest()!=meta['sha256']:raise ValueError('Changed logo pixels')
                if record is None:
                    self._save_database(request, meta, data)
            return dict(image=data,refresh=now>=retry,retry_at=retry,source=meta.get('resolved_url',meta['url']),brand_source=meta.get('brand_source'),fetched_at=meta['fetched_at'])
        except (OSError,ValueError,TypeError,KeyError):return dict(image=None,refresh=True,retry_at=now,source=request.url,fetched_at=None)

    def _load_database(self, request):
        if self.database is None or not self.database.is_file():
            return None
        try:
            with closing(sqlite3.connect(self.database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                row = db.execute('SELECT metadata, image FROM artwork WHERE key = ?', (request.key,)).fetchone()
                return (json.loads(row[0]), row[1]) if row else None
        except (sqlite3.Error, ValueError):
            return None

    def monogram(self, identity, label, theme, render):
        """Save standalone artwork without marking it as a provider logo."""
        if self.database is None:
            return None
        identity_hash = hashlib.sha256(f'{identity}|{label}|{theme}'.encode('utf8')).hexdigest()
        request = LogoRequest('badge_' + identity_hash, 'monogram-v1.png')
        stored = self._load_database(request)
        if stored:
            metadata, image = stored
            if (metadata.get('state') == 'generated-monogram' and image and len(image) <= MAX_BYTES
                    and image.startswith(PNG) and hashlib.sha256(image).hexdigest() == metadata.get('sha256')):
                return image
        image = render()
        if image:
            self._save_database(request, {'state': 'generated-monogram', 'identity': identity,
                                          'sha256': hashlib.sha256(image).hexdigest()}, image)
        return image

    def _save_database(self, request, meta, data):
        if self.database is None:
            return False
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS artwork (key TEXT PRIMARY KEY, metadata TEXT NOT NULL, image BLOB)')
                db.execute('INSERT OR REPLACE INTO artwork VALUES (?, ?, ?)',
                           (request.key, json.dumps(meta, ensure_ascii=True), data))
            return True
        except (OSError, sqlite3.Error):
            return False
    def _atomic(self,path,data):
        self.folder.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix='logo-',suffix='.tmp',dir=self.folder)
        try:
            with os.fdopen(fd,'wb') as file:file.write(data);file.flush();os.fsync(file.fileno())
            os.replace(name,path)
        finally:
            if os.path.exists(name):os.unlink(name)
    def fetch(self,request,now=None,session=None):
        import requests
        now=now or datetime.now(timezone.utc)
        if session is None:
            with requests.Session() as owned:
                owned.trust_env=False
                return self.fetch(request,now,owned)
        previous=self.load(request,now);data=previous['image'];success=False;failure='unavailable'
        resolved_url=previous.get('source',request.url);brand_source=previous.get('brand_source')
        def download(url):
            started=time.monotonic()
            with closing(session.get(url,timeout=(3,5),verify=True,allow_redirects=False,stream=True)) as response:
                if response.status_code!=200:raise ValueError('HTTP '+str(response.status_code))
                mime=response.headers.get('Content-Type','').split(';')[0].lower()
                accepted=('image/png','image/jpeg','image/webp','image/x-icon','image/vnd.microsoft.icon','application/octet-stream') if request.source_url else ('image/png',)
                if mime not in accepted:raise ValueError('Invalid logo content type')
                chunks=bytearray();length=0
                for chunk in response.iter_content(chunk_size=1):
                    length+=len(chunk)
                    if length>MAX_BYTES or time.monotonic()-started>12:raise ValueError('Logo response limit')
                    chunks.extend(chunk)
                if request.source_url:
                    from features.public_logo_sources import normalize_brand_image
                    return normalize_brand_image(bytes(chunks))
                return normalize_png(bytes(chunks))
        try:
            data=download(request.url);success=True;resolved_url=request.url;brand_source=None
        except (requests.RequestException,ValueError,OSError) as error:
            failure=type(error).__name__
            if request.alternate_url:
                try:data=download(request.alternate_url);success=True;resolved_url=request.alternate_url;brand_source=request.url
                except (requests.RequestException,ValueError,OSError):pass
            brand=self.resolver.resolve(request,session) if not success else None
            if brand and brand['filename']!=request.filename:
                candidate=LogoRequest(request.identity,brand['filename']).url
                try:data=download(candidate);success=True;resolved_url=candidate;brand_source=brand['source']
                except (requests.RequestException,ValueError,OSError) as error:failure=type(error).__name__
        meta=dict(schema=1,key=request.key,identity=request.identity,url=request.url,
                  resolved_url=resolved_url,brand_source=brand_source,
                  fetched_at=now.isoformat() if success else previous['fetched_at'] or now.isoformat(),
                  retry_at=(now+timedelta(days=30) if success else now+timedelta(hours=3)).isoformat(),
                  sha256=hashlib.sha256(data).hexdigest() if data else None,state='cached' if success else failure)
        if not self._save_database(request, meta, data):
            if success:self._atomic(self.image_path(request),data)
            self._atomic(self._meta_path(request),json.dumps(meta,ensure_ascii=True).encode())
        return self.load(request,now)
