"""Rewrite application modules as Python imports them. Files on disk are never changed."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from importlib.abc import MetaPathFinder
from importlib.machinery import ModuleSpec, SourceFileLoader
from importlib.util import decode_source
from pathlib import Path
from types import CodeType, ModuleType

from .inventory import is_application_file
from .rewrite import Rewriter
from .source import Settings


class _Loader(SourceFileLoader):
    def __init__(self, name: str, path: str, file: str, settings: Settings):
        super().__init__(name, path)
        self.file = file
        self.settings = settings

    def get_code(self, fullname: str) -> CodeType:
        """Always from source: a cached .pyc would not have the switches, and must not get them."""
        text = decode_source(self.get_data(self.path))
        tree = Rewriter(text, self.file, self.settings).rewrite()
        return compile(tree, self.path, "exec", dont_inherit=True)


class _Finder(MetaPathFinder):
    def __init__(self, sources: Sequence[Path], root: Path, settings: Settings):
        self.sources = [s.resolve() for s in sources]
        self.root = root
        self.settings = settings

    def find_spec(self, name: str, path: Sequence[str] | None, target: ModuleType | None = None) -> ModuleSpec | None:
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is None:
                continue
            if file := self._application_file(spec):
                assert spec.origin
                spec.loader = _Loader(spec.name, spec.origin, file, self.settings)
            return spec
        return None

    def _application_file(self, spec: ModuleSpec) -> str | None:
        if not spec.origin or not spec.origin.endswith(".py") or not isinstance(spec.loader, SourceFileLoader):
            return None
        path = Path(spec.origin).resolve()
        if not any(path == s or s in path.parents for s in self.sources) or self.root not in path.parents:
            return None
        file = path.relative_to(self.root).as_posix()
        return file if is_application_file(file) else None


def install(sources: Sequence[Path], root: Path, settings: Settings) -> None:
    sys.meta_path.insert(0, _Finder(sources, root, settings))
