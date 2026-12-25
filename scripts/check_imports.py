"""Import every module of the named packages: `python scripts/check_imports.py avk`.

A file that one supported Python accepts can fail in another as soon as it is imported. The
checks run this on the oldest one. A module that needs an optional extra is counted as skipped.
"""

import importlib
import pkgutil
import sys


def main(packages: list[str]) -> int:
    imported, skipped, failed = 0, 0, 0
    for package in packages:
        path = importlib.import_module(package).__path__
        for module in pkgutil.walk_packages(path, package + ".", onerror=lambda _: None):
            if module.name.endswith(".__main__"):
                continue
            try:
                importlib.import_module(module.name)
                imported += 1
            except ModuleNotFoundError as error:
                missing = (error.name or package).split(".")[0]
                if missing not in packages:
                    skipped += 1
                    continue
                failed += 1
                print(f"{module.name}: {error}")
            except Exception as error:
                failed += 1
                print(f"{module.name}: {type(error).__name__}: {error}")
    version = sys.version.split()[0]
    print(f"Python {version}: {imported} imported, {skipped} need an extra, {failed} failed")
    return 1 if failed or not imported else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
