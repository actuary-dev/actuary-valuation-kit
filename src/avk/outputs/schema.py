"""Ordered output labels; writers consume this contract without calculations.

An entry is `(output name, source, basis)`. `entries` are value columns: summed in the
aggregate file and present in every per-policy-month row. `keys` lead each per-policy-month
row and are never summed; their source is a column or one of the markers `POLICY` (the
policy number), `STEP` (the projection step, which also leads the aggregate file) and
`CALENDAR` (the calendar month of each step, 1 to 12, from the valuation date).

`seriatim` entries are `(output name, source, basis, step)`: the seriatim file holds one row
per policy, the policy number (the `POLICY` key's name) then each source column's value at its
projection step.

A run with supplied scenarios (not the single deterministic path) leads every file with a
`SCENARIO` column naming each row's scenario.

The schema puts every value column's name in capitals (`avk.outputs.names`), so a product may
declare it in any spelling.
"""

from dataclasses import dataclass

from avk.outputs.names import column_name

POLICY = "<policy number>"
STEP = "<projection step>"
CALENDAR = "<calendar month>"
SCENARIO = "Scenario"

type Entry = tuple[str, str, str | None]
type SliceEntry = tuple[str, str, str | None, int]


def _file_order(name: str) -> tuple[int, str]:
    """The place of a column among those of its section.

    Capitals and the underscore sort differently from small letters, so the order is that of
    the name in small letters with its `BE` or `MC` ending in capitals, and the `IFRS17` and
    `MCEV` columns first."""
    stem, _, layer = name.rpartition("_")
    small = f"{stem.lower()}_{layer}" if layer in ("BE", "MC") else name.lower()
    return (0 if name.startswith(("IFRS17_", "MCEV_")) else 1, small)


@dataclass(frozen=True)
class OutputSchema:
    entries: tuple[Entry, ...] = ()
    keys: tuple[Entry, ...] = ()
    # Keys formatted as integers in output files.
    integer_keys: frozenset[str] = frozenset()
    seriatim: tuple[SliceEntry, ...] = ()
    integer_slices: frozenset[str] = frozenset()
    # (value, condition) slice names. A nonzero condition makes the value inapplicable.
    blank_slices: tuple[tuple[str, str], ...] = ()
    # Aggregate and policy-month amounts that exist only at the valuation date.
    opening_only: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        def named[Item: tuple[object, ...]](items: tuple[Item, ...]) -> tuple[Item, ...]:
            return tuple((column_name(str(item[0])), *item[1:]) for item in items)  # type: ignore[misc]

        for part in ("entries", "keys", "seriatim"):
            object.__setattr__(self, part, named(getattr(self, part)))
        for part in ("integer_keys", "integer_slices", "opening_only"):
            object.__setattr__(self, part, frozenset(map(column_name, getattr(self, part))))
        pairs = tuple((column_name(a), column_name(b)) for a, b in self.blank_slices)
        object.__setattr__(self, "blank_slices", pairs)
        # Projection values share section/alphabetical order across product families.
        # Keys and seriatim slices retain their explicit schema order.
        if any(name.startswith("CASHFLOWS_") for name, _, _ in self.entries):

            def section(entry: Entry) -> tuple[int, tuple[int, str]]:
                name = entry[0]
                if name.startswith("DECREMENTS_"):
                    return (0 if name.endswith("_RESERVING") else 2, _file_order(name))
                if name.startswith("CASHFLOWS_"):
                    return (1 if name.endswith("_RESERVING") else 3, _file_order(name))
                return (4, _file_order(name))

            object.__setattr__(self, "entries", tuple(sorted(self.entries, key=section)))
        names = [entry[0] for entry in (*self.keys, *self.entries)]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate output name")
        if not self.integer_keys <= {name for name, _, _ in self.keys}:
            raise ValueError("integer_keys must name keys")
        sliced = [entry[0] for entry in self.seriatim]
        if len(set(sliced)) != len(sliced) or self.policy in sliced:
            raise ValueError("Duplicate seriatim output name")
        if not self.integer_slices <= set(sliced):
            raise ValueError("integer_slices must name seriatim outputs")
        if any(
            value not in sliced or condition not in sliced for value, condition in self.blank_slices
        ):
            raise ValueError("blank_slices must refer to seriatim outputs")
        if any(step < 0 for _, _, _, step in self.seriatim):
            raise ValueError("A seriatim step is a projection step, never negative")

    def insert_after(self, name: str, entries: tuple[Entry, ...]) -> "OutputSchema":
        name = column_name(name)
        names = [entry[0] for entry in self.entries]
        if name not in names:
            raise ValueError(f"Unknown output column: {name}")
        i = names.index(name) + 1
        return OutputSchema(
            self.entries[:i] + tuple(entries) + self.entries[i:],
            self.keys,
            self.integer_keys,
            self.seriatim,
            self.integer_slices,
            self.blank_slices,
            self.opening_only,
        )

    def _key(self, marker: str, what: str) -> str:
        for name, source, _ in self.keys:
            if source == marker:
                return name
        raise ValueError(f"The output schema names no {what} key")

    @property
    def step(self) -> str:
        """The output name of the projection step."""
        return self._key(STEP, "projection step")

    @property
    def policy(self) -> str | None:
        """The output name of the policy number, if the schema has one."""
        try:
            return self._key(POLICY, "policy number")
        except ValueError:
            return None
