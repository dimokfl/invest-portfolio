"""Exact amounts without implicit currency conversion or float input."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
from types import MappingProxyType

class CurrencyMismatch(ValueError):
    pass

def _validate_decimal(value):
    if not isinstance(value,Decimal):
        raise TypeError("Use Decimal explicitly, not float")
    if not value.is_finite():
        raise ValueError("Amount must be finite")
    return value

def decimal_to_storage(value: Decimal) -> str:
    return format(_validate_decimal(value),"f")

def decimal_from_storage(value: str) -> Decimal:
    if not isinstance(value,str):
        raise TypeError("Stored decimal must be a string")
    return _validate_decimal(Decimal(value))

@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str
    def __post_init__(self):
        _validate_decimal(self.amount)
        if not isinstance(self.currency,str) or len(self.currency)!=3 or not self.currency.isascii() or not self.currency.isalpha():
            raise ValueError("Currency must be a three-letter code")
        object.__setattr__(self,"currency",self.currency.upper())

    def add(self,other):
        if self.currency!=other.currency:
            raise CurrencyMismatch("Cannot add different currencies without an FX snapshot")
        with localcontext() as context:
            context.prec=34
            return Money(self.amount+other.amount,self.currency)

class MoneyBag:
    def __init__(self):
        self._amounts={}

    @property
    def amounts(self):
        return MappingProxyType(dict(self._amounts))

    def add(self,money: Money) -> None:
        current=Money(self._amounts.get(money.currency,Decimal("0")),money.currency)
        self._amounts[money.currency]=current.add(money).amount
