"""Reactive state store for OpenUI Lang 1.0."""

from __future__ import annotations

from typing import Any, Callable


def _same_val(a: Any, b: Any) -> bool:
    if a is b:
        return True
    if type(a) is not type(b):
        return False
    if isinstance(a, dict) and isinstance(b, dict):
        if len(a) != len(b):
            return False
        return all(k in b and (a[k] is b[k] or (type(a[k]) is type(b[k]) and a[k] == b[k])) for k in a)
    return a == b


class Store:
    def __init__(self) -> None:
        self._state: dict[str, Any] = {}
        self._pristine: set[str] = set()
        self._listeners: list[Callable[[], None]] = []
        self._snapshot: dict[str, Any] = {}

    def _notify(self) -> None:
        for fn in list(self._listeners):
            fn()

    def _rebuild_snapshot(self) -> None:
        self._snapshot = dict(self._state)

    def get(self, name: str) -> Any:
        return self._state.get(name)

    def set(self, name: str, value: Any, *, pristine: bool = False) -> None:
        if pristine:
            self._pristine.add(name)
        else:
            self._pristine.discard(name)
        if name in self._state and _same_val(self._state[name], value):
            return
        self._state[name] = value
        self._rebuild_snapshot()
        self._notify()

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsub() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsub

    def get_snapshot(self) -> dict[str, Any]:
        return self._snapshot

    def initialize(
        self,
        defaults: dict[str, Any],
        persisted: dict[str, Any] | None = None,
    ) -> None:
        changed = False
        if persisted:
            for k, v in persisted.items():
                self._pristine.discard(k)
                if k not in self._state or not _same_val(self._state[k], v):
                    self._state[k] = v
                    changed = True
        for k, v in defaults.items():
            if k not in self._state:
                self._state[k] = v
                self._pristine.add(k)
                changed = True
            elif k in self._pristine and not _same_val(self._state[k], v):
                self._state[k] = v
                changed = True
        if changed:
            self._rebuild_snapshot()
            self._notify()

    def clear_values(self) -> None:
        """Reset all state values while preserving active subscriptions."""
        self._state.clear()
        self._pristine.clear()
        self._snapshot = {}

    def dispose(self) -> None:
        self._state.clear()
        self._pristine.clear()
        self._listeners.clear()
        self._snapshot = {}
