"""Dated official CBR quotes. Derived cache only; never changes broker cash."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
import hashlib
import json
import os
import tempfile
from xml.etree import ElementTree

CBR_URL='https://www.cbr.ru/scripts/XML_daily.asp'


def positive(value):
    result=Decimal(str(value).replace(' ','').replace('\xa0','').replace(',','.'))
    if not result.is_finite() or result<=0:raise ValueError('Invalid FX quote')
    return result


@dataclass(frozen=True)
class FxBook:
    effective_date:date
    fetched_at:str
    rates:object
    source:str=CBR_URL
    raw_hash:str=''

    def __post_init__(self):
        normalized={str(k).upper():positive(v) for k,v in self.rates.items()}
        if normalized.get('RUB')!=Decimal(1):raise ValueError('RUB base must be one')
        if any(len(k)!=3 or not k.isascii() or not k.isalpha() for k in normalized):raise ValueError('Invalid currency')
        stamp=datetime.fromisoformat(self.fetched_at)
        if stamp.tzinfo is None:raise ValueError('FX fetch time must be timezone aware')
        if self.source!=CBR_URL:raise ValueError('Unexpected FX source')
        object.__setattr__(self,'rates',MappingProxyType(normalized))

    def convert(self,amount,currency):
        amount=Decimal(str(amount))
        if not amount.is_finite():raise ValueError('Invalid amount')
        code=str(currency or '').upper()
        rate=self.rates.get('RUB' if code=='SUR' else code)
        return None if rate is None else amount*rate


def parse_cbr(raw,requested_day,fetched_at):
    if len(raw)>1024*1024 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('Invalid FX XML')
    root=ElementTree.fromstring(raw)
    if root.tag!='ValCurs':raise ValueError('Unexpected CBR document')
    day=datetime.strptime(root.attrib['Date'],'%d.%m.%Y').date()
    if day>requested_day:raise ValueError('Future FX effective date')
    rates={'RUB':Decimal(1)}
    for item in root.findall('Valute'):
        code=(item.findtext('CharCode') or '').strip().upper()
        if code in rates:raise ValueError('Duplicate currency')
        nominal=positive(item.findtext('Nominal'))
        if nominal!=nominal.to_integral_value():raise ValueError('Invalid quote nominal')
        rates[code]=positive(item.findtext('Value'))/nominal
    if len(rates)<2:raise ValueError('Empty CBR quote set')
    return FxBook(day,fetched_at.isoformat(),rates,raw_hash=hashlib.sha256(raw).hexdigest())


def fetch_book(day=None):
    from services.http_client import get
    day=day or date.today()
    response=get(CBR_URL,params={'date_req':day.strftime('%d/%m/%Y')})
    try:
        response.raise_for_status()
        return parse_cbr(response.content,day,datetime.now(timezone.utc))
    finally:response.close()


def load_book(path,*,as_of=None):
    try:
        data=json.loads(Path(path).read_text(encoding='utf8'))
        if data['schema']!=1:raise ValueError('Unsupported FX cache')
        book=FxBook(date.fromisoformat(data['effective_date']),data['fetched_at'],data['rates'],data['source'],data['raw_hash'])
        if book.effective_date>(as_of or date.today()):raise ValueError('Future FX cache')
        return book
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError):return None


def save_book(path,book):
    """One writer per profile controller. Atomic replacement, retain last good on failure."""
    path=Path(path);previous=load_book(path)
    if previous and previous.effective_date>book.effective_date:raise ValueError('FX date would move backwards')
    path.parent.mkdir(parents=True,exist_ok=True)
    data=dict(schema=1,effective_date=book.effective_date.isoformat(),fetched_at=book.fetched_at,rates={k:str(v) for k,v in book.rates.items()},source=book.source,raw_hash=book.raw_hash)
    name=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,prefix='.fx-',suffix='.tmp',delete=False) as stream:
            name=stream.name;json.dump(data,stream,ensure_ascii=False);stream.flush();os.fsync(stream.fileno())
        os.replace(name,path);name=None
    finally:
        if name is not None:Path(name).unlink(missing_ok=True)


def profile_fx_path(data_dir):return Path(data_dir)/'market-cache'/'cbr-rates.json'
