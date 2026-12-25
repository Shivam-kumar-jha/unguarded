"""Find the access checks in a file, and rewrite the file so that each can be switched off.

Every check gets a switch from `switch.py`, which is normally on and changes nothing:

    if item.owner_id != me.id:         if __ug__.on("...") and item.owner_id != me.id:
    .where(Item.owner_id == me.id)     .where(*((Item.owner_id == me.id,) if __ug__.on("...") else ()))
    @login_required                    @__ug__.decorator("...", login_required)

With the switch off, the condition is not even evaluated, just as if it had been deleted.

Each check also keeps the edit that would delete it from the source text. That is a second,
separate way to remove the same check, used to print a patch and to test this file.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from importlib.util import decode_source
from pathlib import Path

from .callers import PEOPLE, Callers, FunctionNode, is_current
from .names import GUARD_WORDS, is_guard, is_guard_dependency, last_name, words
from .refusals import DENIED, FAILED, leaves, refusal

RUNTIME = "__ug__"
IGNORE = "unguarded: ignore"

# Calls whose arguments narrow a database query.
QUERIES = frozenset(
    """filter filter_by where get aget get_or_404 one_or_404 first_or_404 get_object_or_404
    aget_object_or_404 get_list_or_404 Q and_""".split()
)
LOOKUPS = frozenset({"get", "aget", "get_or_404", "one_or_404", "get_object_or_404", "aget_object_or_404"})
MODEL_FIRST = frozenset({"get_object_or_404", "aget_object_or_404"})  # their first argument is not a condition
RELATION_TESTS = frozenset({"or_", "any", "has", "contains", "in_"})
OWN_RECORD = frozenset({"id", "pk", "username", "email"})  # User.id == me.id finds me; it limits nothing
# Methods that Django and Django REST call to ask "is this allowed?"
RULES = frozenset(
    """has_permission has_object_permission test_func has_view_permission has_add_permission
    has_change_permission has_delete_permission has_module_permission""".split()
)
DECORATOR_LISTS = frozenset({"decorators", "method_decorators"})  # Flask's class-based views
ROUTES = frozenset({"path", "re_path", "url"})  # Django's urls.py
METHODS = frozenset("get post put patch delete options head api_route route websocket".split())  # @app.get("/")
SKIPPED_FOLDERS = frozenset(
    """tests test testing migrations alembic node_modules site-packages venv .venv env .git
    __pycache__ build dist docs""".split()
)

Edit = tuple[int, int, str]  # replace the bytes from start to end with this text
Node = ast.expr | ast.stmt | ast.keyword | ast.arg


@dataclass(frozen=True)
class Settings:
    callers: frozenset[str] = frozenset()  # more parameter names that mean "the caller"
    guards: frozenset[str] = frozenset()  # more decorators, mixins and dependencies that are checks


@dataclass(frozen=True)
class Check:
    id: str
    kind: str
    file: str
    line: int
    function: str
    code: str
    edits: tuple[Edit, ...] = field(repr=False)

    @property
    def key(self) -> tuple[str, str, str, str]:
        """Identifies the check even after lines move or other checks are added."""
        return (self.file, self.function, self.kind, self.code)


class Source:
    """Source text addressed by syntax-tree positions, which count UTF-8 bytes."""

    def __init__(self, text: str):
        self.data = text.encode()
        self.lines = [0] + [i + 1 for i, byte in enumerate(self.data) if byte == 10]

    def start(self, node: Node) -> int:
        return self.lines[node.lineno - 1] + node.col_offset

    def end(self, node: Node) -> int:
        assert node.end_lineno is not None and node.end_col_offset is not None
        return self.lines[node.end_lineno - 1] + node.end_col_offset

    def text(self, node: Node) -> str:
        return self.data[self.start(node) : self.end(node)].decode()

    def line(self, number: int) -> str:
        return self.data[self.lines[number - 1] :].split(b"\n", 1)[0].decode()

    def whole_lines(self, node: ast.expr | ast.stmt) -> Edit:
        last = node.end_lineno or node.lineno
        end = self.lines[last] if last < len(self.lines) else len(self.data)
        return (self.lines[node.lineno - 1], end, "")

    def without(self, item: Node, group: ast.expr | None = None, end: int = 0) -> Edit:
        """Remove one item from a comma-separated list, with the comma after it."""
        if isinstance(group, ast.Tuple):  # (A,) must become () and (A, B) must become (B,)
            rest = [self.text(e) for e in group.elts if e is not item]
            return (self.start(group), self.end(group), f"({', '.join(rest)}{',' * (len(rest) == 1)})")
        end = end or self.end(item)
        after = self.data[end:].lstrip()
        if after.startswith(b","):
            end = len(self.data) - len(after[1:].lstrip(b" "))
        return (self.start(item), end, "")

    def edited(self, edits: Sequence[Edit]) -> str:
        data = self.data
        for start, end, text in sorted(edits, reverse=True):
            data = data[:start] + text.encode() + data[end:]
        return data.decode()


@dataclass
class _Refusal:
    """What marking found out about an `if`: when it refuses, how, and where it stands."""

    when_true: bool
    strength: str
    removable: bool  # nothing else hangs on it, so the whole statement can go
    alone: bool  # the only statement in its block


class Rewriter(ast.NodeTransformer):
    def __init__(self, text: str, file: str, settings: Settings):
        self.source = Source(text)
        self.file = file
        self.settings = settings
        self.checks: list[Check] = []
        self.places = {"<module>"}  # every function and class
        self.scope: list[str] = []
        self.callers = Callers(settings.callers)
        self.rule = False
        self.widening = False  # inside `a | b` or `~a`, where dropping a part would not let more through
        self.refusals: dict[ast.If, _Refusal] = {}
        self.counts: Counter[str] = Counter()

    def rewrite(self) -> ast.Module:
        tree = ast.parse(self.source.data)
        self._mark(tree)
        self.visit(tree)
        if self.checks:
            position = 0
            for i, stmt in enumerate(tree.body):
                docstring = i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
                if docstring or (isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__"):
                    position = i + 1
            name = [ast.alias("unguarded.switch", RUNTIME)]
            tree.body.insert(position, ast.Import(name, lineno=1, col_offset=0))
        return ast.fix_missing_locations(tree)

    # --- Recording a check ---------------------------------------------------

    def _add(self, kind: str, node: Node, code: str, edit: Edit) -> str | None:
        if IGNORE in self.source.line(node.lineno):
            return None
        function = ".".join(self.scope) or "<module>"
        base = f"{self.file}::{function}::{kind}"
        self.counts[base] += 1
        name = base if self.counts[base] == 1 else f"{base}#{self.counts[base]}"
        self.checks.append(Check(name, kind, self.file, node.lineno, function, " ".join(code.split()), (edit,)))
        return name

    @staticmethod
    def _call(function: str, check: str, *arguments: ast.expr) -> ast.Call:
        target = ast.Attribute(ast.Name(RUNTIME, ast.Load()), function, ast.Load())
        return ast.Call(target, [ast.Constant(check), *arguments], [])

    def _spread(self, function: str, check: str, node: ast.expr) -> ast.Starred:
        return ast.copy_location(ast.Starred(self._call(function, check, node), ast.Load()), node)

    def _switched(self, check: str, test: ast.expr, off: bool) -> ast.expr:
        """`test` while the check is on. While it is off, simply `off`."""
        on: ast.expr = self._call("on", check)
        if off:
            return ast.copy_location(ast.BoolOp(ast.Or(), [ast.UnaryOp(ast.Not(), on), test]), test)
        return ast.copy_location(ast.BoolOp(ast.And(), [on, test]), test)

    def _while_on(self, check: str, item: ast.expr, nothing: ast.expr) -> ast.expr:
        return ast.copy_location(ast.IfExp(self._call("on", check), item, nothing), item)

    # --- An `if` that turns the request away ---------------------------------

    def _mark(self, tree: ast.AST, rule: bool = False) -> None:
        """Decide which `if` statements refuse. This needs the statements around them."""
        manners: set[ast.stmt] = set()  # inside a refusal, these only choose how to say no
        for parent in ast.walk(tree):
            for name in ("body", "orelse", "finalbody"):
                block = getattr(parent, name, None)
                if not isinstance(block, list):
                    continue
                for i, stmt in enumerate(block):
                    if not isinstance(stmt, ast.If) or stmt in manners:
                        continue
                    is_elif = name == "orelse" and isinstance(parent, ast.If) and stmt.col_offset == parent.col_offset
                    alone = len(block) == 1
                    here = refusal(stmt.body, rule)
                    others = stmt.orelse or (block[i + 1 : i + 2] if leaves(stmt.body, rule) else [])
                    otherwise = refusal(others, rule)
                    if here or otherwise:
                        manners |= {
                            n for s in (stmt.body if here else others) for n in ast.walk(s) if isinstance(n, ast.If)
                        }
                    if here and otherwise:
                        continue
                    if here:
                        removable = not stmt.orelse and not is_elif
                        self.refusals[stmt] = _Refusal(True, here, removable, alone)
                    elif otherwise:
                        self.refusals[stmt] = _Refusal(False, otherwise, False, alone)

    def visit_If(self, node: ast.If) -> ast.AST:
        found = self.refusals.get(node)
        test = self._condition(node, found) if found else None
        if test is None:
            return self.generic_visit(node)
        node.test = test
        node.body = [self.visit(s) for s in node.body]
        node.orelse = [self.visit(s) for s in node.orelse]
        return node

    def _condition(self, node: ast.If, found: _Refusal) -> ast.expr | None:
        test = node.test
        if isinstance(test, ast.Constant) or _only_settings(test):
            return None  # the same for everybody, whoever is asking
        off = not found.when_true  # the answer that turns nobody away

        # `if not item or item.owner_id != me.id: raise 404` is two questions in one.
        # Only the second is an access check, so only that part is switched.
        joiner = ast.Or if found.when_true else ast.And
        if isinstance(test, ast.BoolOp) and isinstance(test.op, joiner):
            parts = [i for i, part in enumerate(test.values) if self._is_access_question(part, found.strength)]
            if parts and len(parts) < len(test.values):
                for i in parts:
                    part = test.values[i]
                    edit = (self.source.start(part), self.source.end(part), str(off))
                    if check := self._add("check", part, f"if {self.source.text(test)}", edit):
                        test.values[i] = self._switched(check, part, off)
                return test

        if found.strength != DENIED and not self._is_access_question(test, found.strength):
            return None  # an ordinary "not found" or "bad request"
        if found.removable:
            edit = self.source.whole_lines(node)
            if found.alone:
                edit = (self.source.start(node), self.source.end(node), "pass")
        else:
            edit = (self.source.start(test), self.source.end(test), str(off))
        check = self._add("check", node, f"if {self.source.text(test)}", edit)
        return self._switched(check, test, off) if check else None

    def _is_access_question(self, test: ast.expr, strength: str) -> bool:
        if strength == FAILED:
            return self.callers.about_account_state(test)
        if strength == DENIED:
            return self.callers.about_caller(test) and not _only_exists(test)
        return self.callers.asks_permission(test) or self.callers.about_account_state(test)

    # --- Functions and classes -----------------------------------------------

    def _enter(self, name: str) -> None:
        self.scope.append(name)
        self.places.add(".".join(self.scope))

    def visit_FunctionDef(self, node: FunctionNode) -> ast.AST:
        self._enter(node.name)
        node.decorator_list = [self._decorator(d) for d in node.decorator_list]
        self._guard_parameters(node)
        node.args = self.visit(node.args)
        before = self.callers, self.rule
        self.callers, self.rule = self.callers.inside(node), node.name in RULES
        if self.rule:
            self._mark(node, rule=True)
        node.body = [self.visit(s) for s in node.body]
        self.callers, self.rule = before
        self.scope.pop()
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        self._enter(node.name)
        node.decorator_list = [self._decorator(d) for d in node.decorator_list]
        for i, base in enumerate(node.bases):
            name = last_name(base)
            if name.endswith("Mixin") and is_guard(name, self.settings.guards):
                if check := self._add("mixin", base, name, self.source.without(base)):
                    node.bases[i] = self._call("mixin", check, base)
        before, self.callers = self.callers, Callers(self.callers.names, bool(words(node.name) & PEOPLE))
        node.body = [self.visit(s) for s in node.body]
        self.callers = before
        self.scope.pop()
        return node

    def _decorator(self, node: ast.expr) -> ast.expr:
        name = last_name(node)
        arguments = node.args if isinstance(node, ast.Call) else []
        if name == "permission_classes" and arguments:
            self._permissions(arguments[0])
            return node
        guard = is_guard(name, self.settings.guards) or (name == "requires" and _names_a_role(arguments))
        if name == "method_decorator":  # @method_decorator(login_required, name="dispatch")
            wrapped = [n for a in arguments for n in ast.walk(a) if isinstance(n, ast.Name | ast.Attribute)]
            guard = any(is_guard(last_name(n), self.settings.guards) for n in wrapped)
        if guard:
            edit = self.source.whole_lines(node)
            if check := self._add("decorator", node, f"@{self.source.text(node)}", edit):
                return self._call("decorator", check, node)
        visited: ast.expr = self.visit(node)
        return visited

    def visit_Return(self, node: ast.Return) -> ast.AST:
        if self.scope[-1:] == ["get_permissions"] and node.value:  # Django REST, chosen per request
            self._permissions(node.value)
            return node
        if self.rule and node.value and not isinstance(node.value, ast.Constant):
            edit = (self.source.start(node.value), self.source.end(node.value), "True")
            if check := self._add("rule", node, self.source.text(node), edit):
                node.value = self._switched(check, node.value, True)
                return node
        return self.generic_visit(node)

    # --- Lists of requirements -----------------------------------------------

    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        names = {last_name(t) for t in node.targets}
        if "permission_classes" in names:
            self._permissions(node.value)
            return node
        if names & DECORATOR_LISTS and isinstance(node.value, ast.List | ast.Tuple):
            for i, item in enumerate(node.value.elts):
                if is_guard(last_name(item), self.settings.guards):
                    edit = self.source.without(item, node.value)
                    if check := self._add("decorator", item, self.source.text(item), edit):
                        node.value.elts[i] = self._call("decorator", check, item)
        return self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> ast.AST:
        """Django REST: REST_FRAMEWORK = {"DEFAULT_PERMISSION_CLASSES": ["...IsAuthenticated"]}"""
        for key, value in zip(node.keys, node.values, strict=True):
            if isinstance(key, ast.Constant) and key.value == "DEFAULT_PERMISSION_CLASSES":
                self._permissions(value)
        return self.generic_visit(node)

    def _permissions(self, group: ast.expr) -> None:
        """Django REST: permission_classes = [IsAuthenticated, IsOwner]"""
        if isinstance(group, ast.List | ast.Tuple):
            for i, item in enumerate(group.elts):
                if "AllowAny" not in self.source.text(item) and not isinstance(item, ast.Starred):
                    if check := self._add("permission", item, self.source.text(item), self.source.without(item, group)):
                        group.elts[i] = self._spread("permission", check, item)

    def _dependencies(self, group: ast.expr) -> None:
        """FastAPI: dependencies=[Depends(require_admin)]"""
        if isinstance(group, ast.List | ast.Tuple):
            for i, item in enumerate(group.elts):
                if self._is_guard_dependency(item):
                    if check := self._add("dependency", item, self.source.text(item), self.source.without(item, group)):
                        group.elts[i] = self._spread("dependency", check, item)

    def _guard_parameters(self, node: FunctionNode) -> None:
        """FastAPI: def users(admin=Depends(require_admin)), when `admin` is never used.

        Then it is there only to keep others out, and the route would work without it.
        """
        args, body = node.args, ast.Module(node.body, [])
        used = {n.id for n in ast.walk(body) if isinstance(n, ast.Name)}
        is_route = any(isinstance(d, ast.Call) and last_name(d) in METHODS for d in node.decorator_list)
        plain = args.posonlyargs + args.args
        defaults: list[ast.expr | None] = [*[None] * (len(plain) - len(args.defaults)), *args.defaults]
        for i, (arg, default) in enumerate(zip(plain + args.kwonlyargs, defaults + args.kw_defaults, strict=True)):
            if arg.arg in used:
                continue
            start, end = self.source.start(arg), self.source.end(default or arg)
            edit = (start, end, "_: int = 0") if args.kwonlyargs == [arg] else self.source.without(arg, end=end)
            code = self.source.data[start:end].decode()
            hint = arg.annotation
            if default and self._is_guard_dependency(default, hint):
                if check := self._add("dependency", arg, code, edit):
                    switched = ast.copy_location(self._call("parameter", check, default), default)
                    if i < len(plain):
                        args.defaults[i - len(plain)] = switched
                    else:
                        args.kw_defaults[i - len(plain)] = switched
            elif isinstance(hint, ast.Subscript) and last_name(hint.value) == "Annotated":
                parts = hint.slice.elts if isinstance(hint.slice, ast.Tuple) else []
                for j, part in enumerate(parts):
                    if self._is_guard_dependency(part, parts[0]):
                        if check := self._add("dependency", arg, code, edit):
                            parts[j] = ast.copy_location(self._call("parameter", check, part), part)
            elif is_route and hint and not default and is_current(last_name(hint)):
                if check := self._add("dependency", arg, code, edit):  # CurrentUser = Annotated[User, Depends(...)]
                    arg.annotation = ast.copy_location(self._call("parameter_type", check, hint), hint)

    def _is_guard_dependency(self, node: ast.expr, hint: ast.expr | None = None) -> bool:
        """Depends(require_admin), Security(...), and Depends() next to the type AdminUser"""
        if not isinstance(node, ast.Call) or last_name(node) not in ("Depends", "Security"):
            return False
        name = last_name(node.args[0] if node.args else hint)
        return bool(name) and (last_name(node) == "Security" or is_guard_dependency(name, self.settings.guards))

    def _wrapped_view(self, view: ast.expr) -> None:
        """Django: path("edit/", login_required(EditView.as_view()))"""
        if isinstance(view, ast.Call) and len(view.args) == 1 and is_guard(last_name(view), self.settings.guards):
            inside = view.args[0]
            edit = (self.source.start(view), self.source.end(view), self.source.text(inside))
            if check := self._add("decorator", view, self.source.text(view), edit):
                view.func = self._call("decorator", check, view.func)
            self._wrapped_view(inside)

    # --- A query limited to the caller's data --------------------------------

    def visit_Call(self, node: ast.Call) -> ast.AST:
        name = last_name(node.func)
        node.func = self.visit(node.func)
        if name in ROUTES and len(node.args) > 1:
            self._wrapped_view(node.args[1])
        narrows = name in QUERIES and not self.widening
        if name in LOOKUPS and len(node.args) + len(node.keywords) - (name in MODEL_FIRST) == 1:
            narrows = False  # Profile.objects.get(user=me) is how you find it, not a limit on top
        for i, arg in enumerate(node.args):
            check = None
            if narrows and self._limits_to_caller(arg):
                check = self._add("filter", arg, f".{name}({self.source.text(arg)})", self.source.without(arg))
            if check:
                either = self._while_on(check, ast.Tuple([arg], ast.Load()), ast.Tuple([], ast.Load()))
                node.args[i] = ast.copy_location(ast.Starred(either, ast.Load()), arg)
            else:
                node.args[i] = self.visit(arg)
        for keyword in node.keywords:
            check = None
            if narrows and keyword.arg and keyword.arg not in OWN_RECORD and self.callers.is_caller(keyword.value):
                code = f".{name}({self.source.text(keyword)})"
                check = self._add("filter", keyword, code, self.source.without(keyword))
            if check:
                condition = ast.Dict([ast.Constant(keyword.arg)], [keyword.value])
                keyword.arg, keyword.value = None, self._while_on(check, condition, ast.Dict([], []))
            elif keyword.arg == "dependencies":
                self._dependencies(keyword.value)
            elif keyword.arg == "permission_classes":
                self._permissions(keyword.value)
            else:
                keyword.value = self.visit(keyword.value)
        return node

    def _limits_to_caller(self, arg: ast.expr) -> bool:
        if isinstance(arg, ast.Compare) and len(arg.ops) == 1 and isinstance(arg.ops[0], ast.Eq | ast.In | ast.Is):
            left, right = arg.left, arg.comparators[0]
            sides = self.callers.is_caller(left), self.callers.is_caller(right)
            column = right if sides[0] else left
            return sides[0] != sides[1] and last_name(column) not in OWN_RECORD
        if isinstance(arg, ast.BinOp) or (isinstance(arg, ast.Call) and last_name(arg) in RELATION_TESTS):
            return self.callers.about_caller(arg)
        return False

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        return self._widening(node, isinstance(node.op, ast.BitOr))

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        return self._widening(node, isinstance(node.op, ast.Invert))

    def _widening(self, node: ast.expr, widens: bool) -> ast.AST:
        before, self.widening = self.widening, self.widening or widens
        result = self.generic_visit(node)
        self.widening = before
        return result


def _names_a_role(arguments: Sequence[ast.expr]) -> bool:
    """Starlette: @requires("authenticated"), @requires(["authenticated", "admin"])"""
    texts = [n.value for a in arguments for n in ast.walk(a) if isinstance(n, ast.Constant)]
    return any(words(str(text)) & GUARD_WORDS for text in texts)


def _only_settings(test: ast.expr) -> bool:
    """`not settings.SIGNUP_OPEN`, `get_config("shares") is False`: a feature that is on or off for all"""
    called = {id(n.func) for n in ast.walk(test) if isinstance(n, ast.Call) and last_name(n.func) in ("bool", "int")}
    names = {n.id for n in ast.walk(test) if isinstance(n, ast.Name) and id(n) not in called}
    return bool(names) and names <= {"settings", "config", "get_config"}


def _only_exists(test: ast.expr) -> bool:
    """`not user` and `user is None` ask whether something was found, not who is asking."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        test = test.operand
    elif isinstance(test, ast.Compare) and isinstance(test.comparators[0], ast.Constant):
        test = test.left
    return isinstance(test, ast.Name) and "current" not in test.id


# --- Whole projects ----------------------------------------------------------


def python_files(paths: Sequence[Path], root: Path) -> Iterator[tuple[Path, str]]:
    """Application files, with their path relative to the project. Tests are left out."""
    for path in paths:
        for file in sorted(path.rglob("*.py")) if path.is_dir() else [path]:
            name = file.resolve().relative_to(root).as_posix()
            if is_application_file(name):
                yield file, name


def is_application_file(name: str) -> bool:
    *folders, file = name.split("/")
    is_test = file.startswith("test_") or file.endswith("_test.py") or file in ("conftest.py", "tests.py", "setup.py")
    return not is_test and not SKIPPED_FOLDERS.intersection(folders)


@dataclass
class Inventory:
    """The access checks of a whole application."""

    checks: list[Check] = field(default_factory=list)
    places: set[tuple[str, str]] = field(default_factory=set)  # every file and function
    unreadable: dict[str, str] = field(default_factory=dict)  # file: why

    def read(self, name: str, data: bytes, settings: Settings) -> None:
        try:
            rewriter = Rewriter(decode_source(data), name, settings)
            rewriter.rewrite()
        except (SyntaxError, UnicodeDecodeError) as problem:
            self.unreadable[name] = str(problem)
        else:
            self.checks += rewriter.checks
            self.places |= {(name, place) for place in rewriter.places}


def checks_in(text: str, name: str, settings: Settings = Settings()) -> list[Check]:
    rewriter = Rewriter(text, name, settings)
    rewriter.rewrite()
    return rewriter.checks


def find_checks(paths: Sequence[Path], root: Path, settings: Settings = Settings()) -> Inventory:
    found = Inventory()
    for file, name in python_files(paths, root):
        found.read(name, file.read_bytes(), settings)
    return found
