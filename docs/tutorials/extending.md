# Nine products made as packages

Each example is a finished package in [extending/extensions](extending/extensions): the formulas,
an invented book, a hand calculation and a second calculation in plain Python. Start in the
project root after the [Linux](../LINUX.md) or [Windows](../WINDOWS.md) installation.

Find the description closest to yours. Its link opens the calculation by hand.

| What you want | Example | Starts from |
|---|---|---|
| Give the premiums back to whoever outlives the term | [Term with return of premium](extending/extensions/term-return-of-premium/checks/hand.md) | Term assurance |
| Cover a loan: the sum assured falls every year | [Decreasing term](extending/extensions/decreasing-term/checks/hand.md) | Term assurance |
| Pay the family an income after a death, in place of a lump sum | [Family income plan](extending/extensions/family-income/checks/hand.md) | Term assurance |
| Pay the sum assured early when a critical illness is diagnosed | [Term with critical illness cover](extending/extensions/critical-illness-term/checks/hand.md) | Term assurance |
| Stop the premiums early, and pay a value on surrender | [Limited-pay term](extending/extensions/limited-pay-term/checks/hand.md) | Term assurance |
| Add a guaranteed amount for every year of premiums | [Endowment with guaranteed additions](extending/extensions/endowment-additions/checks/hand.md) | Savings endowment |
| Cover to age 100, with additions of 2 % a year | [Whole life](extending/extensions/whole-life/checks/hand.md) | Savings endowment |
| Pay twice the sum assured at the end, with bonuses | [With-profits double endowment](extending/extensions/double-endowment/checks/hand.md) | Participating endowment |
| Add a bonus to the fund at maturity | [Unit-linked plan with maturity bonus](extending/extensions/unit-linked-bonus/checks/hand.md) | Unit-linked product |

## Check one of them

```sh
uv run avk extend test decreasing-term --workspace docs/tutorials/extending
```

It builds the product, runs the example and compares it with both sets of figures. The first run
compiles the formulas and takes longer than the next ones.

## Make the first one yourself

1. Start a package in a new folder:

   ```sh
   uv run avk extend new decreasing-term --from TERM --label "Decreasing term" --workspace work
   ```

2. Open `work/extensions/decreasing-term/src/avk_ext_decreasing_term/formulas.py`. Replace the
   death benefit and every other formula that used the level sum assured. The finished
   [formulas](extending/extensions/decreasing-term/src/avk_ext_decreasing_term/formulas.py) show
   which ones: claims, claim expenses, coverage units and reinsurance.
3. Check it:

   ```sh
   uv run avk extend check decreasing-term --workspace work
   ```

4. Copy `example/` and `checks/` from the finished package, then test it:

   ```sh
   uv run avk extend test decreasing-term --workspace work
   ```

Leave one of the replacements out and run `test` again: the second calculation differs, and the
report names the result, the policy and the month. That is what the second calculation is for.

## The added reserving basis

The net premium reserve of the term with return of premium comes from a description of a few lines,
[net-premium.toml](extending/net-premium.toml). Its formulas were written by `avk extend new`:

```sh
uv run avk extend new my-term --from TERM --basis docs/tutorials/extending/net-premium.toml --workspace work
```

The [hand calculation](extending/extensions/term-return-of-premium/checks/hand.md) works out the
net premium and the reserve for one policy.

## What the examples leave out

- **Critical illness**: the claim pays the whole sum assured and ends the policy. Paying a part and
  continuing with the rest needs a second group of lives, which the term formulas do not have. The
  death rates are not lowered for deaths after a diagnosis, so claims are on the high side.
  Reinsurance covers deaths only. A `morbidity` shock is refused unless the run also holds a rider;
  to test higher rates, change `morbidity.csv`.
- **Family income plan**: a death counts the whole value of the income at once, because a reserve is
  held for policies in force only. Families that already receive an income at the valuation date are
  not in the policy file, so reserve for them separately.
- **Limited-pay term**: the reserve is not raised to the surrender value.
- **Unit-linked bonus**: the second calculation covers policies past their lock-in with every
  premium paid. Add a case of your own before you use it for policies that still pay.

Next: [add your own product](../extending.md).
