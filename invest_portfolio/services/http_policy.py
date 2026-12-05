"""Process-local source health. Cached financial values remain owned by SQLite."""
from dataclasses import dataclass
import math
from threading import Lock
from time import monotonic


class SourceUnavailable(RuntimeError):
    """Safe to display: never embeds a request URL, credentials or response body."""
    def __init__(self, source, reason, retry_after=0):
        self.source = source
        self.reason = reason
        self.retry_after = max(0, int(math.ceil(retry_after)))
        super().__init__(f"{source}: {reason}")


class RefreshCancelled(RuntimeError):
    pass


@dataclass
class _SourceState:
    failures: int = 0
    retry_at: float = 0
    probe: bool = False


class SourceCircuit:
    """A failed host pauses; after the pause only one caller may probe it."""
    def __init__(self, *, clock=monotonic, base_delay=30, max_delay=900):
        self._clock = clock
        self._base = base_delay
        self._maximum = max_delay
        self._states = {}
        self._generations = {}
        self._lock = Lock()

    def acquire(self, source):
        with self._lock:
            state = self._states.get(source)
            generation = self._generations.get(source, 0)
            if state is None:
                return generation
            remaining = state.retry_at - self._clock()
            if remaining > 0 or state.probe:
                raise SourceUnavailable(source, 'cooldown', max(1, remaining))
            state.probe = True
            return generation

    def success(self, source, generation):
        with self._lock:
            if generation != self._generations.get(source, 0):
                return
            self._states.pop(source, None)

    def failure(self, source, generation, *, retry_after=0):
        with self._lock:
            if generation != self._generations.get(source, 0):
                return
            self._generations[source] = generation + 1
            state = self._states.setdefault(source, _SourceState())
            state.failures += 1
            delay = min(self._maximum,
                        self._base * 2 ** min(state.failures - 1, 10))
            # A server's Retry-After can require a longer pause, capped at 1 hour.
            delay = max(delay, min(3600, max(0, retry_after)))
            state.retry_at = self._clock() + delay
            state.probe = False

    def release_probe(self, source, generation):
        with self._lock:
            if generation != self._generations.get(source, 0):
                return
            state = self._states.get(source)
            if state is not None:
                state.probe = False

    def snapshot(self):
        with self._lock:
            now = self._clock()
            return {
                source: {'state': 'probing' if state.probe else 'cooldown',
                         'failures': state.failures,
                         'retry_after_seconds': max(0, math.ceil(state.retry_at - now))}
                for source, state in self._states.items()
            }


source_circuit = SourceCircuit()
