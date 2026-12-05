"""Storage contracts and provenance for normalized income facts."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from uuid import UUID
from shared.quality import Coverage
from .models import IncomeEvent, Entitlement, Settlement, require_text, require_uuid
from .query import IncomeQuery

@dataclass(frozen=True)
class SourceRecord:
    provider: str
    account_ref: str
    external_id: str
    revision: str
    payload_ref: str
    source_hash: str
    received_at: datetime

    def __post_init__(self):
        for name in ('provider','account_ref','external_id','revision','payload_ref'):
            require_text(getattr(self,name),name)
        if (not isinstance(self.source_hash,str) or len(self.source_hash)!=64
                or any(c not in '0123456789abcdef' for c in self.source_hash)):
            raise ValueError('source_hash must be a lowercase SHA-256 digest')
        if not isinstance(self.received_at,datetime) or self.received_at.utcoffset() is None:
            raise ValueError('received_at must include timezone')
        object.__setattr__(self,'received_at',self.received_at.astimezone(timezone.utc))

    @property
    def key(self):
        return self.provider,self.account_ref,self.external_id

@dataclass(frozen=True)
class SourceLink:
    provider: str
    account_ref: str
    external_id: str
    settlement_id: UUID
    evidence_ref: str

    def __post_init__(self):
        for name in ('provider','account_ref','external_id','evidence_ref'):
            require_text(getattr(self,name),name)
        require_uuid(self.settlement_id,'settlement_id')

@dataclass(frozen=True)
class IncomeDataset:
    events: tuple[IncomeEvent,...]
    entitlements: tuple[Entitlement,...]
    settlements: tuple[Settlement,...]
    revision: str
    coverage: Coverage
    source_links: tuple[SourceLink,...] = ()

@dataclass(frozen=True)
class SourceUpsertResult:
    record_id: str
    inserted: bool

class IncomeRepository(Protocol):
    def load_dataset(self, query: IncomeQuery) -> IncomeDataset: ...
    def upsert_source_record(self, record: SourceRecord) -> SourceUpsertResult: ...
