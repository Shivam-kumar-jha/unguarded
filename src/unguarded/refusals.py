"""Recognise code that turns a request away."""

from __future__ import annotations

import ast
import re

from .names import last_name, words

DENIED = "denied"  # says no: 401 or 403
HIDDEN = "hidden"  # says "not found", or sends the caller to log in
FAILED = "failed"  # any other client error, such as 400 "Inactive user"

REFUSAL_WORDS = frozenset("forbidden forbid unauthorized unauthorised unauthenticated denied deny".split())
# These mean a refusal only in an exception: raise PermissionError, but not return get_permissions().
EXCEPTION_WORDS = REFUSAL_WORDS | frozenset("permission permissions privileges authentication authorization".split())
NOT_FOUND = frozenset({"Http404", "NotFound", "HTTPNotFound", "NotFoundError", "ObjectNotFound"})
REDIRECTS = frozenset({"redirect", "HttpResponseRedirect", "RedirectResponse", "redirect_to_login"})
LOGIN_WORDS = frozenset({"login", "signin", "logon"})


def refusal(body: list[ast.stmt], rule: bool = False) -> str | None:
    """Does this block refuse the request? `rule` means `return False` counts as refusing."""
    for stmt in body:
        found = _in_statement(stmt, rule)
        if found:
            return found
    return None


def _in_statement(stmt: ast.stmt, rule: bool) -> str | None:
    if isinstance(stmt, ast.Raise):
        return _classify(stmt.exc, EXCEPTION_WORDS)
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        return _classify(stmt.value)
    if isinstance(stmt, ast.Return):
        value = stmt.value
        if rule and isinstance(value, ast.Constant) and value.value is False:
            return DENIED
        if isinstance(value, ast.Tuple):  # Flask: return "no", 403
            return _from_code(next(filter(None, map(_code, value.elts)), None))
        return _classify(value)
    if isinstance(stmt, ast.If):
        # Nobody gets past this: 403 for a program, say, and off to the registration page for a person.
        here, otherwise = refusal(stmt.body, rule), refusal(stmt.orelse, rule)
        if (here or _redirects(stmt.body)) and (otherwise or _redirects(stmt.orelse)):
            return here or otherwise
    return None


def leaves(body: list[ast.stmt], rule: bool = False) -> bool:
    """Does the function end here?"""
    return bool(body) and (isinstance(body[-1], ast.Return | ast.Raise | ast.Continue) or bool(refusal(body, rule)))


def _redirects(body: list[ast.stmt]) -> bool:
    return bool(body) and isinstance(body[-1], ast.Return) and last_name(body[-1].value) in REDIRECTS


def _classify(node: ast.expr | None, refusing: frozenset[str] = REFUSAL_WORDS) -> str | None:
    if node is None:
        return None
    name = last_name(node)
    if isinstance(node, ast.Call):
        arguments = [k.value for k in node.keywords if k.arg in ("status_code", "status", "code")]
        code = next(filter(None, map(_code, arguments + node.args)), None)
        if code:
            return _from_code(code)
        if name in REDIRECTS and _mentions_login(node):
            return HIDDEN
    if name in NOT_FOUND:
        return HIDDEN
    return DENIED if words(name) & refusing else None


def _code(node: ast.expr) -> int | None:
    """The HTTP status in 403, status.HTTP_403_FORBIDDEN or HTTPStatus.FORBIDDEN."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, int) and 400 <= node.value < 600 else None
    if isinstance(node, ast.Attribute | ast.Name):
        name = last_name(node)
        if number := re.search(r"(?:^|_)([45]\d\d)(?:_|$)", name):
            return int(number[1])
        return {"FORBIDDEN": 403, "UNAUTHORIZED": 401, "NOT_FOUND": 404}.get(name)
    return None


def _from_code(code: int | None) -> str | None:
    if code is None or code >= 500:
        return None
    return DENIED if code in (401, 403) else HIDDEN if code == 404 else FAILED


def _mentions_login(call: ast.Call) -> bool:
    if words(last_name(call)) & LOGIN_WORDS:
        return True
    text = " ".join(str(n.value) for n in ast.walk(call) if isinstance(n, ast.Constant))
    names = " ".join(last_name(n) for n in ast.walk(call) if isinstance(n, ast.Name | ast.Attribute))
    return bool(words(f"{text} {names}") & LOGIN_WORDS)
