"""A shared, immutable report scope for every income presentation."""
from dataclasses import dataclass
from uuid import UUID

from shared.money import Money
from shared.periods import Period
from decimal import Decimal
from .models import Certainty, SettlementState, require_uuid, require_text


@dataclass(frozen=True)
class IncomeQuery:
    report_period: Period
    selected_range: Period | None = None
    account_ids: frozenset[UUID] = frozenset()
    instrument_ids: frozenset[UUID] = frozenset()
    event_kinds: frozenset[str] = frozenset()
    certainties: frozenset[Certainty] = frozenset()
    settlement_states: frozenset[SettlementState] = frozenset()
    display_currency: str | None = None
    amount_basis: str = "gross"
    date_basis: str = "scheduled"
    include_unverified: bool = False

    def __post_init__(self):
        if not isinstance(self.report_period, Period):
            raise TypeError("Report scope must be Period")
        if self.selected_range is not None:
            if not isinstance(self.selected_range, Period):
                raise TypeError("Selection must be Period")
            if self.report_period.intersect(self.selected_range) != self.selected_range:
                raise ValueError("Selection must be inside report period")
        for name in ("account_ids", "instrument_ids", "event_kinds", "certainties", "settlement_states"):
            raw = getattr(self, name)
            if isinstance(raw, (str, bytes)):
                raise TypeError("Filters must be collections, not text")
            values = frozenset(raw)
            for value in values:
                if name in ("account_ids", "instrument_ids"):
                    require_uuid(value, name)
                elif name == "event_kinds":
                    require_text(value, name)
                elif not isinstance(value, Certainty if name == "certainties" else SettlementState):
                    raise TypeError("Filters require typed enum values")
            object.__setattr__(self, name, values)
        if self.display_currency is not None:
            object.__setattr__(self, "display_currency", Money(Decimal(0), self.display_currency).currency)
        if self.amount_basis not in {"gross", "net"}:
            raise ValueError("Amount basis must be gross or net")
        if self.date_basis not in {"scheduled", "credited"}:
            raise ValueError("Date basis must be scheduled or credited")
        if type(self.include_unverified) is not bool:
            raise TypeError("include_unverified must be boolean")
