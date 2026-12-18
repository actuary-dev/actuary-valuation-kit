"""Check that a front end's committed files are the ones its sources build.

    npm --prefix studio run build
    python scripts/check_frontend.py src/avk/ui/studio/static

Each front end builds into the Python package that serves it. After a fresh build, this
compares that folder with the commit: a different, added or missing file means the package
ships an older build. Line endings do not count. Standard library only and read only, so it
runs before any environment is installed.
"""

import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

TEXT = {".css", ".html", ".js", ".json", ".map", ".svg", ".txt"}


def _content(name: str, data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n") if Path(name).suffix in TEXT else data


def differences(shipped: Mapping[str, bytes], built: Mapping[str, bytes]) -> list[str]:
    """How the shipped files differ from the built ones, by name."""
    found = [f"{name} is shipped but no longer built" for name in sorted(shipped.keys() - built)]
    found += [f"{name} is built but not shipped" for name in sorted(built.keys() - shipped)]
    found += [
        f"{name} differs from the build"
        for name in sorted(shipped.keys() & built)
        if _content(name, shipped[name]) != _content(name, built[name])
    ]
    return found


def committed(repository: Path, folder: str) -> dict[str, bytes]:
    def git(*arguments: str) -> bytes:
        return subprocess.run(
            ["git", *arguments], cwd=repository, check=True, capture_output=True
        ).stdout

    names = git("ls-tree", "-r", "--name-only", "-z", "HEAD", "--", folder).decode().split("\0")
    return {name.removeprefix(f"{folder}/"): git("show", f"HEAD:{name}") for name in names if name}


def main(arguments: list[str]) -> int:
    if not arguments:
        raise SystemExit("usage: check_frontend.py <static folder>...")
    repository = Path(__file__).resolve().parents[1]
    failed = False
    for argument in arguments:
        folder = Path(argument).as_posix().rstrip("/")
        root = repository / folder
        built = {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }
        shipped = committed(repository, folder)
        if not shipped:
            raise SystemExit(f"{folder} holds no committed files")
        problems = differences(shipped, built)
        for problem in problems:
            print(f"{folder}: {problem}")
        if problems:
            print(f"{folder}: build the front end and commit the result")
        failed = failed or bool(problems)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
