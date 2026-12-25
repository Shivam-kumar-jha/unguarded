"""The run-time half. Rewritten code calls these functions at every access check.

Normally each one hands back what it was given, so the application behaves as written.
Two settings change that:

  off       the id of the one check that is switched off in this run
  watching  note which test reaches which check
"""

from __future__ import annotations

import functools
import inspect
from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import Any

off = ""
watching = False
current_test = ""
reached: defaultdict[str, set[str]] = defaultdict(set)
unwatchable: set[str] = set()  # checks we can't see a test arrive at


def _arrive(check: str) -> None:
    if watching and current_test:
        reached[check].add(current_test)


def refuse(check: str, condition: Any) -> Any:
    """`if refuse(..., not_allowed): raise 403`"""
    _arrive(check)
    return False if check == off else condition


def allow(check: str, condition: Any) -> Any:
    """`if allow(..., allowed): return page`, and the result of a permission method"""
    _arrive(check)
    return True if check == off else condition


def where(check: str, condition: Any) -> tuple[Any, ...]:
    """`query.where(*where(..., Item.owner_id == me.id))`"""
    _arrive(check)
    return () if check == off else (condition,)


def filters(check: str, **conditions: Any) -> Mapping[str, Any]:
    """`Item.objects.filter(pk=pk, **filters(..., owner=me))`"""
    _arrive(check)
    return {} if check == off else conditions


def decorator(check: str, original: Callable[..., Any]) -> Callable[..., Any]:
    """`@decorator(..., login_required)`"""
    if check == off:
        return lambda function: function
    if not watching:
        return original

    def apply(target: Any) -> Any:
        guarded = original(target)
        if inspect.isclass(guarded) and hasattr(guarded, "dispatch"):  # a Django class-based view
            guarded.dispatch = _watched(check, guarded.dispatch)
        elif inspect.isfunction(guarded):
            return _watched(check, guarded)
        else:
            unwatchable.add(check)
        return guarded

    return apply


def dependency(check: str, original: Any) -> tuple[Any, ...]:
    """FastAPI: `dependencies=[*dependency(..., Depends(require_admin))]`"""
    if check == off:
        return ()
    if not watching:
        return (original,)
    from fastapi import Depends

    return (Depends(lambda: _arrive(check)), original)


def permission(check: str, original: Any) -> tuple[Any, ...]:
    """Django REST: `permission_classes = [*permission(..., IsOwner)]`"""
    if check == off:
        return ()
    if not watching:
        return (original,)

    class Watch:
        def has_permission(self, request: Any, view: Any) -> bool:
            _arrive(check)
            return True

        def has_object_permission(self, request: Any, view: Any, obj: Any) -> bool:
            return True

    return (Watch, original)


def mixin(check: str, original: type) -> type:
    """Django: `class Edit(mixin(..., LoginRequiredMixin), UpdateView)`"""
    if check == off:
        return type("Removed", (), {})
    if not watching:
        return original

    class Watched(original):  # type: ignore[misc, valid-type]
        def dispatch(self, *args: Any, **kwargs: Any) -> Any:
            _arrive(check)
            return super().dispatch(*args, **kwargs)

    return Watched


def _watched(check: str, function: Callable[..., Any]) -> Callable[..., Any]:
    if inspect.iscoroutinefunction(function):

        @functools.wraps(function)
        async def arrive_async(*args: Any, **kwargs: Any) -> Any:
            _arrive(check)
            return await function(*args, **kwargs)

        return arrive_async

    @functools.wraps(function)
    def arrive(*args: Any, **kwargs: Any) -> Any:
        _arrive(check)
        return function(*args, **kwargs)

    return arrive
