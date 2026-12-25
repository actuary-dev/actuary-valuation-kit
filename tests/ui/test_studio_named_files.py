"""Files that a run file names itself: case tables, stress sets and a case's own policy book."""

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from avk import api
from avk.ui.studio.compose import ComposeError, Setup, TableEdit, compose
from avk.ui.studio.scopes import setup_digest
from avk.ui.studio.server import create_app
from avk.ui.studio.store import RunMeta, Store, now

CASES = "Name,mortality.Multiplicative\nup,{}\n"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "home")


class Book:
    """An invented Term book whose run file lies in a subfolder of its workspace."""

    def __init__(self, store: Store, tmp_path: Path, **settings: Any) -> None:
        self.store, self.root = store, tmp_path / "book"
        self.run_file = api.generate_demo(self.root / "close", "TERM", 12, 7)
        self.folder = self.run_file.parent
        self.settings = json.loads(self.run_file.read_text(encoding="utf-8"))
        policies = next(
            item.path
            for item in api.describe_run(self.run_file).inputs
            if item.name == "policies_term"
        )
        frame = pl.read_csv(policies, infer_schema=False)
        frame.head(5).write_csv(self.folder / "own.csv")
        key = api.identifier_column(frame.columns)
        assert key is not None
        self.policies = frame[key].to_list()
        self.workspace = store.add_workspace("Book", self.root).id
        self.out = tmp_path / "composed"
        self.save(**settings)

    def save(self, **settings: Any) -> None:
        self.settings |= settings
        self.run_file.write_text(json.dumps(self.settings), encoding="utf-8")

    def setup(self, **edits: Any) -> Setup:
        name = self.run_file.relative_to(self.root).as_posix()
        return Setup(workspace=self.workspace, run_file=name, **edits)

    def compose(self, **edits: Any) -> dict[str, Any]:
        """The composed settings, after the engine accepted the run file."""
        data, self.changes = compose(self.store, self.setup(**edits), self.out)
        self.cases = {case.name: case for case in api.check(self.out / "run.json").cases}
        return data


def test_the_case_table_beside_the_run_file_is_the_one_shown_and_edited(
    store: Store, tmp_path: Path
) -> None:
    book = Book(store, tmp_path, Cases={"CSV": "cases.csv"})
    (book.folder / "cases.csv").write_text(CASES.format(1.1), encoding="utf-8")
    (book.root / "cases.csv").write_text(CASES.format(9.9), encoding="utf-8")  # another table
    http = TestClient(create_app(store.home))
    url = f"/api/workspaces/{book.workspace}"
    described = http.get(f"{url}/describe", params={"file": book.setup().run_file}).json()
    named = described["settings"]["Cases"]["CSV"]
    shown = http.get(f"{url}/file", params={"path": named}).json()
    assert shown["rows"] == [["up", 1.1]]
    book.compose(files={shown["path"]: TableEdit(columns=shown["columns"], rows=[["up", 1.5]])})
    assert book.cases["up"].shocks["mortality"].multiplicative == 1.5
    assert [change["kind"] for change in book.changes] == ["file"]


def test_an_edit_of_a_file_the_run_does_not_name_is_refused(store: Store, tmp_path: Path) -> None:
    book = Book(store, tmp_path, Cases={"CSV": "cases.csv"})
    for folder in (book.folder, book.root):
        (folder / "cases.csv").write_text(CASES.format(1.1), encoding="utf-8")
    edit = TableEdit(columns=["Name", "mortality.Multiplicative"], rows=[["up", 1.5]])
    with pytest.raises(ComposeError, match="no longer uses the edited file cases.csv"):
        book.compose(files={str(book.root / "cases.csv"): edit})
    # The case list was taken out of the run afterwards: its edited table is not used.
    own = str(book.folder / "cases.csv")
    data = book.compose(files={own: edit}, settings={"Cases": None})
    assert "Cases" not in data and not book.cases
    assert [change["kind"] for change in book.changes] == ["setting"]


def test_two_edited_files_of_one_name_stay_apart(store: Store, tmp_path: Path) -> None:
    book = Book(store, tmp_path)
    for name in ("x", "y"):
        (book.folder / name).mkdir()
        (book.folder / name / "t.csv").write_text("a\n1\n", encoding="utf-8")
    book.save(Stress_Set={"Cases": {"CSV": "x/t.csv"}, "Correlation": {"CSV": "y/t.csv"}})
    edits = {
        str(book.folder / name / "t.csv"): TableEdit(columns=["a"], rows=[[value]])
        for name, value in (("x", 10), ("y", 20))
    }
    data, _ = compose(store, book.setup(files=edits), book.out)
    held = data["Stress_Set"]
    assert Path(held["Cases"]["CSV"]).read_text(encoding="utf-8") == "a\n10\n"
    assert Path(held["Correlation"]["CSV"]).read_text(encoding="utf-8") == "a\n20\n"


def test_paths_inside_a_case_table_and_an_edited_case_list_are_found(
    store: Store, tmp_path: Path
) -> None:
    book = Book(store, tmp_path, Cases={"CSV": "cases.csv"})
    table = "Name,Overrides.Policy_Data.policies_term,mortality.Multiplicative\n"
    (book.folder / "cases.csv").write_text(f"{table}own,own.csv,\nup,,1.1\n", encoding="utf-8")
    book.compose()
    assert list(book.cases) == ["own", "up"] and not book.changes
    listed = [{"Name": "mine", "Overrides": {"Policy_Data": {"policies_term": "own.csv"}}}]
    book.compose(settings={"Cases": listed})
    assert list(book.cases) == ["mine"]


def test_paths_inside_a_stress_set_of_its_own_are_found(store: Store, tmp_path: Path) -> None:
    book = Book(store, tmp_path, Stress_Set="stresses.yaml")
    (book.folder / "stresses.yaml").write_text(
        "Cases:\n- {Name: a, Risk: a, Overrides: {Policy_Data: {policies_term: own.csv}}}\n",
        encoding="utf-8",
    )
    data, _ = compose(store, book.setup(), book.out)
    (case,) = data["Stress_Set"]["Cases"]
    assert case["Overrides"]["Policy_Data"]["policies_term"] == str(book.folder / "own.csv")
    with pytest.raises(ComposeError, match="instead of the book: case a"):
        compose(store, book.setup(policies=book.policies[:2]), book.out)


@pytest.mark.parametrize("form", ["list", "table", "opening"])
def test_a_selection_never_leaves_another_book_whole(
    store: Store, tmp_path: Path, form: str
) -> None:
    own = {"Policy_Data": {"policies_term": "own.csv"}}
    if form == "list":
        settings: dict[str, Any] = {"Cases": [{"Name": "own", "Overrides": own}]}
    elif form == "table":
        settings = {"Cases": {"CSV": "cases.csv"}}
    else:
        settings = {"IFRS17": {"Roll_Forward": {"Opening": own}}}
    book = Book(store, tmp_path, **settings)
    text = "Name,Overrides.Policy_Data.policies_term\nother,\nown,own.csv\n"
    (book.folder / "cases.csv").write_text(text, encoding="utf-8")
    what = "the opening of the roll-forward" if form == "opening" else "case own"
    with pytest.raises(ComposeError, match=f"instead of the book: {what}\\. Run the whole"):
        compose(store, book.setup(policies=book.policies[:2]), book.out)


def test_a_selection_still_cuts_the_book_of_ordinary_cases(store: Store, tmp_path: Path) -> None:
    book = Book(store, tmp_path, Cases={"CSV": "cases.csv"})
    (book.folder / "cases.csv").write_text(CASES.format(1.1), encoding="utf-8")
    book.compose(policies=book.policies[:2])
    assert list(book.cases) == ["up"]
    assert setup_digest(store, book.setup()) != setup_digest(
        store, book.setup(policies=book.policies[:2])
    )


def test_a_removed_workspace_never_gives_its_drafts_to_another_folder(
    store: Store, tmp_path: Path
) -> None:
    first, second = tmp_path / "first" / "book", tmp_path / "second" / "book"
    for folder in (first, second):
        api.generate_demo(folder, "TERM", 3, 7)
    http = TestClient(create_app(store.home))
    http.get("/api/session")
    old = store.add_workspace("book", first).id
    where = {"workspace": old, "file": "valuation.json"}
    edit = {"draft": {"label": "Edits of the first book"}, "revision": 0}
    assert http.put("/api/draft", params=where, json=edit).is_success
    store.remove_workspace(old)
    other = store.add_workspace("book", second).id
    assert other != old
    held = http.get("/api/draft", params={**where, "workspace": other}).json()
    assert held["draft"] is None
    assert store.add_workspace("book", first).id == old  # its runs and drafts belong to it again
    assert [item.id for item in store.workspaces()] == [other, old]


def test_a_workspace_name_of_an_earlier_run_is_not_reused(store: Store, tmp_path: Path) -> None:
    """A home of an earlier Studio kept no list of removed workspaces, but its runs name them."""
    run_id, _ = store.new_run_dir()
    store.save_meta(
        RunMeta(run_id, "", "book", "valuation.json", now(), "Valuation", ["TERM"], "2020-12-31")
    )
    (tmp_path / "new").mkdir()
    assert store.add_workspace("book", tmp_path / "new").id == "book-2"
