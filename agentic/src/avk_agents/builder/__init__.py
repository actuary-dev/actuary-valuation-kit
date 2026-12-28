"""The builder: a description in words becomes a product package that a person may enable.

`shapes` says what an answer of an AI holds, `prompts` what it is told, `hand` works out the hand
calculation, `loop` goes from the brief to the report, `label` says what was checked, `builds` keeps
the builds of a workspace and `api` serves them. The code a model writes is only ever run by
`avk.extend.checks`, in a separate limited process.
"""
