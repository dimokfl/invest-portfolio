"""Unknown financial data is represented explicitly, never as a synthetic zero."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum

class Coverage(str,Enum):
    COMPLETE="complete"
    PARTIAL="partial"
    UNKNOWN="unknown"

@dataclass(frozen=True)
class DataQuality:
    coverage: Coverage
    source_id: str | None = None
    as_of: datetime | None = None
    reason: str | None = None

@dataclass(frozen=True)
class MetricResult:
    value: Decimal | None
    unit: str
    method: str
    annualized: bool
    coverage: Coverage
    reason: str | None = None
