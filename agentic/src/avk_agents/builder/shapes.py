"""What the model is asked for. Every answer is one of these, checked before it is used."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BASES = {
    "TERM": "Term assurance",
    "NONPAR_SAVINGS": "Non-participating savings endowment",
    "PARTICIPATING": "Participating endowment",
}


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Question(Shape):
    question: str
    why: str = Field(description="What in the model changes with the answer")
    usual: str = Field(description="The answer that is used if the person has no preference")


class Result(Shape):
    column: str = Field(description="Output name, such as CASHFLOWS_COVER_IN_FORCE_BE")
    meaning: str = Field(description="Exact definition: amount, lives, timing and basis")
    new: bool = Field(description="False when the starting product already writes it")


class Choice(Shape):
    value: int
    meaning: str


class Column(Shape):
    name: str = Field(description="Capitalised words, such as Waiting Months")
    type: Literal["amount", "number", "whole number", "fraction", "years", "months", "choice"]
    description: str = Field(description="One plain sentence for the person who fills it in")
    values: list[Choice] = Field(description="The values of a choice, or empty")
    minimum: float | None = Field(description="Smallest value, or null for the usual one")
    maximum: float | None = Field(description="Largest value, or null")
    default: float | None = Field(
        description="Used where a policy has none; null when every policy must state it"
    )


class Spec(Shape):
    questions: list[Question] = Field(description="Empty unless an answer changes the model")
    cannot: str = Field(description="Why this cannot be built from a starting product, or empty")
    name: str = Field(description="The product's name in plain words")
    folder: str = Field(description="Small letters, digits and hyphens, such as decreasing-term")
    base: Literal["TERM", "NONPAR_SAVINGS", "PARTICIPATING"]
    text: str = Field(description="The specification in plain English, in Markdown")
    assumptions: list[str] = Field(description="What was decided without asking")
    results: list[Result] = Field(description="New results, and moved results to prove")
    basis: str = Field(description="TOML description of an added reserving basis, or empty")
    columns: list[Column] = Field(description="New columns of the policy file, or empty")


class Call(Shape):
    tool: str
    arguments: str = Field(description="The tool's arguments as one JSON object")


class LookUp(Shape):
    calls: list[Call] = Field(description="What to look up now, or empty when nothing is needed")


class File(Shape):
    path: str
    content: str


class Code(Shape):
    stands: bool = Field(description="True if the code is right as it is; files is then empty")
    note: str = Field(description="One or two sentences: what was written or corrected, and why")
    projection_years: int = Field(description="Longer than the longest remaining policy term")
    files: list[File] = Field(description="Each new or changed file, complete")


class Where(Shape):
    column: str
    value: str


class Input(Shape):
    name: str = Field(description="Short name used in formulas")
    meaning: str
    table: str = Field(description="A table of the example, or policies")
    where: list[Where] = Field(description="The columns and values that pick exactly one row")
    column: str = Field(description="The column that holds the number")


class Step(Shape):
    name: str
    meaning: str
    formula: str = Field(description="Arithmetic on earlier names: + - * / ** min max")


class Figure(Shape):
    name: str = Field(description="The step or input that gives the value")
    column: str = Field(description="The result it must equal")
    policy: str
    step: int


class Hand(Shape):
    inputs: list[Input]
    steps: list[Step]
    figures: list[Figure]


class Second(Shape):
    stands: bool = Field(description="True if the figures are right as they are")
    note: str
    independent: str = Field(description="Complete checks/independent.py, or empty if it stands")
    hand: Hand | None = Field(description="The hand calculation, or null if it stands")
