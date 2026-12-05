"""Local, encrypted estimates derived from dated broker statements."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from ._cash40.tinvest_sealed import protect, unprotect


LEGACY_FILENAME = 'historical-statement-valuations.dpapi'
FILENAME = 'historical-statement-valuations-v2.dpapi'
ENTROPY = b'InvestFolio.statement.valuations.v1'
LIMIT = 2_000_000
REPORT = re.compile(r'broker-report-(\d{4}-\d{2}-\d{2})-(\d{4}-\d{2}-\d{2})\.xlsx')
CHECKSUM = re.compile('[0-9a-f]{64}')


@dataclass(frozen=True)
class StatementValuation:
    day: date
    value: Decimal
    price_day: date | None
    priced: int
    missing: int
    source: str
    sha256: str
    account: str
    replayed: bool = False

    @classmethod
    def from_record(cls, row):
        day = date.fromisoformat(row['day'])
        price_day = date.fromisoformat(row['price_day']) if row['price_day'] else None
        value = Decimal(row['value'])
        source = REPORT.fullmatch(row['source'])
        replay = row.get('replay')
        if (not value.is_finite() or abs(value) >= 10**15
                or price_day and not 0 <= (day - price_day).days <= 7
                or any(type(row[key]) is not int or not 0 <= row[key] <= 100_000
                       for key in ('priced', 'missing'))
                or row['priced'] and price_day is None
                or source is None
                or any(not CHECKSUM.fullmatch(row[key]) for key in ('sha256', 'account'))):
            raise ValueError('Invalid statement valuation')
        start, end = map(date.fromisoformat, source.groups())
        if replay is None:
            if not start <= day == end:
                raise ValueError('Statement valuation does not match the report end date')
        else:
            if not isinstance(replay, dict):
                raise ValueError('Invalid reconciliation evidence')
            check = REPORT.fullmatch(replay['check_source'])
            if (check is None or not start <= day < end or (day + timedelta(days=1)).day != 1
                    or date.fromisoformat(check[1]) != start or date.fromisoformat(check[2]) <= end
                    or any(not CHECKSUM.fullmatch(replay[key]) for key in ('check_sha256', 'opening_sha256'))):
                raise ValueError('Month-end reconciliation lacks two covering reports')
        return cls(day, value, price_day, row['priced'], row['missing'],
                   row['source'], row['sha256'], row['account'], replay is not None)


def save_valuations(path, records):
    for record in records:
        StatementValuation.from_record(record)
    payload = protect(json.dumps({'version': 1, 'records': records}).encode(), ENTROPY)
    if len(payload) > LIMIT:
        raise ValueError('Statement valuations file is too large')
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_bytes(payload)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def load_valuations(path):
    try:
        with Path(path).open('rb') as handle:
            encoded = handle.read(LIMIT + 1)
        if len(encoded) > LIMIT:
            return ()
        doc = json.loads(unprotect(encoded, ENTROPY))
        if doc['version'] != 1 or not isinstance(doc['records'], list):
            return ()
        return tuple(StatementValuation.from_record(row) for row in doc['records'])
    except (OSError, KeyError, ValueError, TypeError, ArithmeticError):
        return ()
