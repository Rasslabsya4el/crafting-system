"""The fence between the two packages (ADR-0066), both ways, and the order inside the PoE2 package (ADR-0018's).

- `crafting_system_poe2` imports from `crafting_system` only the game-neutral modules `NEUTRAL`, each by its public names: never a
  private file (`crafting_system.solver._graph`), a private name (`from crafting_system.solver import _x`), or the bare package.
- Nothing under `crafting_system` imports `crafting_system_poe2`.
- Inside `crafting_system_poe2`, each module imports only the modules listed before it in `POE2_LAYERS`.

An import counts when written as `import`, `from ... import` (relative ones included, inside a function too), or as a call of
`import_module` / `__import__` (by any alias) whose name is a literal string, positional or `name=`. A name built at run time
(`"crafting_system." + x`, `sys.modules[...]`) is not seen: such code is refused in review, not here. The checker itself is
tested on planted sources, so a scan that finds nothing is not a blind one.
"""

import ast
from pathlib import Path

import pytest

import crafting_system
import crafting_system_poe2

POE1 = "crafting_system"
POE2 = "crafting_system_poe2"
POE1_DIR = Path(crafting_system.__file__).parent
POE2_DIR = Path(crafting_system_poe2.__file__).parent

NEUTRAL = frozenset({"solver", "risk", "budget", "parallel", "config"})  # ADR-0066; keep in step with the ADR's list
POE2_LAYERS = ("data", "rules", "items", "actions", "abstraction", "prices", "targets", "planner")


def imported_names(source: str, own_package: tuple[str, ...]) -> list[tuple[str, ...]]:
    """Every dotted name `source` imports, absolute, as a tuple of parts.

    `from a.b import c` gives `("a", "b", "c")`: `c` may be a module or a name in `a.b`, and the checks below read it either way.
    `own_package` is the package the source sits in (for `pkg/a/b.py` it is `("pkg", "a")`), which relative imports count from.
    """
    tree = ast.parse(source)
    importers = {"import_module", "__import__"}
    for node in ast.walk(tree):  # `from importlib import import_module as im` makes `im` an importer too
        if isinstance(node, ast.ImportFrom) and node.module == "importlib":
            importers.update(alias.asname for alias in node.names if alias.name == "import_module" and alias.asname)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(tuple(alias.name.split(".")) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = tuple((node.module or "").split("."))
            else:
                base = own_package[: len(own_package) - (node.level - 1)]
                if node.module:
                    base += tuple(node.module.split("."))
            found.extend(base + (alias.name,) for alias in node.names)
        elif isinstance(node, ast.Call):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
            if called not in importers:
                continue
            named = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "name"), None)
            if isinstance(named, ast.Constant) and isinstance(named.value, str) and not named.value.startswith("."):
                found.append(tuple(named.value.split(".")))
    return found


def poe1_imports_not_allowed(source: str, own_package: tuple[str, ...]) -> list[str]:
    """The imports of `crafting_system` in PoE2 code that the fence forbids, as dotted names."""
    bad = []
    for parts in imported_names(source, own_package):
        if parts[0] != POE1:
            continue
        allowed = len(parts) >= 2 and parts[1] in NEUTRAL and not any(part.startswith("_") for part in parts[2:])
        if not allowed:
            bad.append(".".join(parts))
    return bad


def poe2_imports(source: str, own_package: tuple[str, ...]) -> list[str]:
    """The imports of `crafting_system_poe2` in PoE1 code, as dotted names."""
    return [".".join(parts) for parts in imported_names(source, own_package) if parts[0] == POE2]


def poe2_layers_out_of_order(source: str, own_package: tuple[str, ...], own: str | None = None) -> list[str]:
    """The PoE2 modules a file of the PoE2 module `own` imports that do not come before it.

    `own_package` is the package the file sits in, which relative imports count from (`package_of`); `own` is the layer the file
    belongs to, by default `own_package[1]`. They differ for a module written as one file: `crafting_system_poe2/rules.py` sits in
    the package `(POE2,)`, so `from .planner import x` is `crafting_system_poe2.planner`, and belongs to the layer `rules` (`layer_of`).
    """
    if own is None:
        own = own_package[1] if len(own_package) > 1 else None
    if own not in POE2_LAYERS:
        return []  # the package's own `__init__.py` sits above the layers and may later name the planner's entry
    before = set(POE2_LAYERS[: POE2_LAYERS.index(own)])
    bad = []
    for parts in imported_names(source, own_package):
        if parts[0] == POE2 and len(parts) > 1 and parts[1] in POE2_LAYERS and parts[1] != own and parts[1] not in before:
            bad.append(".".join(parts))
    return bad


def package_of(path: Path, package_dir: Path, name: str) -> tuple[str, ...]:
    relative = path.relative_to(package_dir)
    folders = relative.parts[:-1]
    return (name, *folders)


def layer_of(path: Path, package_dir: Path) -> str | None:
    """The top-level module a file belongs to: `pkg/rules/x.py` and `pkg/rules.py` are both `rules`; `pkg/__init__.py` is None."""
    relative = path.relative_to(package_dir)
    if len(relative.parts) > 1:
        return relative.parts[0]
    return None if relative.stem == "__init__" else relative.stem


def scan(package_dir: Path, name: str, check) -> dict[str, list[str]]:
    problems = {}
    for path in sorted(package_dir.rglob("*.py")):
        found = check(path.read_text(encoding="utf-8"), package_of(path, package_dir, name))
        if found:
            problems[path.relative_to(package_dir).as_posix()] = found
    return problems


def scan_layers(package_dir: Path) -> dict[str, list[str]]:
    """`scan` of the PoE2 layer order: relative imports count from the file's package, the layer is the file's top-level module."""
    problems = {}
    for path in sorted(package_dir.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        found = poe2_layers_out_of_order(source, package_of(path, package_dir, POE2), layer_of(path, package_dir))
        if found:
            problems[path.relative_to(package_dir).as_posix()] = found
    return problems


# --- the checker on planted sources -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "import crafting_system.solver",
        "from crafting_system.risk import evaluate",
        "from crafting_system import budget, parallel",
        "import crafting_system.config as config",
        "from crafting_system.solver import Action, Model",
    ],
)
def test_poe2_may_import_a_neutral_module_by_its_public_names(source):
    assert poe1_imports_not_allowed(source, (POE2, "planner")) == []


@pytest.mark.parametrize(
    "source",
    [
        "import crafting_system",
        "from crafting_system import rules",
        "import crafting_system.items",
        "from crafting_system.actions import Action",
        "from crafting_system.planner import plan_target",
        "from crafting_system.cli import route_page",
        "from crafting_system import solver, data",
        "import crafting_system.solver._graph",
        "from crafting_system.solver._solve import solve",
        "from crafting_system.solver import _graph",
        "def late():\n    from crafting_system.abstraction import Abstraction\n",
        "import importlib\nimportlib.import_module('crafting_system.targets')\n",
        "__import__('crafting_system.prices')",
        "import importlib\nimportlib.import_module(name='crafting_system.items')\n",
        "from importlib import import_module as load\nload('crafting_system.rules')\n",
    ],
)
def test_poe2_importing_a_game_module_or_a_private_file_of_poe1_is_reported(source):
    assert poe1_imports_not_allowed(source, (POE2, "planner")) != []


@pytest.mark.parametrize(
    "source",
    [
        "import crafting_system_poe2",
        "from crafting_system_poe2.items import Item",
        "from crafting_system_poe2 import planner",
        "def late():\n    import crafting_system_poe2.data\n",
        "from importlib import import_module\nimport_module('crafting_system_poe2.rules')\n",
        "from importlib import import_module as load\nload(name='crafting_system_poe2')\n",
    ],
)
def test_poe1_importing_poe2_is_reported(source):
    assert poe2_imports(source, (POE1, "planner")) != []


@pytest.mark.parametrize(
    "source", ["import crafting_system.solver", "from ..solver import solve", "from . import _envelope", "import math"]
)
def test_poe1_importing_itself_is_not_reported(source):
    assert poe2_imports(source, (POE1, "planner")) == []


def test_a_relative_import_inside_poe2_stays_inside_poe2():
    """`from ..items import x` in `crafting_system_poe2/actions/` is PoE2's own `items`, never PoE1's."""
    assert poe1_imports_not_allowed("from ..items import Item", (POE2, "actions")) == []
    assert poe2_layers_out_of_order("from ..items import Item", (POE2, "actions")) == []


@pytest.mark.parametrize(
    "source, own",
    [
        ("from ..planner import x", "items"),
        ("from crafting_system_poe2.actions import x", "data"),
        ("from .. import targets", "prices"),
    ],
)
def test_poe2_importing_a_later_poe2_module_is_reported(source, own):
    assert poe2_layers_out_of_order(source, (POE2, own)) != []


@pytest.mark.parametrize(
    "source, found",
    [
        ("from crafting_system_poe2.planner import x\n", ["crafting_system_poe2.planner.x"]),
        ("from .planner import x\n", ["crafting_system_poe2.planner.x"]),
        ("from . import planner\n", ["crafting_system_poe2.planner"]),
        ("def late():\n    from .targets import t\n", ["crafting_system_poe2.targets.t"]),
    ],
)
def test_a_poe2_module_written_as_one_file_keeps_the_layer_order(tmp_path, source, found):
    (tmp_path / "rules.py").write_text(source, encoding="utf-8")
    (tmp_path / "__init__.py").write_text("from .planner import plan\n", encoding="utf-8")

    assert scan_layers(tmp_path) == {"rules.py": found}


@pytest.mark.parametrize("source", ["from .data import d\n", "from . import data\n", "from crafting_system_poe2.data import d\n"])
def test_a_poe2_module_written_as_one_file_may_import_an_earlier_one(tmp_path, source):
    (tmp_path / "rules.py").write_text(source, encoding="utf-8")

    assert scan_layers(tmp_path) == {}


# --- the real packages --------------------------------------------------------------------------------------------------------


def test_poe2_imports_only_the_neutral_modules_of_poe1():
    assert scan(POE2_DIR, POE2, poe1_imports_not_allowed) == {}


def test_nothing_in_poe1_imports_poe2():
    assert scan(POE1_DIR, POE1, poe2_imports) == {}


def test_each_poe2_module_imports_only_those_before_it():
    assert scan_layers(POE2_DIR) == {}


def test_the_scans_cover_both_packages():
    poe2 = {path.relative_to(POE2_DIR).as_posix() for path in POE2_DIR.rglob("*.py")}
    poe1 = {path.relative_to(POE1_DIR).as_posix() for path in POE1_DIR.rglob("*.py")}

    assert {f"{layer}/__init__.py" for layer in POE2_LAYERS} | {"__init__.py"} <= poe2
    assert {"solver/__init__.py", "planner/__init__.py", "cli/__init__.py", "config.py"} <= poe1


def test_the_neutral_modules_exist_in_poe1_and_import_no_game_module():
    """What PoE2 may import must itself stay game-neutral: a neutral module reads only other neutral modules of `crafting_system`."""
    problems = {}
    for name in sorted(NEUTRAL):
        folder = POE1_DIR / name
        paths = sorted(folder.rglob("*.py")) if folder.is_dir() else [POE1_DIR / f"{name}.py"]
        assert paths and all(path.exists() for path in paths), name
        for path in paths:
            for parts in imported_names(path.read_text(encoding="utf-8"), package_of(path, POE1_DIR, POE1)):
                if parts[0] == POE1 and (len(parts) < 2 or parts[1] not in NEUTRAL):
                    problems.setdefault(path.relative_to(POE1_DIR).as_posix(), []).append(".".join(parts))

    assert problems == {}
