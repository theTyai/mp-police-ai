"""Wiring tests: catch "module X has no attribute Y" before the app runs.

Example of the bug this guards against: backend/ai/answer.py calls query_router.understand(...), but someone
replaced query_router.py with an older copy that had no understand(). Python only notices when an officer asks
a question. This test reads every project file, finds each `module.name` used on one of our own modules, and
checks that the name really exists. No database or model is needed.
"""
import ast
import importlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("backend", "common", "database", "preprocessing", "tools")
RUN_ON_IMPORT = {"tools.check_prereqs"}       # scripts that do their work when imported: never import these


def project_files():
    for pkg in PACKAGES:
        yield from sorted((ROOT / pkg).rglob("*.py"))


def module_name(path: Path) -> str:
    parts = path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def from_base(node: ast.ImportFrom, this: str) -> str:
    """The absolute module a `from ... import` reads from (resolves `from . import x` / `from .store import y`)."""
    if not node.level:
        return node.module or ""
    package = this.split(".")[:-1]          # the package this module is in (our __init__.py files are empty)
    package = package[: len(package) - node.level + 1]
    return ".".join(package + ([node.module] if node.module else []))


def is_module(full: str) -> bool:
    path = ROOT / Path(*full.split("."))
    return path.with_suffix(".py").exists() or path.is_dir()


def imported_project_modules(tree: ast.Module, this: str) -> dict[str, str]:
    """{local name: full module name} for `import a.b as x` and `from pkg import module` of our own modules."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] in PACKAGES and a.asname:
                    names[a.asname] = a.name
        elif isinstance(node, ast.ImportFrom):
            base = from_base(node, this)
            if base.split(".")[0] not in PACKAGES:
                continue
            for a in node.names:
                if is_module(f"{base}.{a.name}"):
                    names[a.asname or a.name] = f"{base}.{a.name}"
    return names


class EveryModuleNameExists(unittest.TestCase):
    def test_attributes_used_on_project_modules_exist(self):
        missing = []
        for path in project_files():
            this = module_name(path)
            tree = ast.parse(path.read_text(encoding="utf-8"))
            mods = imported_project_modules(tree, this)
            for node in ast.walk(tree):
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id in mods and mods[node.value.id] not in RUN_ON_IMPORT):
                    target = importlib.import_module(mods[node.value.id])
                    if not hasattr(target, node.attr):
                        missing.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno} uses "
                                       f"{mods[node.value.id]}.{node.attr}, which does not exist")
        self.assertEqual(missing, [], "\n" + "\n".join(sorted(set(missing))))

    def test_names_imported_from_project_modules_exist(self):
        missing = []
        for path in project_files():
            this = module_name(path)
            tree = ast.parse(path.read_text(encoding="utf-8"))
            mods = imported_project_modules(tree, this)
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom):
                    continue
                for a in node.names:
                    local = a.asname or a.name
                    if local in mods:
                        continue                               # a module, checked above
                    base = from_base(node, this)
                    if base.split(".")[0] not in PACKAGES or base in RUN_ON_IMPORT:
                        continue
                    if not hasattr(importlib.import_module(base), a.name):
                        missing.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno} imports {a.name} "
                                       f"from {base}, which does not have it")
        self.assertEqual(missing, [], "\n" + "\n".join(sorted(set(missing))))


if __name__ == "__main__":
    unittest.main()
