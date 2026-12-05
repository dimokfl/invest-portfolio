"""Reviewed public artwork boundaries; no arbitrary URL fetch capability."""
import json,re
from pathlib import Path
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlsplit
from PIL import Image

ASSETS=Path(__file__).resolve().parents[1]/'assets'
OFFICIAL_HOSTS={'www.wealthim.ru','vk.company','a101.ru','www.avtoban.ru','abz-1.ru','moskva.brusnika.ru','static.tildacdn.com','segezha-group.com','www.tgk-14.com'}

@lru_cache(maxsize=1)
def official_logos():
    try:return json.loads((ASSETS/'official-issuer-logos.json').read_text(encoding='utf8'))
    except (OSError,ValueError):return {}

def allowed_logo_url(url):
    if not isinstance(url,str) or len(url)>1024:return False
    try:p=urlsplit(url);port=p.port
    except ValueError:return False
    if p.scheme!='https' or p.username or p.password or port or p.fragment:return False
    if p.netloc=='mybroker.storage.bcs.ru':return bool(re.fullmatch(r'/FinInstrumentLogo/[A-Z]{2}[A-Z0-9]{10}\.png',p.path)) and not p.query
    if p.netloc=='r-insight.ru':return bool(re.fullmatch(r'/logos/(?:\d{10}|\d{12})\.png',p.path)) and not p.query
    return p.netloc in OFFICIAL_HOSTS and any(url==item.get('url') for item in official_logos().values())

def normalize_brand_image(data):
    if len(data)>256*1024:raise ValueError('Oversized artwork')
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in ('PNG','JPEG','WEBP','ICO') or not (16<=image.width<=1024 and 16<=image.height<=1024):raise ValueError('Unsupported artwork')
            image.load();result=image.convert('RGBA');result.thumbnail((192,192),Image.Resampling.LANCZOS)
            out=BytesIO();result.save(out,format='PNG');return out.getvalue()
    except (OSError,Image.DecompressionBombError) as error:raise ValueError('Invalid artwork pixels') from error
