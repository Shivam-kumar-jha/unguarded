"""The words people use when they name access checks."""

from __future__ import annotations

import ast
import re

# What the check is about.
GUARD_WORDS = frozenset(
    """login auth authed authenticate authenticated authentication authorize authorized authorise
    authorised authorization authorisation permission permissions perm perms role roles admin admins
    superuser staff owner owners scope scopes access acl jwt token member members team sudo verified
    visibility""".split()
)
# Words that turn a name into a demand: login_required, admins_only, require_role.
DEMAND_WORDS = frozenset(
    """required require requires only check verify ensure need needs must protected accepted
    authenticate authorize authorise restrict restricted has""".split()
)
# Names that lift a check instead, like login_not_required, or ask about something else, like
# require_team_mode, which is a setting of the whole application.
EXEMPT_WORDS = frozenset("exempt optional not anonymous public skip without no disable mode".split())

# Real checks whose names don't follow the pattern, and names that only look like checks.
KNOWN_GUARDS = frozenset({"user_passes_test", "UserPassesTestMixin", "require_sudo_mode"})
CALLBACKS = frozenset({"verify_token", "verify_password"})  # Flask-HTTPAuth registers a function with these


def words(name: str) -> frozenset[str]:
    """Split a name: get_current_user, LoginRequiredMixin and HTTPForbidden all work."""
    spaced = re.sub(r"([a-z0-9])([A-Z])|([A-Z])([A-Z][a-z])", r"\1\3 \2\4", name)
    return frozenset(w.lower() for w in re.split(r"[^A-Za-z0-9]+", spaced) if w)


def last_name(node: ast.AST | None) -> str:
    """The rightmost name: `auth.login_required` and `login_required("x")` give login_required."""
    if isinstance(node, ast.Call):
        return last_name(node.func)
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def is_guard(name: str, extra: frozenset[str] = frozenset()) -> bool:
    """Does this decorator or mixin name demand something of the caller?"""
    if name in KNOWN_GUARDS or name in extra:
        return True
    w = words(name)
    return bool(w & GUARD_WORDS and w & DEMAND_WORDS) and not w & EXEMPT_WORDS and name not in CALLBACKS


def is_guard_dependency(name: str, extra: frozenset[str] = frozenset()) -> bool:
    """The same for FastAPI's `dependencies=[Depends(...)]`, where names are looser.

    Something listed there returns nothing to the route, so `get_current_user` in that
    position can only be a check.
    """
    w = words(name)
    return name in extra or (bool(w & (GUARD_WORDS | {"user", "key", "secret"})) and not w & EXEMPT_WORDS)
