"""The stable rule codes findings carry, with what each one means.

A code names the rule, never the message: front ends may group, count and translate by it.
Add a code here (and to `docs/diagnostics.md`) before using it; do not rename or reuse one.
"""

from collections.abc import Mapping
from types import MappingProxyType

RULES: Mapping[str, str] = MappingProxyType(
    {
        "policy.empty": "The policy table has no rows",
        "policy.missing_column": "A required column is absent",
        "policy.repeated_column": "Two columns have the same name once spaces are trimmed",
        "policy.missing_id": "A row has no policy number",
        "policy.duplicate_id": "A policy number appears on more than one row",
        "policy.matured": "The policy ended before the valuation date",
        "policy.product_mismatch": "The row's product label is not the product being valued",
        "product.not_requested": "The row's product is not in Products_to_run",
        "value.missing": "A required value is blank",
        "value.not_numeric": "The value cannot be read as a finite number",
        "value.ambiguous_grouping": "Commas in the number are not thousands groups",
        "value.not_whole": "A whole number is required",
        "value.too_many_decimals": "The amount has more decimal places than accepted",
        "value.out_of_range": "The number lies outside its accepted range",
        "value.not_accepted": "The code or label is not in the accepted list",
        "value.unparseable_date": "The date cannot be read",
        "value.ambiguous_date": "The day and month of the dates could be read either way round",
        "value.defaulted": "A blank was read as the documented default",
        "value.rounded": "The engine uses a rounded form of the value",
        "value.zero": "A zero amount was accepted; confirm that it is intended",
        "fields.payment_term": "The premium payment term disagrees with the policy term",
        "fields.single_premium": "Frequency and payment term disagree on a single premium",
        "fields.paid_up": "Paid-up amounts disagree with the policy status",
        "fields.age": "The entry age disagrees with the birth and start dates",
        "fields.dates": "The row's dates are out of order",
        "fields.state": "The policy status disagrees with its dates or amounts",
        "fields.premiums_paid": "Premiums paid disagree with the premium schedule",
        "fields.eligibility": "The policy lies outside its variant's or regime's limits",
        "fields.ignored": "A supplied value is not used for this policy",
        "book.mixed_value": "The book holds several values where a run needs one",
        "companion.missing_row": "A policy has no row in a companion table",
        "companion.orphan": "A companion row names a policy that is not in the book",
        "companion.duplicate": "A companion table repeats a key",
        "companion.mismatch": "A companion row disagrees with its policy",
        "companion.invalid": "A companion table value is missing or not accepted",
        "basis.unknown_key": "The policy's key has no row in an assumption table",
        "basis.age_outside_table": "The policy's age lies outside an assumption table",
        "basis.below_band": "The amount lies below the first band of an assumption table",
        "basis.invalid_table": "An assumption or product table breaks one of its own rules",
        "basis.invalid_parameter": "A product parameter is missing or not accepted",
        "basis.unread_parameter": "A product parameter that the product does not use is set",
        "decrement.above_one": "A final decrement probability exceeds 1",
        "decrement.below_zero": "A final decrement probability is below 0",
        "horizon.truncated": "The projection stops before some policies end (research only)",
        "horizon.short": "The projection must reach the end of every policy and does not",
        "capability.unsupported": "The product does not support what the run file asks for",
        "provisions.settings": "A technical-provisions setting is missing or not accepted",
        "provisions.group": "A policy has no technical-provisions group",
        "config.invalid": "The run file is missing, unreadable or invalid",
        "input.invalid": "An input table is missing, unreadable or invalid",
        "formula.invalid": "A formula cannot be used",
        "kernel.failed": "The compiled formulas could not be built or run",
        "output.failed": "An output could not be written",
        "error": "Another failure",
        "note": "Information recorded with the run",
        "unclassified": "A rule that declares no code (for example in an extension)",
    }
)
