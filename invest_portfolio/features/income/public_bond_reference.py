"""Dated public bond reference fallback. HTML scripts are decoded, never executed."""
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal,InvalidOperation
from html.parser import HTMLParser
import hashlib,json,re

VERSION='public-bond-reference-v1'

class _Scripts(HTMLParser):
    def __init__(self):super().__init__();self.scripts=[];self.active=False
    def handle_starttag(self,tag,attrs):
        if tag=='script':self.active=True;self.scripts.append('')
    def handle_endtag(self,tag):
        if tag=='script':self.active=False
    def handle_data(self,data):
        if self.active:self.scripts[-1]+=data

def _number(v,positive=False):
    try:n=Decimal(str(v))
    except (ValueError,InvalidOperation):raise ValueError('Invalid public amount') from None
    if not n.is_finite() or n<0 or (positive and n==0):raise ValueError('Invalid public amount')
    return n

def _time(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('Source timestamp must include timezone')
    return t.astimezone(timezone.utc)

def parse_page(html,code,now):
    if not re.fullmatch('[A-Z]{2}[A-Z0-9]{10}',code) or len(html)>4*1024*1024:raise ValueError('Invalid public page')
    parser=_Scripts();parser.feed(html);chunks=[]
    for script in parser.scripts:
        if script.startswith('self.__next_f.push(') and script.endswith(')'):
            try:item=json.loads(script[len('self.__next_f.push('):-1])
            except ValueError:continue
            if isinstance(item,list) and len(item)==2 and item[0]==1 and isinstance(item[1],str):chunks.append(item[1])
    candidates=[]
    def walk(value):
        if isinstance(value,dict):
            if 'initialBond' in value:candidates.append(value['initialBond'])
            for child in value.values():walk(child)
        elif isinstance(value,list):
            for child in value:walk(child)
    for line in ''.join(chunks).splitlines():
        if ':' not in line:continue
        try:value=json.loads(line.split(':',1)[1])
        except ValueError:continue
        walk(value)
    if len(candidates)!=1 or not isinstance(candidates[0],dict):raise ValueError('Unsupported public page shape')
    b=candidates[0]
    if b['isin']!=code or b['secid']!=code:raise ValueError('Bond identity mismatch')
    now=_time(now.isoformat());updated=_time(b['updatedAt']);priced=date.fromisoformat(b['priceDate']);maturity=date.fromisoformat(b['matDate'])
    if updated>now or priced>now.date() or priced>updated.date():raise ValueError('Future public snapshot')
    if now-updated>timedelta(days=7):raise ValueError('Public reference is stale')
    currency='RUB' if b['faceUnit']=='SUR' else b['faceUnit']
    if currency!='RUB':raise ValueError('Fallback currently supports verified RUB bonds only')
    nominal=_number(b['currentFaceValue'],True);price=_number(b['price'],True)
    period=b['couponPeriodDays']
    if not isinstance(period,int) or isinstance(period,bool) or not 1<=period<=366:raise ValueError('Invalid coupon period')
    for key in ('floatingCoupon','hasOffer','hasAmortization'):
        if not isinstance(b[key],bool):raise ValueError('Unknown bond terms')
    if b.get('offerDate'):date.fromisoformat(b['offerDate'])
    if not isinstance(b.get('offers'),list) or not isinstance(b.get('amortizations'),list):raise ValueError('Unknown principal/offer schedule')
    if not b['hasOffer'] and (b.get('offerDate') or b['offers']):raise ValueError('Inconsistent offer terms')
    for principal in b['amortizations']:
        day=date.fromisoformat(principal['date']);_number(principal['value'],True)
        if day>maturity or (day<maturity and not b['hasAmortization']):raise ValueError('Inconsistent amortization terms')
    rows={}
    for item in b['coupons']:
        day=date.fromisoformat(item['date']);unit=str(_number(item['value'],True)) if item['value'] is not None else None
        if day>maturity:raise ValueError('Coupon beyond maturity')
        row=dict(day=day.isoformat(),record_date=None,unit=unit,currency=currency,secid=code,isin=code,date_estimated=False)
        if day.isoformat() in rows and rows[day.isoformat()]!=row:raise ValueError('Conflicting coupon schedule')
        rows[day.isoformat()]=row
    if not rows:raise ValueError('Empty coupon source')
    nearest=date.fromisoformat(b['nextCouponDate'])
    if nearest.isoformat() not in rows:raise ValueError('Missing explicitly stated next coupon')
    if not b['floatingCoupon'] and not b['hasOffer'] and max(rows)!=maturity.isoformat():raise ValueError('Truncated fixed coupon schedule')
    return dict(version=VERSION,code=code,url='https://nettobond.ru/bond/'+code,provider='NettoBond / данные MOEX ISS',
       source_sha256=hashlib.sha256(html.encode('utf8')).hexdigest(),fetched_at=now.isoformat(),updated_at=updated.isoformat(),
       currency=currency,nominal=str(nominal),price_percent=str(price),price_rub=str(nominal*price/100),price_date=priced.isoformat(),
       maturity_date=maturity.isoformat(),coupon_type='Плавающий' if b['floatingCoupon'] else 'Фиксированный',
       coupon_period_days=period,coupon_frequency=round(365/period),coupon_rub=str(_number(b['couponValue'],True)),
       coupon_percent=str(_number(b['couponPercent'],True)) if b['couponPercent'] is not None else None,
       offer=b['hasOffer'],offer_date=b.get('offerDate'),amortization=b['hasAmortization'],rows=[rows[k] for k in sorted(rows)])

def coupon_cache(reference):
    rows=[dict(r) for r in reference['rows']]
    # Scenario dates only; an unknown fixed coupon after a dated offer stays unknown here.
    # The projection separately labels the unchanged-coupon assumption; no nominal reset is crossed.
    plain_float=reference['coupon_type']=='Плавающий' and not reference['offer']
    fixed_offer=reference['coupon_type']=='Фиксированный' and reference['offer'] and reference.get('offer_date')
    if (plain_float or fixed_offer) and not reference['amortization']:
        day=date.fromisoformat(rows[-1]['day']);end=date.fromisoformat(reference['maturity_date'])
        while day+timedelta(days=reference['coupon_period_days'])<=end:
            day+=timedelta(days=reference['coupon_period_days'])
            rows.append(dict(day=day.isoformat(),record_date=None,unit=None,currency=reference['currency'],
                             isin=reference['code'],secid=reference['code'],date_estimated=True))
            if len(rows)>1000:raise ValueError('Scenario schedule limit')
    return dict(version=VERSION,code=reference['code'],url=reference['url'],provider=reference['provider'],
                fetched_at=reference['fetched_at'],complete=True,rows=rows,reference=reference)

def fetch_reference(code,session=None):
    import requests
    if not re.fullmatch('[A-Z]{2}[A-Z0-9]{10}',code):raise ValueError('Fallback requires exact ISIN')
    if session is None:
        with requests.Session() as owned:return fetch_reference(code,owned)
    response=session.get('https://nettobond.ru/bond/'+code,timeout=(5,15),verify=True)
    response.raise_for_status()
    if len(response.content)>4*1024*1024:raise ValueError('Public page too large')
    return parse_page(response.content.decode('utf8'),code,datetime.now(timezone.utc))

def fetch_schedule(code):
    from .published_coupons import fetch_coupon_schedule
    try:return fetch_coupon_schedule(code)
    except Exception:
        # Preserves HTTPS and exact identity; failed fallback leaves the last good cache intact.
        return coupon_cache(fetch_reference(code))
