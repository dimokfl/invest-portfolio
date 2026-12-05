"""Validated public MOEX coupon schedules; only explicit snapshot writes."""
from datetime import date,datetime,timezone
from decimal import Decimal
import hashlib,json,re,sqlite3
import requests

BASE='https://iss.moex.com/iss/securities/'
VERSION='moex-coupons-v1'


def normalize_coupons(payload,code):
    block=payload.get('coupons')
    if not isinstance(block,dict) or not {'coupondate','faceunit','value','secid','isin'}<=set(block.get('columns',())):
        raise ValueError('Unsupported coupon response')
    result={}
    for values in block.get('data',()):
        if len(values)!=len(block['columns']):raise ValueError('Malformed coupon row')
        item=dict(zip(block['columns'],values))
        if code not in (item['secid'],item['isin']):raise ValueError('Coupon instrument mismatch')
        day=date.fromisoformat(str(item['coupondate']));record=item.get('recorddate')
        if record:date.fromisoformat(record)
        currency=str(item['faceunit'] or '').upper()
        if currency=='SUR':currency='RUB'
        unit=None
        if item['value'] is not None:
            number=Decimal(str(item['value']))
            if not number.is_finite() or number<0:raise ValueError('Invalid coupon amount')
            # Zero placeholders do not establish a published zero coupon.
            if number>0:unit=str(number)
        row={'day':day.isoformat(),'record_date':record,'unit':unit,'currency':currency,'secid':item['secid'],'isin':item['isin']}
        if day in result and result[day]!=row:raise ValueError('Conflicting coupon rows')
        result[day]=row
    return tuple(result[key] for key in sorted(result))


def fetch_coupon_schedule(code,session=None):
    if not re.fullmatch(r'[A-Z0-9]{6,24}',code):raise ValueError('Invalid public instrument code')
    if session is None:
        with requests.Session() as owned_session:return fetch_coupon_schedule(code,owned_session)
    rows=[];pages=[];seen=set();offset=0
    for _ in range(100):
        response=session.get(BASE+code+'/bondization.json',params={'iss.meta':'off','iss.only':'coupons','start':offset},timeout=(8,20),verify=True)
        response.raise_for_status()
        # Decimal parse avoids converting money through a binary float.
        payload=json.loads(response.text,parse_float=Decimal)
        block=payload.get('coupons',{});raw=block.get('data',[])
        normalized=normalize_coupons(payload,code)
        pages.append(hashlib.sha256(response.content).hexdigest())
        if not raw:break
        signature=hashlib.sha256(json.dumps(raw,default=str).encode()).hexdigest()
        if signature in seen:raise ValueError('Coupon pagination did not advance')
        seen.add(signature);rows.extend(normalized);offset+=len(raw)
    else:raise ValueError('Coupon pagination limit reached')
    unique={}
    for row in rows:
        if row['day'] in unique and unique[row['day']]!=row:raise ValueError('Conflicting paginated coupon')
        unique[row['day']]=row
    return {'version':VERSION,'code':code,'url':BASE+code+'/bondization.json','fetched_at':datetime.now(timezone.utc).isoformat(),'page_hashes':pages,'complete':True,'rows':[unique[key] for key in sorted(unique)]}


def save_coupon_cache(conn,code,result):
    with conn:
        conn.execute('CREATE TABLE IF NOT EXISTS preview_coupon_cache (code TEXT PRIMARY KEY,payload TEXT NOT NULL)')
        conn.execute('INSERT OR REPLACE INTO preview_coupon_cache VALUES(?,?)',(code,json.dumps(result,ensure_ascii=False)))


def read_coupon_cache(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='preview_coupon_cache'").fetchone():return {}
    result={}
    for code,payload in conn.execute('SELECT code,payload FROM preview_coupon_cache'):
        item=json.loads(payload)
        if item.get('version') not in (VERSION,'public-bond-reference-v1') or item.get('code')!=code or not item.get('complete'):continue
        result[code]=item
    return result


def published_for_asset(data,asset):
    code=str(asset.get('ticker') or '').strip().upper()
    return data.published_coupon_cache.get(code)
