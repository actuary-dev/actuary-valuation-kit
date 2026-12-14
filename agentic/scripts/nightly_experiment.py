"""Nightly experiment: the offline datasets against the real model provider (plan §14, §15 R11).

Plan §14: "A nightly experiment runs the datasets against the real models." This script runs
them through the WP15 experiment runner with a model-provider override: the variant uses the
real provider (the configured one, or `--model-provider`), and the report pairs it with the
latest release snapshot in `evals/releases/` that was not blocked, or with the current offline
baseline (the runner's cached evaluation of this commit) when there is none.

    uv run python scripts/nightly_experiment.py [--home DIR] [--target T ...]
        [--model-provider anthropic|offline]

Without the provider's credential it prints `skipped: model provider credentials not set` and
exits 0. Exit codes: 0 no regression (or skipped), 1 a regression, 2 the experiment failed.
The script never prints a credential: everything it and the runner write to stdout and
stderr passes through a filter that replaces credential values.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import TextIO, get_args

from avk_agents.config import ModelProvider, Settings
from avk_agents.evals.experiments import ExperimentStore
from avk_agents.evals.release_evidence import ReleaseSnapshot, read_snapshot, release_files
from avk_agents.schemas.experiments import ExperimentSpec, ExperimentTarget

ROOT = Path(__file__).resolve().parents[1]
CREDENTIALS: dict[ModelProvider, str] = {"anthropic": "ANTHROPIC_API_KEY"}
SKIPPED = "skipped: model provider credentials not set"
MASK = "[credential]"


class _Masked(io.TextIOBase):
    """A text stream that replaces secret values line by line before writing them on."""

    def __init__(self, stream: TextIO, secrets: tuple[str, ...]) -> None:
        self._stream = stream
        self._secrets = secrets
        self._pending = ""

    def _mask(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, MASK)
        return text

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        # Whole lines only, so a secret split across two writes is still masked.
        *lines, self._pending = (self._pending + text).split("\n")
        for line in lines:
            self._stream.write(self._mask(line) + "\n")
        return len(text)

    def flush(self) -> None:
        if self._pending:
            self._stream.write(self._mask(self._pending))
            self._pending = ""
        self._stream.flush()


def latest_release(root: Path) -> ReleaseSnapshot | None:
    """The latest snapshot in `evals/releases/` that was released, not blocked."""
    for path in reversed(release_files(root)):
        snapshot = read_snapshot(path)
        if not snapshot.blocked:
            return snapshot
    return None


def _provider(requested: ModelProvider | None, configured: ModelProvider) -> ModelProvider:
    """The override, else the configured provider when it is a real one, else the default."""
    if requested is not None:
        return requested
    return configured if configured != "offline" else "anthropic"


def _run(args: argparse.Namespace, provider: ModelProvider) -> int:
    settings = Settings.from_env(home=args.home)
    targets: tuple[ExperimentTarget, ...] = tuple(args.target or get_args(ExperimentTarget))
    spec = ExperimentSpec(name="Nightly experiment", overrides=(), targets=targets)
    release = latest_release(ROOT)
    store = ExperimentStore(settings)
    experiment = store.prepare(spec, {}, allow_engine=True, variant_provider=provider)
    detail = store.run(experiment, release=release)
    if detail.pairwise is None:
        print("nightly experiment failed", file=sys.stderr)
        return 2
    against = f"release {release.version}" if release else "the current offline baseline"
    print(f"nightly experiment {experiment.directory.name}: {provider} against {against}")
    print(f"pairwise report: {experiment.directory / 'pairwise.json'}")
    if not detail.pairwise.no_regression:
        print("regression: see the pairwise report")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--home", type=Path, help="workspace (default: AVK_AGENTS_HOME)")
    parser.add_argument(
        "--model-provider",
        choices=get_args(ModelProvider),
        help="override the configured provider (offline: the deterministic fake models)",
    )
    parser.add_argument(
        "--target",
        action="append",
        choices=get_args(ExperimentTarget),
        help="repeat to select targets (default: all)",
    )
    args = parser.parse_args(argv)
    configured = Settings.from_env(home=args.home).model_provider
    provider = _provider(args.model_provider, configured)
    credential = CREDENTIALS.get(provider)
    if credential is not None and not os.environ.get(credential, "").strip():
        print(SKIPPED)
        return 0
    secrets = tuple(
        value for name in CREDENTIALS.values() if len(value := os.environ.get(name, "")) >= 4
    )
    out, err = _Masked(sys.stdout, secrets), _Masked(sys.stderr, secrets)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                return _run(args, provider)
            except Exception:
                traceback.print_exc()
                print("nightly experiment failed", file=sys.stderr)
                return 2
    finally:
        out.flush()
        err.flush()


if __name__ == "__main__":
    sys.exit(main())
