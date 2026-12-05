"""Public market data by date for portfolio history.

Only generic calendar dates are sent to the exchange and central bank.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import gzip
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from xml.etree import ElementTree

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

ZERO = Decimal(0)
BOARDS = {'shares': ('TQBR', 'TQTF', 'TQTD', 'TQPI', 'TQIF', 'TQDE', 'TQTE', 'TQTS', 'TQNE'),
          'bonds': ('TQOB', 'TQCB', 'TQIR', 'TQOD', 'TQOE', 'TQUD', 'TQOY')}
MOEX = 'https://iss.moex.com/iss/history/engines/stock/markets'


def decimal(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).replace(' ', '').replace('\xa0', '').replace(',', '.'))
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def read_json(session, url, params):
    response = session.get(url, params=params, timeout=request_timeout(session), allow_redirects=False)
    response.raise_for_status()
    return response.json(parse_float=Decimal)


def history(session, market, day):
    url = f'{MOEX}/{market}/securities.json'
    fields = 'BOARDID,TRADEDATE,SECID,CLOSE,LEGALCLOSEPRICE,CURRENCYID,TRADINGSESSION,FACEVALUE,FACEUNIT,ACCINT'
    params = {'date': day.isoformat(), 'iss.meta': 'off', 'iss.only': 'history,history.cursor',
              'history.columns': fields}
    by_code = defaultdict(list)
    for offset in range(0, 8000, 100):
        page = read_json(session, url, {**params, 'start': offset})
        table = page['history']
        for raw in table['data']:
            row = dict(zip(table['columns'], raw))
            if row['BOARDID'] not in BOARDS[market]:
                continue
            if row['TRADEDATE'] != day.isoformat() or row.get('TRADINGSESSION') not in (None, 3):
                continue
            if (decimal(row.get('CLOSE')) or decimal(row.get('LEGALCLOSEPRICE')) or ZERO) > 0:
                by_code[row['SECID']].append(row)
        if len(table['data']) < 100:
            return by_code
    raise ValueError('Unfinished exchange history pagination')


def fx_rates(session, day):
    response = session.get('https://www.cbr.ru/scripts/XML_daily.asp',
                           params={'date_req': day.strftime('%d/%m/%Y')}, timeout=request_timeout(session), allow_redirects=False)
    response.raise_for_status()
    root = ElementTree.fromstring(response.content)
    effective = date.fromisoformat('-'.join(reversed(root.attrib['Date'].split('.'))))
    if not 0 <= (day - effective).days <= 10:
        raise ValueError('CBR rate date mismatch')
    return {'RUB': Decimal(1), 'SUR': Decimal(1),
            **{item.findtext('CharCode'): decimal(item.findtext('Value')) / decimal(item.findtext('Nominal'))
               for item in root.findall('Valute')}}


def unit_value(market, rows, rates):
    prices = []
    for row in rows:
        close = decimal(row.get('CLOSE')) or decimal(row.get('LEGALCLOSEPRICE'))
        code = row.get('CURRENCYID')
        face = decimal(row.get('FACEVALUE'))
        coupon = decimal(row.get('ACCINT'))
        if code not in rates or close is None:
            continue
        if market == 'bonds':
            face_unit = row.get('FACEUNIT')
            if face is None or face_unit not in rates or coupon is None or face <= 0 or coupon < 0:
                continue
            value = close * face * rates[face_unit] / 100 + coupon * rates[code]
        else:
            value = close * rates[code]
        prices.append((BOARDS[market].index(row['BOARDID']), value))
    if not prices:
        return None
    rank = min(p[0] for p in prices)
    best = {v for r, v in prices if r == rank}
    return next(iter(best)) if len(best) == 1 else None


def request_timeout(session):
    deadline = getattr(session, '_history_deadline', None)
    if deadline is None:
        return 5, 12
    remaining = deadline - monotonic()
    if remaining < 0.25:
        raise TimeoutError('Public market time budget exhausted')
    return min(4, remaining / 2), min(7, remaining / 2)


def cache_day(folder, day, *, deadline=None):
    target = folder / f'{day}.json.gz'
    if target.exists():
        return
    with requests.Session() as session:
        session.trust_env = False
        session._history_deadline = deadline
        if deadline is None:
            session.mount('https://', HTTPAdapter(max_retries=Retry(total=2, backoff_factor=0.5,
                                                                   status_forcelist=(429, 502, 503, 504))))
        rates = fx_rates(session, day)
        tables = {market: history(session, market, day) for market in BOARDS}
    with NamedTemporaryFile(dir=folder, delete=False) as handle:
        temp = Path(handle.name)
    try:
        with gzip.open(temp, 'wt', encoding='utf8') as handle:
            json.dump({'rates': rates, 'quotes': tables}, handle, default=str)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def read_market(folder, day):
    path = folder / f'{day}.json.gz'
    if not path.exists():
        return None
    with gzip.open(path, 'rt', encoding='utf8') as handle:
        return json.load(handle)


def update_recent_months(folder, today, *, budget=28):
    """Catch up on public quotes through the earliest month in the local market archive."""
    deadline = monotonic() + budget
    month_end = today.replace(day=1) - timedelta(days=1)
    oldest = month_end.replace(day=1) - timedelta(days=1)
    for path in folder.glob('????-??-??.json.gz'):
        try:
            oldest = min(oldest, date.fromisoformat(path.name[:10]))
        except ValueError:
            continue
    oldest = oldest.replace(day=1)
    while month_end >= oldest:
        for offset in range(8):
            trading_day = month_end - timedelta(days=offset)
            cache_day(folder, trading_day, deadline=deadline)
            if any(read_market(folder, trading_day)['quotes'].values()):
                break
        else:
            raise ValueError('No public closing prices in the calendar window')
        month_end = month_end.replace(day=1) - timedelta(days=1)
