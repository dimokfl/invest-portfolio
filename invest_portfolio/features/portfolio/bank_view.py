"""Read models for published bank snapshots. The legacy ledger is independent."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from features.issuer_brand_catalog import SHARE_LOGO_IDENTITIES, VERIFIED_BRANDS
from features.issuer_directory import bundled_instrument_name

from .api_portfolio_history import FILENAME as API_HISTORY_FILENAME, load_api_valuations
from .cash_balances import money
from .statement_valuation import FILENAME, LEGACY_FILENAME, load_valuations


CLASSES = {
    'bond': ('Облигации', 'totalAmountBonds'),
    'share': ('Акции', 'totalAmountShares'),
    'etf': ('Фонды', 'totalAmountEtf'),
    'option': ('Опционы', 'totalAmountOptions'),
    'futures': ('Фьючерсы', 'totalAmountFutures'),
    'currency': ('Валюты', 'totalAmountCurrencies'),
    'sp': ('Структурные продукты', 'totalAmountSp'),
    'dfa': ('ЦФА', 'totalAmountDfa'),
}
EVENT_TYPES = {
    'OPERATION_TYPE_COUPON': 'Купон', 'OPERATION_TYPE_DIVIDEND': 'Дивиденд',
    'OPERATION_TYPE_DIV_EXT': 'Дивиденд',
    'OPERATION_TYPE_INPUT': 'Пополнение', 'OPERATION_TYPE_OUTPUT': 'Вывод',
}
MARGIN_TYPES = {
    'OPERATION_TYPE_ACCRUING_VARMARGIN': 'Зачисление',
    'OPERATION_TYPE_WRITING_OFF_VARMARGIN': 'Списание',
}
EVENT_TYPES.update(MARGIN_TYPES)
PAYOUTS = ('Купон', 'Дивиденд')
PRINCIPAL = ('Погашение', 'Амортизация')
EVENT_TYPES.update({'OPERATION_TYPE_BOND_REPAYMENT_FULL': PRINCIPAL[0],
                    'OPERATION_TYPE_BOND_REPAYMENT': PRINCIPAL[1]})
FUNDING = ('Пополнение', 'Вывод')
ZERO = Decimal(0)
LEDGER_KINDS = {'bond': 'bond', 'stock': 'share', 'fund': 'etf', 'option': 'option', 'future': 'futures'}
COMPARABLE_INSTRUMENTS = frozenset(('share', 'bond', 'etf', 'option'))
CLOSE_PRICE_INSTRUMENTS = frozenset(('share', 'etf', 'futures'))
MOSCOW_TIME = timezone(timedelta(hours=3))


@dataclass(frozen=True)
class PurchaseComparison:
    purchase: Decimal
    current: Decimal
    matched: int
    positions: int
    missing_accounts: int


@dataclass(frozen=True)
class PortfolioMonth:
    month: date
    valued_on: date | None
    value: Decimal | None
    deposits: Decimal | None
    withdrawals: Decimal | None
    estimated: bool = False
    unpriced: int = 0
    price_day: date | None = None
    replayed: bool = False
    api: bool = False
    cash_checked: bool = False
    missing_details: tuple = ()
    opening_confirmed: bool = False
    listing_closes: bool = False


def bank_money(value):
    if not isinstance(value, dict):
        return None, None
    try:
        return money(value)
    except (ArithmeticError, TypeError, ValueError):
        return None, None


def quantity(value):
    if isinstance(value, dict) and 'units' in value:
        return Decimal(value['units']) + Decimal(value.get('nano', 0)) / 1_000_000_000
    return None


def futures_terms(quote):
    from .read_model import number

    points = number(quote.get('points'))
    increment = number(quote.get('increment'))
    step_value = number(quote.get('step_value'))
    factor = step_value / increment if increment and increment > 0 and step_value and step_value > 0 else None
    return points, factor


def position_valuation(position):
    """Compare like-for-like cash quotes of the remaining long position."""
    if position.get('instrumentType') not in COMPARABLE_INSTRUMENTS:
        return None, None, None, None
    count = quantity(position.get('quantity'))
    currency, price = bank_money(position.get('currentPrice'))
    cost_currency, cost = bank_money(position.get('averagePositionPrice'))
    if count is None or count == 0 or count < 0 and position.get('instrumentType') != 'option':
        return None, None, None, None
    value = price * abs(count) if price is not None and price >= 0 else None
    purchase = cost * abs(count) if cost is not None and cost > 0 else None
    if value is None or purchase is None or currency != cost_currency:
        return value, purchase, None, None
    change = value - purchase if count > 0 else purchase - value
    return value, purchase, change, change / purchase * 100


def event_asset_kind(event):
    operation = event.get('type')
    if operation in MARGIN_TYPES:
        return 'futures'
    if operation == 'OPERATION_TYPE_COUPON':
        return 'bond'
    instrument = str(event.get('instrumentKind') or event.get('instrumentType') or '').lower()
    instrument = instrument.removeprefix('instrument_type_')
    return 'futures' if instrument == 'future' else instrument


def previous_evening_prices(portfolio, response, observed_at):
    """Accept only a dated bank evening quote preceding the snapshot's market day."""
    instruments = {row.get('instrumentUid') for row in portfolio.get('positions', ())
                   if row.get('instrumentType') in CLOSE_PRICE_INSTRUMENTS}
    observed = datetime.fromisoformat(observed_at).astimezone(MOSCOW_TIME).date()
    rows = response.get('closePrices')
    if not isinstance(rows, list):
        return {}
    prices, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        uid = row.get('instrumentUid')
        if not isinstance(uid, str) or uid not in instruments:
            continue
        if uid in seen:
            prices.pop(uid, None)
            continue
        seen.add(uid)
        try:
            evening = datetime.fromisoformat(row['eveningSessionPriceTime'])
            session = datetime.fromisoformat(row['time'])
            if evening.utcoffset() is None or session.utcoffset() is None:
                continue
            day = evening.astimezone(MOSCOW_TIME).date()
            session_day = session.astimezone(MOSCOW_TIME).date()
            if not 1 <= (observed - day).days <= 7 or session_day > observed:
                continue
            if day < session_day < observed:
                continue
            price = quantity(row.get('eveningSessionPrice'))
            if price is not None and price.is_finite() and price > 0:
                prices[uid] = {'price': str(price), 'day': day.isoformat()}
        except (KeyError, TypeError, ValueError, ArithmeticError):
            continue
    return prices


_LISTED_NAMES = {
    'AFKS': 'АФК «Система»', 'RU000A0DQZE3': 'АФК «Система»',
    'SGZH': 'Сегежа Групп', 'AFLT': 'Аэрофлот', 'GAZP': 'Газпром',
    'PLZL': 'Полюс', 'SELG': 'Селигдар', 'SMLT': 'Группа «Самолёт»',
    'RU000A10CZA1': 'ГК «Самолёт» БО-П20',
    'RTKM': 'Ростелеком', 'RTKMP': 'Ростелеком (прив.)',
    'TATN': 'Татнефть', 'TATNP': 'Татнефть (прив.)',
    'CHMF': 'Северсталь', 'MAGN': 'ММК', 'SNGS': 'Сургутнефтегаз',
    'SNGSP': 'Сургутнефтегаз (прив.)', 'SBER': 'Сбербанк', 'SBERP': 'Сбербанк (прив.)',
    'VTBR': 'ВТБ', 'X5': 'ИКС 5', 'MGNT': 'Магнит', 'NVTK': 'НОВАТЭК',
    'OZON': 'Озон', 'LKOH': 'ЛУКОЙЛ', 'GMKN': 'Норникель', 'ROSN': 'Роснефть',
    'MOEX': 'Московская биржа', 'MTSS': 'МТС', 'LQDT': 'ВИМ Ликвидность',
    'TMON': 'Т-Капитал Денежный рынок', 'SIBN': 'Газпром нефть',
    'RU000A10B3Q2': 'Биннофарм Групп 001Р-05', 'RU000A10GDN2': 'Софтлайн 002Р-03',
    'RAGR': 'Русагро', 'RU000A0JQUZ6': 'Русагро',
    'TGLD': 'Т-Капитал Золото', 'TGLD@': 'Т-Капитал Золото', 'RU000A101X50': 'Т-Капитал Золото',
    'RU000A10FX26': 'Фабрика ПО 001Р-02',
}


class BankDataset:
    def __init__(self, broker, zone, links=None):
        self.broker = broker
        self.zone = zone
        self.accounts = []
        self.links = links or {}
        self.reload()

    def reload(self):
        self.accounts = self.broker.accounts()
        load_reference = getattr(self.broker, 'security_reference', None)
        self.security_reference = load_reference() if callable(load_reference) else {}
        previous = getattr(self, 'snapshots', {})
        self.snapshots = {}
        self._position_operation_indexes = {}
        self.unreadable_snapshots = set()
        for account in self.accounts:
            key = account['id']
            try:
                data = self.broker.projection(key)
                if data is not None:
                    self.snapshots[key] = data
            except Exception:
                self.unreadable_snapshots.add(key)
                if key in previous:
                    self.snapshots[key] = previous[key]
        fingerprints = {}
        for key, snapshot in self.snapshots.items():
            remote = snapshot.get('account_id')
            if isinstance(remote, str) and remote:
                fingerprints.setdefault(sha256(remote.encode()).hexdigest(), []).append(key)
        self.statement_values = defaultdict(dict)
        self.api_values = defaultdict(dict)
        directory = getattr(self.broker, 'directory', None)
        if directory is not None:
            conflicts = set()
            root = Path(directory).parent
            records = load_valuations(root / FILENAME) or load_valuations(root / LEGACY_FILENAME)
            for record in records:
                matches = fingerprints.get(record.account, [])
                if len(matches) != 1:
                    continue
                key = matches[0]
                previous = self.statement_values[key].get(record.day)
                if previous is not None and (previous.value, previous.missing, previous.price_day, previous.replayed) != (
                        record.value, record.missing, record.price_day, record.replayed):
                    conflicts.add((key, record.day))
                self.statement_values[key][record.day] = record
            for key, day in conflicts:
                del self.statement_values[key][day]
            api_records = load_api_valuations(root / API_HISTORY_FILENAME)
            for record in api_records:
                matches = fingerprints.get(record.account, [])
                if len(matches) != 1:
                    continue
                key = matches[0]
                origin = self.snapshots[key].get('history_coverage', {}).get('origin')
                if origin and datetime.fromisoformat(origin).astimezone(MOSCOW_TIME).date() == record.opened:
                    self.api_values[key][record.day] = record
        self.ledger_accounts = {}
        for local, link in self.links.items():
            if not isinstance(link, dict):
                continue
            matches = fingerprints.get(link.get('identity_sha256'), [])
            if len(matches) == 1:
                self.ledger_accounts[str(local)] = matches[0]
        for local, key in tuple(self.ledger_accounts.items()):
            if tuple(self.ledger_accounts.values()).count(key) > 1:
                for conflicting, candidate in tuple(self.ledger_accounts.items()):
                    if candidate == key:
                        del self.ledger_accounts[conflicting]

    def ledger_key(self, local):
        return None if local is None else self.ledger_accounts.get(str(local), '')

    def comparison_positions(self, row):
        """Show unique matches within a confirmed local-to-bank account pair."""
        kind = LEDGER_KINDS.get(row['kind'])
        records = row.get('raw_records', ())
        identifiers = {str(record.get(field) or '').strip().upper()
                       for record in records for field in ('ticker', 'isin', 'figi', 'instrument_uid')} - {''}
        scope = {self.ledger_key(leg['account_id']) for leg in row.get('detail_legs', row.get('legs', ()))
                 if leg['account_id'] is not None}
        for key in sorted(scope - {'', None}):
            entries = [(name, position) for name, position in self.positions(key, kind)
                       if identifiers.intersection(str(position.get(field) or '').strip().upper()
                                                   for field in ('ticker', 'figi', 'instrumentUid'))]
            if len(entries) == 1:
                yield entries[0]

    def selected(self, key):
        return [account for account in self.accounts if key is None or account['id'] == key]

    def observed(self, key):
        return [(account, self.snapshots[account['id']]) for account in self.selected(key)
                if account['id'] in self.snapshots]

    def complete_history(self, key):
        selected, observed = self.selected(key), self.observed(key)
        return bool(selected) and len(selected) == len(observed) and all(
            snapshot.get('pagination_complete') and not snapshot.get('identity_quarantine')
            for _, snapshot in observed
        )

    def payout_record_quantity(self, key, position, record_day):
        """Use today's balance only if it is still valid at the past record date."""
        from .bank_history_replay import CASH_EVENTS, market_day

        snapshot = self.snapshots[key]
        coverage = snapshot.get('history_coverage', {})
        origin, target = coverage.get('origin'), coverage.get('target')
        if (not self.complete_history(key) or not origin or not target
                or not market_day(origin) <= record_day <= market_day(target)):
            return None
        for event in snapshot.get('operations', ()):
            if (event.get('state') not in ('OPERATION_STATE_EXECUTED', 'OPERATION_STATE_PROGRESS')
                    or market_day(event['date']) < record_day):
                continue
            operation = event.get('type', '').removeprefix('OPERATION_TYPE_')
            if operation in CASH_EVENTS and operation not in ('BOND_REPAYMENT_FULL', 'FUTURE_EXPIRATION', 'OPTION_EXPIRATION'):
                continue
            if (not (event.get('instrumentUid') or event.get('figi'))
                    or event.get('instrumentUid') == position.get('instrumentUid')
                    or event.get('figi') and event['figi'] == position.get('figi')):
                return None
        return quantity(position.get('quantity'))

    def account_snapshot_times(self, key):
        """Return each account's valuation timestamp, including failed refreshes."""
        results = getattr(self.broker, 'last_refresh_results', {})
        entries = []
        for account in self.selected(key):
            data = self.snapshots.get(account['id'], {})
            stamp = (data.get('finalization') or {}).get('portfolio_at') or data.get('fetched_at')
            try:
                parsed = datetime.fromisoformat(stamp)
                at = parsed.astimezone(self.zone) if parsed.tzinfo else None
            except (TypeError, ValueError):
                at = None
            entries.append((account, at, results.get(account['id']) is False or
                            account['id'] in self.unreadable_snapshots))
        return entries

    def snapshot_summary(self, key, *, today=None):
        entries = self.account_snapshot_times(key)
        dates = {at.date() for _, at, _ in entries if at}
        if len(dates) > 1:
            return 'Снимки за разные даты'
        if any(failed for _, _, failed in entries):
            return 'Есть счета, которые не обновились'
        if dates and any(at is None for _, at, _ in entries):
            return 'Есть счета без снимка'
        if dates and min(dates) < (today or datetime.now(self.zone).date()):
            return 'Сохранённые снимки'
        return ''

    def snapshot_label(self, key):
        entries = self.account_snapshot_times(key)
        if not entries:
            return 'Т-Банк · снимок недоступен'
        headline = self.snapshot_summary(key)
        today = datetime.now(self.zone).date()
        parts = []
        for account, at, failed in entries:
            state = f'{at:%d.%m.%Y %H:%M}' if at else 'нет снимка'
            if account['id'] in self.unreadable_snapshots:
                state += ' (ошибка чтения, показан сохранённый)' if at else ' (ошибка чтения)'
            elif failed:
                state += ' (не обновился)'
            elif at and at.date() < today:
                state += ' (сохранённый)'
            parts.append(f'{account["name"]} · {state}')
        return ' · '.join(filter(None, ('Т-Банк', headline, '  |  '.join(parts))))

    def rub_total(self, key, rows):
        if not self.complete_history(key) or any(row[3] is None for row in rows):
            return None
        return sum((value for _, _, _, code, value in rows if code == 'RUB'), ZERO)

    def total(self, key, field):
        selected = self.selected(key)
        values = [bank_money(s['portfolio'].get(field)) for _, s in self.observed(key)]
        known = [value for code, value in values if code == 'RUB']
        return sum(known, ZERO) if selected and len(known) == len(selected) else None

    def portfolio_months(self, key, start, today, *, history='statements'):
        """Same-day bank or reconstructed valuations and independently reported RUB flows."""
        selected, observed = self.selected(key), self.observed(key)
        sources = []
        for _, snapshot in observed:
            daily = {}
            points = list(snapshot.get('portfolio_observations', ()))
            currency, current = bank_money(snapshot['portfolio'].get('totalAmountPortfolio'))
            at = (snapshot.get('finalization') or {}).get('portfolio_at') or snapshot.get('fetched_at')
            if currency == 'RUB' and at:
                points.append((at, str(current)))
            for timestamp, amount in points:
                local = datetime.fromisoformat(timestamp).astimezone(self.zone)
                if local.date() > today:
                    continue
                day = local.date()
                if day not in daily or local > daily[day][0]:
                    daily[day] = local, Decimal(amount)
            sources.append(daily)
        values = {}
        if selected and len(selected) == len(sources):
            for day in sorted(set.intersection(*(set(series) for series in sources))):
                values[day.replace(day=1)] = (day, sum((series[day][1] for series in sources), ZERO))
        estimates = {}
        api = history in ('api', 'checked')
        statement_sources = [] if api else [self.statement_values.get(account['id'], {}) for account in selected]
        if statement_sources:
            for day in sorted(set.intersection(*(set(series) for series in statement_sources))):
                month = day.replace(day=1)
                if day > today or month in values:
                    continue
                records = [series[day] for series in statement_sources]
                price_days = {row.price_day for row in records if row.price_day}
                if len(price_days) > 1:
                    continue
                estimates[month] = (day, sum((row.value for row in records), ZERO),
                                    sum(row.missing for row in records), next(iter(price_days), None),
                                    any(row.replayed for row in records), False, (), False, False)
        if api:
            estimates = self.api_months(selected, values, today, checked=history == 'checked')
        bounds = [datetime.fromisoformat(target) for _, snapshot in observed
                  if (target := snapshot.get('history_coverage', {}).get('target'))]
        cutoff = min(bounds) if bounds and len(bounds) == len(selected) and self.complete_history(key) else None
        through = cutoff.astimezone(self.zone).date() if cutoff else None
        flows = defaultdict(lambda: [ZERO, ZERO])
        missing_flows = set()
        for day, _, category, currency, value, event in self.event_records(key, FUNDING, start):
            if day > today:
                continue
            if cutoff and datetime.fromisoformat(event['date']) > cutoff:
                continue
            month = day.replace(day=1)
            if currency is None or value is None:
                missing_flows.add((month, category))
            elif currency == 'RUB':
                flows[month][FUNDING.index(category)] += value
        first = start or min((*values, *estimates, *flows, today.replace(day=1)))
        months = []
        month = first
        while month <= today:
            next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
            end = min(today, next_month - timedelta(days=1))
            # The open month is explicitly shown through the latest covered day.
            covered = through is not None and (end <= through or month <= through and end == today)
            deposit, withdrawal = (flows[month][i] if covered and (month, category) not in missing_flows else None
                                   for i, category in enumerate(FUNDING))
            valued_on, value = values.get(month, (None, None))
            if month in estimates:
                valued_on, value, unpriced, price_day, replayed, cash_checked, details, opening, listing = estimates[month]
                months.append(PortfolioMonth(month, valued_on, value, deposit, withdrawal,
                                             True, unpriced, price_day, replayed, api, cash_checked, details, opening,
                                             listing))
            else:
                months.append(PortfolioMonth(month, valued_on, value, deposit, withdrawal))
            month = next_month
        return months, through

    def api_months(self, accounts, values, today, *, checked=False):
        from .bank_history_replay import LISTING_CLOSE_DAY, listing_close_supplement

        sources = [self.api_values.get(account['id'], {}) for account in accounts]
        if not sources or not all(sources):
            return {}
        result = {}
        origins = [next(iter(series.values())).opened for series in sources]
        for day in sorted(set().union(*sources)):
            month = day.replace(day=1)
            if day > today or month in values:
                continue
            active_accounts = [account for origin, account in zip(origins, accounts) if origin <= day]
            records = [series.get(day) for origin, series in zip(origins, sources) if origin <= day]
            if any(row is None for row in records):
                continue
            amounts = [row.checked_cash if checked and row.checked_cash is not None else row.value for row in records]
            known = [amount for amount in amounts if amount is not None]
            missing = sum(row.checked_missing if checked and row.checked_missing is not None else row.missing
                          for row in records)
            checked_cash = checked and any(row.checked_cash is not None for row in records)
            account_details = [row.checked_details if checked and row.checked_cash is not None else row.details
                               for row in records]
            details = []
            opening = checked and bool(records) and all(row.opening_confirmed for row in records)
            value = sum(known, ZERO) if known else None
            listing = False
            for account, unresolved in zip(active_accounts, account_details):
                labels = ()
                if checked and day == LISTING_CLOSE_DAY and value is not None and unresolved:
                    extra, labels = listing_close_supplement(
                        self.snapshots.get(account['id']), day, unresolved)
                    value += extra
                    missing -= len(labels)
                    listing = listing or bool(labels)
                details.extend((account['name'], item, reason) for item, reason in unresolved if item not in labels)
            quote_days = {row.price_day for row in records if row.price_day}
            if len(quote_days) > 1:
                continue
            result[month] = (day, value, missing, next(iter(quote_days), None), False, checked_cash,
                             tuple(details), opening, listing)
        return result

    def structure(self, key):
        observed = self.observed(key)
        return [(name, self.total(key, field)) for name, field in CLASSES.values()
                if any(field in data['portfolio'] for _, data in observed)]

    def positions(self, key, kind):
        return [(account['name'], row) for account, row in self.position_records(key, kind)]

    def purchase_comparison(self, key, kind=None):
        """Sum comparable RUB prices for the same open long positions in both columns."""
        positions = [(name, row) for name, row in self.positions(key, kind)
                     if row.get('instrumentType') != 'currency' and quantity(row.get('quantity')) != ZERO]
        purchase, current, matched = ZERO, ZERO, 0
        for _, row in positions:
            if row.get('instrumentType') not in COMPARABLE_INSTRUMENTS or (quantity(row.get('quantity')) or ZERO) < 0:
                continue
            value, cost, change, _ = position_valuation(row)
            if change is None or bank_money(row.get('currentPrice'))[0] != 'RUB':
                continue
            purchase += cost
            current += value
            matched += 1
        return PurchaseComparison(purchase, current, matched, len(positions),
                                  len(self.selected(key)) - len(self.observed(key)))

    def position_records(self, key, kind):
        return [(account, row) for account, snapshot in self.observed(key)
                for row in snapshot['portfolio'].get('positions', [])
                if (kind is None or row.get('instrumentType') == kind)]

    def currency_balances(self, key):
        """Native-currency amounts reported by the broker; never mix currencies."""
        result = defaultdict(list)
        for account, snapshot in self.observed(key):
            cash = snapshot.get('cash_availability', {}).get('currencies', ())
            by_currency = {}
            reported = [*snapshot.get('positions', {}).get('money', ()),
                        *(entry.get('reported_balance') for entry in cash)]
            for raw in reported:
                code, balance = bank_money(raw)
                if code:
                    by_currency[code] = balance
            for code, balance in by_currency.items():
                result[code].append((account['name'], balance))
        return [(code, result[code]) for code in sorted(result, key=lambda code: (code != 'RUB', code))]

    def archived_positions(self, key, kind):
        """Previously traded instruments absent from the published holdings."""
        archive_types = {'OPERATION_TYPE_BUY', 'OPERATION_TYPE_BUY_CARD', 'OPERATION_TYPE_BUY_MARGIN',
                         'OPERATION_TYPE_SELL', 'OPERATION_TYPE_SELL_CARD', 'OPERATION_TYPE_SELL_MARGIN',
                         'OPERATION_TYPE_BOND_REPAYMENT_FULL', 'OPERATION_TYPE_FUTURE_EXPIRATION',
                         'OPERATION_TYPE_OPTION_EXPIRATION'}
        for account, snapshot in self.observed(key):
            if not snapshot.get('fetched_at'):
                continue
            operations = snapshot.get('operations', ())
            aliases = defaultdict(set)
            for row in (*snapshot['portfolio'].get('positions', ()), *operations):
                if row.get('figi') and row.get('instrumentUid'):
                    aliases[row['figi']].add(row['instrumentUid'])

            def identity(row):
                uid, figi = row.get('instrumentUid'), row.get('figi')
                candidates = aliases.get(figi, ())
                return uid or (next(iter(candidates)) if len(candidates) == 1 else figi if not candidates else None)

            active = {identity(row) for row in snapshot['portfolio'].get('positions', ())
                      if quantity(row.get('quantity')) != ZERO}
            seen = set(active)
            for row in sorted(operations, key=lambda event: event.get('date', ''), reverse=True):
                asset = event_asset_kind(row)
                code = identity(row)
                if (not code or code in seen or asset not in LEDGER_KINDS.values()
                        or kind is not None and asset != kind or row.get('type') not in archive_types
                        or row.get('state') != 'OPERATION_STATE_EXECUTED'):
                    continue
                seen.add(code)
                uid = row.get('instrumentUid')
                candidates = aliases.get(row.get('figi'), ())
                if uid is None and len(candidates) == 1:
                    uid = next(iter(candidates))
                yield account, {'instrumentType': asset, 'figi': row.get('figi'), 'instrumentUid': uid,
                                'ticker': row.get('ticker'), 'quantity': {'units': '0'}, 'archived': True}

    def daily_price_change(self, key, position):
        quote = self.snapshots.get(key, {}).get('evening_closes', {}).get(position.get('instrumentUid'))
        if not quote or position.get('instrumentType') not in CLOSE_PRICE_INSTRUMENTS:
            return None
        count = quantity(position.get('quantity'))
        if not count:
            return None
        previous = Decimal(quote['price'])
        if position.get('instrumentType') == 'futures':
            current, _, exposure, _, at = self.futures_quote(key, position)
            if current is None or exposure is None or not at:
                return None
            if datetime.fromisoformat(at).astimezone(MOSCOW_TIME).date() <= datetime.fromisoformat(quote['day']).date():
                return None
            direction = 1 if count > 0 else -1
            ratio = (current - previous) / previous * direction
            return (current - previous) * exposure / current * direction, ratio * 100, quote['day'], previous
        currency, current = bank_money(position.get('currentPrice'))
        if currency != 'RUB' or current is None or current <= 0:
            return None
        movement = current - previous
        return movement * count, movement / previous * 100 * (1 if count > 0 else -1), quote['day'], previous

    def broker_daily_change(self, key, position):
        """Use the broker's daily result and estimate its base from the open position."""
        currency, change = bank_money(position.get('dailyYield'))
        percent = quantity(position.get('dailyYieldRelative'))
        if percent is not None and percent.is_finite():
            return currency, change, percent, False

        count = quantity(position.get('quantity'))
        if change is None or not currency or not count:
            return currency, change, None, False
        kind = position.get('instrumentType')
        if kind == 'futures':
            _, _, exposure, _, _ = self.futures_quote(key, position)
            value_currency = 'RUB'
        elif kind in COMPARABLE_INSTRUMENTS:
            value_currency, price = bank_money(position.get('currentPrice'))
            exposure = price * abs(count) if price is not None and price >= 0 else None
        else:
            return currency, change, None, False
        if exposure is None or value_currency != currency:
            return currency, change, None, False
        base = exposure - change if count > 0 else exposure + change
        return (currency, change, change / base * 100, True) if base > 0 else (currency, change, None, False)

    def futures_quote(self, key, position):
        quote = self.snapshots.get(key, {}).get('future_quotes', {}).get(position.get('instrumentUid'), {})
        points, factor = futures_terms(quote)
        entry = quantity(position.get('averagePositionPricePt'))
        contracts = quantity(position.get('quantity'))
        multiplier = abs(contracts) * factor if contracts and factor is not None else None
        current = points * multiplier if points is not None and multiplier is not None else None
        initial = entry * multiplier if entry is not None and multiplier is not None else None
        return points, entry, current, initial, quote.get('at')

    @staticmethod
    def futures_entry_change(position, current, initial):
        """Mark-to-entry movement of the open contracts, excluding cash postings."""
        contracts = quantity(position.get('quantity'))
        if not contracts or current is None or initial is None or initial <= 0:
            return None, None
        change = (current - initial) if contracts > 0 else (initial - current)
        return change, change / initial * 100

    def position_operations(self, key, position, *, bond_figi_history=False):
        uid = position.get('instrumentUid')
        figi = position.get('figi')
        position_uid = position.get('positionUid')
        include_bond_history = bond_figi_history and position.get('instrumentType') == 'bond'
        allow_bond_alias = (
            include_bond_history and bool(figi)
            and sum(row.get('figi') == figi and bool(quantity(row.get('quantity')))
                    for _, row in self.position_records(key, 'bond')) == 1
        )

        def matches(row):
            event_uid = row.get('instrumentUid')
            if (include_bond_history
                    and row.get('instrumentType') == 'bond' and position_uid
                    and row.get('positionUid') == position_uid):
                return True
            if uid and event_uid:
                return uid == event_uid or (allow_bond_alias and figi == row.get('figi')
                                            and row.get('instrumentType') in (None, '', 'bond'))
            return bool(figi and figi == row.get('figi'))

        operations = []
        for account, snapshot in self.observed(key):
            rows = snapshot.get('operations', ())
            by_uid, by_figi, by_position = self._operation_indexes(account['id'], rows)
            candidates = set(by_uid.get(uid, ()))
            candidates.update(by_figi.get(figi, ()))
            if include_bond_history:
                candidates.update(by_position.get(position_uid, ()))
            for index in sorted(candidates):
                row = rows[index]
                children = row.get('childOperations') or ()
                if row.get('type') in MARGIN_TYPES and children:
                    # The parent payment is the account-wide clearing entry.
                    # Use the breakdown instead wherever it is present.
                    operations.extend({**row, 'payment': child.get('payment')}
                                      for child in children if uid and child.get('instrumentUid') == uid)
                elif matches(row):
                    operations.append(row)
        return operations

    def _operation_indexes(self, account, rows):
        if account not in self._position_operation_indexes:
            by_uid, by_figi, by_position = defaultdict(list), defaultdict(list), defaultdict(list)
            for index, row in enumerate(rows):
                if row.get('state') != 'OPERATION_STATE_EXECUTED':
                    continue
                children = row.get('childOperations') or ()
                if row.get('type') in MARGIN_TYPES and children:
                    for uid in {child.get('instrumentUid') for child in children} - {None, ''}:
                        by_uid[uid].append(index)
                    continue
                if uid := row.get('instrumentUid'):
                    by_uid[uid].append(index)
                if figi := row.get('figi'):
                    by_figi[figi].append(index)
                if row.get('instrumentType') == 'bond' and (position_uid := row.get('positionUid')):
                    by_position[position_uid].append(index)
            self._position_operation_indexes[account] = by_uid, by_figi, by_position
        return self._position_operation_indexes[account]

    def position_tickers(self, key):
        """Recover the ticker only when published bank operations agree on an instrument UID."""
        tickers = defaultdict(set)
        for _, snapshot in self.observed(key):
            for row in (*snapshot.get('operations', ()), *snapshot.get('portfolio', {}).get('positions', ())):
                uid, ticker = row.get('instrumentUid'), row.get('ticker')
                if uid and ticker:
                    tickers[uid].add(ticker)
        return {uid: next(iter(values)) for uid, values in tickers.items() if len(values) == 1}

    @staticmethod
    def instrument_name(ticker, figi, groups):
        identifiers = {str(value).upper() for value in (ticker, figi) if value}
        names = {group['name'] for group in groups for raw in group.get('raw_records', ())
                 if group['name'].strip().upper() not in identifiers
                 and identifiers.intersection(str(raw.get(field) or '').upper()
                                              for field in ('ticker', 'isin', 'figi'))}
        if len(names) == 1:
            return next(iter(names))
        for identifier in (ticker, figi):
            code = str(identifier or '').upper()
            name = _LISTED_NAMES.get(code) or bundled_instrument_name(code)
            if name and name.upper() not in identifiers:
                return name
            brand = VERIFIED_BRANDS.get(SHARE_LOGO_IDENTITIES.get(code, code))
            if brand:
                return brand[1]
        return ticker or figi or 'Инструмент не указан'

    def payout_schedule_coverage(self, key, day):
        expected = set()
        fresh = set()
        for account, position in self.position_records(key, None):
            uid, kind = position.get('instrumentUid'), position.get('instrumentType')
            count = quantity(position.get('quantity'))
            if not uid or kind not in ('bond', 'share', 'etf') or count is None or count <= 0:
                continue
            remote = account['id']
            cache = self.snapshots[remote].get('payout_schedules', {}).get(uid, {})
            for field in ('fetched', 'principal_fetched') if kind == 'bond' else ('fetched',):
                item = remote, uid, field
                expected.add(item)
                if cache.get(field) == day.isoformat():
                    fresh.add(item)
        return len(fresh), len(expected)

    def event_records(self, key, categories, start=None, *, kind=None, states=('OPERATION_STATE_EXECUTED',),
                      event_types=None):
        labels = EVENT_TYPES if event_types is None else event_types
        for account, snapshot in self.observed(key):
            for event in snapshot['operations']:
                label = labels.get(event.get('type'))
                if label not in categories or event.get('state') not in states:
                    continue
                if kind is not None and event_asset_kind(event) != kind:
                    continue
                day = datetime.fromisoformat(event['date']).astimezone(self.zone).date()
                if start is not None and day < start:
                    continue
                currency, value = bank_money(event.get('payment'))
                yield day, account, label, currency, value, event

    def events(self, key, categories, start=None, *, kind=None):
        return sorted(((day, account['name'], label, currency, value)
                       for day, account, label, currency, value, _
                       in self.event_records(key, categories, start, kind=kind)),
                      key=lambda row: row[0], reverse=True)

    @staticmethod
    def monthly(rows, categories):
        groups = defaultdict(lambda: [ZERO] * len(categories))
        for day, _, name, currency, value in rows:
            if currency == 'RUB':
                groups[day.year, day.month][categories.index(name)] += value
        return groups
