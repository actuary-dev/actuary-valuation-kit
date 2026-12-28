"""Product packages kept beside a book: finding, enabling and loading them.

A package is an ordinary product package in `<workspace>/extensions/<slug>/`: a
`pyproject.toml` with one `avk.products` entry point and its source in `src/avk_ext_<slug>/`.
It is never installed. Enabling records the folder and the SHA-256 of its code in a list that
belongs to the user, not to the workspace, so opening somebody else's book runs none of its
code. Only the bytes that were enabled are ever executed: a package that changed afterwards is
left out, with the reason, until it is checked and enabled again.
"""

import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import linecache
import os
import re
import sys
import threading
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.metadata import EntryPoint
from pathlib import Path
from types import CodeType, ModuleType
from typing import TYPE_CHECKING, Any

from avk.runtime.errors import ConfigError
from avk.runtime.progress import replace_file

if TYPE_CHECKING:
    from avk.products.registry import ProductFactory

FOLDER = "extensions"
PREFIX = "avk_ext_"
GROUP = "avk.products"
LIST_VARIABLE = "AVK_EXTENSIONS_FILE"
SLUG = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
CODE = re.compile(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)*")
_LOCK = threading.RLock()


@dataclass(frozen=True)
class Package:
    """One product package as it is on disk now."""

    folder: Path
    slug: str
    name: str
    code: str
    base: str
    entry: EntryPoint
    sources: Mapping[str, bytes]  # path below the folder -> content, the code only
    digest: str

    @property
    def module(self) -> str:
        return module_name(self.slug)


@dataclass(frozen=True)
class Listed:
    """An enabled package and, when it cannot be used, the reason."""

    folder: Path
    code: str
    digest: str
    problem: str | None = None


def module_name(slug: str) -> str:
    return PREFIX + slug.replace("-", "_")


def package_folder(workspace: str | Path, slug: str) -> Path:
    if not SLUG.fullmatch(slug):
        raise ConfigError(
            f"{slug!r} is not a package name. Use small letters, digits and single hyphens, "
            "for example term-plus"
        )
    return Path(workspace).resolve() / FOLDER / slug


def read_package(folder: str | Path) -> Package:
    """Read a package's declaration and code. Nothing in it is executed."""
    folder = Path(folder).resolve()
    declared = folder / "pyproject.toml"
    try:
        text = declared.read_bytes()
        content = tomllib.loads(text.decode("utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"No product package in {folder}: it has no pyproject.toml") from None
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"Cannot read {declared}: {error}") from error
    if not SLUG.fullmatch(folder.name):
        raise ConfigError(f"{folder.name!r} is not a package name (small letters and hyphens)")
    entries = content.get("project", {}).get("entry-points", {}).get(GROUP, {})
    if not isinstance(entries, dict) or len(entries) != 1:
        raise ConfigError(f"{declared} must declare exactly one {GROUP} entry point")
    ((entry_name, target),) = entries.items()
    module = module_name(folder.name)
    if not isinstance(target, str) or not re.fullmatch(rf"{module}(\.\w+)*:\w+", target):
        raise ConfigError(f"{declared}: the {GROUP} entry point must name a class in {module}")
    about = content.get("tool", {}).get("avk", {})
    code, base = str(about.get("code", "")), str(about.get("base", ""))
    if not CODE.fullmatch(code) or not CODE.fullmatch(base):
        raise ConfigError(f"{declared}: [tool.avk] must state code and base in capitals")
    root = folder / "src" / module
    sources = {"pyproject.toml": text}
    for path in sorted(root.rglob("*.py")):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ConfigError(f"{path} leads outside the package")
        sources[path.relative_to(folder).as_posix()] = path.read_bytes()
    if f"src/{module}/__init__.py" not in sources:
        raise ConfigError(f"{folder} has no code in src/{module}")
    digest = hashlib.sha256()
    for name, data in sorted(sources.items()):
        digest.update(f"{name}\0{len(data)}\0".encode() + data)
    return Package(
        folder,
        folder.name,
        str(about.get("name") or folder.name),
        code,
        base,
        EntryPoint(entry_name, target, GROUP),
        sources,
        digest.hexdigest(),
    )


def find_packages(workspace: str | Path) -> list[tuple[str, Package | str]]:
    """Every package folder of a workspace by name: the package, or why it cannot be read."""
    found: list[tuple[str, Package | str]] = []
    root = Path(workspace).resolve() / FOLDER
    for path in sorted(root.iterdir()) if root.is_dir() else ():
        if (path / "pyproject.toml").is_file():
            try:
                found.append((path.name, read_package(path)))
            except ConfigError as error:
                found.append((path.name, str(error)))
    return found


# The user's list of enabled packages.


def list_file() -> Path:
    """`AVK_EXTENSIONS_FILE`, else `.avk/extensions.json` in the user's home folder."""
    configured = os.environ.get(LIST_VARIABLE)
    return Path(configured).expanduser() if configured else Path.home() / ".avk" / "extensions.json"


def _read_list() -> dict[str, dict[str, str]]:
    path = list_file()
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ConfigError(f"Cannot read the list of enabled products {path}: {error}") from error
    enabled = content.get("enabled") if isinstance(content, dict) else None
    if not isinstance(enabled, dict) or not all(
        isinstance(item, dict) and isinstance(item.get("code"), str) and "digest" in item
        for item in enabled.values()
    ):
        raise ConfigError(f"{path} is not a list of enabled products")
    return enabled


def _write_list(enabled: Mapping[str, Mapping[str, str]]) -> None:
    path = list_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps({"enabled": enabled}, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    replace_file(temporary, path)


def enable(package: Package) -> None:
    """Let this user's runs load exactly this code."""
    from avk.products.registry import ProductRegistry

    with _LOCK:
        enabled = _read_list()
        enabled.pop(str(package.folder), None)
        if package.code in ProductRegistry.default(extensions=False).codes():
            raise ConfigError(f"{package.code} is already the code of an installed product")
        for folder, item in enabled.items():
            if item["code"] == package.code or Path(folder).name == package.slug:
                raise ConfigError(
                    f"{item['code']} in {folder} is enabled already and has the same "
                    f"{'code' if item['code'] == package.code else 'name'}. Disable it first"
                )
        enabled[str(package.folder)] = {"code": package.code, "digest": package.digest}
        _write_list(enabled)


def disable(folder: str | Path) -> bool:
    """Take a package off the user's list; False when it was not on it. Its files stay."""
    with _LOCK:
        enabled = _read_list()
        if enabled.pop(str(Path(folder).resolve()), None) is None:
            return False
        _write_list(enabled)
        return True


def enabled_packages() -> list[tuple[Listed, Package | None]]:
    """The user's enabled packages, each with its code when that code is still the same."""
    found: list[tuple[Listed, Package | None]] = []
    for name, item in sorted(_read_list().items()):
        folder, code, digest = Path(name), item["code"], item["digest"]
        try:
            package = read_package(folder)
        except (ConfigError, OSError) as error:
            found.append((Listed(folder, code, digest, str(error)), None))
            continue
        if package.digest != digest:
            told = (
                f"its code in {folder} changed after it was enabled. Check it, then run "
                f"avk extend enable {package.slug}"
            )
            found.append((Listed(folder, code, digest, told), None))
        else:
            found.append((Listed(folder, code, digest), package))
    return found


def in_use() -> tuple[tuple[str, str], ...]:
    """Code and digest of each package that runs load now: it changes when a list of products
    made earlier is out of date."""
    return tuple((item.code, item.digest) for item, package in enabled_packages() if package)


# Loading: the bytes that were hashed, never a compiled file left beside them.


class _Loader(importlib.abc.InspectLoader):
    def __init__(self, path: str, data: bytes) -> None:
        self.path, self.data = path, data

    def get_source(self, fullname: str) -> str:
        return importlib.util.decode_source(self.data)

    def get_code(self, fullname: str) -> CodeType:
        return self.source_to_code(self.data, self.path)

    def get_filename(self, fullname: str) -> str:
        return self.path


class _Finder(importlib.abc.MetaPathFinder):
    """Serves the modules of loaded packages from memory."""

    def __init__(self) -> None:
        self.modules: dict[str, tuple[str, bytes, bool]] = {}

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> importlib.machinery.ModuleSpec | None:
        held = self.modules.get(fullname)
        if held is None:
            return None
        file, data, is_package = held
        spec = importlib.machinery.ModuleSpec(
            fullname, _Loader(file, data), origin=file, is_package=is_package
        )
        spec.has_location = True
        return spec


_FINDER = _Finder()
_LOADED: dict[str, tuple[str, "ProductFactory"]] = {}  # module -> digest and folder, factory


def _forget(module: str) -> None:
    for held in (_FINDER.modules, sys.modules):
        for name in [n for n in held if n == module or n.startswith(module + ".")]:
            del held[name]
    _LOADED.pop(module, None)


def load(package: Package) -> "ProductFactory":
    """Execute a package's code and return its factory. Callers decide that it may run."""
    from avk.products.registry import ProductFactory

    identity = f"{package.digest} {package.folder}"
    with _LOCK:
        held = _LOADED.get(package.module)
        if held is not None and held[0] == identity:
            return held[1]
        _forget(package.module)
        if _FINDER not in sys.meta_path:
            sys.meta_path.append(_FINDER)
        for name, data in package.sources.items():
            if not name.startswith("src/"):
                continue
            parts = name.removeprefix("src/").removesuffix(".py").split("/")
            is_package = parts[-1] == "__init__"
            file = str(package.folder / name)
            _FINDER.modules[".".join(parts[:-1] if is_package else parts)] = (
                file,
                data,
                is_package,
            )
            linecache.checkcache(file)
        try:
            made: Any = package.entry.load()
            factory = made() if isinstance(made, type) else made
        except Exception as error:
            _forget(package.module)
            raise ConfigError(f"{package.code}: the package cannot be loaded: {error}") from error
        if not isinstance(factory, ProductFactory) or factory.code != package.code:
            _forget(package.module)
            raise ConfigError(
                f"{package.folder.name}: {package.entry.value} must be a product factory whose "
                f"code is {package.code}"
            )
        if _forgets_opening_reserve(factory.definition(), package.module):
            _forget(package.module)
            raise ConfigError(
                f"{package.code}: it replaces net_reserve_pp, so it must also replace "
                "opening_reserve_pp, the reserve that a policy in force brings to the first month"
            )
        _LOADED[package.module] = (identity, factory)
        return factory


def _forgets_opening_reserve(definition: type, module: str) -> bool:
    """Whether the package's own reserve is held, but the first month opens with another one."""
    from avk.products.common.profit import ProfitSignature

    def owner(column: str) -> type | None:
        return next((cls for cls in definition.__mro__ if column in vars(cls)), None)

    def own(column: str) -> bool:
        return getattr(owner(column), "__module__", "").split(".")[0] == module

    reads_both = owner("be_reserves") is ProfitSignature
    return reads_both and own("net_reserve_pp") and not own("opening_reserve_pp")


_ON_TRIAL: list["ProductFactory"] = []


@contextmanager
def on_trial(package: Package) -> Iterator["ProductFactory"]:
    """Load a package that is not enabled, for its checks. Every registry made inside the block
    offers it; nothing is left of it afterwards."""
    held = list(_ON_TRIAL)
    factory = load(package)
    _ON_TRIAL[:] = [item for item in held if item.code != factory.code] + [factory]
    try:
        yield factory
    finally:
        _ON_TRIAL[:] = held
        with _LOCK:
            _forget(package.module)


def usable_factories() -> Iterator[tuple[str, "ProductFactory | str"]]:
    """What a registry adds: each package's product code with its factory, or the reason that
    it is left out. A package that cannot be used never stops another product's run."""
    trial = {factory.code for factory in _ON_TRIAL}
    for factory in _ON_TRIAL:
        yield factory.code, factory
    for listed, package in enabled_packages():
        if listed.code in trial:
            continue
        if package is None:
            yield listed.code, listed.problem or "it cannot be read"
            continue
        try:
            yield listed.code, load(package)
        except ConfigError as error:
            yield listed.code, str(error)
