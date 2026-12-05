"""Verified position snapshots and published payment conditions."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID
from shared.money import Money
from shared.periods import Period
from shared.quality import Coverage
from features.income.models import IncomeEvent, require_uuid, require_text, optional_date


def references(values):
    if isinstance(values,(str,bytes)):
        raise TypeError('Source references must be a collection')
    result=tuple(values)
    if not result:
        raise ValueError('At least one source reference is required')
    for value in result:
        require_text(value,'source_ref')
    return tuple(sorted(set(result)))


def finite_decimal(value,name,*,optional=False):
    if optional and value is None:
        return
    if not isinstance(value,Decimal):
        raise TypeError(name+' must be Decimal')
    if not value.is_finite() or value<0:
        raise ValueError(name+' must be finite and nonnegative')


@dataclass(frozen=True)
class PositionSnapshot:
    account_id: UUID
    instrument_id: UUID
    quantity: Decimal
    quantity_as_of: date
    cost_basis: Money | None
    source_refs: tuple[str,...]
    coverage: Coverage

    def __post_init__(self):
        require_uuid(self.account_id,'account_id'); require_uuid(self.instrument_id,'instrument_id')
        finite_decimal(self.quantity,'quantity')
        if type(self.quantity_as_of) is not date:
            raise TypeError('Position requires a calendar date')
        if self.cost_basis is not None and not isinstance(self.cost_basis,Money):
            raise TypeError('cost_basis must be Money')
        if not isinstance(self.coverage,Coverage):
            raise TypeError('Position requires typed coverage')
        object.__setattr__(self,'source_refs',references(self.source_refs))


@dataclass(frozen=True)
class NominalPoint:
    effective_on: date
    nominal: Money

    def __post_init__(self):
        if type(self.effective_on) is not date or not isinstance(self.nominal,Money):
            raise TypeError('Nominal point requires date and Money')
        if self.nominal.amount<0:
            raise ValueError('Nominal cannot be negative')


@dataclass(frozen=True)
class CouponTerms:
    rate_kind: str
    annual_rate: Decimal | None
    accrual_period: Period
    day_count: str
    nominal_policy: str

    def __post_init__(self):
        if self.rate_kind not in {'fixed','floating'}:
            raise ValueError('Unsupported coupon rate kind')
        finite_decimal(self.annual_rate,'annual_rate',optional=True)
        if not isinstance(self.accrual_period,Period):
            raise TypeError('Accrual period must be Period')
        if self.day_count not in {'ACT/365F','ACT/366F','ACT/360'}:
            raise ValueError('A supported explicit day count is required')
        if self.nominal_policy not in {'period_start','daily_balance'}:
            raise ValueError('A supported explicit nominal policy is required')


@dataclass(frozen=True)
class PublishedSchedule:
    event: IncomeEvent
    unit_amount: Money | None
    nominal_schedule: tuple[NominalPoint,...]
    record_date: date | None
    source_refs: tuple[str,...]
    coupon_terms: CouponTerms | None = None

    def __post_init__(self):
        if not isinstance(self.event,IncomeEvent):
            raise TypeError('Schedule requires an IncomeEvent')
        if self.unit_amount is not None:
            if not isinstance(self.unit_amount,Money):
                raise TypeError('Published gross unit amount must be Money')
            if self.unit_amount.amount<0:
                raise ValueError('Expected unit amount cannot be negative')
        optional_date(self.record_date,'record_date')
        if self.coupon_terms is not None and not isinstance(self.coupon_terms,CouponTerms):
            raise TypeError('coupon_terms must be CouponTerms')
        points={}
        for point in self.nominal_schedule:
            if not isinstance(point,NominalPoint):
                raise TypeError('Nominal schedule requires NominalPoint objects')
            if point.effective_on in points and points[point.effective_on]!=point:
                raise ValueError('Conflicting nominal values on the same date')
            points[point.effective_on]=point
        values=tuple(points[d] for d in sorted(points))
        if len({p.nominal.currency for p in values})>1:
            raise ValueError('Nominal schedule cannot mix currencies')
        if self.unit_amount is not None and values and self.unit_amount.currency!=values[0].nominal.currency:
            raise ValueError('Published amount and nominal currency differ')
        object.__setattr__(self,'nominal_schedule',values)
        object.__setattr__(self,'source_refs',references(self.source_refs))
