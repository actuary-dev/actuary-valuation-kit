"""`avk run`, `avk check` and `avk start` load little; they answer as the whole command does."""

import subprocess
import sys

import pytest

from avk import cli, cli_run


def _answer(main, capsys, *argv):
    try:
        code = main(argv)
    except SystemExit as stopped:
        code = stopped.code
    return code, *capsys.readouterr()


@pytest.mark.parametrize(
    "argv",
    [
        ("run",),
        ("run", "--help"),
        ("run", "missing.json"),
        ("run", "missing.json", "--unknown"),
        ("check", "missing.json"),
        ("check", "missing.json", "--json"),
        ("check", "missing.json", "--show-values"),
        ("start", "--help"),
        ("start", "--unknown"),
        ("start", "--policies", "0"),
        ("unknown",),
        ("--version",),
        (),
    ],
)
def test_every_answer_is_that_of_the_whole_command_line(capsys, monkeypatch, tmp_path, argv):
    monkeypatch.chdir(tmp_path)
    assert _answer(cli_run.main, capsys, *argv) == _answer(cli.main, capsys, *argv)


def test_a_run_loads_neither_the_other_commands_nor_other_products():
    script = (
        "import sys, avk.cli_run\n"
        "from avk.products.registry import ProductRegistry\n"
        "ProductRegistry.default().for_code('TERM')\n"
        "unwanted = ('avk.api', 'avk.cli', 'avk.review', 'avk.onboarding', 'avk.replication',"
        " 'avk.products.participating', 'avk.products.unit_linked')\n"
        "print([name for name in unwanted if name in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"


def test_start_leaves_the_engine_to_the_server_it_opens():
    script = (
        "import sys, avk.cli_run\n"
        "avk.cli_run.main(['start', '--policies', '0'])\n"
        "print([name for name in ('numba', 'polars', 'avk.api') if name in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    assert "--policies takes a number" in done.stderr
    assert done.stdout.strip() == "[]"
