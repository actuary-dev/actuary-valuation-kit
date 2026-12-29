"""Git-pinned Markdown passages and their DuckDB store (plan §6.3 and A10)."""

from __future__ import annotations

import html
import re
import subprocess
from bisect import bisect_right
from collections.abc import Iterator, Sequence
from pathlib import Path
from threading import RLock
from unicodedata import category

import duckdb

from avk_agents.config import Settings
from avk_agents.schemas.docs import Passage, Regime, Scope
from avk_agents.schemas.provenance import canonical_json, sha256_hex

_PRODUCT_GUIDES = {
    "savings": "NONPAR_SAVINGS",
    "immediate-annuity": "IMMEDIATE_ANNUITY",
    "unit-linked-compliance": "UNIT_LINKED",
    "unit-linked-stochastic": "UNIT_LINKED",
}
_PRODUCT_CODES = (
    "TERM",
    "UNIT_LINKED",
    "PARTICIPATING",
    "UNIVERSAL_LIFE",
    "NONPAR_SAVINGS",
    "IMMEDIATE_ANNUITY",
    "DEFERRED_ANNUITY",
    "CREDIT_LIFE",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
    "US_TERM",
    "US_WHOLE_LIFE",
    "US_UNIVERSAL_LIFE",
    "US_FIXED_ANNUITY",
    "US_INCOME_ANNUITY",
)
_DESIGN_ROOTS = ("docs/superpowers/specs/", "docs/superpowers/plans/", "plans/")
_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)")
_TOKENS = re.compile(r"\w+|[^\w\s]")
_FIELDS = "passage_id, doc_id, path, anchor, commit_sha, heading, text, doc_type, regime, product"
_LOCK = RLock()  # DuckDB connections within a process must use one access mode at a time.


class DocsIndexError(RuntimeError):
    """The configured documentation snapshot is unavailable (plan §6.3)."""


def _git(repo: Path, *args: str) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=30,
        ).stdout.decode("utf-8")
    except (OSError, subprocess.SubprocessError, UnicodeError, ValueError) as exc:
        raise DocsIndexError(
            "Could not read the requested documentation snapshot from Git."
        ) from exc


def resolve_commit(repo: Path, commit: str | None = None) -> str:
    """Resolve a Git revision to its full commit ID (plan §6.3)."""
    ref = "HEAD" if commit is None else commit
    return _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()


def _slug(heading: str) -> str:
    plain = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    plain = html.unescape(re.sub(r"<[^>]*>", "", plain)).lower()
    return "".join(
        "-" if char == " " else char
        for char in plain
        if char in " -_" or category(char)[0] in "LMN"
    )


def _labels(text: str) -> Iterator[tuple[int, int, str]]:
    fence = ""
    offset = 0
    paragraph: list[str] = []
    paragraph_start = 0
    for line in text.splitlines(keepends=True):
        start, offset = offset, offset + len(line)
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            continue
        if marker:
            fence = marker[1]
            paragraph.clear()
            continue
        raw = line.rstrip("\r\n")
        if match := _ATX.fullmatch(raw):
            heading = re.sub(r"(?:^|[ \t]+)#+[ \t]*$", "", (match[2] or "").strip())
            yield start, len(match[1]), heading
        elif underline := _SETEXT.fullmatch(raw):
            if paragraph:
                yield paragraph_start, 1 if underline[1][0] == "=" else 2, " ".join(paragraph)
        elif raw.strip() and not re.match(r"^(?:[ \t]{4}|\t|\s*(?:[|<>]|[-+*]\s|\d+[.)]\s))", raw):
            if not paragraph:
                paragraph_start = start
            paragraph.append(raw.strip())
            continue
        paragraph.clear()


def _headings(text: str) -> Iterator[tuple[int, int, str, str]]:
    seen: set[str] = set()
    for start, level, heading in _labels(text):
        slug = _slug(heading)
        anchor, suffix = slug, 0
        while anchor in seen:
            suffix += 1
            anchor = f"{slug}-{suffix}"
        seen.add(anchor)
        yield start, level, heading, anchor


def _sections(text: str, fallback: str) -> Iterator[tuple[str, str, str, str]]:
    """Yield heading, anchor, parent heading and an exact slice of the Git blob."""
    heading, anchor, parent = fallback, "", ""
    start = 0
    for offset, level, label, slug in _headings(text):
        if level > 3:
            continue
        if offset > start:
            yield heading, anchor, parent, text[start:offset]
        if level < 3:
            parent = label
        start, heading, anchor = offset, label, slug
    if start < len(text):
        yield heading, anchor, parent, text[start:]


def _chunks(section: str) -> Iterator[str]:
    """Balance long sections around line breaks with at most 800 lexical tokens."""
    tokens = list(_TOKENS.finditer(section))
    line_ends = [match.end() for match in re.finditer("\n", section)]
    offset, first = 0, 0
    while len(tokens) - first > 800:
        # Split near the middle to avoid a short continuation of a just-over-limit section.
        remaining = len(tokens) - first
        target = first + remaining // ((remaining + 799) // 800)
        limit = tokens[target].start()
        i = bisect_right(line_ends, limit)
        end = line_ends[i - 1] if i and line_ends[i - 1] >= tokens[first + 299].end() else limit
        yield section[offset:end]
        offset = end
        first = bisect_right(tokens, end, lo=first + 1, key=lambda token: token.end())
    if offset < len(section):
        yield section[offset:]


def _metadata(path: str, heading: str, parent: str) -> tuple[Scope, Regime | None, str | None]:
    stem = Path(path).stem.lower()
    product: str | None = None
    if path.startswith("docs/products/") or stem in _PRODUCT_GUIDES:
        base = stem.removesuffix("-compliance").removesuffix("-stochastic")
        product = _PRODUCT_GUIDES.get(stem, base.upper().replace("-", "_"))
    if not product and path.startswith("docs/reference/"):
        for title in (heading, parent):
            name = re.sub(r"[^A-Z0-9]+", "_", title.strip().upper()).strip("_")
            product = next(
                (code for code in _PRODUCT_CODES if re.match(rf"{code}(_|$)", name)), None
            )
            if product:
                break
    if path.startswith(("docs/superpowers/", "plans/")) or path == "CHANGELOG.md":
        scope: Scope = "design_log"
        if re.search(r"(?:^|[-_])(?:ul|unit-linked)(?:[-_]|$)", stem):
            product = "UNIT_LINKED"
        elif re.search(r"(?:^|[-_])(?:par|participating)(?:[-_]|$)", stem):
            product = "PARTICIPATING"
    else:
        scope = "product" if product else "engine"
    topic = re.sub(r"[^a-z0-9]", "", f"{stem} {heading} {parent}".lower())
    regime: Regime | None = None
    if "ifrs17" in topic and "solvencyii" not in topic:
        regime = "ifrs17"
    elif "solvencyii" in topic and "ifrs17" not in topic:
        regime = "solvency_ii"
    return scope, regime, product


def make_passage(
    *,
    doc_id: str,
    path: str,
    heading: str,
    anchor: str,
    text: str,
    doc_type: Scope,
    commit: str | None = None,
    regime: Regime | None = None,
    product: str | None = None,
) -> Passage:
    """Seal an exact text slice with the schema's content-addressed identity (A10)."""
    digest = sha256_hex(canonical_json([doc_id, anchor, commit, text]))
    return Passage(
        passage_id=f"ps_{digest[:12]}",
        doc_id=doc_id,
        path=path,
        anchor=anchor,
        commit=commit,
        heading=heading,
        text=text,
        doc_type=doc_type,
        regime=regime,
        product=product,
    )


def chunk_document(path: str, commit: str, text: str) -> list[Passage]:
    """Split Markdown using H2/H3 boundaries and preserve each slice verbatim (plan §6.3)."""
    passages: list[Passage] = []
    for heading, anchor, parent, section in _sections(text, Path(path).stem):
        scope, regime, product = _metadata(path, heading, parent)
        passages.extend(
            make_passage(
                doc_id=path,
                path=path,
                heading=heading,
                anchor=anchor,
                text=chunk,
                doc_type=scope,
                commit=commit,
                regime=regime,
                product=product,
            )
            for chunk in _chunks(section)
        )
    return passages


class PassageIndex:
    """Read snapshots by commit, in source order, without changing the index (plan §6.3)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self, where: str, params: list[object]) -> list[Passage]:
        if not self.path.is_file():
            return []
        with _LOCK, duckdb.connect(str(self.path), read_only=True) as connection:
            rows = connection.execute(
                f"SELECT {_FIELDS} FROM passages WHERE {where} ORDER BY commit_sha, path, ordinal",
                params,
            ).fetchall()
        return [
            Passage(
                passage_id=row[0],
                doc_id=row[1],
                path=row[2],
                anchor=row[3],
                commit=row[4],
                heading=row[5],
                text=row[6],
                doc_type=row[7],
                regime=row[8],
                product=row[9],
            )
            for row in rows
        ]

    def has_commit(self, commit: str) -> bool:
        if not self.path.is_file():
            return False
        with _LOCK, duckdb.connect(str(self.path), read_only=True) as connection:
            return (
                connection.execute(
                    "SELECT 1 FROM snapshots WHERE commit_sha = ?",
                    [commit],
                ).fetchone()
                is not None
            )

    def select(
        self,
        *,
        commit: str,
        doc_id: str | None = None,
        anchor: str | None = None,
        scope: Sequence[Scope] | None = None,
        product: str | None = None,
        allowed_products: tuple[str, ...] | None = None,
    ) -> list[Passage]:
        tests = ["commit_sha = ?"]
        params: list[object] = [commit]
        for column, value in (("doc_id", doc_id), ("anchor", anchor)):
            if value is not None:
                tests.append(f"{column} = ?")
                params.append(value)
        if scope is not None:
            tests.append("doc_type IN (SELECT unnest(?::VARCHAR[]))")
            params.append(list(scope))
        if product is not None:
            tests.append("product = ?")
            params.append(product)
        if allowed_products is not None:
            tests.append("(product IS NULL OR product IN (SELECT unnest(?::VARCHAR[])))")
            params.append(list(allowed_products))
        return self._read(" AND ".join(tests), params)

    def get(self, passage_id: str) -> Passage | None:
        rows = self._read("passage_id = ?", [passage_id])
        return next(iter(rows), None)


def build_index(settings: Settings, commit: str | None = None) -> str:
    """Add a Git snapshot atomically and return its full commit ID (plan §6.3)."""
    snapshot = resolve_commit(settings.repo_root, commit)
    path = settings.docs_index
    with _LOCK:
        if PassageIndex(path).has_commit(snapshot):
            return snapshot
        records: list[tuple[object, ...]] = []
        paths = _git(
            settings.repo_root,
            "ls-tree",
            "-rz",
            snapshot,
            "--",
            "docs",
            "plans",
            "src/avk/presets/README.md",
            "CHANGELOG.md",
        )
        for entry in paths.split("\0"):
            if not entry:
                continue
            meta, name = entry.split("\t", 1)
            if not meta.startswith(("100644 blob ", "100755 blob ")):
                continue
            if not name.endswith(".md") and not name.startswith(_DESIGN_ROOTS):
                continue
            text = _git(settings.repo_root, "show", f"{snapshot}:{name}")
            records.extend(
                (
                    p.passage_id,
                    p.doc_id,
                    p.path,
                    p.anchor,
                    p.commit,
                    p.heading,
                    p.text,
                    p.doc_type,
                    p.regime,
                    p.product,
                    ordinal,
                )
                for ordinal, p in enumerate(chunk_document(name, snapshot, text))
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        with duckdb.connect(str(path)) as connection:
            connection.begin()
            connection.execute(
                "CREATE TABLE IF NOT EXISTS snapshots (commit_sha VARCHAR PRIMARY KEY)"
            )
            connection.execute("""
                CREATE TABLE IF NOT EXISTS passages (
                    passage_id VARCHAR NOT NULL, doc_id VARCHAR NOT NULL, path VARCHAR NOT NULL,
                    anchor VARCHAR NOT NULL, commit_sha VARCHAR NOT NULL, heading VARCHAR NOT NULL,
                    text VARCHAR NOT NULL, doc_type VARCHAR NOT NULL, regime VARCHAR,
                    product VARCHAR, ordinal INTEGER NOT NULL,
                    PRIMARY KEY (commit_sha, path, ordinal)
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS passage_by_id ON passages (passage_id)")
            if (
                connection.execute(
                    "SELECT 1 FROM snapshots WHERE commit_sha = ?",
                    [snapshot],
                ).fetchone()
                is None
            ):
                if records:
                    connection.executemany(
                        "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", records
                    )
                connection.execute("INSERT INTO snapshots VALUES (?)", [snapshot])
            connection.commit()
    return snapshot
