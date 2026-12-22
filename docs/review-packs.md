# Review packs

A review pack lets a colleague review a finished run without your computer, your folders or a
licence for anything. It says what was valued, from which inputs, whether the totals tie, what each
result means, what changed against another run and what is still undecided.

## Write one

Name the output folder of a finished run. `--reference` reads it against an earlier run.

```sh
avk pack write book/output/valuation --out packs/december --zip \
  --reference book/output/november \
  --import imported/import.json \
  --title "Term book, December 2025" --prepared-by "A. Actuary"
```

| Option | Use it to |
| --- | --- |
| `--reference RUN` | Show differences, changed inputs and the movement by policy |
| `--import FILE` | Add the reconciliation from the source system's file ([policy import](inputs/importing-policies.md)) |
| `--include-basis` | Add the assumption tables the run read |
| `--zip` | Also write one zip file to send |

The command prints the **pack digest**. Send it separately from the pack, for example by phone or
in the meeting invitation.

In [Valuation Studio](studio.md), open **Review pack**, choose the run and create the pack. Studio adds
the import record by itself when the run valued an imported book.

In a pair, A is the reference and B is the run you named. Every change is B less A.

## Read one in ten minutes

Open `report.html`. It needs no internet connection and prints cleanly. Read it in this order:

1. **What needs attention.** Blockers first, then points to review, each with what to do.
2. **Control totals.** Every line should say "ties".
3. **Results.** Each figure has its units, sign, projection step and definition.
4. **Differences**, for a pair: the change, then policies that left, entered and stayed.
5. **Decisions still open.** Who has to decide what.

`results.csv` adds every other book-level measure and says how each may be combined.

## What the control totals compare

| Control | Compares |
| --- | --- |
| Policies read | Rows of the policy file with the policies the run counted |
| Policies written | Policies counted with rows of the policy-level table |
| A measure by name | The sum over policies with the book value at the same step |
| Import | Source rows and amounts with what was left out, rejected and written |
| Policy file valued | The fingerprint of the imported file with the file the run read |

Counts must be equal. Projected values may differ by 1e-6 of their size plus 1e-5, and sums of
imported amounts by 1e-9 of their size plus 1e-5. A control that cannot be checked any more, for
example because the policy file was moved, says "not available". It never counts as a tie.

## The movement between two runs

For every policy-level measure that can be added:

    B = A - policies that left + policies that entered + change on policies in both

This splits a change by policy. It does not split it by cause. New assumptions, ageing and a new
version of the formulas all sit in the last term, and the findings list which of them differ.

## Check that nothing changed

```sh
avk pack verify packs/december.zip --digest <the digest you received>
```

Without AVK, and with Python 3.9 or later: `python verify_pack.py` inside the pack. Both report
every changed, missing and added file.

The digest proves that the files are the ones the sender sealed, if you received the digest
another way. It does not prove who sealed them or that the results are right. Someone who can
change the pack can also change the checker inside it, so use your own copy if you do not trust the
sender.

## Rebuild the run

```sh
avk pack replay packs/december.zip --inputs received-inputs --out rebuilt
```

Put the original input files in one folder. Names do not matter: files are found by SHA-256.
`run/inputs.json` lists what is needed, and a missing file is named before anything runs. The
command values the book again and compares every book-level table. It says "identical", or gives
the largest difference and where it is.

A run that reads a database, or whose input files name other files, cannot be rebuilt this way. The
pack says so.

## The next month

A reviewer who read last month's pack only needs what is new:

```sh
avk pack compare packs/november.zip packs/december.zip
```

| Group | Meaning |
| --- | --- |
| New | A point the earlier pack did not have |
| Other figures than before | The same check in the same place, with other numbers |
| Control | A control total that does not tie or could not be checked |
| As before | The same point, word for word. It is still open |
| Resolved | A point of the earlier pack that is gone |

The first three are the exceptions. The command also lists every input that changed, says whether
the policy import used the same column matching, and shows the headline figures that moved most.
Both packs are verified first. This compares two packs with each other. It does not say that the
earlier one was accepted.

To use a saved column matching for the new extract, see
[policy import](inputs/importing-policies.md#reuse-the-mapping-next-month).

## Ask for a correction

A pack never changes. A reviewer asks in a log beside the packs, and the preparer answers with a new
pack:

```sh
avk pack request packs/december.zip --log packs/review-log.json --by "B. Lee" \
  --decision D02 --text "Use the filed lapse table."
avk pack answer C01 --log packs/review-log.json --by "A. Actuary" \
  --text "Valued again on the filed table." --corrected packs/december-2.zip
avk pack log packs/review-log.json
```

`log` lists the requests that still wait first. Each request keeps the fingerprint of the pack it is
about, so the earlier pack can still be found, verified and rebuilt. Names are shown as stated. An
answer is a reply, not an acceptance: the decision stays open.

In Studio, **Review pack** shows requests that wait at the top, and each pack shows what is new since
the latest earlier pack of the same products.

## What is never in a pack

- Policy rows and policy numbers. `scope.json` lists the policy-level tables with their size and
  SHA-256, so a reviewer can ask for them and check what arrives.
- Local folders, passwords and connection settings. If a title or an input table would show a
  policy number or a local path, no pack is written and the message names the file.

With `--include-basis` the pack holds your assumption tables. Treat it as confidentially as the
tables themselves.

## Open means open

A pack records no approval. Every decision in it is open and carries no name, including whether the
scope is right, whether the results are accepted and whether they may be used. "Prepared by" is
shown as stated. Record sign-offs in your own governance process. An assumption approval that a
job recorded when it was submitted is quoted in `scope.json` as a fact about that job. It closes
nothing here.
