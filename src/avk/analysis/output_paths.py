"""Keep analysis reports from replacing their inputs."""

from collections.abc import Iterable
from pathlib import Path

from avk.runs.check import CheckReport
from avk.runs.config import RunConfig
from avk.runs.run_file import path_sites
from avk.runtime.errors import OutputError


def named_input_paths(config: RunConfig, root: str | Path | None) -> set[Path]:
    """The run file and the files named directly in it."""
    path = config._path
    folder = path.parent if path else Path(root or config.root_folder or Path.cwd())
    inputs = {
        folder / value
        for _, value, kind in path_sites(config.model_dump(by_alias=True))
        if kind != "opaque"
    }
    if path is not None:
        inputs.add(path)
    return inputs


def run_input_paths(report: CheckReport, root: str | Path | None) -> set[Path]:
    """The files of a checked run, including resolved tables and case inputs."""
    inputs = named_input_paths(report.config, root)
    inputs.update(Path(item.path) for item in report.inputs.locations.values() if item.path)
    for child in (*report.products.values(), *report.case_reports.values()):
        inputs.update(run_input_paths(child, root))
    return inputs


def protect_inputs(destinations: Iterable[Path], inputs: Iterable[Path]) -> None:
    """Check all destinations before any report is written or removed."""
    sources = {path.resolve() for path in inputs}
    for path in destinations:
        resolved = path.resolve()
        if resolved in sources or (
            resolved.exists()
            and any(source.exists() and resolved.samefile(source) for source in sources)
        ):
            raise OutputError(f"{path} is an input: choose another output folder")
