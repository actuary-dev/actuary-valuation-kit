"""Policy and personal-data detection and scrubbing (plan §3 P8 and §15 R9)."""

from __future__ import annotations

import re
from collections.abc import Mapping

REDACTED = "[REDACTED]"
DENIED_FIELDS = frozenset(
    {
        "policy",
        "policynumber",
        "policynumbers",
        "policyid",
        "policyids",
        "policyno",
        "policynum",
        "policynbr",
        "policynumberraw",
        "rawpolicynumber",
        "firstname",
        "middlename",
        "lastname",
        "surname",
        "fullname",
        "name",
        "policyholder",
        "policyholdername",
        "insuredname",
        "beneficiaryname",
        "dob",
        "dateofbirth",
        "birthdate",
        "ssn",
        "socialsecuritynumber",
        "nationalid",
        "taxid",
        "address",
        "streetaddress",
        "postaladdress",
        "postcode",
        "zipcode",
        "email",
        "emailaddress",
        "phone",
        "phonenumber",
        "mobile",
        "mobilenumber",
        "bankaccount",
        "accountnumber",
        "creditcardnumber",
        "passport",
        "passportnumber",
        "gender",
        "sex",
        "smokingstatus",
        "smokerstatus",
        "smoker",
        "password",
        "apikey",
        "authorization",
        "approvaltoken",
        "accesstoken",
        "refreshtoken",
        "secret",
        "cookie",
        "setcookie",
        "exceptionstacktrace",
    }
)
_WORD = re.compile(r"[^a-z0-9]")
_DEMO_POLICY = re.compile(
    r"(?<![\w])(?:"
    r"(?:DEMO|DEF|ANN)[-_]?\d+|"
    r"[A-Z]{2,6}[-_]?\d{5,}"
    r")(?![\w])"
)
_PSEUDONYM = re.compile(r"pn_[0-9a-f]{10}\b")
_POLICY_FIELD = r"polic(?:y|ies)[ _.-]*(?:numbers?|ids?|no\.?|num|nbr)"
_POLICY_LABEL = re.compile(
    rf"(?i)(\b{_POLICY_FIELD}\s*(?:[:=]\s*|\s+)[#'\x22]?)"
    r"((?!pn_[0-9a-f]{10}\b)(?=[\w/-]*\d)[\w/-]+)"
)
# The top-level domain starts with a letter, so a tool id such as `get_x@1.0.0` is no address.
_EMAIL = re.compile(r"\b[\w.+%-]+@(?:[\w-]+\.)+[A-Za-z][\w-]*\b")
_PHONE = re.compile(r"(?<!\w)(?:\+\d{1,3}[-. ]?)?(?:\(\d{3}\)|\d{3})[-. ]\d{3}[-. ]\d{4}\b")
_FIELDS_PATTERN = "|".join(
    r"[ \t_.-]*".join(field) for field in sorted(DENIED_FIELDS, key=lambda key: (-len(key), key))
)
_PAIR = re.compile(
    rf"""(?ix)
    ( (?<![\w]) ['"]? (?:{_FIELDS_PATTERN}) ['"]? \s* [:=] \s* )
    ( "[^"\r\n]*" | '[^'\r\n]*' | [^,;|\r\n}}\]]+ )
    """
)
_BOUNDARY = re.compile(r"[\s_.:/-]+")
_SQL_IDENTIFIER = re.compile(r"""'[^']*(?:''[^']*)*'|"[^"]*(?:""[^"]*)*"|\b\w+\b""")
_COUNT_POLICY = re.compile(
    r'(?i)\bcount\s*\(\s*distinct\s+(?:\w+\.)?"?policy[ _]?(?:number|id)"?\s*\)'
)


def denied_field(field: str) -> bool:
    """Recognise spelling and dotted-path variants of the denylist (plan §15 R9)."""
    if _WORD.sub("", field.lower()) in DENIED_FIELDS:
        return True
    for part in re.split(r"[.:/]", field):
        if _WORD.sub("", part.lower()) in DENIED_FIELDS:
            return True
    words = _BOUNDARY.split(field.lower().strip("'\" "))
    return len(words) > 1 and _WORD.sub("", "".join(words[-2:])) in DENIED_FIELDS


def _find_policy_numbers(text: str) -> set[str]:
    return {m[2] for m in _POLICY_LABEL.finditer(text)} | set(_DEMO_POLICY.findall(text))


def contains_private_text(text: str, *, allow_pseudonyms: bool = False) -> bool:
    """Recognise policy identifiers and free-text personal fields without returning values."""
    return (
        bool(_find_policy_numbers(text))
        or (not allow_pseudonyms and _PSEUDONYM.search(text) is not None)
        or _EMAIL.search(text) is not None
        or _PHONE.search(text) is not None
        or _PAIR.search(text) is not None
    )


def contains_private_sql(sql: str) -> bool:
    """Catch private source fields in an exhibited query, except counting distinct policies."""
    visible = _COUNT_POLICY.sub("", sql)
    return any(
        not token.startswith("'") and denied_field(token.strip('"'))
        for token in _SQL_IDENTIFIER.findall(visible)
    )


def scrub_text(text: str) -> str:
    """Remove personal values from an unstructured string (plan §15 R9)."""
    text = _POLICY_LABEL.sub(lambda match: f"{match[1]}{REDACTED}", text)
    text = _DEMO_POLICY.sub(REDACTED, text)
    text = _EMAIL.sub(REDACTED, text)
    text = _PHONE.sub(REDACTED, text)
    return _PAIR.sub(lambda m: f"{m[1]}{REDACTED}", text)


def redact(value: object) -> object:
    """Scrub nested tool, event or telemetry data before it crosses a boundary."""
    if isinstance(value, Mapping):
        return {
            scrub_text(str(key)): redact(item)
            for key, item in value.items()
            if not denied_field(str(key))
        }
    if isinstance(value, tuple):
        return tuple(redact(item) for item in value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    return scrub_text(value) if isinstance(value, str) else value


def contains_private_data(value: object) -> bool:
    """Detect denied fields at any nesting level and personal values in free text."""
    if isinstance(value, Mapping):
        return any(
            denied_field(str(key)) or contains_private_text(str(key)) or contains_private_data(item)
            for key, item in value.items()
        )
    if isinstance(value, (tuple, list)):
        return any(contains_private_data(item) for item in value)
    return isinstance(value, str) and contains_private_text(value)
