"""AST guard preventing cross-module imports or attribute access of private helpers under src/."""

import ast
import pathlib

_SRC_DIR = pathlib.Path(__file__).resolve().parents[1] / "src"


def _is_private_name(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _known_internal_modules(src_dir: pathlib.Path) -> set[str]:
    modules: set[str] = {"src"}
    for filepath in src_dir.rglob("*.py"):
        rel = filepath.relative_to(src_dir.parent).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts.pop()
        for idx in range(1, len(parts) + 1):
            modules.add(".".join(parts[:idx]))
    return modules


def test_no_private_cross_module_imports_in_src():
    """Ensures no module under `src/` imports or accesses a private (`_`-prefixed) symbol from another `src` module."""
    files = sorted(_SRC_DIR.rglob("*.py"))
    assert files, f"Expected Python files under {_SRC_DIR}"
    internal_modules = _known_internal_modules(_SRC_DIR)

    violations: list[str] = []
    for filepath in files:
        tree = ast.parse(filepath.read_text(encoding="utf-8"), filename=str(filepath))
        imported_module_aliases: dict[str, str] = {}

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in internal_modules or alias.name.startswith("src."):
                        local_name = alias.asname or alias.name.split(".")[0]
                        imported_module_aliases[local_name] = alias.name
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                is_internal = module.startswith("src") or node.level > 0
                if not is_internal:
                    continue
                private_names = [a.name for a in node.names if _is_private_name(a.name)]
                if private_names:
                    violations.append(
                        f"{filepath}:{node.lineno}: from {module or '.'} import {', '.join(private_names)}"
                    )
                for alias in node.names:
                    candidate = f"{module}.{alias.name}" if module else alias.name
                    if candidate in internal_modules:
                        imported_module_aliases[alias.asname or alias.name] = candidate

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in imported_module_aliases
                and _is_private_name(node.attr)
            ):
                target_mod = imported_module_aliases[node.value.id]
                violations.append(
                    f"{filepath}:{node.lineno}: private attribute access {node.value.id}.{node.attr} ({target_mod})"
                )

    assert not violations, "Private cross-module imports/accesses found in src/:\n" + "\n".join(
        violations
    )
