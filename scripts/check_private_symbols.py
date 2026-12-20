"""AST linter: flag top-level public functions and variables only used inside their own module.

A top-level function or variable in `perfectcrew/` that does not start with `_`
must be imported/referenced by another file in `perfectcrew/`, listed in
`__all__`, or registered as a CLI script in `pyproject.toml`.
"""

from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "perfectcrew"
_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
_IGNORED_NAMES = {"logger"}


def _module_name(path: Path) -> str:
    rel = path.relative_to(_PACKAGE_ROOT.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _script_exports() -> dict[str, set[str]]:
    exports: dict[str, set[str]] = {}
    if not _PYPROJECT.exists():
        return exports
    data = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))
    for target in data.get("project", {}).get("scripts", {}).values():
        if ":" in target:
            mod, attr = target.split(":", 1)
            exports.setdefault(mod, set()).add(attr.split(".")[0])
    return exports


def _is_route_decorated(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        if (
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and isinstance(dec.func.value, ast.Name)
            and dec.func.value.id == "app"
        ):
            return True
    return False


def _collect_definitions(tree: ast.Module) -> tuple[list[tuple[str, int]], set[str]]:
    """Return (public top-level definitions [(name, lineno)], explicit __all__)."""
    defs: list[tuple[str, int]] = []
    explicit_all: set[str] = set()
    seen: set[str] = set()

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_route_decorated(node):
                continue
            name, lineno = node.name, node.lineno
            if (
                not name.startswith("_")
                and name not in _IGNORED_NAMES
                and name not in seen
            ):
                defs.append((name, lineno))
                seen.add(name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if not isinstance(target, ast.Name):
                    continue
                if target.id == "__all__" and isinstance(
                    node.value, (ast.List, ast.Tuple, ast.Set)
                ):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            explicit_all.add(elt.value)
                    continue
                name = target.id
                if (
                    not name.startswith("_")
                    and name not in _IGNORED_NAMES
                    and name not in seen
                ):
                    defs.append((name, node.lineno))
                    seen.add(name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
            if (
                not name.startswith("_")
                and name not in _IGNORED_NAMES
                and name not in seen
            ):
                defs.append((name, node.lineno))
                seen.add(name)

    return defs, explicit_all


def _collect_external_refs(trees: dict[str, ast.Module]) -> dict[str, set[str]]:
    """Map module_name -> set of symbol names referenced by OTHER modules."""
    refs: dict[str, set[str]] = {}
    all_modules = set(trees.keys())

    for current_mod, tree in trees.items():
        # Track local aliases pointing to another module in perfectcrew: alias -> full_mod
        module_aliases: dict[str, str] = {}

        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                target_mod = node.module
                if target_mod == current_mod:
                    continue
                for alias in node.names:
                    local_name = alias.asname or alias.name
                    sub_mod = f"{target_mod}.{alias.name}"
                    if sub_mod in all_modules:
                        module_aliases[local_name] = sub_mod
                    elif target_mod in all_modules:
                        refs.setdefault(target_mod, set()).add(alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in all_modules and alias.name != current_mod:
                        local_name = alias.asname or alias.name
                        module_aliases[local_name] = alias.name

        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                target_mod = module_aliases.get(node.value.id)
                if target_mod and target_mod != current_mod:
                    refs.setdefault(target_mod, set()).add(node.attr)

    return refs


def main() -> int:
    files = sorted(
        p
        for p in _PACKAGE_ROOT.rglob("*.py")
        if p.name not in {"__init__.py", "__main__.py"}
    )
    trees: dict[str, ast.Module] = {}
    paths: dict[str, Path] = {}
    for path in files:
        mod = _module_name(path)
        trees[mod] = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        paths[mod] = path

    external_refs = _collect_external_refs(trees)
    for mod, names in _script_exports().items():
        external_refs.setdefault(mod, set()).update(names)

    violations: list[str] = []
    for mod, tree in trees.items():
        defs, explicit_all = _collect_definitions(tree)
        used_externally = external_refs.get(mod, set()) | explicit_all
        rel_path = paths[mod].relative_to(_PACKAGE_ROOT.parent)
        for name, lineno in defs:
            if name not in used_externally:
                violations.append(
                    f"{rel_path}:{lineno}: `{name}` is only used inside this module — prefix with `_{name}`"
                )

    if violations:
        print("\n".join(violations))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
