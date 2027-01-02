# Build or change a product

A product is a small Python package outside AVK. AVK finds it through the `avk.products` entry point,
so its own files are never edited.

**With the AVK tools connected**, call `build_product` with the user's words and answer its questions
with `continue_build`. AVK writes the package, checks it and sends faults back. When it asks for a
second calculation, let a new conversation answer that has not seen the formulas. Then show the user
`describe_product` (part `report`) and `compare_product`. Only the user puts the product in use.
Do not run `avk extend enable` for them. Ask before calling `run_product`. If the user supplies
a run file, tell them the file chooses which products run.

For both tools, show each `table_markdown` unchanged with its `table_path`. Keep the scope notes.
If the table is too long to show, give the file path so the user can open it.
Do not retype or round figures, add scenarios together or fill gaps with zeros. Run results
cover one reporting step per product. Comparisons cover the invented example across all steps.
If the tool reports an error, give the user the reason and the next step.

**With a terminal only:**

1. **Write the calculation down first**: when each payment happens, to whom, on which decrement, and one
   policy worked by hand. Ask the user about anything the wording leaves open.
2. **Start from the closest product.** In the AVK source, `docs/tutorials/term.md` with
   `docs/tutorials/package` is a complete example; `docs/developer/adding-a-product.md` lists the files a
   new family needs.
3. **Compose, do not copy.** Reuse the components for lives, premiums, expenses and reserves. Each column
   has one owner; replace a formula with `@override`. Formula modules import only `avk.model.lang` and
   other formula modules, and never read files.
4. **Give it its own product code** and declare honestly what it supports.
5. **Check it:**

```sh
avk compile MY_TERM
avk check my-product/valuation.json
avk check-product my-product/valuation.json --figures my-product/by-hand.csv
avk compare-models TERM MY_TERM
```

`check-product` looks for undefined values and for results that depend on batch or policy order, and
compares the figures you worked out by hand. `compare-models` lists every formula that differs from the
starting product: show it to the user.

Done means: the hand-worked policy agrees, the checks pass, and the user has seen the changed
formulas. State what was assumed and what was not tested.
