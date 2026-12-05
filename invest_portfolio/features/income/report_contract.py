"""Renderer-neutral period-report request and result for income data.

This module has no Qt or persistence dependency. It scopes already loaded
source rows and describes the exact data a renderer may present; it does not
convert currencies or infer missing amounts.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

_STATUSES = frozenset(('received', 'waiting', 'announced', 'estimated', 'principal'))
_FILTER_STATUSES = _STATUSES - {'principal'}
_CURRENCY_POLICIES = frozenset(('single-display-unit', 'source-native-unconverted'))


@dataclass(frozen=True)
class IncomePeriodRequest:
    period_start: date
    period_end: date
    account_id: int | str | None = None
    account_name: str | None = None
    payment_kind: str | None = None
    status: str | None = None
    detail_start: date | None = None
    detail_end: date | None = None
    include_principal: bool = False
    as_of: date | None = None
    currency_policy: str = 'single-display-unit'
    currency_basis: str = 'source-values-unconverted'
    completeness_notes: tuple[str, ...] = ()
    average_periods: Decimal = Decimal(12)
    valuation_amount: Decimal | None = None
    valuation_as_of: date | None = None
    valuation_notes: tuple[str, ...] = ()

    def __post_init__(self):
        _require_date(self.period_start, 'period_start')
        _require_date(self.period_end, 'period_end')
        if self.period_end <= self.period_start:
            raise ValueError('period_end must be later than period_start')
        if (self.detail_start is None) != (self.detail_end is None):
            raise ValueError('detail_start and detail_end must be supplied together')
        if self.detail_start is not None:
            _require_date(self.detail_start, 'detail_start')
            _require_date(self.detail_end, 'detail_end')
            if self.detail_end <= self.detail_start:
                raise ValueError('detail_end must be later than detail_start')
            if self.detail_start < self.period_start or self.detail_end > self.period_end:
                raise ValueError('detail range must be inside the report period')
        if self.include_principal:
            if self.as_of is None:
                raise ValueError('as_of is required when principal rows are included')
        if self.as_of is not None:
            _require_date(self.as_of, 'as_of')
        if self.status is not None and self.status not in _FILTER_STATUSES:
            raise ValueError('status must be a filterable income status or None; principal uses include_principal')
        if self.currency_policy not in _CURRENCY_POLICIES:
            raise ValueError('currency_policy must declare a single display unit or unconverted source values')
        if not isinstance(self.currency_basis, str) or not self.currency_basis.strip():
            raise ValueError('currency_basis must describe how amounts are presented')
        if not isinstance(self.average_periods, Decimal) or not self.average_periods.is_finite() or self.average_periods <= 0:
            raise ValueError('average_periods must be a positive finite Decimal')
        if self.valuation_amount is not None:
            if not isinstance(self.valuation_amount, Decimal) or not self.valuation_amount.is_finite() or self.valuation_amount < 0:
                raise ValueError('valuation_amount must be a non-negative finite Decimal or None')
        if self.valuation_as_of is not None:
            _require_date(self.valuation_as_of, 'valuation_as_of')
        object.__setattr__(self, 'completeness_notes', tuple(self.completeness_notes))
        object.__setattr__(self, 'valuation_notes', tuple(self.valuation_notes))


@dataclass(frozen=True)
class IncomeMonthPoint:
    period_start: date
    period_end: date
    amounts_by_status: tuple[tuple[str, Decimal], ...]
    source_row_ids: tuple[str, ...]

    @property
    def total(self):
        return sum((amount for _, amount in self.amounts_by_status), Decimal(0))


@dataclass(frozen=True)
class IncomePeriodResult:
    request: IncomePeriodRequest
    chart_rows: tuple[object, ...]
    principal_rows: tuple[object, ...]
    detail_rows: tuple[object, ...]
    monthly_series: tuple[IncomeMonthPoint, ...]
    income_total: Decimal
    received_total: Decimal
    detail_income_total: Decimal
    detail_principal_total: Decimal
    detail_counts_by_status: tuple[tuple[str, int], ...]
    average_period_amount: Decimal
    average_daily_amount: Decimal
    payout_yield_percent: Decimal | None
    detail_yield_percent: Decimal | None
    valuation_amount: Decimal | None
    valuation_as_of: date | None
    valuation_notes: tuple[str, ...]
    currency_basis: str
    currency_policy: str
    completeness_notes: tuple[str, ...]


def build_income_period_report(rows, request, *, principal_rows=(), detail_source_rows=None):
    """Apply report scope and selection; keep principal outside income metrics."""
    if not isinstance(request, IncomePeriodRequest):
        raise TypeError('request must be an IncomePeriodRequest')

    chart_rows = tuple(row for row in rows if _matches(row, request, principal=False))
    detail_source = rows if detail_source_rows is None else detail_source_rows
    detail_income_rows = tuple(row for row in detail_source
                               if _matches(row, request, principal=False) and
                               _inside_details(row.day, request))
    principal = tuple(row for row in principal_rows
                      if request.include_principal and
                      _matches(row, request, principal=True))
    _validate_currency_policy((*chart_rows, *detail_income_rows, *principal), request)
    detail_rows = tuple(sorted(
        (*detail_income_rows,
         *(row for row in principal if _inside_details(row.day, request))),
        key=lambda row: row.day,
    ))
    income_detail = detail_income_rows
    principal_detail = tuple(row for row in detail_rows if row.status == 'principal')

    points = _monthly_series((*chart_rows, *principal), request)
    status_counts = defaultdict(int)
    for row in detail_rows:
        status_counts[row.status] += 1

    income_total = _sum(row.amount for row in chart_rows)
    detail_income_total = _sum(row.amount for row in income_detail)
    valuation = request.valuation_amount
    yield_percent = lambda amount: amount / valuation * Decimal(100) if valuation is not None and valuation > 0 else None
    return IncomePeriodResult(
        request=request,
        chart_rows=chart_rows,
        principal_rows=principal,
        detail_rows=detail_rows,
        monthly_series=points,
        income_total=income_total,
        received_total=_sum(row.amount for row in chart_rows if row.status == 'received'),
        detail_income_total=detail_income_total,
        detail_principal_total=_sum(row.amount for row in principal_detail),
        detail_counts_by_status=tuple(sorted(status_counts.items())),
        average_period_amount=income_total / request.average_periods,
        average_daily_amount=income_total / Decimal((request.period_end - request.period_start).days),
        payout_yield_percent=yield_percent(income_total),
        detail_yield_percent=yield_percent(detail_income_total),
        valuation_amount=valuation if valuation is not None and valuation > 0 else None,
        valuation_as_of=request.valuation_as_of,
        valuation_notes=request.valuation_notes,
        currency_basis=request.currency_basis,
        currency_policy=request.currency_policy,
        completeness_notes=request.completeness_notes,
    )


def _matches(row, request, *, principal):
    day = getattr(row, 'day', None)
    _require_date(day, 'row.day')
    if not request.period_start <= day < request.period_end:
        return False
    status = getattr(row, 'status', None)
    if status not in _STATUSES:
        raise ValueError('report row has an unknown income status')
    if not _matches_account(row, request):
        return False
    if principal:
        if status != 'principal' or request.payment_kind is not None:
            return False
        if request.status == 'received':
            return day <= request.as_of
        if request.status == 'estimated':
            return day > request.as_of
        return request.status is None
    if status == 'principal':
        return False
    if request.payment_kind is not None and getattr(row, 'kind', None) != request.payment_kind:
        return False
    if request.status is not None and getattr(row, 'status', None) != request.status:
        return False
    return True


def _matches_account(row, request):
    identity = request.account_id
    name = request.account_name
    row_identity = getattr(row, 'account_id', None)
    if identity is None and name is None:
        return True
    if identity == 'unresolved':
        return row_identity is None
    if identity is not None and row_identity is not None:
        return row_identity == identity
    if name is not None:
        return getattr(row, 'account', None) == name
    return row_identity == identity


def _inside_details(day, request):
    return (request.detail_start is None or
            request.detail_start <= day < request.detail_end)


def _validate_currency_policy(rows, request):
    if request.currency_policy != 'source-native-unconverted':
        return
    currencies={str(getattr(row,'currency_code',None) or '').strip().upper() for row in rows}
    if '' in currencies or len(currencies)>1:
        raise ValueError('source-native-unconverted reports require one known currency per result')


def _monthly_series(rows, request):
    rows = tuple(rows)
    grouped = defaultdict(lambda: defaultdict(Decimal))
    ids = defaultdict(list)
    base_ids = tuple(_source_row_id(row) for row in rows)
    totals = Counter(base_ids)
    occurrences = defaultdict(int)
    for row, base_id in zip(rows, base_ids):
        amount = getattr(row, 'amount', None)
        if not isinstance(amount, Decimal) or not amount.is_finite():
            raise ValueError('report row amount must be a finite Decimal')
        month_start = date(row.day.year, row.day.month, 1)
        grouped[month_start][row.status] += amount
        occurrences[base_id] += 1
        row_id = f'{base_id}#{occurrences[base_id]}' if totals[base_id] > 1 else base_id
        ids[month_start].append(row_id)

    points = []
    month_start = date(request.period_start.year, request.period_start.month, 1)
    while month_start < request.period_end:
        next_month = _add_month(month_start, 1)
        bucket_start = max(request.period_start, month_start)
        bucket_end = min(request.period_end, next_month)
        amounts = grouped[month_start]
        points.append(IncomeMonthPoint(
            bucket_start,
            bucket_end,
            tuple(sorted(amounts.items())),
            tuple(ids[month_start]),
        ))
        month_start = next_month
    return tuple(points)


def _source_row_id(row):
    payment_id = getattr(row, 'payment_id', None)
    if payment_id is not None:
        return f'payment:{payment_id}'
    source = str(getattr(row, 'source_ref', '') or '').strip() or 'derived'
    day = row.day.isoformat()
    account = getattr(row, 'account_id', None)
    kind = str(getattr(row, 'kind', '') or '')
    name = str(getattr(row, 'name', '') or '')
    asset_type = str(getattr(row, 'asset_type', '') or '')
    asset_id = str(getattr(row, 'asset_id', '') or '')
    status = str(getattr(row, 'status', '') or '')
    raw_amount = getattr(row, 'amount', None)
    amount = str(raw_amount) if raw_amount is not None else ''
    return f'source:{source}|{day}|{account}|{kind}|{asset_type}:{asset_id}|{status}|{name}|{amount}'


def _sum(values):
    total = Decimal(0)
    for value in values:
        if not isinstance(value, Decimal) or not value.is_finite():
            raise ValueError('report row amount must be a finite Decimal')
        total += value
    return total


def _add_month(day, count):
    index = day.year * 12 + day.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def _require_date(value, name):
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValueError(f'{name} must be a calendar date')
