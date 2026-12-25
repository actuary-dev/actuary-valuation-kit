"""Time whole runs from the run file to the last written file, for one or more versions of AVK.

    uv run python scripts/measure_runs.py --repeats 4
    uv run python scripts/measure_runs.py --source old=../earlier/src --source now=src --first

Each version runs in its own process, on the same generated books (invented data), which the
first version named writes. The versions take turns, so other work on the computer falls on all
of them. The table shows the best of all repeats, which leaves out the first run of a process.
`--first` adds a first run on an empty kernel cache: a new process that also compiles. Every
version has to write the same bytes; a file that differs is named and ends the script.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RUNS = {
    "TERM 100,000 valuation": ("TERM", 100_000, "valuation"),
    "UNIT_LINKED 1,000 valuation": ("UNIT_LINKED", 1_000, "valuation"),
    "TERM 10,000 IFRS 17 measurement": ("TERM", 10_000, "measurement"),
    "UNIT_LINKED 1,000 IFRS 17 measurement": ("UNIT_LINKED", 1_000, "measurement"),
    "TERM 1,000 IFRS 17 roll-forward": ("TERM", 1_000, "rollforward"),
    "TERM 10,000 IFRS 17 roll-forward": ("TERM", 10_000, "rollforward"),
    "TERM 100,000 stress capital": ("TERM", 100_000, "capital"),
    "UNIT_LINKED 1,000 stress capital": ("UNIT_LINKED", 1_000, "capital"),
    "TERM 10,000 cases": ("TERM", 10_000, "cases"),
}
FIRST = {
    "TERM 1,000 valuation, empty cache": ("TERM", 1_000, "valuation"),
    "UNIT_LINKED 1,000 valuation, empty cache": ("UNIT_LINKED", 1_000, "valuation"),
}
CHILD = """
import hashlib, json, sys, time
from pathlib import Path
from avk import api
work, repeats, runs = Path(sys.argv[1]), int(sys.argv[2]), json.loads(sys.argv[3])
for name, (product, policies, kind) in runs.items():
    book = work / f"{product}-{policies}"
    if not book.exists():
        api.generate_demo(book, product=product, count=policies)
    if not repeats:
        continue
    seconds = []
    for _ in range(repeats):
        begun = time.perf_counter()
        result = api.run(book / f"{kind}.json", output=work / "output")
        seconds.append(time.perf_counter() - begun)
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in result.files}
    print(json.dumps({"run": name, "seconds": min(seconds[1:] or seconds), "files": files}))
"""


def child(source: str, work: Path, repeats: int, runs: dict, cache: str | None = None) -> list:
    environment = {**os.environ, "PYTHONPATH": str(Path(source).resolve())}
    if cache:
        environment["AVK_CACHE_DIR"] = cache
    command = [sys.executable, "-c", CHILD, str(work), str(repeats), json.dumps(runs)]
    done = subprocess.run(command, env=environment, stdout=subprocess.PIPE, text=True, check=True)
    return [json.loads(line) for line in done.stdout.splitlines() if line.startswith('{"run"')]


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--source", action="append", help="name=folder that holds avk")
    parser.add_argument("--repeats", type=int, default=4, help="runs per process, two or more")
    parser.add_argument("--rounds", type=int, default=2, help="processes per version")
    parser.add_argument("--first", action="store_true", help="also time an empty kernel cache")
    parser.add_argument("--only", help="part of a run's name")
    parser.add_argument("--work", type=Path, help="keep the books here (default: temporary)")
    args = parser.parse_args()
    if args.repeats < 2 or args.rounds < 1:
        parser.error("--repeats needs two or more and --rounds one or more")
    sources = dict(item.split("=", 1) for item in args.source or ["now=src"])

    def chosen(runs: dict) -> dict:
        return {name: run for name, run in runs.items() if (args.only or "") in name}

    first = chosen(FIRST) if args.first else {}
    best: dict[tuple[str, str], float] = {}
    files: dict[str, dict[str, str]] = {}
    with tempfile.TemporaryDirectory(prefix="avk-runs-") as temporary:
        work = (args.work or Path(temporary)).resolve()
        work.mkdir(parents=True, exist_ok=True)
        child(next(iter(sources.values())), work, 0, chosen(RUNS) | first)

        def measure(version: str, repeats: int, runs: dict, cache: str | None = None) -> None:
            for row in child(sources[version], work, repeats, runs, cache):
                key = row["run"], version
                best[key] = min(row["seconds"], best.get(key, float("inf")))
                expected = files.setdefault(row["run"], row["files"])
                if row["files"] != expected:
                    changed = {n for n, _ in row["files"].items() ^ expected.items()}
                    sys.exit(f"{row['run']}: {version} wrote different {sorted(changed)}")

        for _ in range(args.rounds):
            for version in sources:
                measure(version, args.repeats, chosen(RUNS))
        for name, run in first.items():
            for version in sources:
                with tempfile.TemporaryDirectory(prefix="avk-cache-") as cache:
                    measure(version, 1, {name: run}, cache)
    print("| Run | " + " | ".join(sources) + " |\n|---|" + "---:|" * len(sources))
    for name in chosen(RUNS) | first:
        print(f"| {name} | " + " | ".join(f"{best[name, v]:.2f} s" for v in sources) + " |")


if __name__ == "__main__":
    main()
