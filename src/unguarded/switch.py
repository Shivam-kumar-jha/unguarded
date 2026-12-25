"""The run-time half: the switches that rewritten code asks at every access check.

Normally they are all on, and the application behaves as written. Two settings change that:

  off       the id of the one check that is switched off in this run
  watching  note which test reaches which check
"""

from __future__ import annotations

import functools
import inspect
from collections import defaultdict
from collections.abc import Callable
from typing import Annotated, Any

off = ""
watching = False
current_test = ""
reached: defaultdict[str, set[str]] = defaultdict(set)
unwatchable: set[str] = set()  # checks we can't see a test arrive at
_by_path: dict[str, type] = {}


def __getattr__(name: str) -> type:
    """Lets Django REST import a watcher by its path, as it does with names in the settings."""
    if name in _by_path:
        return _by_path[name]
    raise AttributeError(name)


def _arrive(check: str) -> None:
    if watching and current_test:
        reached[check].add(current_test)


def on(check: str) -> bool:
    """Asked at every condition: `if on("...") and item.owner_id != me.id: raise 403`"""
    _arrive(check)
    return check != off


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


def parameter(check: str, original: Any) -> Any:
    """FastAPI: `def users(admin=parameter(..., Depends(require_admin)))`"""
    if check != off and not watching:
        return original
    from fastapi import Depends

    return Depends(_nobody if check == off else _arrive_first(check, default=original))


def parameter_type(check: str, original: Any) -> Any:
    """FastAPI: `def users(_: parameter_type(..., CurrentUser))`, with CurrentUser = Annotated[...]"""
    if check != off and not watching:
        return original
    from fastapi import Depends

    return Annotated[Any, Depends(_nobody if check == off else _arrive_first(check, annotation=original))]


def _nobody() -> None:
    """Asks for nothing. The route never looks at the answer."""


def _arrive_first(check: str, **original: Any) -> Callable[..., Any]:
    """Note the arrival before the check can refuse. FastAPI works through parameters in order."""
    from fastapi import Depends

    def both(**values: Any) -> Any:
        return values["value"]

    first = inspect.Parameter("first", inspect.Parameter.KEYWORD_ONLY, default=Depends(lambda: _arrive(check)))
    second = inspect.Parameter("value", inspect.Parameter.KEYWORD_ONLY, **original)
    both.__signature__ = inspect.Signature([first, second])  # type: ignore[attr-defined]
    return both


def permission(check: str, original: Any) -> tuple[Any, ...]:
    """Django REST: `permission_classes = [*permission(..., IsOwner)]`

    The list can also hold objects (in get_permissions) or import paths (in the settings).
    """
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

    if isinstance(original, str):
        name = f"Watch{len(_by_path)}"
        _by_path[name] = Watch
        return (f"{__name__}.{name}", original)
    return (Watch if inspect.isclass(original) else Watch(), original)


def mixin(check: str, original: type) -> type:
    """Django: `class Edit(mixin(..., LoginRequiredMixin), UpdateView)`"""
    if check == off:
        return type("Removed", (), {})
    if not watching:
        return original

    class Watched(original):  # type: ignore[misc]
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
