"""Calendar intervals with an exclusive right boundary."""
from dataclasses import dataclass
from datetime import date

@dataclass(frozen=True)
class Period:
    start: date
    end_exclusive: date

    def __post_init__(self):
        if type(self.start) is not date or type(self.end_exclusive) is not date:
            raise TypeError("Period boundaries must be calendar dates")
        if self.end_exclusive<=self.start:
            raise ValueError("Period must contain at least one day")

    @property
    def days(self):
        return (self.end_exclusive-self.start).days

    def contains(self,day):
        return self.start<=day<self.end_exclusive

    def intersect(self,other):
        start,end=max(self.start,other.start),min(self.end_exclusive,other.end_exclusive)
        return Period(start,end) if start<end else None
