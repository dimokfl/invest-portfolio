"""Immutable income facts. No persistence, network or GUI dependencies."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from enum import Enum
from uuid import UUID

from shared.money import Money, CurrencyMismatch
from shared.periods import Period


class Certainty(str, Enum):
    CONFIRMED = "confirmed"
    ANNOUNCED = "announced"
    ESTIMATED = "estimated"
    UNVERIFIED = "unverified"


class SettlementState(str, Enum):
    SCHEDULED = "scheduled"
    DUE = "due"
    PARTIAL = "partial"
    SETTLED = "settled"
    OVERDUE = "overdue"
    CANCELED = "canceled"


class DatePrecision(str, Enum):
    DAY = "day"
    MONTH = "month"
    RANGE = "range"
    UNKNOWN = "unknown"


def require_uuid(value, name):
    if not isinstance(value, UUID):
        raise TypeError(f"{name} must be UUID")


def require_text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be nonempty text")


def optional_date(value, name):
    if value is not None and type(value) is not date:
        raise TypeError(f"{name} must be a calendar date")


@dataclass(frozen=True)
class DateWindow:
    start: date | None
    end_exclusive: date | None
    precision: DatePrecision

    def __post_init__(self):
        if not isinstance(self.precision, DatePrecision):
            raise TypeError("Date precision must be explicit")
        optional_date(self.start, "start")
        optional_date(self.end_exclusive, "end_exclusive")
        if self.precision is DatePrecision.UNKNOWN:
            if self.start is not None or self.end_exclusive is not None:
                raise ValueError("Unknown date cannot carry fabricated bounds")
            return
        if self.start is None or self.end_exclusive is None:
            raise ValueError("Known date window requires both bounds")
        interval = Period(self.start, self.end_exclusive)
        if self.precision is DatePrecision.DAY and interval.days != 1:
            raise ValueError("DAY must cover exactly one calendar day")
        if self.precision is DatePrecision.MONTH:
            next_month = (date(self.start.year + 1, 1, 1) if self.start.month == 12
                          else date(self.start.year, self.start.month + 1, 1))
            if self.start.day != 1 or self.end_exclusive != next_month:
                raise ValueError("MONTH must cover exactly one complete month")

    @property
    def exact_day(self):
        return self.start if self.precision is DatePrecision.DAY else None

    @property
    def period(self):
        return Period(self.start, self.end_exclusive) if self.start is not None else None


@dataclass(frozen=True)
class IncomeEvent:
    event_id: UUID
    instrument_id: UUID
    kind: str
    schedule: DateWindow
    certainty: Certainty
    revision: int

    def __post_init__(self):
        require_uuid(self.event_id, "event_id")
        require_uuid(self.instrument_id, "instrument_id")
        require_text(self.kind, "kind")
        if not isinstance(self.schedule, DateWindow) or not isinstance(self.certainty, Certainty):
            raise TypeError("Event requires typed schedule and certainty")
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("Revision must be a positive integer")


@dataclass(frozen=True)
class Entitlement:
    id: UUID
    event_id: UUID
    account_id: UUID
    quantity: Decimal | None
    quantity_as_of: date | None
    gross: Money | None
    basis: str

    def __post_init__(self):
        for name in ("id", "event_id", "account_id"):
            require_uuid(getattr(self, name), name)
        optional_date(self.quantity_as_of, "quantity_as_of")
        require_text(self.basis, "basis")
        if self.quantity is not None:
            if not isinstance(self.quantity, Decimal):
                raise TypeError("Quantity must be Decimal")
            if not self.quantity.is_finite() or self.quantity < 0:
                raise ValueError("Quantity must be finite and nonnegative")
        if self.gross is not None:
            if not isinstance(self.gross, Money):
                raise TypeError("Gross must be Money")
            if self.gross.amount < 0:
                raise ValueError("Expected gross cannot be negative")


@dataclass(frozen=True)
class Settlement:
    id: UUID
    entitlement_id: UUID
    credited_on: date
    gross: Money | None
    tax: Money | None
    net: Money | None
    source_ref: str
    correction_of: UUID | None = None

    def __post_init__(self):
        require_uuid(self.id, "id")
        require_uuid(self.entitlement_id, "entitlement_id")
        if type(self.credited_on) is not date:
            raise TypeError("credited_on must be a calendar date")
        require_text(self.source_ref, "source_ref")
        if self.correction_of is not None:
            require_uuid(self.correction_of, "correction_of")
            if self.correction_of == self.id:
                raise ValueError("Settlement cannot correct itself")
        amounts = [v for v in (self.gross, self.tax, self.net) if v is not None]
        if not amounts:
            raise ValueError("Settlement requires at least one known amount")
        if any(not isinstance(v, Money) for v in amounts):
            raise TypeError("Settlement amounts must be Money")
        if len({v.currency for v in amounts}) > 1:
            raise CurrencyMismatch("Settlement currencies must match")
        if any(v.amount < 0 for v in amounts) and self.correction_of is None:
            raise ValueError("Negative posting requires an explicit correction link")
        if all(v is not None for v in (self.gross, self.tax, self.net)):
            # Exact identity, independent of the caller's Decimal context.
            values = (self.gross.amount, self.tax.amount, self.net.amount)
            precision = max(v.adjusted() for v in values) - min(v.as_tuple().exponent for v in values) + 3
            with localcontext() as context:
                context.prec = max(34, precision)
                if self.gross.amount - self.tax.amount != self.net.amount:
                    raise ValueError("Gross minus tax must equal net")

    @property
    def is_correction(self):
        return self.correction_of is not None
