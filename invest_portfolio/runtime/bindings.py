"""Temporary compatibility handles for legacy pages."""
class BoundProxy:
    def __init__(self, name):
        self._name = name
        self._target = None

    def bind(self, target):
        self._target = target

    def __getattr__(self, name):
        if self._target is None:
            raise RuntimeError(f"{self._name} is not configured; start through main.py")
        return getattr(self._target, name)
