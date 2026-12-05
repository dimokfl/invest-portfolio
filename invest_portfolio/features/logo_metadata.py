"""Public T-Invest branding metadata. No authentication or financial state."""
import json,re,time,threading
from contextlib import closing
from html.parser import HTMLParser
from urllib.parse import urlsplit
import requests

CDN='invest-brands.cdn-tinkoff.ru'
MAX_DOCUMENT=2*1024*1024

def logo_filename(value):
    if not isinstance(value,str):return None
    if value.startswith('https://') or value.startswith('//'):
        parts=urlsplit(value if value.startswith('https:') else 'https:'+value)
        if parts.hostname!=CDN or parts.netloc!=CDN or parts.query or parts.fragment:return None
        value=parts.path.removeprefix('/')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}\.png',value):return None
    return re.sub(r'x[0-9]{2,3}$','',value[:-4])+'x160.png'

class _Scripts(HTMLParser):
    def __init__(self):super().__init__();self.collect=False;self.parts=[];self.documents=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='script':self.collect=a.get('type') in ('application/json','application/ld+json') or a.get('id') in ('__NEXT_DATA__','__TRAMVAI_STATE__');self.parts=[]
    def handle_data(self,data):
        if self.collect:self.parts.append(data)
    def handle_endtag(self,tag):
        if tag=='script' and self.collect:self.documents.append(''.join(self.parts));self.collect=False

def logo_from_document(text,identity):
    """Only brands attached to the exact instrument; never recommendations."""
    if len(text)>MAX_DOCUMENT:return None
    documents=[text]
    if text.lstrip().startswith('<'):
        parser=_Scripts();parser.feed(text);documents=parser.documents
    found=set();nodes=0
    for document in documents:
        try:root=json.loads(document)
        except (ValueError,RecursionError):continue
        pending=[(root,0)]
        while pending:
            node,depth=pending.pop();nodes+=1
            if nodes>100000 or depth>80:return None
            if isinstance(node,dict):
                matching=any(str(node.get(k,'')).upper()==identity.upper() for k in ('ticker','isin','symbol','securityCode'))
                if matching:
                    for brand in (node.get('brand'),node.get('brandInfo')):
                        if not isinstance(brand,dict):continue
                        for key in ('logoName','logo_name','logoUrl','logo_url'):
                            name=logo_filename(brand.get(key))
                            if name:found.add(name)
                pending.extend((v,depth+1) for v in node.values() if isinstance(v,(dict,list)))
            elif isinstance(node,list):pending.extend((v,depth+1) for v in node if isinstance(v,(dict,list)))
    return next(iter(found)) if len(found)==1 else None

class MetadataResolver:
    def __init__(self,clock=time.monotonic):self.clock=clock;self._paused=0;self._lock=threading.Lock()
    def resolve(self,request,session):
        if not request.section:return None
        with self._lock:
            if self.clock()<self._paused:return None
        code=request.identity
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',code):return None
        urls=[f'https://api.tinkoff.ru/trading/{request.section}/get?ticker={code}',f'https://www.tbank.ru/invest/{request.section}/{code}/']
        reachable=False
        for url in urls:
            try:
                started=self.clock()
                with closing(session.get(url,timeout=(3,5),verify=True,allow_redirects=False,stream=True)) as response:
                    if response.status_code!=200:continue
                    mime=response.headers.get('Content-Type','').split(';')[0].lower()
                    if mime not in ('application/json','text/html'):continue
                    chunks=bytearray();size=0
                    for chunk in response.iter_content(chunk_size=1):
                        size+=len(chunk)
                        if size>MAX_DOCUMENT or self.clock()-started>12:raise ValueError('Brand metadata response limit')
                        chunks.extend(chunk)
                    reachable=True;filename=logo_from_document(bytes(chunks).decode('utf8'),code)
                    if filename:return dict(filename=filename,source=url)
            except (requests.RequestException,ValueError,OSError,UnicodeError):continue
        if not reachable:
            with self._lock:self._paused=self.clock()+900
        return None
