"""`avk plug`: list, add, test and remove the AIs that AVK can use, and say who does what."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import shlex
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, get_args

import httpx

from avk_agents.connect.server import studio_home
from avk_agents.plugs.ask import model_for
from avk_agents.plugs.plug import PINNED, Format, Plug, PlugError, notice, speaking, supplied
from avk_agents.plugs.store import DOES, REFUSES, Jobs, Plugs, Second
from avk_agents.plugs.talk import ModelError, Need, test_connection
from avk_agents.plugs.tasks import attempt

RISK = (
    "It runs with your own rights: it could read, change or send your files. AVK can stop it only "
    "when it says what it does."
)
REGISTRY = "https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json"


def registry(transport: httpx.BaseTransport | None = None) -> dict[str, Plug]:
    """The agents of the public registry that npx can fetch in one exact version."""
    try:
        with httpx.Client(transport=transport, timeout=20) as client:
            listed = client.get(REGISTRY).raise_for_status().json()["agents"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise PlugError("The list of agents cannot be read now. Try again later.") from error
    found = {}
    for item in listed:
        held: Mapping[str, Any] = item.get("distribution", {}).get("npx") or {}
        if PINNED.fullmatch(held.get("package", "")):
            found[item["id"]] = Plug(
                item["id"],
                item["name"],
                "agent",
                command=("npx", held["package"], *held.get("args", ())),
                env=held.get("env", {}),
                licence=item.get("license", ""),
                help=item.get("website") or item.get("repository", ""),
            )
    return found


def _agrees(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="avk plug", description=__doc__)
    does = parser.add_subparsers(dest="does", required=True)
    listed = does.add_parser("list", help="your AIs, and those you can add")
    listed.add_argument("--agents", action="store_true", help="also fetch the public registry")
    add = does.add_parser("add", help="add an AI; it says what that means and asks first")
    add.add_argument("name", help="a name from the list, or a new one for your own")
    add.add_argument("--model")
    add.add_argument("--address", help="for a service: its full address")
    add.add_argument("--format", choices=get_args(Format), help="the format the service takes")
    add.add_argument("--command", help="for a tool: how to start it, in quotation marks")
    add.add_argument("--agent", action="store_true", help="the command speaks the Agent Protocol")
    add.add_argument("--key", metavar="VARIABLE", help="the name of its key, never the key")
    add.add_argument("--policies", action="store_true", help="allow rows of single policies")
    add.add_argument("--minutes", type=float, help="the longest time for one answer")
    add.add_argument("--dollars", type=float, help="the most that one job may cost")
    add.add_argument("--yes", action="store_true", help="do not ask")
    for name, text in (
        ("test", "try it with a few small tasks"),
        ("accept", "let a tool work although it does not stay in its folder"),
        ("remove", "forget it and its key"),
    ):
        does.add_parser(name, help=text).add_argument("name")
    jobs = does.add_parser("jobs", help="say which AI writes, checks and explains")
    jobs.add_argument("--write", metavar="NAME", help="writes the formulas of a product")
    jobs.add_argument("--explain", metavar="NAME", help="answers in the assistant")
    jobs.add_argument("--second", choices=get_args(Second), help="who checks a new product")
    jobs.add_argument("--check", metavar="NAME", nargs="*", help="the other AIs that check")
    return parser


def _made(args: argparse.Namespace, plugs: Plugs, agents: Callable[[], dict[str, Plug]]) -> Plug:
    """The plug that `add` describes: a held or supplied one, a new one or one of the registry."""
    if args.name in {*plugs.held(), *supplied()}:
        base = plugs.plug(args.name)
    elif args.command:
        base = Plug(args.name, args.name, "agent" if args.agent else "command")
    elif args.address:
        base = Plug(args.name, args.name, needs_key=bool(args.key))
    elif found := agents().get(args.name):
        base = found
    else:
        raise PlugError(
            f"Neither AVK nor the public registry offers {args.name} as a download. For your own, "
            "add --address, or install the tool and add --command."
        )
    given = {
        name: getattr(args, name)
        for name in ("model", "address", "format", "key", "minutes", "dollars")
        if getattr(args, name) is not None
    }
    if "format" in given and "address" not in given and base.uses:
        base = speaking(base, given["format"])
    if args.command:
        words = shlex.split(args.command, posix=os.name != "nt")
        given["command"] = tuple(word.strip('"') for word in words)
    return replace(base, **given, policies=args.policies or base.policies)


def _add(
    args: argparse.Namespace,
    plugs: Plugs,
    agrees: Callable[[str], bool],
    ask_key: Callable[[str], str],
    agents: Callable[[], dict[str, Plug]],
) -> int:
    plug = _made(args, plugs, agents)
    if plug.kind == "address" and not plug.chosen:
        raise PlugError(f"Name a model of {plug.name} with --model.")
    rows = "are sent as well." if plug.policies else "are left out. --policies allows them."
    told = notice(plug) if plug.local else [*notice(plug), f"Rows of single policies {rows}"]
    print(f"{plug.name}\n" + "\n".join(f"- {line}" for line in told))
    if not args.yes and not agrees("Add it?"):
        print("Nothing was added.")
        return 1
    key = None
    if plug.key and not plugs.key(plug):
        way = "it needs one" if plug.needs_key else "Enter if it needs none from AVK"
        key = ask_key(f"Paste the key; it is not shown ({way}): ")
    plugs.add(plug, key)
    print(f"Added. Next: avk plug test {plug.id}")
    return 0


def _list(plugs: Plugs, more: Mapping[str, Plug]) -> None:
    held, wrong = plugs.read()
    jobs = plugs.jobs()
    if held or wrong:
        print("Your AIs")
    for name, plug in held.items():
        has = [job for job in ("write", "explain") if getattr(jobs, job) == name]
        has += ["check"] if jobs.second == "others" and name in jobs.check else []
        lacks = plugs.missing(name)
        print(f"  {name:<14}{plug.name}, {plug.chosen or 'its own model'}: {', '.join(has) or '-'}")
        if lacks:
            print(f"{'':16}{lacks}")
    for name, why in wrong.items():
        print(f"  {name:<14}{why}")
    offered = {k: v for k, v in supplied().items() if k not in held}
    for title, tool in (("Services and local programs", False), ("Tools on this computer", True)):
        names = [k for k, plug in offered.items() if plug.tool == tool]
        print(f"{title} you can add\n  {', '.join(names)}")
    if more:
        print("Agents of the public registry")
        for name, plug in more.items():
            if name not in offered:
                print(f"  {name:<20}{plug.goes_to}  {plug.licence}")
    print("Next: avk plug add NAME")


def main(
    argv: Sequence[str] | None = None,
    *,
    plugs: Plugs | None = None,
    agrees: Callable[[str], bool] = _agrees,
    ask_key: Callable[[str], str] = getpass.getpass,
    agents: Callable[[], dict[str, Plug]] = registry,
) -> int:
    args = _parser().parse_args(argv)
    plugs = plugs or Plugs(studio_home(os.environ) / "assistant")
    try:
        if args.does == "list":
            _list(plugs, agents() if args.agents else {})
        elif args.does == "add":
            return _add(args, plugs, agrees, ask_key, agents)
        elif args.does == "test":
            _test(args.name, plugs)
        elif args.does == "accept":
            plug = plugs.plug(args.name)
            why = plugs.tried(plug).get(REFUSES, "")
            if not why:
                raise PlugError(f"There is nothing to accept. Next: avk plug test {args.name}")
            print(f"{why}\n{RISK}")
            if not agrees("Let it work all the same?"):
                print("Nothing was changed.")
                return 1
            plugs.accept(plug)
            print(f"{plug.name} may work.")
        elif args.does == "remove":
            plugs.forget(args.name)
            print(f"{args.name} and its key are removed.")
        else:
            now = plugs.jobs()
            given = {k: getattr(args, k) for k in ("write", "explain", "second")}
            check = now.check if args.check is None else tuple(args.check)
            made = replace(now, check=check, **{k: v for k, v in given.items() if v is not None})
            if made != now:
                plugs.give(made)
            print(_shared(made))
    except (PlugError, ModelError) as error:
        print(getattr(error, "told", str(error)), file=sys.stderr)
        return 1
    return 0


def _test(name: str, plugs: Plugs) -> None:
    held = plugs.connection(name)
    if held is None:
        raise PlugError(plugs.missing(name) or f"Add {name} first.")
    asyncio.run(test_connection(model_for(held, Need("test", fetch=True))))
    print(f"{held.plug.name} answered. A few small tasks follow.")
    for task in plugs.tasks(held.plug):
        why = attempt(task["id"], held)
        plugs.note_task(held.plug, task["id"], why)
        print(f"  {task['label']:<52}{why or 'yes'}")
    for job, does in DOES.items():
        print(plugs.unsuited(held.plug, job) or f"You can let it {does}.")


def _shared(jobs: Jobs) -> str:
    second = {
        "none": "nobody; AVK's own checks still run",
        "fresh": "the same AI in a fresh conversation that never sees the code",
        "others": ", ".join(jobs.check),
    }[jobs.second]
    return f"Write: {jobs.write or '-'}\nExplain: {jobs.explain or '-'}\nSecond check: {second}"


if __name__ == "__main__":
    raise SystemExit(main())
