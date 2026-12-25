"""Recognise code that talks about whoever is making the request."""

from __future__ import annotations

import ast
from collections.abc import Iterable

from .names import GUARD_WORDS, last_name, words

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef

# Someone, or the tenant they belong to.
PEOPLE = frozenset(
    """user account tenant team member org organization organisation workspace company customer
    admin superuser identity principal profile household""".split()
)
# `request.user`, `g.user`, `self.request.tenant`, `info.context.user`
CARRIERS = frozenset({"request", "g", "state", "context", "ctx"})
# Parameter names that mean the caller. Others can be added in the settings.
PARAMETERS = frozenset(
    """user current_user me principal viewer requester caller auth_user request_user
    tenant tenant_id current_tenant""".split()
)
# Zero-argument questions about the caller, like CTFd's is_admin() and authed().
STATUS_WORDS = frozenset("admin admins authed authenticated superuser staff logged".split())
# Whether an account may be used at all.
ACCOUNT_STATE = frozenset("active inactive disabled banned blocked locked suspended".split())
ASKING_WORDS = GUARD_WORDS | frozenset("can may allowed anonymous accessible".split())
CONVERSIONS = frozenset({"str", "int", "UUID", "getattr"})


class Callers:
    """The names that stand for the caller inside one function."""

    def __init__(self, names: Iterable[str] = (), in_person: bool = False):
        self.names = set(names)
        self.in_person = in_person  # in `class User`, the caller is self and `user` is someone else

    def inside(self, function: FunctionNode) -> Callers:
        """Follow the caller into a function, through its parameters and simple assignments."""
        inner = Callers(self.names, self.in_person)
        args = function.args
        parameters = args.posonlyargs + args.args + args.kwonlyargs
        defaults = {a.arg: d for a, d in zip(args.args[::-1], args.defaults[::-1], strict=False)}
        defaults |= {a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True) if d}
        for p in parameters:
            hints = [n for n in (p.annotation, defaults.get(p.arg)) if n]
            named = p.arg in PARAMETERS and not self.in_person
            if named or any(_is_current(last_name(n)) for h in hints for n in ast.walk(h)):
                inner.names.add(p.arg)
        for node in ast.walk(function):
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value:
                target, value = node.target, node.value
            else:
                continue
            if isinstance(target, ast.Name) and inner.is_caller(value):
                inner.names.add(target.id)
        return inner

    @staticmethod
    def is_identity(node: ast.expr) -> bool:
        """Is this unmistakably the caller? `current_user`, `g.user`, `self.request.tenant`"""
        if isinstance(node, ast.Attribute):
            holder = last_name(node.value)
            if (holder in CARRIERS and node.attr in PEOPLE) or (holder == "self" and node.attr == "user"):
                return True
        return isinstance(node, ast.Name | ast.Attribute | ast.Call) and _is_current(last_name(node))

    def is_caller(self, node: ast.expr) -> bool:
        """Is this expression the caller, or something read straight off them?"""
        if self.is_identity(node):
            return True
        if isinstance(node, ast.Await):
            return self.is_caller(node.value)
        if isinstance(node, ast.Name):
            return node.id in self.names
        if isinstance(node, ast.Attribute):
            return self.is_caller(node.value)
        if isinstance(node, ast.Subscript):
            return self.is_caller(node.value) or (last_name(node.value) == "session" and _is_person(node.slice))
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and (self.is_caller(func.value) or self._session_get(node)):
                return True
            return last_name(func) in CONVERSIONS and bool(node.args) and self.is_caller(node.args[0])
        return False

    def about_caller(self, node: ast.expr) -> bool:
        """Does this expression depend on who the caller is?"""
        for part in ast.walk(node):
            if isinstance(part, ast.expr) and self.is_caller(part):
                return True
            if isinstance(part, ast.Call) and not part.args and words(last_name(part)) & STATUS_WORDS:
                return True
            if isinstance(part, ast.Attribute) and last_name(part.value) == "request" and part.attr in GUARD_WORDS:
                return True  # Django REST: request.auth
        return False

    def asks_permission(self, node: ast.expr) -> bool:
        """Is this about what the caller may do? `doc.owner != me` is. `me.is_following(x)` is not."""
        missing = node.operand if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) else node
        if isinstance(missing, ast.Compare) and isinstance(missing.comparators[0], ast.Constant):
            missing = missing.left
        if self.is_identity(missing):
            return True  # `not g.user`, `request.user is None`: nobody is logged in
        for part in ast.walk(node):
            if isinstance(part, ast.Compare) and not isinstance(part.comparators[0], ast.Constant):
                if self.is_caller(part.left) or self.is_caller(part.comparators[0]):
                    return True
            if isinstance(part, ast.Attribute | ast.Name) and words(last_name(part)) & ASKING_WORDS:
                return self.about_caller(node)
        return False

    @staticmethod
    def about_account_state(node: ast.expr) -> bool:
        """`not user.is_active`, whoever the user is"""
        return any(isinstance(n, ast.Attribute) and words(n.attr) & ACCOUNT_STATE for n in ast.walk(node))

    @staticmethod
    def _session_get(node: ast.Call) -> bool:
        func = node.func
        return (
            isinstance(func, ast.Attribute)
            and func.attr == "get"
            and last_name(func.value) == "session"
            and bool(node.args)
            and _is_person(node.args[0])
        )


def _is_current(name: str) -> bool:
    """current_user, get_current_team, CurrentUser, get_jwt_identity"""
    w = words(name)
    return ("current" in w and bool(w & PEOPLE)) or {"jwt", "identity"} <= w


def _is_person(key: ast.expr) -> bool:
    return isinstance(key, ast.Constant) and bool(words(str(key.value)) & PEOPLE)
