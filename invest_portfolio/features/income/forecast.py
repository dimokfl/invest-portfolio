"""Deterministic income scenarios. No network calls, tax guesses or invented dates."""
from dataclasses import dataclass
from datetime import date,datetime,timezone
from decimal import Decimal,localcontext
import json
from uuid import UUID,uuid5
from shared.money import Money
from shared.periods import Period
from shared.quality import Coverage
from features.market.models import PositionSnapshot,PublishedSchedule
from .models import Certainty,DateWindow,DatePrecision,require_text,optional_date

FORECAST_NAMESPACE=UUID('6f619459-bc0d-4776-887b-7bc322f749ea')

@dataclass(frozen=True)
class ForecastScenario:
    as_of: datetime
    position_policy: str
    method_version: str
    tax_assessment_ref: str | None = None
    calendar_day: date | None = None

    def __post_init__(self):
        if not isinstance(self.as_of,datetime) or self.as_of.utcoffset() is None:
            raise ValueError('as_of must include timezone')
        object.__setattr__(self,'as_of',self.as_of.astimezone(timezone.utc))
        if self.position_policy not in {'unchanged','historical_only'}:
            raise ValueError('Unsupported position policy')
        require_text(self.method_version,'method_version')
        if self.tax_assessment_ref is not None:
            require_text(self.tax_assessment_ref,'tax_assessment_ref')
        optional_date(self.calendar_day,'calendar_day')

    @property
    def day(self):
        # Provider/UI may pass the actual local calendar day explicitly.
        # Default is UTC; source dates themselves are never timezone-converted.
        return self.calendar_day or self.as_of.date()


@dataclass(frozen=True)
class ForecastEntitlement:
    id: UUID
    event_id: UUID
    account_id: UUID
    instrument_id: UUID
    event_revision: int
    quantity: Decimal
    quantity_as_of: date
    date_window: DateWindow
    amount: Money | None
    source_refs: tuple[str,...]
    assumptions: tuple[str,...]
    certainty: Certainty
    scenario: ForecastScenario
    position_confirmed: bool
    coverage: Coverage
    reason: str | None = None
    net: Money | None = None


def _coupon_amount(schedule):
    if schedule.unit_amount is not None:
        return schedule.unit_amount,None
    terms=schedule.coupon_terms
    if terms is None:
        return None,'unknown_unit_amount'
    if terms.annual_rate is None:
        return None,'unknown_coupon_rate'
    points=schedule.nominal_schedule
    start,end=terms.accrual_period.start,terms.accrual_period.end_exclusive
    nominal=next((p.nominal for p in reversed(points) if p.effective_on<=start),None)
    if nominal is None:
        return None,'unknown_effective_nominal'
    denominator=Decimal({'ACT/365F':365,'ACT/366F':366,'ACT/360':360}[terms.day_count])
    with localcontext() as context:
        context.prec=34
        if terms.nominal_policy=='period_start':
            amount=nominal.amount*terms.annual_rate*Decimal((end-start).days)/denominator
        else:
            balance=nominal.amount; previous=start; weighted=Decimal(0)
            for point in points:
                if start<point.effective_on<end:
                    weighted+=balance*Decimal((point.effective_on-previous).days)
                    previous=point.effective_on;balance=point.nominal.amount
            weighted+=balance*Decimal((end-previous).days)
            amount=weighted*terms.annual_rate/denominator
    return Money(amount,nominal.currency),None


def forecast_income(holdings,schedules,period,scenario):
    if not isinstance(period,Period) or not isinstance(scenario,ForecastScenario):
        raise TypeError('Forecast requires Period and ForecastScenario')
    by_position={}
    for position in holdings:
        if not isinstance(position,PositionSnapshot):
            raise TypeError('Holdings require PositionSnapshot objects')
        key=(position.account_id,position.instrument_id,position.quantity_as_of)
        if key in by_position and by_position[key]!=position:
            raise ValueError('Conflicting positions for the same account/instrument/date')
        by_position[key]=position
    by_event={}
    for schedule in schedules:
        if not isinstance(schedule,PublishedSchedule):
            raise TypeError('Schedules require PublishedSchedule objects')
        event=schedule.event
        old=by_event.get(event.event_id)
        if old is not None:
            if old.event.instrument_id!=event.instrument_id or old.event.kind!=event.kind:
                raise ValueError('Event identity changed instrument or kind')
            if old.event.revision==event.revision and old!=schedule:
                raise ValueError('Conflicting schedules for one event revision')
        if old is None or event.revision>old.event.revision:
            by_event[event.event_id]=schedule
    groups={}
    for position in by_position.values():
        if position.quantity_as_of<=scenario.day:
            groups.setdefault((position.account_id,position.instrument_id),[]).append(position)
    results=[]
    for schedule in sorted(by_event.values(),key=lambda x:str(x.event.event_id)):
        event=schedule.event;window=event.schedule
        if window.period is not None and window.period.intersect(period) is None:
            continue
        for (account_id,instrument_id),positions in sorted(groups.items(),key=lambda x:(str(x[0][0]),str(x[0][1]))):
            if instrument_id!=event.instrument_id:
                continue
            assumptions=[]
            historical=schedule.record_date is not None and schedule.record_date<=scenario.day
            if historical:
                position=next((p for p in positions if p.quantity_as_of==schedule.record_date and p.coverage is Coverage.COMPLETE),None)
                if position is None:
                    continue
            else:
                # A forward holdings scenario is not evidence of a past right.
                if schedule.record_date is None and window.period is not None and window.end_exclusive<=scenario.day:
                    continue
                if scenario.position_policy!='unchanged':
                    continue
                position=max(positions,key=lambda p:p.quantity_as_of)
                if position.coverage is Coverage.UNKNOWN:
                    continue
                assumptions.append('portfolio_unchanged_until_record_date')
                if schedule.record_date is None:
                    assumptions.append('record_date_unknown')
                if position.quantity_as_of<scenario.day:
                    assumptions.append('position_snapshot_precedes_scenario_day')
            if position.quantity==0:
                continue
            if window.precision is DatePrecision.UNKNOWN:
                assumptions.append('payment_date_unknown')
            elif window.precision is not DatePrecision.DAY:
                assumptions.append('payment_day_unknown')
            unit,reason=_coupon_amount(schedule)
            amount=None
            if unit is not None:
                with localcontext() as context:
                    context.prec=34
                    amount=Money(unit.amount*position.quantity,unit.currency)
            if schedule.record_date is None and (window.start is None or window.start<scenario.day):
                amount=None
                reason='historical_entitlement_unknown'
                assumptions.append('payment_timing_does_not_establish_future_entitlement')
            certainty=event.certainty
            if certainty is Certainty.CONFIRMED:
                certainty=Certainty.ANNOUNCED
            if schedule.unit_amount is None and certainty is not Certainty.UNVERIFIED:
                certainty=Certainty.ESTIMATED
                assumptions.append('amount_calculated_from_published_terms')
            refs=tuple(sorted(set((*position.source_refs,*schedule.source_refs))))
            identity=json.dumps([str(event.event_id),event.revision,str(account_id),str(position.quantity),
                position.quantity_as_of.isoformat(),scenario.as_of.isoformat(),scenario.day.isoformat(),
                scenario.position_policy,scenario.method_version,scenario.tax_assessment_ref,refs],separators=(',',':'))
            results.append(ForecastEntitlement(uuid5(FORECAST_NAMESPACE,identity),event.event_id,account_id,
                instrument_id,event.revision,position.quantity,position.quantity_as_of,window,amount,
                refs,tuple(assumptions),certainty,scenario,historical,
                Coverage.PARTIAL if amount is None else position.coverage,reason))
    return tuple(results)
