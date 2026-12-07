"""Read-only security reference enrichment, independent of broker transactions."""
from contextlib import closing
from datetime import date, datetime, timedelta
import json
import re
import sqlite3
from time import monotonic

from ._cash40.tinvest_readonly import BrokerReadError
from .bank_view import bank_money
from .instrument_terms import coupon_amounts, coupon_event_terms, derivative_terms

CACHE = 'security-reference.sqlite'
DIVIDEND_START = date(1990, 1, 1)
COUPON_NAMES = {'CONSTANT': 'Постоянный', 'FIX': 'Фиксированный', 'FIXED': 'Фиксированный',
                'FLOATING': 'Плавающий', 'DISCOUNT': 'Дисконтный', 'MORTGAGE': 'Ипотечный',
                'VARIABLE': 'Переменный', 'OTHER': 'Прочий'}
DIVIDEND_ACTIVE = 'Дивидендные · платят'
DIVIDEND_PAUSED = 'Дивидендные · пауза'
DIVIDEND_NONE = 'Недивидендные'
DIVIDEND_UNCHECKED = 'История дивидендов не загружена'
UID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.I)
DERIVATIVES = {'futures': 'FutureBy', 'option': 'OptionBy'}


def valid_uid(uid):
    return isinstance(uid, str) and UID.fullmatch(uid) is not None


def text(field):
    return ' '.join(field.split())[:180] if isinstance(field, str) and field.isprintable() else ''


def day(field):
    try:
        return datetime.fromisoformat(field).date() if isinstance(field, str) else None
    except ValueError:
        return None


def bond_info(row):
    info = {}
    nominal = row.get('nominal')
    unit, value = bank_money(nominal) if isinstance(nominal, dict) else (None, None)
    if unit and value is not None and value.is_finite() and value > 0:
        info.update(nominal_unit=unit, nominal=str(value))
    for target, source in (('amortization', 'amortizationFlag'), ('floating', 'floatingCouponFlag')):
        if isinstance(row.get(source), bool):
            info[target] = row[source]
    info.update({key: name for key, field in (('name','name'), ('sector','sector'), ('isin','isin'), ('ticker','ticker'), ('figi','figi'))
                 if (name := text(row.get(field)))})
    if maturity := day(row.get('maturityDate')):
        info['maturity'] = maturity.isoformat()
    if date(1970, 1, 1) < (call := day(row.get('callDate')) or date.min):
        info['call'] = call.isoformat()
    return info


def coupon_type_labels(info):
    codes = {value.removeprefix('COUPON_TYPE_') for value in info.get('coupon_types', ())}
    names = {COUPON_NAMES[value] for value in codes if value in COUPON_NAMES}
    if not names and info.get('floating') is True:
        names.add('Плавающий')
    return ' / '.join(sorted(names))


def dividend_history(rows, today):
    dates = set()
    complete = True
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError('Unexpected dividend row')
        if text(item.get('dividendType')).casefold() in ('cancelled', 'canceled', 'return of capital'):
            continue
        stamp = day(item.get('paymentDate'))
        money = item.get('dividendNet')
        _, value = bank_money(money) if isinstance(money, dict) else (None, None)
        if stamp and stamp <= today and value is not None and value.is_finite() and value > 0:
            dates.add(stamp.isoformat())
        elif stamp is None or stamp <= today:
            complete = False
    return sorted(dates), complete


def recent_dividend_amounts(rows, today):
    amounts = set()
    for item in rows:
        stamp = day(item.get('paymentDate'))
        if (stamp is None or not today - timedelta(days=366) <= stamp <= today
                or text(item.get('dividendType')).casefold() not in ('', 'regular', 'regular cash')):
            continue
        money = item.get('dividendNet')
        currency, value = bank_money(money) if isinstance(money, dict) else (None, None)
        if currency and value is not None and value.is_finite() and value > 0:
            amounts.add((stamp.isoformat(), currency, str(value.normalize())))
    return [list(row) for row in sorted(amounts)]


def dividend_status(dates, today, *, covered=False):
    if not dates:
        return DIVIDEND_NONE if covered else DIVIDEND_UNCHECKED
    try:
        boundary = today.replace(year=today.year - 2)
    except ValueError:
        boundary = today.replace(year=today.year - 2, day=28)
    recent = any(date.fromisoformat(value) >= boundary for value in dates)
    return DIVIDEND_ACTIVE if recent else DIVIDEND_PAUSED


def load(directory):
    path = directory / CACHE
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            return {uid: json.loads(data) for uid, data in db.execute('SELECT uid,data FROM security')}
    except (OSError, ValueError, sqlite3.Error):
        return {}


def publish(directory, entries):
    if not entries:
        return
    with closing(sqlite3.connect(directory / CACHE, timeout=3)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS security (uid TEXT PRIMARY KEY, data TEXT NOT NULL)')
        db.executemany('INSERT INTO security VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET data=excluded.data',
                       ((uid, json.dumps(values, ensure_ascii=False)) for uid, values in entries.items()))


def register(positions, saved, today):
    """Register new holdings before trying any network request."""
    return {
        uid: {**saved.get(uid, {}), 'kind': kind,
              'first_seen': saved.get(uid, {}).get('first_seen') or today.isoformat()}
        for uid, kind in positions if valid_uid(uid)
        and (saved.get(uid, {}).get('kind') != kind or not saved.get(uid, {}).get('first_seen'))
    }


def pending_names(uids, saved, today):
    cutoff = today - timedelta(days=6)
    return [uid for uid in dict.fromkeys(uids) if valid_uid(uid) and not saved.get(uid, {}).get('name')
            and (day(saved.get(uid, {}).get('name_attempt')) or date.min) < cutoff]


def reference_jobs(positions, saved, today):
    cutoff = today - timedelta(days=6)
    pending = []
    for uid, kind in positions:
        if not valid_uid(uid):
            continue
        current = saved.get(uid, {})
        if kind == 'bond':
            if ((day(current.get('bond_checked')) or date.min) < cutoff
                    and day(current.get('bond_attempt')) != today):
                pending.append((current.get('bond_attempt', ''), uid, 'bond'))
            if 'coupon_amounts' not in current or (day(current.get('coupon_checked')) or date.min) < cutoff:
                pending.append((current.get('coupon_checked', ''), uid, 'coupon'))
            if day(current.get('coupon_terms_attempt')) != today:
                pending.append((current.get('coupon_terms_attempt', ''), uid, 'coupon_terms'))
        if kind == 'share' and ('dividend_amounts' not in current or
                                (day(current.get('dividend_checked')) or date.min) < cutoff):
            pending.append((current.get('dividend_checked', ''), uid, 'share'))
        if (kind in DERIVATIVES and not current.get('derivative', {}).get('expiry')
                and day(current.get('derivative_attempt')) != today):
            pending.append((current.get('derivative_attempt', ''), uid, kind))
    return pending


def collect(reader, positions, saved, today, *, name_uids=()):
    fresh = {}
    uids = {uid: kind for uid, kind in positions if valid_uid(uid)}
    for uid in pending_names(name_uids, saved, today)[:8]:
        if monotonic() >= reader._deadline - 2:
            return fresh
        info = {**saved.get(uid, {}), 'name_attempt': today.isoformat()}
        try:
            row = reader._read('InstrumentsService/GetInstrumentBy', {
                'idType': 'INSTRUMENT_ID_TYPE_UID', 'id': uid,
            }).get('instrument')
        except BrokerReadError as error:
            if getattr(error, 'status', None) != 404:
                return fresh
            row = None
        if isinstance(row, dict) and row.get('uid') == uid:
            name, ticker, isin, figi = (text(row.get(key)) for key in ('name', 'ticker', 'isin', 'figi'))
            if name.casefold() not in {'', ticker.casefold(), isin.casefold(), figi.casefold(), uid.casefold()}:
                info.update(name=name)
                if ticker:
                    info['ticker'] = ticker
                if isin:
                    info['isin'] = isin
                if figi:
                    info['figi'] = figi
        fresh[uid] = info
    needed = {uid for _, uid, kind in reference_jobs(uids.items(), saved, today) if kind == 'bond'}
    if needed:
        try:
            reply = reader._read('InstrumentsService/Bonds', {'instrumentStatus':'INSTRUMENT_STATUS_BASE'})
        except BrokerReadError as error:
            if getattr(error, 'status', None) == 429:
                raise
            reply = {}
        rows = reply.get('instruments')
        for row in rows if isinstance(rows, list) else ():
            if isinstance(row, dict) and row.get('uid') in needed:
                fresh[row['uid']] = {**fresh.get(row['uid'], saved.get(row['uid'], {})), **bond_info(row),
                                     'bond_checked': today.isoformat()}
    pending = reference_jobs(uids.items(), {**saved, **fresh}, today)
    for _, uid, kind in sorted(pending, key=lambda item: (item[0], item[2] == 'coupon'))[:28]:
        if monotonic() >= reader._deadline - 2:
            break
        info = fresh.get(uid, saved.get(uid, {})).copy()
        try:
            if kind == 'bond':
                info['bond_attempt'] = today.isoformat()
                reply = reader._read('InstrumentsService/BondBy', {'idType':'INSTRUMENT_ID_TYPE_UID','id':uid})
                row = reply.get('instrument')
                if isinstance(row, dict) and row.get('uid') == uid:
                    info.update(bond_info(row), bond_checked=today.isoformat())
            elif kind == 'coupon':
                start = (today - timedelta(days=366)).isoformat() + 'T00:00:00Z'
                stop = (today + timedelta(days=366)).isoformat() + 'T23:59:59Z'
                reply = reader._read('InstrumentsService/GetBondCoupons', {'instrumentId':uid,'from':start,'to':stop})
                events = reply.get('events')
                if isinstance(events, list):
                    kinds = {text(row.get('couponType')).upper() for row in events if isinstance(row, dict)}
                    kinds.difference_update(('', 'COUPON_TYPE_UNSPECIFIED'))
                    info.update(coupon_types=sorted(kinds), coupon_checked=today.isoformat(),
                                coupon_amounts=coupon_amounts(events, uid, info.get('figi')),
                                coupon_amounts_checked=today.isoformat())
            elif kind == 'coupon_terms':
                start = today.isoformat() + 'T00:00:00Z'
                stop = (today + timedelta(days=366)).isoformat() + 'T23:59:59Z'
                reply = reader._read('InstrumentsService/GetBondEvents', {
                    'instrumentId': uid, 'type': 'EVENT_TYPE_CPN', 'from': start, 'to': stop,
                })
                events = reply.get('events')
                info['coupon_terms_attempt'] = today.isoformat()
                if isinstance(events, list) and len(events) <= 500:
                    info.update(coupon_terms=coupon_event_terms(events, uid, info.get('figi')),
                                coupon_terms_checked=today.isoformat())
            elif kind in DERIVATIVES:
                reply = reader._read('InstrumentsService/' + DERIVATIVES[kind],
                                     {'idType': 'INSTRUMENT_ID_TYPE_UID', 'id': uid})
                row = reply.get('instrument')
                info['derivative_attempt'] = today.isoformat()
                if isinstance(row, dict) and row.get('uid') == uid:
                    terms = derivative_terms(row)
                    if terms:
                        info['derivative'] = {**info.get('derivative', {}), **terms}
                        for field in ('name', 'ticker'):
                            if field in terms:
                                info[field] = terms[field]
            else:
                reply = reader._read('InstrumentsService/GetDividends', {
                    'instrumentId':uid, 'from':DIVIDEND_START.isoformat()+'T00:00:00Z',
                    'to':today.isoformat()+'T23:59:59Z'})
                if isinstance(reply.get('dividends'), list):
                    dates, complete = dividend_history(reply['dividends'], today)
                    info.update(dividends=dates, dividend_history_complete=complete,
                                dividend_amounts=recent_dividend_amounts(reply['dividends'], today),
                                dividend_checked=today.isoformat())
        except BrokerReadError as error:
            if error.diagnostic_reason in ('timeout','network','tls','throttled','limit'):
                break
        except (ValueError, TypeError, ArithmeticError):
            continue
        if info != saved.get(uid):
            fresh[uid] = info
    return fresh
