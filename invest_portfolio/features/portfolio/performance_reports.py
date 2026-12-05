"""Read-only attribution and a cash-flow-adjusted portfolio benchmark."""
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from time import monotonic

import requests

from .historical_market import decimal
from .instrument_history import build_history, catalogue, prefix_match


ZERO = Decimal(0)
INDICES = {'MCFTR': 'Акции Мосбиржи · полная доходность',
           'RGBITR': 'ОФЗ · полная доходность',
           'RUCBTRNS': 'Корпоративные облигации · полная доходность'}
FLOWS = {
    'OPERATION_TYPE_INPUT': 1, 'OPERATION_TYPE_INPUT_ACQUIRING': 1, 'OPERATION_TYPE_INPUT_SWIFT': 1,
    'OPERATION_TYPE_OUTPUT': -1, 'OPERATION_TYPE_OUTPUT_ACQUIRING': -1, 'OPERATION_TYPE_OUTPUT_SWIFT': -1,
    'OPERATION_TYPE_INP_MULTI': 1, 'OPERATION_TYPE_OUT_MULTI': -1,
}
TRANSFERS = {'OPERATION_TYPE_INP_MULTI', 'OPERATION_TYPE_OUT_MULTI'}


def contributions(bank, groups, account, start, end, query=''):
    rows = []
    for key, paper in catalogue(bank, groups).items():
        if not prefix_match(query, paper['name'], paper['ticker'], *paper['aliases']):
            continue
        marks = {}
        events, metrics, _, notes = build_history(bank, paper, account, end, start=start, period_marks=marks)
        units = set(metrics) | {row[6] for row in events if row[6]}
        for unit in sorted(units):
            parts = metrics.get(unit, {})
            known_marks = marks.get(unit, [])
            mark = sum(known_marks, ZERO) if known_marks and None not in known_marks and not notes else None
            rows.append((key, paper['name'], unit, parts.get('Закрытые сделки'), parts.get('Выплаты'),
                         parts.get('Комиссии сделок'), parts.get('Вариационная маржа'), mark,
                         sum(parts.values(), ZERO) + (mark or ZERO) if parts or mark is not None else None,
                         'Частично' if notes or mark is None else 'Доступные компоненты'))
    return sorted(rows, key=lambda row: (row[2], row[8] is None, -(row[8] or ZERO), row[1]))


def dietz(opening, closing, start, end, flows):
    """Modified Dietz for one interval using dated external cash flows."""
    days = (end - start).days
    if opening is None or closing is None or days <= 0:
        return None
    amounts = [(day, amount) for day, amount in flows.items() if start < day <= end]
    if any(amount is None for _, amount in amounts):
        return None
    net = sum((amount for _, amount in amounts), ZERO)
    capital = opening + sum((amount * (end - day).days / days for day, amount in amounts), ZERO)
    return (closing - opening - net) / capital if capital > 0 else None


def _flows(bank, account, start, end):
    result, transfers, invalid = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), set()
    for day, _, label, unit, amount, _ in bank.event_records(
            account, tuple(FLOWS), start + timedelta(days=1), event_types={kind: kind for kind in FLOWS}):
        if day > end:
            continue
        if unit != 'RUB' or amount is None:
            invalid.add(day)
        elif label in TRANSFERS and account is None:
            transfers[day] += FLOWS[label] * abs(amount)
        else:
            result[day] += FLOWS[label] * abs(amount)
    invalid.update(day for day, net in transfers.items() if net != ZERO)
    return result | dict.fromkeys(invalid)


def fetch_index(code, start, end, *, session_factory=requests.Session):
    if code not in INDICES:
        raise ValueError('Неизвестный индекс Мосбиржи.')
    endpoint = f'https://iss.moex.com/iss/history/engines/stock/markets/index/securities/{code}.json'
    levels, offset = {}, 0
    deadline = monotonic() + 40
    with session_factory() as session:
        for _ in range(120):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError('Мосбиржа не успела вернуть исторический ряд.')
            response = session.get(endpoint, params={
                'from': (start - timedelta(days=14)).isoformat(), 'till': end.isoformat(), 'start': offset,
                'iss.only': 'history,history.cursor', 'iss.meta': 'off',
                'history.columns': 'TRADEDATE,SECID,CLOSE',
            }, timeout=(min(4, remaining), min(10, remaining)), allow_redirects=False)
            response.raise_for_status()
            payload = response.json(parse_float=Decimal)
            table = payload['history']
            for values in table['data']:
                row = dict(zip(table['columns'], values, strict=True))
                day, value = date.fromisoformat(row['TRADEDATE']), decimal(row['CLOSE'])
                if row['SECID'] != code or value is None or value <= ZERO:
                    continue
                if day in levels and levels[day] != value:
                    raise ValueError('Мосбиржа вернула разные уровни индекса на одну дату.')
                levels[day] = value
            cursor = payload.get('history.cursor', {}).get('data') or ()
            offset += len(table['data'])
            if not table['data'] or (cursor and offset >= int(cursor[0][1])):
                return levels
    raise ValueError('Мосбиржа вернула неполный исторический ряд.')


def benchmark(bank, account, start, end, levels):
    months, through = bank.portfolio_months(account, start.replace(day=1), end, history='checked')
    observations = [row for row in months if (row.valued_on is None or row.valued_on >= start)]
    flows = _flows(bank, account, start, end)
    days = sorted(levels)
    def index_on(day):
        index = bisect_right(days, day) - 1
        return levels[days[index]] if index >= 0 and (day - days[index]).days <= 10 else None
    portfolio_base, index_base = Decimal(100), Decimal(100)
    rows = []
    for first, last in zip(observations, observations[1:]):
        start_day, end_day = first.valued_on, last.valued_on
        p_return = i_return = None
        if start_day and end_day and not (first.unpriced or last.unpriced):
            if through and end_day <= through and bank.complete_history(account):
                p_return = dietz(first.value, last.value, start_day, end_day, flows)
            old, new = index_on(start_day), index_on(end_day)
            if old is not None and new is not None:
                i_return = new / old - 1
        if p_return is None or i_return is None:
            portfolio_base = index_base = Decimal(100)
            rows.append((end_day or last.month, p_return, i_return, None, None))
            continue
        portfolio_base *= 1 + p_return
        index_base *= 1 + i_return
        rows.append((end_day, p_return, i_return, portfolio_base, index_base))
    return rows
