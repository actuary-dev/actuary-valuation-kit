"""How the command line reads: grouped help, help for the arguments every command shares,
and paths and counts written the way a person would write them."""

import argparse
from pathlib import Path

# Every command, in the order the work is done. A test keeps this list complete.
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Set up",
        (
            "start",
            "connect",
            "plug",
            "demo",
            "import",
            "snapshot",
            "config",
            "scenarios",
            "compile",
            "capabilities",
            "capability-manifest",
        ),
    ),
    ("Run", ("check", "estimate", "run", "job", "schedule", "journey")),
    (
        "Understand results",
        (
            "outputs",
            "compare",
            "compare-excel",
            "trace",
            "contributions",
            "movement",
            "shock-scope",
            "convergence",
            "experience",
        ),
    ),
    ("Review and approve", ("replicate", "pack", "report", "approvals")),
    ("Product tools", ("extend", "check-product", "compare-models", "ul", "par", "guarantee-cost")),
)
EXAMPLES = (
    ("avk start", "see a first result in the browser"),
    ("avk demo generate demo --product TERM", "write an invented book and its run files"),
    ("avk check demo/valuation.json", "validate a run without projecting it"),
    ("avk run demo/valuation.json", "project it and write the results"),
    ("avk replicate demo/valuation.json --first 10", "audit it in Excel"),
)
# Help for arguments that mean the same thing in every command that takes them.
SHARED_HELP = {
    "config": "run file (.json)",
    "root": "folder the run file's relative paths start from (default: the run file's own)",
    "dump_inputs": "folder to write the prepared inputs to",
    "json": "print JSON instead of text",
    "product": "product code (avk capabilities lists them)",
    "policy": "policy number",
    "count": "number of policies",
    "seed": "random seed; the same seed writes the same book",
    "store": "folder that holds the jobs and their history",
    "at": "ISO observation time",
    "sheet": "worksheet to read (default: the first)",
    "delimiter": "column separator of a text file",
    "encoding": "text encoding of the file",
    "period": "valuation month (YYYY-MM)",
    "reason": "why; kept in the record",
    "title": "title shown on the pack",
}


class AvkParser(argparse.ArgumentParser):
    """The top parser: its help groups the commands by the job they do."""

    def format_help(self) -> str:
        about = {
            choice.dest: choice.help or ""
            for action in self._actions
            if isinstance(action, argparse._SubParsersAction)
            for choice in action._choices_actions
        }
        width = max(map(len, about), default=0) + 2
        lines = [f"usage: {self.prog} <command> [options]", "", self.description or "", ""]
        for title, names in GROUPS:
            lines.append(f"{title}:")
            lines += [f"  {name:<{width}}{about.get(name, '')}" for name in names]
            lines.append("")
        wide = max(len(command) for command, _ in EXAMPLES) + 2
        lines.append("Examples:")
        lines += [f"  {command:<{wide}}{does}" for command, does in EXAMPLES]
        lines += ["", f"'{self.prog} <command> --help' explains one command.", ""]
        return "\n".join(lines)


def describe(parser: argparse.ArgumentParser) -> None:
    """Give every argument without its own help the shared one, in every command."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in dict.fromkeys(action.choices.values()):
                describe(child)
            for choice in action._choices_actions:
                named = action.choices[choice.dest]
                named.description = named.description or choice.help
        elif action.help is None:
            action.help = SHARED_HELP.get(action.dest)


def shown_path(path: str | Path) -> str:
    """A path from the current folder when it is inside it, otherwise in full."""
    path = Path(path)
    try:
        return str(path.resolve().relative_to(Path.cwd()))
    except (OSError, ValueError):
        return str(path)


def counted(number: int, one: str, many: str | None = None) -> str:
    """`1 scenario`, `2 scenarios`, `12,000 policies`."""
    return f"{number:,} {one if number == 1 else many or one + 's'}"
