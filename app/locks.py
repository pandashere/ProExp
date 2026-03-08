from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock
from weakref import WeakValueDictionary

_registry_guard = Lock()


class _ManagedLock:
    def __init__(self):
        self.lock = Lock()


_lock_registry: WeakValueDictionary[tuple[str, ...], _ManagedLock] = WeakValueDictionary()


@contextmanager
def scoped_lock(*parts: str) -> Iterator[None]:
    key = tuple(parts)
    with _registry_guard:
        managed = _lock_registry.get(key)
        if managed is None:
            managed = _ManagedLock()
            _lock_registry[key] = managed

    managed.lock.acquire()
    try:
        yield
    finally:
        managed.lock.release()
