"""Conservative local unary pacing. No credentials, raw headers or unbounded retry."""
from dataclasses import dataclass
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from math import ceil,isfinite
from random import SystemRandom
from time import monotonic,sleep
from .tinvest_readonly import MARKET_READS

METHODS=frozenset(('UsersService/GetAccounts','OperationsService/GetPortfolio','OperationsService/GetPositions','OperationsService/GetOperationsByCursor','OperationsService/GetWithdrawLimits')) | MARKET_READS
class Clock:
    def monotonic(self):return monotonic()
    def utcnow(self):return datetime.now(timezone.utc)
    def sleep(self,n):sleep(n)

@dataclass(frozen=True)
class RetryDecision:
    seconds:int|None
    blocked:bool=False

class RatePause(ValueError):
    def __init__(self,reason):self.reason=reason;super().__init__('rate_'+reason)

def retry_after(value,now):
    if value is None:return RetryDecision(None)
    if type(value) is not str or len(value)>128 or not value.isascii() or any(ord(c)<32 or ord(c)==127 for c in value):return RetryDecision(None)
    value=value.strip()
    if value.isdigit():
        if len(value)>8:return RetryDecision(None,True)
        seconds=int(value)
    else:
        try:
            at=parsedate_to_datetime(value)
            if at.utcoffset() is None or now.utcoffset() is None:return RetryDecision(None)
            seconds=max(0,ceil((at-now).total_seconds()))
        except (ValueError,TypeError,OverflowError):return RetryDecision(None)
    return RetryDecision(None,True) if seconds>86400 else RetryDecision(seconds)

class RateController:
    def __init__(self,*,clock=None,initial_delay=0,jitter=None,cancelled=None):
        self.clock=clock or Clock();self.jitter=jitter or (lambda:SystemRandom().uniform(0,.1))
        self.cancelled=cancelled
        if type(initial_delay) not in (int,float) or not isfinite(initial_delay) or not 0<=initial_delay<=86400:raise ValueError('rate_state')
        self.next_at=self.clock.monotonic()+initial_delay;self.cooldown=False;self.blocked=False;self.attempt=0
    @classmethod
    def from_state(cls,state,**kwargs):
        if not safe_rate_state(state):raise ValueError('rate_state')
        value=cls(initial_delay=state['delay_seconds'],**kwargs)
        value.cooldown=state['delay_seconds']>0;value.blocked=state['blocked'];value.attempt=state['attempt']
        return value
    def before_request(self,method,*,deadline):
        if method not in METHODS:raise ValueError('rate_scope')
        if self.cancelled is not None and self.cancelled():raise RatePause('cancelled')
        now=self.clock.monotonic();delay=max(0,self.next_at-now)
        if self.blocked:raise RatePause('blocked')
        # Long waits belong to the nonblocking GUI timer, not a token-holding worker.
        if self.cooldown and delay>0:raise RatePause('cooldown')
        if self.cooldown:self.cooldown=False
        if deadline is not None and now+delay>=deadline:raise RatePause('budget')
        while delay>0:
            self.clock.sleep(min(delay,.1) if self.cancelled is not None else delay)
            if self.cancelled is not None and self.cancelled():raise RatePause('cancelled')
            delay=max(0,self.next_at-self.clock.monotonic())
        if deadline is not None and self.clock.monotonic()>=deadline:raise RatePause('budget')
        self.next_at=self.clock.monotonic()+1
    def throttled(self,decision,*,attempt=0):
        self.attempt=min(max(attempt,0)+1,20);self.cooldown=True
        if decision.blocked:self.blocked=True;return
        if decision.seconds is not None:delay=max(1,decision.seconds)
        else:delay=min(300,45*(2**min(max(attempt,0),4)));delay=min(300,ceil(delay*(1+min(.1,max(0,self.jitter())))))
        self.next_at=max(self.next_at,self.clock.monotonic()+delay)
    def state(self):return dict(schema=1,delay_seconds=min(86400,max(0,ceil(self.next_at-self.clock.monotonic()))),blocked=self.blocked,attempt=self.attempt)

def safe_rate_state(value):
    return bool(isinstance(value,dict) and set(value)=={'schema','delay_seconds','blocked','attempt'} and type(value['schema']) is int and value['schema']==1 and type(value['delay_seconds']) is int and 0<=value['delay_seconds']<=86400 and type(value['blocked']) is bool and type(value['attempt']) is int and 0<=value['attempt']<=20)
