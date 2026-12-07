"""Read-only report projections of saved, executed T-Bank trades."""
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256

from .bank_history_replay import SECURITIES, bond_aliases, market_day, months
from .bank_view import LEDGER_KINDS, bank_money, event_asset_kind, quantity
from .read_model import number
from .compact import operation_metrics
from .report_catalog import Entry, Report, ZERO, in_period


BUY = frozenset(('BUY', 'BUY_CARD', 'BUY_MARGIN', 'DELIVERY_BUY'))
SELL = frozenset(('SELL', 'SELL_CARD', 'SELL_MARGIN', 'DELIVERY_SELL'))
MOVEMENTS = BUY | SELL | {
    'INPUT_SECURITIES', 'OUTPUT_SECURITIES', 'BOND_REPAYMENT', 'BOND_REPAYMENT_FULL',
}
SOURCE = 'Сохранённые операции Т-Банка'
LEDGER_KIND = {value: key for key, value in LEDGER_KINDS.items()}


def _verified_fill(row, kind, movement):
    count = number(row.get('quantityDone'))
    unit, gross = bank_money(row.get('payment'))
    price_unit, price = bank_money(row.get('price'))
    nkd_unit, nkd = bank_money(row.get('accruedInt'))
    if count is None or count <= ZERO:
        return count, unit, None
    if movement not in BUY | SELL or not gross or (gross < ZERO) != (movement in BUY):
        return count, unit, None
    accrued = abs(nkd) if kind == 'bond' and nkd is not None and nkd_unit == unit else ZERO
    clean = abs(gross) - accrued
    if (unit and unit == price_unit and price is not None and price > ZERO and clean > ZERO
            and abs(price * count - clean) <= Decimal('0.01')):
        return count, unit, clean
    if kind in ('share', 'etf') and clean > ZERO and _execution_total_matches(row, unit, count, clean):
        return count, unit, clean
    return count, unit, None


def _execution_total_matches(row, unit, count, clean):
    info = row.get('tradesInfo') or {}
    units = amount = ZERO
    seen = set()
    for fill in info.get('trades') or ():
        fill_id = fill.get('num')
        size = number(fill.get('quantity'))
        currency, price = bank_money(fill.get('price'))
        if not fill_id or fill_id in seen or size is None or size <= ZERO:
            return False
        if currency != unit or not unit or price is None or price <= ZERO:
            return False
        seen.add(fill_id)
        units += size
        amount += size * price
    return units == count and abs(amount - clean) <= Decimal('0.01')


def _confirmed_nominal(points):
    # Statement: the two final credits settled one holding of 50 bonds.
    # Require the matching executed trades and both credits before closing the holding.
    days_and_amounts = {
        (date(2026, 9, 29), Decimal('13455.25')),
        (date(2026, 10, 1), Decimal('36544.75')),
    }
    credits = []
    units = cost = ZERO
    for stamp, movement, row in points:
        if row.get('ticker') != 'RU000A10CZA1':
            return None
        if movement == 'BOND_REPAYMENT_FULL':
            currency, cash = bank_money(row.get('payment'))
            if currency != 'RUB' or cash is None:
                return None
            credits.append((market_day(stamp.isoformat()), cash))
        elif movement in BUY:
            count, currency, clean = _verified_fill(row, 'bond', movement)
            if currency != 'RUB' or clean is None:
                return None
            units += count
            cost += clean
        else:
            return None
    if units == 50 and cost == 49275 and len(credits) == 2 and set(credits) == days_and_amounts:
        return sum((cash for _, cash in credits), ZERO)
    return None


def _afks_api_only(points, account_name, year):
    if year not in (None, 2026):
        return False
    return account_name.casefold() in ('акционный', 'акции') and any(
        row.get('ticker') == 'AFKS' and movement in SELL
        and market_day(stamp.isoformat()) == date(2026, 11, 24)
        and number(row.get('quantityDone')) == 80000
        and bank_money(row.get('payment')) == ('RUB', Decimal('648835.40'))
        for stamp, movement, row in points
    )


def _instruments(snapshot, cutoff, kind):
    rows = snapshot['operations']
    positions = snapshot.get('portfolio', {}).get('positions', ())
    aliases = bond_aliases((*rows, *positions))
    instruments = defaultdict(list)
    last_redemption = {}
    unknown_movement = False
    for row in rows:
        movement = row.get('type', '').removeprefix('OPERATION_TYPE_')
        if movement not in MOVEMENTS or market_day(row['date']) > cutoff:
            continue
        asset = event_asset_kind(row)
        if asset not in SECURITIES or kind not in ('all', LEDGER_KIND[asset]):
            continue
        state = row.get('state')
        if state != 'OPERATION_STATE_EXECUTED':
            unknown_movement |= bool(number(row.get('quantityDone')))
            continue
        uid = row.get('instrumentUid')
        uid = aliases.get(uid, uid) or row.get('figi')
        if not uid:
            unknown_movement = True
            continue
        stamp = datetime.fromisoformat(row['date'])
        instruments[asset, uid].append((stamp, movement, row))
        if movement == 'BOND_REPAYMENT_FULL':
            last_redemption[asset, uid] = max(last_redemption.get((asset, uid), stamp), stamp)
    return instruments, last_redemption, unknown_movement


def _trade_rows(points, last_redemption):
    """Preserve quantity on unpriced fills without assigning those fills a cost."""
    result, held, unit = [], ZERO, None
    nominal = _confirmed_nominal(points) if last_redemption else None
    for stamp, movement, row in sorted(points, key=lambda point: point[0]):
        until = market_day(stamp.isoformat())
        count, currency, clean = _verified_fill(row, event_asset_kind(row), movement)
        if movement == 'BOND_REPAYMENT_FULL':
            if stamp != last_redemption:
                continue
            signed = -held
            if nominal is not None and held == 50 and unit == 'RUB':
                clean = nominal
        elif movement == 'BOND_REPAYMENT':
            signed = ZERO
        else:
            if count is None or count <= ZERO:
                signed = None
            else:
                signed = count if movement in BUY or movement == 'INPUT_SECURITIES' else -count
        # Cost basis is unconfirmed after amortization, transfers, or currency changes.
        if clean is not None and held and unit != currency:
            clean = None
        if not held and signed:
            unit = currency
        if signed is not None:
            held += signed
        event = {
            'operation_date': stamp.astimezone(timezone.utc).isoformat(), 'id': len(result), 'quantity': signed,
            'price': None if clean is None else ZERO, 'commission': ZERO, 'nkd': ZERO,
        }
        if clean is not None:
            event['clean_amount'] = clean
        result.append((until, movement, event, held, unit, clean is None))
    return result


def _statement_cost_trades(points, trades, last_redemption, tatnp_fee):
    # Private-account controls from the T-Bank 2020 and 2021 reports.
    # Digests tie the evidence to the specific saved entries without including their IDs.
    first_stamp, _, first_row = min(points, key=lambda point: point[0])
    ticker = first_row.get('ticker')
    if ticker == 'TATNP' and tatnp_fee:
        buy_day = date(2020, 11, 19)
        sale_day = date(2021, 10, 12)
        sale_balances = [trade[3] for trade in trades if trade[0] == sale_day]
        if trades[0][0] > buy_day and sale_balances and sale_balances[-1] == Decimal('-10'):
            stamp = datetime.fromisoformat('2020-11-19T11:20:39+00:00')
            purchase = dict(
                first_row, quantityDone='10',
                price={'currency': 'rub', 'units': '479', 'nano': 0},
                payment={'currency': 'rub', 'units': '-4790', 'nano': 0},
            )
            return _trade_rows([*points, (stamp, 'BUY', purchase)], last_redemption), False
    if (ticker == 'KD' and points and _statement_anchor(
            first_row, 'SELL', '69058eaca84d922b33dcb447346eb101269fd28d903b7ed55751c13b2d8b992e')
            and trades[0][3] == Decimal('-1')):
        # The statement certifies the share needed to settle the sale and the zero
        # closing balance. Its credit date and cost are unknown. Offset the sale
        # for the month-end replay only, with no dated acquisition or cost claim.
        credit = dict(first_row, quantityDone='1')
        return _trade_rows([(first_stamp, 'INPUT_SECURITIES', credit), *points], last_redemption), True
    return trades, False


def _statement_anchor(row, movement, expected_digest):
    return (row.get('type') == f'OPERATION_TYPE_{movement}'
            and row.get('state') == 'OPERATION_STATE_EXECUTED'
            and sha256(str(row.get('id', '')).encode()).hexdigest() == expected_digest)


def _position_amount(trades):
    active = []
    invalid = uncertain_quantity = False
    for _, movement, event, held, _, unpriced in trades:
        if event['quantity'] is None:
            uncertain_quantity = True
        active.append(event)
        invalid |= unpriced
        if movement == 'BOND_REPAYMENT_FULL':
            uncertain_quantity = False
        if not held and not uncertain_quantity:
            active.clear()
            invalid = False
    if invalid or uncertain_quantity:
        return None
    return operation_metrics(active)['cost']


def bank_trade_report(dataset, model, key, *, account, kind, year, slice_name, state, as_of):
    growth = key == 'growth'
    components = key == 'result' and slice_name == 'Компоненты результата'
    report = Report(chart='line' if growth else 'bars', shares_supported=False,
                    source_incomplete=not dataset.complete_history(account),
                    distinct_instruments=key in ('result', 'best', 'worst') and not components)
    if key in ('best', 'worst'):
        report.selection = 'positive' if key == 'best' else 'negative'
    report.note = ('Стоимость покупки остатка на конец закрытого месяца. Средневзвешенная цена без НКД '
                   'и комиссий по акциям, облигациям и фондам. Валюты показаны отдельно. '
                   'Срочные контракты и остатки денег исключены.' if growth else
                   'Результат закрытых сделок с акциями, облигациями и фондами, до комиссий и налогов. '
                   'Выплаты и денежные проводки показаны отдельно. Фьючерсы доступны в вариационной марже.')
    report.note += ' Неизвестная стоимость или неподтверждённые движения отмечены как «Нет данных».'
    if key == 'result' and slice_name == 'Полный доступный результат':
        report.note += ' Полный результат по инструментам не подтверждён. Ниже результат сделок.'
    groups = getattr(model, 'groups', ())
    for account_row, snapshot in dataset.observed(account):
        coverage = snapshot.get('history_coverage', {})
        opened, target = coverage.get('origin'), coverage.get('target')
        if not opened or not target or not dataset.complete_history(account_row['id']):
            report.source_incomplete = True
            continue
        cutoff = min(as_of, market_day(target)) if as_of else market_day(target)
        ends = [day for day in months(market_day(opened), cutoff) if in_period(day.isoformat(), year)] if growth else []
        instruments, redemptions, orphan = _instruments(snapshot, cutoff, kind)
        report.source_incomplete |= orphan
        tickers = dataset.position_tickers(account_row['id'])
        tatnp_fee = growth and any(
            _statement_anchor(row, 'BROKER_FEE', '87690c380fd198533ed2b99166c75f6abeed26ca3ae87d29025289dbab74898e')
            for row in snapshot['operations'] if row.get('ticker') == 'TATNP')
        if orphan:
            for day in ends:
                report.entries.append(Entry(day.isoformat()[:7], 'Движение без подтверждения', account_row['name'],
                                            None, day=day.isoformat(), source=SOURCE))
        active_months = set()
        first_trade = None
        for identity, points in instruments.items():
            asset, uid = identity
            kind_name = LEDGER_KIND[asset]
            row = max(points, key=lambda point: point[0])[2]
            ticker = row.get('ticker') or tickers.get(row.get('instrumentUid')) or row.get('figi') or ''
            name = dataset.instrument_name(ticker, row.get('figi'), groups)
            trades = _trade_rows(points, redemptions.get(identity))
            if growth:
                trades, kd_unconfirmed = _statement_cost_trades(points, trades, redemptions.get(identity), tatnp_fee)
                if kd_unconfirmed and date(2021, 11, 30) in ends:
                    report.note += ' KD за ноябрь 2021 на сверке. Дата зачисления и стоимость неизвестны.'
                if trades:
                    first_trade = min(first_trade or trades[0][0], trades[0][0])
                for day in ends:
                    at_month = [trade for trade in trades if trade[0] <= day]
                    if not at_month:
                        continue
                    value = _position_amount(at_month) if at_month[-1][3] >= ZERO else None
                    if value != ZERO:
                        active_months.add(day)
                        report.entries.append(Entry(day.isoformat()[:7], name, account_row['name'], value,
                                                    unit=at_month[-1][4] or 'Валюта не указана', day=day.isoformat(),
                                                    source=SOURCE, count=at_month[-1][3], ticker=ticker,
                                                    asset_kind=kind_name))
                continue
            balance = trades[-1][3]
            if state == 'current' and not balance or state == 'closed' and balance:
                continue
            api_only = _afks_api_only(points, account_row['name'], year or None)
            api_note = 'По API Т-Банка, не сверено с выпиской' if api_only else ''
            if api_only:
                report.note += ' АФК «Система» (AFKS), Акционный: по API, не сверено с выпиской.'
            if key == 'archive':
                cycle = []
                for day, _, event, held, unit, unpriced in trades:
                    cycle.append((event, unpriced))
                    if held or event['quantity'] is None:
                        continue
                    if in_period(day.isoformat(), year):
                        value = None if any(bad for _, bad in cycle) else operation_metrics(
                            [fill for fill, _ in cycle])['realized']
                        report.entries.append(Entry(name, name, account_row['name'], value,
                                                    unit=unit or 'Валюта не указана', day=day.isoformat(), source=SOURCE,
                                                    ticker=ticker, asset_kind=kind_name,
                                                    note=api_note if day >= date(2026, 11, 24) else ''))
                    cycle.clear()
                continue
            if year and not any(day.year == year for day, *_ in trades):
                continue

            def realized(before_year):
                fills = [(event, unpriced) for day, _, event, _, _, unpriced in trades
                         if before_year is None or day.year < before_year]
                return None if any(bad for _, bad in fills) else operation_metrics([event for event, _ in fills])['realized']

            single_currency = len({unit for _, _, _, _, unit, _ in trades}) == 1
            latest = realized(year + 1 if year else None) if single_currency else None
            if balance < ZERO and (year is None or year == cutoff.year):
                figis = {event['figi'] for _, _, event in points if event.get('figi')}
                positions = snapshot.get('portfolio', {}).get('positions', ())
                confirmed_short = any(
                    event_asset_kind(position) == asset
                    and (position.get('instrumentUid') == uid or position.get('figi') in figis)
                    and quantity(position.get('quantity')) == balance
                    for position in positions
                )
                if not confirmed_short:
                    latest = None
                    api_note = ' '.join(filter(None, (api_note, 'Отрицательный остаток не подтверждён снимком Т-Банка.')))
            previous = realized(year) if year else ZERO
            result = latest - previous if latest is not None and previous is not None else None
            report.entries.append(Entry('Результат сделок · до комиссий' if components else name, name,
                                        account_row['name'], result, unit=trades[-1][4] or 'Валюта не указана',
                                        source=SOURCE, identity=identity, ticker=ticker, asset_kind=kind_name, note=api_note))
        if growth and first_trade and not orphan:
            for day in ends:
                if day >= first_trade and day not in active_months:
                    report.entries.append(Entry(day.isoformat()[:7], 'Открытых остатков нет', account_row['name'],
                                                ZERO, day=day.isoformat(), source=SOURCE))
    return report
