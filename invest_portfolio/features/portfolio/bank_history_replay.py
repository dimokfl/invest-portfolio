"""Reconstruct month ends from published read-only T-Bank account operations."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import re
from sqlite3 import Error as DatabaseError
from xml.etree.ElementTree import ParseError

from requests import RequestException, get as http_get

from .api_portfolio_history import (CASH_CONTROL_FILE, ENTROPY, FILENAME, load_cash_controls,
                                    load_confirmed_absences, load_empty_openings, load_position_controls,
                                    load_redemption_controls, load_repo_controls,
                                    load_sealed, load_settlement_controls, save_api_valuations,
                                    save_sealed)
from .bank_view import MOSCOW_TIME, ZERO, bank_money, event_asset_kind, quantity
from .historical_market import BOARDS, read_market, unit_value, update_recent_months
from ._cash40.tinvest_sync import checked_directory
from ._cash40.tinvest_readonly import BrokerReadError, validate_decimal


TRADES = {'BUY': 1, 'SELL': -1, 'INPUT_SECURITIES': 1, 'OUTPUT_SECURITIES': -1}
SECURITIES = {'share', 'etf', 'bond'}
FX_PAIRS = {
    ('USD000UTSTOM', 'CETS'): 'USD',
    ('USD000UTSTOM', 'CNGD'): 'USD',
    ('USD000UTSTOM', 'CNGDOTC'): 'USD',
    ('USD000000TOD', 'CETS'): 'USD',
    ('EUR_RUB__TOM', 'CETS'): 'EUR',
    ('CNYRUB_TOM', 'CETS'): 'CNY',
}
CASH_EVENTS = {'INPUT', 'OUTPUT', 'INP_MULTI', 'OUT_MULTI', 'TRACK_MFEE', 'TRACK_PFEE', 'DIVIDEND',
               'COUPON', 'BROKER_FEE', 'SERVICE_FEE', 'MARGIN_FEE', 'ACCRUING_VARMARGIN',
               'WRITING_OFF_VARMARGIN', 'BOND_REPAYMENT', 'BOND_REPAYMENT_FULL', 'OVERNIGHT',
               'OPTION_EXPIRATION', 'FUTURE_EXPIRATION', 'TAX', 'DIVIDEND_TAX', 'BENEFIT_TAX',
               'TAX_CORRECTION', 'BOND_TAX', 'TAX_PROGRESSIVE', 'DIVIDEND_TAX_PROGRESSIVE',
               'BOND_TAX_PROGRESSIVE', 'BENEFIT_TAX_PROGRESSIVE', 'TAX_CORRECTION_PROGRESSIVE',
               'TAX_CORRECTION_COUPON', 'CASH_FEE', 'OTHER_FEE'}
MARKET_CACHE = 'public-monthly-market'
ISIN = re.compile('[A-Z]{2}[A-Z0-9]{10}')
# TMON@ is the broker's SPB listing of the same T-Capital fund unit as MOEX TMON (RU000A106DL2).
REVIEWED_MARKET_ALIASES = {('etf', 'TMON@', 'SPBRU'): 'TMON'}
# SPB's instrument specification confirms the bond's USD face value and percent price.
SPB_BOND = ('bond', 'SIBN6P3', 'SPBRUBND')  # RU000A10CLW5
SPB_QUOTES = 'historical-spb-bond-quotes.dpapi'
SPB_ENTROPY = b'InvestFolio.history.SIBN6P3.v1'
SHARE_QUOTES = 'historical-foreign-share-quotes.dpapi'
SHARE_ENTROPY = b'InvestFolio.history.foreign.shares.v1'
INSTRUMENT_UID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
FOREIGN_SHARE_BOARDS = {'SPBXM', 'SPBRU_OTC'}
# The broker's pre-spin-off candles for AT&T are adjusted and disagree with USD fills.
ADJUSTED_FOREIGN_SERIES = {('share', 'T', 'SPBXM')}
# Primary-listing closes, in USD, on 2021-12-31. AT&T is pre-WarnerMedia distribution.
LISTING_CLOSE_DAY = date(2021, 12, 31)
# https://cbr.ru/eng/currency_base/daily/?UniDbQuery.Posted=True&UniDbQuery.To=31.12.2021
LISTING_CLOSE_USD_RUB = Decimal('74.2926')
LISTING_CLOSES = {
    # https://www.sec.gov/Archives/edgar/data/1114446/000111444622000284/tc7056010f_1fwp.htm
    ('share', 'T', 'SPBXM'): (frozenset({'BBG000BSJK37'}), Decimal('24.60')),
    # https://www.sec.gov/Archives/edgar/data/1747009/000110465922027312/tm223505-1_def14a.htm
    ('share', 'US2946001011', 'MFBTB'): (frozenset({'US2946001011'}), Decimal('10.34')),
    # https://www.imperialoil.ca/-/media/Imperial/Files/2022-SEC/2021-FORM-10K-FILED-Feb-23-2022.pdf
    ('share', 'US30231G1022', 'T00TB'): (frozenset({'TCSB231G1022', 'TCSF231G1022'}), Decimal('61.19')),
}
MISSING_LISTING_PRICE_REASONS = {
    'Цена API скорректирована после выделения WarnerMedia',
    'Нет подтверждённой цены Т-Банка на дату оценки',
    'Для этой площадки или типа актива нужен другой источник цены',
}
OPTION_QUOTES = 'historical-moex-premium-options.dpapi'
OPTION_ENTROPY = b'InvestFolio.history.moex.premium.options.v1'
# T-Bank identifies these six series as MOEX premium options. Verify the conversion
# factor against actual RUB trade postings, which also detects API quantity units.
REVIEWED_PREMIUM_OPTIONS = {'GZ125CH5A': (date(2025, 8, 6), 1),
                            **{ticker: (date(2026, 6, 19), 100) for ticker in
                               ('Si77CF6', 'Si81.5CF6', 'Si81CF6', 'Si82CF6', 'Si76.5CF6')}}


def market_day(timestamp):
    return datetime.fromisoformat(timestamp).astimezone(MOSCOW_TIME).date()


def months(opened, through):
    month = opened.replace(day=1)
    while True:
        next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        if next_month > through:
            return
        yield next_month - timedelta(days=1)
        month = next_month


def bond_aliases(rows):
    issues = defaultdict(set)
    kinds = defaultdict(set)
    for row in rows:
        uid, ticker = row.get('instrumentUid'), row.get('ticker') or ''
        kind = event_asset_kind(row)
        if uid:
            if kind and kind != 'unspecified':
                kinds[uid].add(kind)
            if kind == 'bond' and ISIN.fullmatch(ticker):
                issues[uid].add(ticker)
    return {uid: 'bond:' + next(iter(values)) for uid, values in issues.items()
            if len(values) == 1 and kinds[uid] == {'bond'}}


def replay(snapshot):
    coverage = snapshot.get('history_coverage', {})
    if (not snapshot.get('pagination_complete') or not coverage.get('receipts_valid')
            or snapshot.get('identity_quarantine')):
        raise ValueError('Unverified operation coverage')
    opened, through = (market_day(coverage[key]) for key in ('origin', 'target'))
    payments, positions = Counter(), Counter()
    identifiers, seen, unsafe, currency_seen = {}, {}, {}, {}
    events = []
    redeemed = {}
    aliases = bond_aliases((*snapshot['operations'], *snapshot['portfolio']['positions']))
    for row in snapshot['operations']:
        state = row.get('state')
        if state in ('OPERATION_STATE_CANCELED', 'OPERATION_STATE_PROGRESS') and not int(row.get('quantityDone') or 0):
            continue
        if state != 'OPERATION_STATE_EXECUTED':
            raise ValueError('An unsupported operation state needs reconciliation')
        day = market_day(row['date'])
        if not opened <= day <= through:
            raise ValueError('Operation dates outside broker coverage')
        event = row['type'].removeprefix('OPERATION_TYPE_')
        uid, kind = row.get('instrumentUid'), event_asset_kind(row)
        uid = aliases.get(uid, uid)
        if event in TRADES and kind != 'currency':
            if not uid:
                raise ValueError('No identity for an executed asset movement')
            ticker = str(row.get('ticker') or '')
            board = str(row.get('classCode') or '')
            seen.setdefault(uid, day)
            identifiers.setdefault(uid, set()).add((kind, ticker, board))
        if event == 'BOND_REPAYMENT_FULL' and uid:
            redeemed.setdefault(uid, []).append(day)
        events.append((day, event, uid, kind, row))
    ends = {}
    through_days = iter(months(opened, through))
    cutoff = next(through_days, None)

    def take(day):
        ends[day] = (dict(positions), dict(payments))

    for day, event, uid, kind, row in sorted(events, key=lambda event: datetime.fromisoformat(event[4]['date'])):
        while cutoff is not None and cutoff < day:
            take(cutoff)
            cutoff = next(through_days, None)
        currency, amount = bank_money(row.get('payment'))
        if currency is None or amount is None:
            raise ValueError('Unsupported payment')
        if kind != 'futures' or event not in TRADES:
            payments[currency] += amount
            if amount:
                currency_seen.setdefault(currency, day)
        if kind == 'currency' and event in ('BUY', 'SELL') and currency == 'RUB':
            bought = FX_PAIRS.get((row.get('ticker'), row.get('classCode')))
            count = int(row.get('quantityDone') or 0)
            if bought and count > 0 and amount * TRADES[event] < 0:
                payments[bought] += count * TRADES[event]
                currency_seen.setdefault(bought, day)
        if event in TRADES and kind != 'currency':
            count = int(row.get('quantityDone') or 0)
            if count <= 0:
                unsafe.setdefault(uid, day)
            else:
                positions[uid] += TRADES[event] * count
        elif event == 'BOND_REPAYMENT_FULL':
            if not uid:
                raise ValueError('Unidentified full redemption')
            if day == max(redeemed[uid]):
                positions[uid] = ZERO
        elif event in ('OPTION_EXPIRATION', 'FUTURE_EXPIRATION') and uid:
            count = int(row.get('quantity') or 0)
            held = positions[uid]
            if count > 0 and abs(held) >= count:
                positions[uid] -= count if held > 0 else -count
            else:
                unsafe.setdefault(uid, day)
        elif event not in CASH_EVENTS and event not in TRADES:
            raise ValueError('Unrecognized executed operation type')
    while cutoff is not None:
        take(cutoff)
        cutoff = next(through_days, None)

    actual, position_ids = Counter(), set()
    for row in snapshot['portfolio']['positions']:
        if row.get('instrumentType') == 'currency':
            continue
        uid = row.get('instrumentUid')
        if not uid or (count := quantity(row.get('quantity'))) is None or uid in position_ids:
            raise ValueError('Ambiguous current bank position')
        position_ids.add(uid)
        actual[aliases.get(uid, uid)] += count
    for uid in positions.keys() | actual.keys():
        if positions[uid] != actual.get(uid, ZERO):
            unsafe[uid] = seen.get(uid, opened)
    cash_now = {}
    for entry in snapshot.get('positions', {}).get('money', ()):
        code, amount = bank_money(entry)
        if code is not None:
            if code in cash_now:
                raise ValueError('Ambiguous current broker cash balance')
            cash_now[code] = amount
    cash_gaps = {code: currency_seen.get(code, opened) for code in payments.keys() | cash_now.keys()
                 if code not in cash_now and bool(payments[code])
                 or code in cash_now and payments[code] != cash_now[code]}
    return opened, ends, identifiers, unsafe, cash_gaps, redeemed


def cash_corrections(ends, controls):
    """Confirm offsets only at anchors and across spans whose net movements agree."""
    result = {}
    for currency in {code for values in controls.values() for code in values}:
        anchors = [(day, Decimal(values[currency]) - ends[day][1].get(currency, ZERO))
                   for day, values in sorted(controls.items()) if day in ends and currency in values]
        for day, delta in anchors:
            result.setdefault(day, {})[currency] = delta
        for (left, opening), (right, closing) in zip(anchors, anchors[1:]):
            if opening == closing:
                for day in ends:
                    if left < day < right:
                        result.setdefault(day, {})[currency] = opening
    return result


def historical_bond_quote(reader, day):
    def query(method, first, last, **fields):
        return reader._read(method, dict(instrumentId='SIBN6P3_SPBRUBND', **{
            'from': f'{first}T00:00:00Z', 'to': f'{last}T00:00:00Z', **fields}))

    def number(raw):
        validate_decimal(raw)
        if not isinstance(raw, dict):
            raise ValueError('Missing historical quotation')
        return Decimal(raw.get('units', 0)) + Decimal(raw.get('nano', 0)) / 1_000_000_000

    candles = query('MarketDataService/GetCandles', day - timedelta(days=7), day + timedelta(days=1),
                    interval='CANDLE_INTERVAL_DAY', candleSourceType='CANDLE_SOURCE_EXCHANGE')['candles']
    closes = {(when, number(candle['close'])) for candle in candles
              if candle.get('isComplete') is True and 0 <= (day - (when := market_day(candle['time']))).days <= 7}
    if not closes:
        return None
    latest = max(when for when, _ in closes)
    candidates = {close for when, close in closes if when == latest}
    if len(candidates) != 1:
        return None
    accruals = query('InstrumentsService/GetAccruedInterests', day, day + timedelta(days=1))['accruedInterests']
    accrued = {(number(row['nominal']), number(row['value'])) for row in accruals
               if market_day(row['date']) == day}
    if len(accrued) != 1:
        return None
    face, interest = next(iter(accrued))
    record = {'day': str(day), 'price_day': str(latest), 'close': str(candidates.pop()),
              'face': str(face), 'interest': str(interest)}
    bond_quote_amount(record)
    return record


def bond_quote_amount(row):
    day, priced = (date.fromisoformat(row[key]) for key in ('day', 'price_day'))
    close, face, interest = (Decimal(row[key]) for key in ('close', 'face', 'interest'))
    if ((day + timedelta(days=1)).day != 1 or not 0 <= (day - priced).days <= 7
            or not 0 < close < 1000 or face != 100 or not 0 <= interest < face):
        raise ValueError('Invalid historical SIBN6P3 quote')
    return close * face / 100 + interest


def load_bond_quotes(path):
    try:
        return {date.fromisoformat(row['day']): row for row in load_sealed(path, SPB_ENTROPY)
                if bond_quote_amount(row) > 0}
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError):
        return {}


def historical_share_quotes(reader, uid, ticker, dates):
    if not INSTRUMENT_UID.fullmatch(uid):
        return []
    method = 'InstrumentsService/GetInstrumentBy'
    instrument = reader._read(method, {'idType': 'INSTRUMENT_ID_TYPE_UID', 'id': uid})['instrument']
    if (instrument.get('uid') != uid or instrument.get('ticker') != ticker
            or instrument.get('classCode') not in FOREIGN_SHARE_BOARDS
            or instrument.get('instrumentType') != 'share' or str(instrument.get('currency')).upper() != 'USD'
            or not ISIN.fullmatch(str(instrument.get('isin') or ''))):
        return []
    first, last = min(dates) - timedelta(days=7), max(dates) + timedelta(days=1)
    candles = reader._read('MarketDataService/GetCandles', {
        'instrumentId': uid, 'interval': 'CANDLE_INTERVAL_DAY', 'from': f'{first}T00:00:00Z',
        'to': f'{last}T00:00:00Z',
    })['candles']
    by_day = defaultdict(set)
    for candle in candles:
        if candle.get('isComplete') is not True:
            continue
        priced = market_day(candle['time'])
        raw = candle['close']
        validate_decimal(raw)
        close = quantity(raw)
        if first <= priced <= last and close is not None and 0 < close < 10**8:
            by_day[priced].add(close)
    results = []
    for day in dates:
        recent = [priced for priced in by_day if 0 <= (day - priced).days <= 7]
        if not recent:
            continue
        latest = max(recent)
        if len(by_day[latest]) == 1:
            results.append({'uid': uid, 'ticker': ticker, 'day': str(day), 'priced': str(latest),
                            'close_usd': str(next(iter(by_day[latest])))})
    return results


def load_share_quotes(path):
    try:
        quotes = {}
        for row in load_sealed(path, SHARE_ENTROPY):
            day, priced = (date.fromisoformat(row[key]) for key in ('day', 'priced'))
            uid, ticker = row['uid'], row['ticker']
            price = Decimal(row['close_usd'])
            key = uid, ticker, day
            if (not INSTRUMENT_UID.fullmatch(uid) or not re.fullmatch(r'[A-Z0-9.-]{1,30}', ticker)
                    or not 0 <= (day - priced).days <= 7 or not 0 < price < 10**8 or key in quotes):
                raise ValueError('Invalid foreign share historical price')
            quotes[key] = row
        return quotes
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError):
        return {}


def update_share_quotes(broker, snapshots, cache, saved):
    for local, snapshot in snapshots:
        try:
            _, ends, identifiers, unsafe, _, _ = replay(snapshot)
        except (ValueError, KeyError, ArithmeticError, TypeError):
            continue
        wanted = []
        for uid, bindings in identifiers.items():
            if len(bindings) != 1 or not INSTRUMENT_UID.fullmatch(uid):
                continue
            kind, ticker, board = next(iter(bindings))
            if kind != 'share' or board not in FOREIGN_SHARE_BOARDS or (kind, ticker, board) in ADJUSTED_FOREIGN_SERIES:
                continue
            dates = tuple(day for day, (positions, _) in ends.items()
                          if positions.get(uid) and day < unsafe.get(uid, date.max)
                          and (uid, ticker, day) not in saved)
            if dates:
                wanted.append((uid, ticker, dates))
        if not wanted:
            continue
        try:
            records = broker.read_historical_share_quotes(local, wanted)
        except (BrokerReadError, ValueError, OSError, TypeError, KeyError, ArithmeticError):
            continue
        if records:
            saved.update({(row['uid'], row['ticker'], date.fromisoformat(row['day'])): row for row in records})
            save_sealed(cache, list(saved.values()), SHARE_ENTROPY)


def option_quote_value(row):
    ticker = row['ticker']
    expiration, expected_multiplier = REVIEWED_PREMIUM_OPTIONS[ticker]
    day, priced = (date.fromisoformat(row[key]) for key in ('day', 'priced'))
    price = Decimal(row['settlement'])
    if (day >= expiration or not 0 <= (day - priced).days <= 4
            or not price.is_finite() or not 0 < price < 10**8):
        raise ValueError('Invalid MOEX premium option settlement')
    return price * expected_multiplier


def load_option_quotes(path):
    try:
        return {(row['ticker'], date.fromisoformat(row['day'])): option_quote_value(row)
                for row in load_sealed(path, OPTION_ENTROPY)}
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError):
        return {}


def premium_option_matches(snapshot, uid, ticker):
    _, multiplier = REVIEWED_PREMIUM_OPTIONS[ticker]
    prices = []
    for op in snapshot['operations']:
        if (op.get('instrumentUid') != uid or op.get('ticker') != ticker
                or op.get('type') not in ('OPERATION_TYPE_BUY', 'OPERATION_TYPE_SELL')
                or op.get('state') != 'OPERATION_STATE_EXECUTED'):
            continue
        currency, payment = bank_money(op.get('payment'))
        price_currency, price = bank_money(op.get('price'))
        count = Decimal(op.get('quantityDone') or 0)
        if currency == price_currency == 'RUB' and count > 0 and price and payment:
            prices.append(abs(payment) == price * count * multiplier)
    return bool(prices) and all(prices)


def update_option_quotes(snapshots, cache):
    try:
        saved = load_sealed(cache, OPTION_ENTROPY)
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError):
        saved = []
    existing = load_option_quotes(cache)
    if not existing:
        saved = []
    requested = set()
    for _, snapshot in snapshots:
        try:
            _, ends, identifiers, unsafe, _, _ = replay(snapshot)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            continue
        for uid, bindings in identifiers.items():
            if len(bindings) != 1 or uid in unsafe:
                continue
            kind, ticker, board = next(iter(bindings))
            if (kind, board) != ('option', 'SPBOPT') or ticker not in REVIEWED_PREMIUM_OPTIONS:
                continue
            expiration, _ = REVIEWED_PREMIUM_OPTIONS[ticker]
            if premium_option_matches(snapshot, uid, ticker):
                requested.update((ticker, day) for day, (positions, _) in ends.items()
                                 if day < expiration and positions.get(uid) and (ticker, day) not in existing)
    for ticker, day in sorted(requested)[:8]:
        try:
            response = http_get(f'https://iss.moex.com/iss/history/engines/futures/markets/options/securities/{ticker}.json',
                                params={'from': str(day - timedelta(days=4)), 'till': str(day), 'iss.meta': 'off',
                                        'iss.only': 'history', 'history.columns': 'BOARDID,TRADEDATE,SECID,SETTLEPRICE'},
                                timeout=(3, 4), allow_redirects=False)
            response.raise_for_status()
            history = response.json(parse_float=Decimal)['history']
            candidates = defaultdict(set)
            for board, priced, secid, amount in history['data']:
                if board == 'ROPD' and secid == ticker and amount is not None:
                    record = {'ticker': ticker, 'day': str(day), 'priced': priced, 'settlement': str(amount)}
                    option_quote_value(record)
                    candidates[priced].add(str(amount))
            latest = max(candidates, default=None)
            if latest is not None and len(candidates[latest]) == 1:
                saved.append({'ticker': ticker, 'day': str(day), 'priced': latest,
                              'settlement': next(iter(candidates[latest]))})
        except (RequestException, KeyError, TypeError, ValueError, ArithmeticError):
            continue
    if len(saved) > len(existing):
        save_sealed(cache, saved, OPTION_ENTROPY)


def update_bond_quotes(broker, snapshots, cache, saved):
    requested = {}
    for local, snapshot in snapshots:
        try:
            _, ends, identities, unsafe, _, _ = replay(snapshot)
        except (ValueError, KeyError, ArithmeticError, TypeError):
            continue
        matches = [uid for uid, keys in identities.items() if keys == {SPB_BOND}]
        if len(matches) != 1:
            continue
        uid = matches[0]
        for day, (positions, _) in ends.items():
            if positions.get(uid) and uid not in unsafe and day not in saved:
                requested.setdefault(local, []).append(day)
    for local, days in requested.items():
        try:
            quotes = broker.read_historical_bond_quotes(local, sorted(set(days), reverse=True)[:4])
        except (BrokerReadError, ValueError, OSError, TypeError, KeyError, ArithmeticError):
            continue
        if quotes:
            saved.update({date.fromisoformat(quote['day']): quote for quote in quotes})
            save_sealed(cache, list(saved.values()), SPB_ENTROPY)
        break


def confirmed_redemptions(snapshot, controls):
    """Reapply only when the refreshed bank postings match the statement installments."""
    if not controls:
        return {}
    aliases = bond_aliases((*snapshot['operations'], *snapshot['portfolio']['positions']))
    credits = defaultdict(list)
    for event in snapshot['operations']:
        if (event.get('type') == 'OPERATION_TYPE_BOND_REPAYMENT_FULL'
                and event.get('state') == 'OPERATION_STATE_EXECUTED'):
            uid = aliases.get(event.get('instrumentUid'))
            if uid:
                currency, amount = bank_money(event.get('payment'))
                credits[uid].append((market_day(event['date']), currency, amount))
    result = {}
    for day, (uid, count, currency, payments) in controls.items():
        observed = Counter(credits[uid])
        expected = Counter((booked, currency, amount) for booked, amount in payments)
        if observed == expected:
            remaining = sum(amount for booked, amount in payments if booked > day)
            if remaining > 0:
                result[day] = (uid, count, currency, remaining)
    return result


def settlement_matches(identifiers, positions, unavailable, expected):
    matches = defaultdict(list)
    for uid, identities in identifiers.items():
        asset = {(kind, ticker) for kind, ticker, _ in identities}
        if len(asset) == 1:
            matches[next(iter(asset))].append(uid)
    for instrument, count in expected.items():
        uids = matches[instrument]
        if len(uids) != 1 or uids[0] in unavailable or positions.get(uids[0], ZERO) != count:
            return False
    return True


def value_months(snapshot, market_cache, controls=None, empty_openings=(), *, confirmed_absences=None,
                 bond_quotes=None, repo_controls=None, redemption_controls=None, settlement_controls=None,
                 position_controls=None, share_quotes=None, option_quotes=None):
    opened, ends, identifiers, unsafe, cash_gaps, redeemed = replay(snapshot)
    account = sha256(snapshot['account_id'].encode()).hexdigest()
    corrections = cash_corrections(ends, controls or {})
    confirmed_absences = confirmed_absences or {}
    bond_quotes = bond_quotes or {}
    repo_controls = repo_controls or {}
    settlement_controls = settlement_controls or {}
    position_controls = position_controls or {}
    share_quotes = share_quotes or {}
    option_quotes = option_quotes or {}
    priced_option_ids = {uid for uid, meta in identifiers.items() if len(meta) == 1
                         for kind, ticker, board in meta if (kind, board) == ('option', 'SPBOPT')
                         and ticker in REVIEWED_PREMIUM_OPTIONS and premium_option_matches(snapshot, uid, ticker)}
    receivables = confirmed_redemptions(snapshot, redemption_controls)
    identity_counts = Counter(identity for identities in identifiers.values() for identity in identities)
    current_tickers = {row.get('instrumentUid'): str(row.get('ticker') or '')
                       for row in snapshot['portfolio']['positions']}

    def instrument_label(uid):
        tickers = sorted({ticker for _, ticker, _ in identifiers.get(uid, ()) if ticker})
        label = ' / '.join(tickers) or current_tickers.get(uid)
        if not label and uid.startswith('bond:'):
            label = uid.removeprefix('bond:')
        label = label or 'Бумага без тикера'
        return ''.join(character for character in label if character.isprintable())[:150] or 'Бумага без тикера'

    for day, (positions, cash) in ends.items():
        market = read_market(market_cache, day)
        rates = {code: Decimal(value) for code, value in market['rates'].items()} if market else {'RUB': Decimal(1)}
        quotes, price_day = {}, None
        for offset in range(8):
            candidate = day - timedelta(days=offset)
            cached = market if not offset else read_market(market_cache, candidate)
            if cached is None:
                break
            if any(cached['quotes'].values()):
                quotes, price_day = cached['quotes'], candidate
                break
        unavailable_assets = {uid: 'Не сошлось количество по операциям и остаткам банка'
                              for uid, cutoff in unsafe.items() if cutoff <= day}
        unavailable_assets.update({uid: 'Части погашения проведены в разные дни'
                                   for uid, dates in redeemed.items() if min(dates) <= day < max(dates)})
        unavailable_cash = {code: 'Денежный остаток требует сверки'
                            for code, cutoff in cash_gaps.items() if cutoff <= day}
        known_components, result = 0, ZERO
        repo_adjustment = ZERO
        priced_positions = {}
        for code, amount in cash.items():
            if code in unavailable_cash:
                continue
            if code not in rates:
                if amount:
                    unavailable_cash[code] = 'Нет курса валюты на дату оценки'
                continue
            if amount:
                known_components += 1
                result += amount * rates[code]
        for uid, count in positions.items():
            if not count or uid in unavailable_assets:
                continue
            meta = identifiers.get(uid, ())
            securities = {(kind, ticker) for kind, ticker, _ in meta}
            if len(securities) != 1:
                unavailable_assets[uid] = 'Не удалось однозначно сопоставить инструмент'
                continue
            kind, ticker = next(iter(securities))
            boards = {board for _, _, board in meta}
            if kind in ('futures', 'option'):
                option = option_quotes.get((ticker, day)) if uid in priced_option_ids else None
                if option is None:
                    unavailable_assets[uid] = 'Срочный контракт требует исторической оценки'
                else:
                    known_components += 1
                    result += count * option
                continue
            venue = 'bonds' if kind == 'bond' else 'shares'
            exchange_alias = REVIEWED_MARKET_ALIASES.get((kind, ticker, next(iter(boards)))) if len(boards) == 1 else None
            eligible = kind in SECURITIES and (exchange_alias is not None or kind == 'bond' and bool(ISIN.fullmatch(ticker))
                                              or len(boards) == 1 and boards <= set(BOARDS[venue]))
            market_ticker = exchange_alias or ticker
            quote = unit_value(venue, quotes.get(venue, {}).get(market_ticker, ()), rates) if eligible else None
            if quote is None and meta == {SPB_BOND} and day in bond_quotes and 'USD' in rates:
                quote = bond_quote_amount(bond_quotes[day]) * rates['USD']
            foreign = share_quotes.get((uid, ticker, day))
            if (quote is None and foreign and kind == 'share' and boards <= FOREIGN_SHARE_BOARDS
                    and not meta & ADJUSTED_FOREIGN_SERIES and 'USD' in rates):
                quote = Decimal(foreign['close_usd']) * rates['USD']
            if quote is None:
                unavailable_assets[uid] = (
                    'Цена API скорректирована после выделения WarnerMedia' if meta & ADJUSTED_FOREIGN_SERIES
                    else 'Нет пригодной котировки в архиве Мосбиржи' if eligible
                    else 'Нет подтверждённой цены Т-Банка на дату оценки' if boards <= FOREIGN_SHARE_BOARDS
                    else 'Для этой площадки или типа актива нужен другой источник цены')
                continue
            known_components += 1
            priced_positions[uid] = count * quote
            result += priced_positions[uid]
            if repo := repo_controls.get(day):
                identity, expected, payable = repo
                if meta == {identity} and identity_counts[identity] == 1 and count == expected:
                    repo_adjustment = payable
        missing = len(unavailable_assets) + len(unavailable_cash)
        row = {'day': day.isoformat(), 'opened': opened.isoformat(), 'account': account,
               'price_day': price_day.isoformat() if price_day else None, 'missing': missing,
               'value': str(result.quantize(Decimal('0.01'))) if known_components or not missing else None}
        securities_details = [[instrument_label(uid), reason] for uid, reason in unavailable_assets.items()]
        row['details'] = sorted(securities_details + [[code, reason] for code, reason in unavailable_cash.items()])
        checked = unavailable_cash.keys() & corrections.get(day, {}).keys() & rates.keys()
        settlement_adjustment = ZERO
        settlement = settlement_controls.get(day)
        settlement_confirmed = False
        if settlement is not None:
            checked.discard('RUB')
            target, expected = settlement
            if settlement_matches(identifiers, positions, unavailable_assets, expected):
                already_counted = 'RUB' not in unavailable_cash
                settlement_adjustment = target - (cash.get('RUB', ZERO) if already_counted else ZERO)
                settlement_confirmed = True
        resolved_cash = checked | ({'RUB'} if settlement_confirmed and 'RUB' in unavailable_cash else set())
        absent = {uid for uid in unavailable_assets if uid in unsafe
                  and len(identities := identifiers.get(uid, ())) == 1
                  and all(identity in confirmed_absences.get(day, ()) and identity_counts[identity] == 1
                          for identity in identities)}
        receivable = ZERO
        resolved_assets = set(absent)
        position_adjustment = ZERO
        reviewed_positions = position_controls.get(day, {})
        for uid, meta in identifiers.items() if reviewed_positions else ():
            if len(meta) != 1 or uid in absent:
                continue
            identity, = meta
            count = position_controls.get(day, {}).get(identity)
            kind, ticker, board = identity
            venue = 'bonds' if kind == 'bond' else 'shares'
            if (count is None or identity_counts[identity] != 1 or board not in BOARDS[venue]
                    or uid not in unsafe and positions.get(uid, ZERO) == count):
                continue
            quote = unit_value(venue, quotes.get(venue, {}).get(ticker, ()), rates)
            if quote is not None:
                position_adjustment += count * quote - priced_positions.get(uid, ZERO)
                if uid in unavailable_assets:
                    resolved_assets.add(uid)
        if day in receivables:
            uid, count, currency, amount = receivables[day]
            if (uid in unavailable_assets and uid not in unsafe and positions.get(uid) == count
                    and currency in rates and (currency not in unavailable_cash or currency in resolved_cash)):
                receivable = amount * rates[currency]
                resolved_assets.add(uid)
        if resolved_cash or resolved_assets or repo_adjustment or settlement_adjustment or position_adjustment:
            adjusted = result + sum(((cash.get(code, ZERO) + corrections[day][code]) * rates[code]
                                     for code in checked), ZERO) - repo_adjustment + receivable + settlement_adjustment
            adjusted += position_adjustment
            if repo_adjustment:
                row['repo_checked'] = True
            if settlement_adjustment:
                row['settlement_checked'] = True
            if position_adjustment:
                row['positions_checked'] = True
            row['checked_cash'] = str(adjusted.quantize(Decimal('0.01')))
            row['checked_missing'] = missing - len(resolved_cash) - len(resolved_assets)
            row['checked_details'] = sorted([[instrument_label(uid), reason] for uid, reason in unavailable_assets.items()
                                             if uid not in resolved_assets] +
                                            [[code, reason] for code, reason in unavailable_cash.items() if code not in resolved_cash])
        if (day in empty_openings and not any(positions.values()) and not any(cash.values())
                and all(market_day(event['date']) > day for event in snapshot['operations'])):
            row.update(checked_cash='0.00', checked_missing=0, checked_details=[], opening_confirmed=True)
        yield row


def listing_close_supplement(snapshot, day, details):
    """Value only positions the saved estimate explicitly excluded for missing prices."""
    if not snapshot or day != LISTING_CLOSE_DAY:
        return ZERO, ()
    missing_labels = Counter(label for label, _ in details)
    excluded = {label for label, reason in details
                if reason in MISSING_LISTING_PRICE_REASONS and missing_labels[label] == 1}
    if not excluded & ({identity[1] for identity in LISTING_CLOSES} | {'ETRN'}):
        return ZERO, ()
    try:
        _, positions_by_day, identities, unsafe, _, _ = replay(snapshot)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return ZERO, ()
    holdings, _ = positions_by_day.get(day, ({}, {}))
    matched = defaultdict(list)
    for uid, instruments in identities.items():
        if len(instruments) == 1:
            identity, = instruments
            if identity in LISTING_CLOSES:
                matched[identity].append(uid)
    figis = defaultdict(set)
    for event in snapshot['operations']:
        if event.get('figi'):
            figis[event.get('instrumentUid')].add(event['figi'])
    amount = ZERO
    resolved = []
    for identity, (expected_figis, usd_close) in LISTING_CLOSES.items():
        labels = ({identity[1], 'ETRN'} if identity[1] == 'US2946001011' else {identity[1]}) & excluded
        uids = matched[identity]
        if len(labels) != 1 or len(uids) != 1:
            continue
        uid = uids[0]
        if (holdings.get(uid, ZERO) > 0 and unsafe.get(uid, date.max) > day
                and figis[uid] and figis[uid] <= expected_figis):
            amount += holdings[uid] * usd_close
            resolved.extend(labels)
    return (amount * LISTING_CLOSE_USD_RUB).quantize(Decimal('0.01')), tuple(resolved)


def retain_better_valuations(saved, rows):
    def coverage(row):
        missing = [row[count] for field, count in (('value', 'missing'), ('checked_cash', 'checked_missing'))
                   if row.get(field) is not None]
        return (bool(missing), -min(missing)) if missing else (False, 0)

    result = {(row['account'], row['opened'], row['day']): row for row in saved}
    for row in rows:
        key = row['account'], row['opened'], row['day']
        previous = result.get(key)
        if previous is None or coverage(previous) <= coverage(row):
            result[key] = row
    return list(result.values())


def rebuild_published_history(broker, *, fetch_market=True, account_id=None):
    root = broker.directory.parent
    snapshots = []
    for account in broker.accounts():
        if account_id is not None and account['id'] != account_id:
            continue
        try:
            snapshot = broker.projection(account['id'])
        except (ValueError, OSError, DatabaseError):
            continue
        if snapshot and snapshot.get('pagination_complete'):
            snapshots.append((account['id'], snapshot))
    if not snapshots:
        return False, False
    cache = root / MARKET_CACHE
    checked_directory(cache)
    cache.mkdir(exist_ok=True)
    quotes_updated = True
    if fetch_market:
        try:
            update_recent_months(cache, datetime.now(timezone.utc).astimezone(MOSCOW_TIME).date())
        except (OSError, ValueError, KeyError, ArithmeticError, RequestException, ParseError):
            quotes_updated = False
    bond_cache = root / SPB_QUOTES
    bond_quotes = load_bond_quotes(bond_cache)
    share_cache = root / SHARE_QUOTES
    share_quotes = load_share_quotes(share_cache)
    option_cache = root / OPTION_QUOTES
    if fetch_market:
        try:
            update_bond_quotes(broker, snapshots, bond_cache, bond_quotes)
            update_share_quotes(broker, snapshots, share_cache, share_quotes)
            update_option_quotes(snapshots, option_cache)
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
            quotes_updated = False
    option_quotes = load_option_quotes(option_cache)
    destination = root / FILENAME
    try:
        saved = load_sealed(destination, ENTROPY)
    except (OSError, ValueError, KeyError, ArithmeticError, TypeError):
        saved = []
    updated = 0
    for _, snapshot in snapshots:
        account = sha256(snapshot['account_id'].encode()).hexdigest()
        controls = load_cash_controls(root / CASH_CONTROL_FILE, account)
        try:
            opened = market_day(snapshot['history_coverage']['origin'])
            empty = load_empty_openings(root / CASH_CONTROL_FILE, account, opened)
            absences = load_confirmed_absences(root / CASH_CONTROL_FILE, account)
            repos = load_repo_controls(root / CASH_CONTROL_FILE, account)
            redemptions = load_redemption_controls(root / CASH_CONTROL_FILE, account)
            settlements = load_settlement_controls(root / CASH_CONTROL_FILE, account)
            positions = load_position_controls(root / CASH_CONTROL_FILE, account)
            rows = list(value_months(snapshot, cache, controls, empty, confirmed_absences=absences,
                                     bond_quotes=bond_quotes, repo_controls=repos, redemption_controls=redemptions,
                                     settlement_controls=settlements, position_controls=positions,
                                     share_quotes=share_quotes, option_quotes=option_quotes))
        except (ValueError, TypeError, KeyError, OSError, ArithmeticError):
            continue
        if not rows:
            continue
        saved = retain_better_valuations(
            [row for row in saved if row['account'] != account or row['opened'] == opened.isoformat()], rows
        )
        updated += 1
    if updated:
        save_api_valuations(destination, saved)
    return updated == len(snapshots), quotes_updated
