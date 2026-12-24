"""Accept one SELECT and nothing else.

This is a second line of defence. The first is an account that may only read.
"""

import re

from avk.runtime.errors import InputError

_CHANGES = (
    "INSERT UPDATE DELETE MERGE INTO DROP ALTER CREATE TRUNCATE GRANT REVOKE EXEC EXECUTE CALL "
    "ATTACH DETACH PRAGMA VACUUM LOCK COPY LOAD OUTFILE DUMPFILE COMMIT ROLLBACK"
).split()
_QUOTES = {"'": "'", '"': '"', "`": "`", "[": "]"}


def _outside_quotes(statement: str) -> str:
    """The statement with every quoted text and name replaced by a blank."""
    kept, at = [], 0
    while at < len(statement):
        character = statement[at]
        closing = _QUOTES.get(character)
        if closing is None:
            kept.append(character)
            at += 1
            continue
        end = statement.find(closing, at + 1)
        while end != -1 and statement[end + 1 : end + 2] == closing:  # a doubled quote is text
            end = statement.find(closing, end + 2)
        if end == -1:
            raise ValueError("has a quote that is not closed")
        kept.append(" ")
        at = end + 1
    return "".join(kept)


def one_select(statement: str, table: str) -> str:
    """The statement without its last semicolon, or an error that says why it is refused."""
    try:
        # Databases disagree on what a backslash in a quote does, so none is accepted.
        if "\\" in statement:
            raise ValueError("holds a backslash")
        # PostgreSQL quotes with $$ or $name$. A quote inside such a text would hide what follows.
        if re.search(r"\$\w*\$", statement):
            raise ValueError("holds a text in dollar signs; use ordinary quotes")
        plain = _outside_quotes(statement).strip()
        if "--" in plain or "/*" in plain or "#" in plain:
            raise ValueError("holds a comment; remove it")
        plain = plain.removesuffix(";").rstrip()
        if ";" in plain or not re.match(r"(SELECT|WITH)\b", plain, re.IGNORECASE):
            raise ValueError("is not one SELECT")
        words = set(re.findall(r"[A-Z_]+", plain.upper()))
        found = [word for word in _CHANGES if word in words]
        if found:
            raise ValueError(
                f"holds {', '.join(found)}, so it is not one SELECT. If that is the name of a "
                "column, put it in quotes"
            )
    except ValueError as error:
        raise InputError(f"Table {table}: the statement {error}. Nothing was read.") from None
    return statement.strip().removesuffix(";").rstrip()
