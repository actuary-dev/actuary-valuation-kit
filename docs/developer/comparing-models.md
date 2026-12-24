# Compare a model with its template

If your company extends a built-in product, a reviewer needs to see what the extension changed. The
comparison lists it from the compiled formulas, so a change of layout, comments or documentation is not
in the list.

```sh
avk compare-models TERM MY_TERM
avk compare-models TERM MY_TERM --json --out comparison.json
```

Both names are product codes. A company product is known by its code once its package is installed with an
[`avk.products` entry point](adding-a-product.md). The command ends with exit code 0 when the models were
compared, whatever the differences.

## An example

[`examples/model-comparison/loyalty_term.py`](../../examples/model-comparison/loyalty_term.py) is an
invented extension of Term. It adds one formula and one product parameter, and replaces one formula:

```python title="loyalty_term.py"
class LoyaltyTerm(Term):
    loyalty_share = param("Loyalty Share")

    def loyalty_credit(self, t):
        """A share of the premiums collected, credited to the policyholder."""
        return self.premiums(t) * self.loyalty_share

    @override
    def commissions(self, t):
        """Commission on the premiums collected, and the loyalty credit."""
        return self.premiums(t) * self.commission_rate(t) + self.loyalty_credit(t)
```

From Python you can pass a product factory, so the package need not be installed. Run this in the folder
of the example:

```python
from avk.modeldiff import compare_models
from loyalty_term import LoyaltyTermFactory

print(compare_models("TERM", LoyaltyTermFactory()).report())
```

Part of the report:

```text
Added: loyalty_credit [reserving, be]
  extension (LoyaltyTerm)
    A share of the premiums collected, credited to the policyholder.
    = premiums * param("Loyalty Share")

Replaced: commissions [reserving, be]
  template (TermCashflows)
    Commission on the premiums collected.
    = premiums * commission_rate
  extension (LoyaltyTerm)
    Commission on the premiums collected, and the loyalty credit.
    = premiums * commission_rate + loyalty_credit

Product parameters
  added: Loyalty Share

The same formula, but it reads something that changed
  acquisition_cost [reserving, be] reads commissions
```

## What is compared

- **Formulas**, for each basis: added, replaced and removed.
- **Affected formulas**: the same formula, but it reads something that changed, directly or through others.
- **Components**: the classes the product is composed of.
- **Inputs**: assumption tables with their axes and rules, product and run parameters, scenario variables,
  policy schedules, policy tables and the policy fields that formulas read.
- **Outputs, run modes and shocks**, with the totals and the sign of each book ratio. A product that declares no run modes is shown as `not declared`.

The report starts with both models: the class, the package with its version, and a digest. The digest
covers the formulas, inputs and outputs. If it is the same later, these are the same too.

## What it does not do

- It does not judge whether a change is right, and it does not say how much a result moves. Run both models
  on the same book for that.
- It does not compare Python code outside the formulas: the rules that check policies, and the preparation of
  policy fields. Read those yourself.
- It can list a formula as replaced although its value stays the same. This happens when a formula reads one
  basis by name and the column it reads had the same definition on every basis in one of the two models.
- It does not sign code, approve a model or roll one back.
