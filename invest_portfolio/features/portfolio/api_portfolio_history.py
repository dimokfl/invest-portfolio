"""Local, sealed month-end estimates from read-only T-Bank operations."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from ._cash40.tinvest_sealed import protect, unprotect


FILENAME = 'historical-api-valuations.dpapi'
ENTROPY = b'InvestFolio.api.valuations.v1'
LIMIT = 2_000_000
FINGERPRINT = re.compile('[0-9a-f]{64}')
CASH_CONTROL_FILE = 'historical-cash-controls.dpapi'
CASH_CONTROL_ENTROPY = b'InvestFolio.historical.cash.controls.v1'


@dataclass(frozen=True)
class ApiValuation:
    day: date
    value: Decimal | None
    price_day: date | None
    missing: int
    account: str
    opened: date
    checked_cash: Decimal | None = None
    checked_missing: int | None = None
    details: tuple = ()
    checked_details: tuple = ()
    opening_confirmed: bool = False

    @classmethod
    def from_record(cls, row):
        day, opened = date.fromisoformat(row['day']), date.fromisoformat(row['opened'])
        value = Decimal(row['value']) if row['value'] is not None else None
        priced_on = date.fromisoformat(row['price_day']) if row['price_day'] else None
        missing = row['missing']
        if ((day + timedelta(days=1)).day != 1 or opened > day
                or value is not None and (not value.is_finite() or abs(value) >= 10**15)
                or priced_on and not 0 <= (day - priced_on).days <= 7
                or type(missing) is not int or not 0 <= missing <= 100_000
                or not FINGERPRINT.fullmatch(row['account'])):
            raise ValueError('Invalid API historical estimate')
        checked, checked_missing = row.get('checked_cash'), row.get('checked_missing')
        empty = row.get('opening_confirmed', False)
        if checked is not None:
            checked = Decimal(checked)
            if (not checked.is_finite() or abs(checked) >= 10**15
                    or type(checked_missing) is not int or not 0 <= checked_missing <= missing
                    or checked_missing == missing and not empty
                    and not (row.get('repo_checked') or row.get('settlement_checked') or row.get('positions_checked'))):
                raise ValueError('Invalid reconciled cash estimate')
        elif checked_missing is not None:
            raise ValueError('Missing reconciled estimate amount')
        def details(key, count):
            entries = row.get(key)
            if entries is None:
                return ()
            if (not isinstance(entries, list) or len(entries) != count
                    or any(not isinstance(el, list) or len(el) != 2
                           or any(not isinstance(part, str) or not 0 < len(part) <= 150
                                  or not part.isprintable() for part in el) for el in entries)):
                raise ValueError('Invalid historical coverage details')
            return tuple(map(tuple, entries))

        if type(empty) is not bool or empty and (checked != 0 or checked_missing != 0 or day.month != opened.month
                                               or day.year != opened.year):
            raise ValueError('Invalid account opening control')
        return cls(day, value, priced_on, missing, row['account'], opened, checked, checked_missing,
                   details('details', missing), details('checked_details', checked_missing), empty)


def save_api_valuations(path, records):
    for record in records:
        ApiValuation.from_record(record)
    save_sealed(path, records, ENTROPY)


def save_sealed(path, records, entropy):
    payload = protect(json.dumps({'version': 1, 'records': records}).encode(), entropy)
    if len(payload) > LIMIT:
        raise ValueError('Historical data exceed local storage limit')
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_bytes(payload)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def load_api_valuations(path):
    try:
        return tuple(ApiValuation.from_record(row) for row in load_sealed(path, ENTROPY))
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return ()


def load_sealed(path, entropy):
    with Path(path).open('rb') as handle:
        payload = handle.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError('Historical data exceed local storage limit')
    document = json.loads(unprotect(payload, entropy))
    if document['version'] != 1 or not isinstance(document['records'], list):
        raise ValueError('Unsupported historical data format')
    return document['records']


def load_cash_controls(path, account):
    try:
        result = {}
        for row in load_sealed(path, CASH_CONTROL_ENTROPY):
            if row['account'] != account:
                continue
            day = date.fromisoformat(row['day'])
            amounts = {code: Decimal(value) for code, value in row['cash'].items()}
            if ((day + timedelta(days=1)).day != 1 or not FINGERPRINT.fullmatch(row['source_sha256'])
                    or any(not re.fullmatch('[A-Z]{3}', code) or not value.is_finite() or abs(value) >= 10**15
                           for code, value in amounts.items())
                    or day in result and result[day] != amounts):
                raise ValueError('Invalid cash control')
            result[day] = amounts
        return result
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return {}


def load_empty_openings(path, account, opened):
    try:
        dates = set()
        for row in load_sealed(path, CASH_CONTROL_ENTROPY):
            if row.get('account') != account or row.get('empty_opened') != opened.isoformat():
                continue
            day = date.fromisoformat(row['day'])
            if (opened <= day and day == (opened.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
                    and row['cash'] and all(not Decimal(amount) for amount in row['cash'].values())
                    and FINGERPRINT.fullmatch(row['source_sha256'])):
                dates.add(day)
        return dates
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return set()


def load_confirmed_absences(path, account):
    """Read exact month-end zero-quantity controls, scoped to their broker account."""
    try:
        result = {}
        for row in load_sealed(path, CASH_CONTROL_ENTROPY):
            if row['account'] != account or 'absent_instruments' not in row:
                continue
            day = date.fromisoformat(row['day'])
            evidence = row['statement_sha256']
            if ((day + timedelta(days=1)).day != 1 or day in result
                    or len(set(evidence)) < 3 or any(not FINGERPRINT.fullmatch(item) for item in evidence)
                    or row['source_sha256'] not in evidence):
                raise ValueError('Invalid position control evidence')
            instruments = set()
            for kind, ticker, board, isin in row['absent_instruments']:
                if (kind not in ('share', 'etf', 'bond') or not re.fullmatch(r'[A-Z0-9@_.-]{1,30}', ticker)
                        or not re.fullmatch(r'[A-Z0-9]{1,16}', board) or not re.fullmatch('[A-Z]{2}[A-Z0-9]{10}', isin)):
                    raise ValueError('Invalid controlled instrument identity')
                instruments.add((kind, ticker, board))
            result[day] = instruments
        return result
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return {}


def load_position_controls(path, account):
    """Read nonzero month-end quantities backed by reconciled broker exports."""
    try:
        result = {}
        for row in load_sealed(path, CASH_CONTROL_ENTROPY):
            if row['account'] != account or 'position_quantities' not in row:
                continue
            day = date.fromisoformat(row['day'])
            evidence = row['statement_sha256']
            if ((day + timedelta(days=1)).day != 1 or day in result
                    or len(set(evidence)) < 3 or any(not FINGERPRINT.fullmatch(item) for item in evidence)
                    or row['source_sha256'] not in evidence):
                raise ValueError('Invalid position control evidence')
            positions = {}
            for kind, ticker, board, isin, raw in row['position_quantities']:
                quantity = Decimal(raw)
                identity = kind, ticker, board
                if (kind not in ('share', 'etf', 'bond') or not re.fullmatch(r'[A-Z0-9@_.-]{1,30}', ticker)
                        or not re.fullmatch(r'[A-Z0-9]{1,16}', board)
                        or not re.fullmatch('[A-Z]{2}[A-Z0-9]{10}', isin) or not 0 < quantity < 10**9
                        or identity in positions):
                    raise ValueError('Invalid position quantity control')
                positions[identity] = quantity
            result[day] = positions
        return result
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return {}


def load_repo_controls(path, account):
    """A verified buyback liability where API holdings still include the collateral."""
    try:
        result = {}
        for row in load_sealed(path, CASH_CONTROL_ENTROPY):
            if row['account'] != account or 'repo' not in row:
                continue
            day = date.fromisoformat(row['day'])
            repo = row['repo']
            close = date.fromisoformat(repo['buyback_day'])
            quantity, amount = Decimal(repo['api_quantity']), Decimal(repo['payable_rub'])
            ticker = repo['ticker']
            if ((day + timedelta(days=1)).day != 1 or day in result or not 0 < (close - day).days <= 7
                    or not FINGERPRINT.fullmatch(row['source_sha256'])
                    or not re.fullmatch(r'SU[A-Z0-9]{10}', ticker)
                    or not 0 < quantity < 10**9 or not 0 < amount < 10**15):
                raise ValueError('Invalid REPO control')
            result[day] = (('bond', ticker, 'TQOB'), quantity, amount)
        return result
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return {}


def load_redemption_controls(path, account):
    """Load reconciled cash installments for a matured issue."""
    try:
        result = {}
        for row in load_sealed(path, CASH_CONTROL_ENTROPY):
            if row['account'] != account or 'redemption' not in row:
                continue
            day = date.fromisoformat(row['day'])
            control = row['redemption']
            isin, currency = control['isin'], control['currency']
            count = Decimal(control['quantity'])
            payments = tuple(sorted((date.fromisoformat(booked), Decimal(amount))
                                    for booked, amount in control['payments']))
            evidence = row['statement_sha256']
            if ((day + timedelta(days=1)).day != 1 or day in result
                    or len(set(evidence)) < 3 or any(not FINGERPRINT.fullmatch(item) for item in evidence)
                    or row['source_sha256'] not in evidence
                    or not re.fullmatch('[A-Z]{2}[A-Z0-9]{10}', isin) or currency != 'RUB'
                    or not 0 < count < 10**9 or len(payments) < 2
                    or any(not 0 < amount < 10**15 for _, amount in payments)
                    or not payments[0][0] <= day < payments[-1][0]):
                raise ValueError('Invalid redemption control')
            result[day] = ('bond:' + isin, count, currency, payments)
        return result
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return {}


def load_settlement_controls(path, account):
    """Load dated net payments for trades already reflected in API quantities."""
    try:
        result = {}
        for row in load_sealed(path, CASH_CONTROL_ENTROPY):
            if row['account'] != account or 'settlement' not in row:
                continue
            day = date.fromisoformat(row['day'])
            record = row['settlement']
            due = date.fromisoformat(record['due'])
            balance = Decimal(row['cash']['RUB'])
            net = Decimal(record['net_rub'])
            positions = {(kind, ticker): Decimal(count) for kind, ticker, count in record['positions']}
            evidence = row['statement_sha256']
            if ((day + timedelta(days=1)).day != 1 or day in result or not 0 < (due - day).days <= 7
                    or len(set(evidence)) < 3 or any(not FINGERPRINT.fullmatch(item) for item in evidence)
                    or row['source_sha256'] not in evidence or not abs(balance) < 10**15 or not abs(net) < 10**15
                    or not positions or len(positions) != len(record['positions'])
                    or any(kind not in ('share', 'bond') or not re.fullmatch('[A-Z0-9]{1,30}', ticker)
                           or not abs(count) < 10**9 for (kind, ticker), count in positions.items())):
                raise ValueError('Invalid unsettled trade control')
            result[day] = balance + net, positions
        return result
    except (OSError, TypeError, KeyError, ArithmeticError, ValueError):
        return {}
