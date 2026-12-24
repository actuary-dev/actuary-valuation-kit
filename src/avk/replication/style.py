"""The replica workbook's look: one palette and one set of cell formats.

The colours are Valuation Studio's: an ink-teal band heads every sheet, teal marks what is
calculated, saffron what the reader may change, and grey what AVK computed. Formats follow
the role of a cell, never the sheet it is on, so a colour means the same thing throughout.
"""

from typing import Any

from avk.replication.labels import NumberKind

FONT = "Aptos"
MONO = "Consolas"

INK = "#0F1F1E"
INK_TEXT = "#FFFFFF"
INK_MUTED = "#A9C4BF"
TEAL = "#0F6E66"
TEAL_SOFT = "#E1F0ED"
TEAL_TEXT = "#0B5A53"
SAFFRON = "#C97A06"
INPUT_FILL = "#FFF7E3"
INPUT_TEXT = "#1D4FA8"
PAPER = "#F7F5F0"
RULE = "#E3DED3"
RULE_STRONG = "#8B8476"
TEXT = "#1C1B18"
TEXT_2 = "#55514A"
TEXT_3 = "#6A655C"
AVK_FILL = "#F2F1ED"
PASS_FILL = "#E5F3E8"
PASS_TEXT = "#1A7F37"
FAIL_FILL = "#FBEAE7"
FAIL_TEXT = "#C0392B"

# Tab colours by role, in the order the sheets are read.
TAB_GUIDE = INK
TAB_ANSWER = SAFFRON
TAB_INPUT = "#2F62B5"
TAB_CALC = TEAL
TAB_AVK = "#8B8476"

CHART_COLOURS = ("#0F766E", "#D97706", "#6D28D9", "#2563EB")

# A zero shows as a dash and a negative amount in brackets, as in a set of accounts.
NUMBER_FORMATS: dict[NumberKind, str] = {
    "whole": '#,##0_);(#,##0);"–"_)',
    "rate": '0.0000%_);(0.0000%);"–"_)',
    "factor": '0.000000_);(0.000000);"–"_)',
    "money": '#,##0.00_);(#,##0.00);"–"_)',
}


class Styles:
    """The workbook's cell formats, made once each."""

    def __init__(self, book: Any) -> None:
        self.book = book
        self._numbers: dict[tuple[str, str, bool], Any] = {}
        make = self.make
        # The band across the top of every sheet.
        self.title = make(
            bold=True, font_size=16, font_color=INK_TEXT, bg_color=INK, valign="vcenter"
        )
        self.band = make(font_color=INK_MUTED, bg_color=INK, valign="vcenter")
        self.note = make(font_color=TEXT_2, valign="vcenter")
        self.heading = make(
            bold=True, font_size=12, font_color=TEAL_TEXT, bottom=2, bottom_color=TEAL
        )
        # Table headings and labels.
        self.label = make(
            bold=True,
            font_color=INK_TEXT,
            bg_color=TEAL,
            text_wrap=True,
            valign="vcenter",
            border=1,
            border_color=TEAL_TEXT,
        )
        self.label_right = make(
            bold=True,
            font_color=INK_TEXT,
            bg_color=TEAL,
            text_wrap=True,
            align="right",
            valign="vcenter",
            border=1,
            border_color=TEAL_TEXT,
        )
        self.label_centre = make(
            bold=True,
            font_color=INK_TEXT,
            bg_color=TEAL,
            align="center",
            valign="vcenter",
            border=1,
            border_color=TEAL_TEXT,
        )
        self.banner = make(bold=True, bg_color=TEAL_SOFT, font_color=TEAL_TEXT, valign="vcenter")
        self.banner_alt = make(
            bold=True, bg_color="#CFE5E0", font_color=TEAL_TEXT, valign="vcenter"
        )
        self.code = make(font_name=MONO, font_size=8, font_color=TEXT_3)
        self.code_right = make(font_name=MONO, font_size=8, font_color=TEXT_3, align="right")
        self.code_wrap = make(
            font_name=MONO, font_size=8, font_color=TEXT_3, text_wrap=True, valign="top"
        )
        self.doc = make(font_size=8, font_color=TEXT_2, text_wrap=True, valign="top")
        # Text.
        self.text = make(bottom=1, bottom_color=RULE)
        self.muted = make(font_color=TEXT_3, bottom=1, bottom_color=RULE)
        self.plain = make()
        self.centre = make(align="center", font_color=TEXT_2)
        self.wrap = make(text_wrap=True, valign="top")
        self.wrap_ruled = make(text_wrap=True, valign="top", bottom=1, bottom_color=RULE)
        self.strong_ruled = make(bold=True, valign="top", bottom=1, bottom_color=RULE)
        self.step = make(bold=True, font_color=SAFFRON, align="center", valign="top")
        # Inputs: blue on cream.
        self.input = make(font_color=INPUT_TEXT, bg_color=INPUT_FILL)
        self.input_big = make(font_color=INPUT_TEXT, bg_color=INPUT_FILL, num_format="#,##0")
        self.input_sci = make(font_color=INPUT_TEXT, bg_color=INPUT_FILL, num_format="0.0E+00")
        self.input_text = make(font_color=INPUT_TEXT, bg_color=INPUT_FILL, num_format="@")
        self.selector = make(
            bold=True,
            font_size=14,
            font_color=INPUT_TEXT,
            bg_color=INPUT_FILL,
            border=2,
            border_color=SAFFRON,
            align="center",
            valign="vcenter",
            num_format="@",
        )
        self.selector_label = make(bold=True, font_size=12, valign="vcenter")
        # Calculated and linked cells, and AVK's own values.
        self.calc = make()
        self.link = make(font_color=TEAL)
        self.link_big = make(font_color=TEAL, num_format="#,##0")
        self.avk = make(font_color=TEXT_3, bg_color=AVK_FILL)
        self.month = make(bold=True, bg_color=PAPER, font_color=TEXT_2)
        self.month_rule = make(
            bold=True, bg_color=PAPER, font_color=TEXT_2, top=1, top_color=RULE_STRONG
        )
        self.date = make(bg_color=PAPER, font_color=TEXT_3, num_format="mmm yyyy", align="left")
        self.date_rule = make(
            bg_color=PAPER,
            font_color=TEXT_3,
            num_format="mmm yyyy",
            align="left",
            top=1,
            top_color=RULE_STRONG,
        )
        # Checks.
        self.error = make(num_format='0.00E+00;-0.00E+00;"–"', align="right")
        self.scale = make(num_format='0.00E+00;-0.00E+00;"–"', font_color=TEXT_3, align="right")
        self.status = make(bold=True, align="center")
        self.verdict = make(bold=True, font_size=14, align="center", valign="vcenter", border=1)
        self.hyperlink = make(font_color=TEAL, underline=1)
        self.hyperlink_top = make(font_color=TEAL, underline=1, valign="top")
        self.back = make(font_color=TEAL, underline=1, bold=True, valign="vcenter")
        self.nav = make(font_color=TEAL, underline=1, bold=True, bottom=1, bottom_color=RULE)
        self.pass_ = make(bg_color=PASS_FILL, font_color=PASS_TEXT, bold=True)
        self.fail = make(bg_color=FAIL_FILL, font_color=FAIL_TEXT, bold=True)

    def make(self, **options: Any) -> Any:
        return self.book.add_format(
            {"font_name": FONT, "font_size": 10, "font_color": TEXT, **options}
        )

    def number(self, kind: NumberKind, role: str = "calc", *, rule: bool = False) -> Any:
        """The format of a number: `calc` for a formula of this sheet, `link` for one read
        from another, `avk` for AVK's own value. `rule` draws the line above a new year."""
        key = (kind, role, rule)
        if key not in self._numbers:
            options: dict[str, Any] = {"num_format": NUMBER_FORMATS[kind], "align": "right"}
            if role == "link":
                options["font_color"] = TEAL
            elif role == "avk":
                options |= {"font_color": TEXT_3, "bg_color": AVK_FILL}
            elif role == "result":
                options |= {"bold": True, "bottom": 1, "bottom_color": RULE}
            elif role == "result_avk":
                options |= {"font_color": TEXT_3, "bottom": 1, "bottom_color": RULE}
            if rule:
                options |= {"top": 1, "top_color": RULE}
            self._numbers[key] = self.make(**options)
        return self._numbers[key]
