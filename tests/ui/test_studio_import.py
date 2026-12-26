import json
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from avk import api
from avk.ui.studio import importer
from avk.ui.studio.compose import ComposeError, Setup, compose
from avk.ui.studio.importer import router
from avk.ui.studio.store import Store, write_json

BASE = "/api/import"
RAW = {"Content-Type": "application/octet-stream"}
CHECK = {"valuation_date": "2021-01-01", "controls": [{"name": "rows", "expected": 3}]}
EXTRACT = (
    "POL_NO,DOC,SUM_INS,PREM,PREM_MODE,PPT,TERM_MTHS,AGE_LBD,SEX,SMK,CHNL,STAT,CCY\n"
    "PRIVATE-001,13/04/2020,12.35,100,A,10,120,25,M,N,0,IF,INR\n"
    "PRIVATE-002,13/04/2020,12.35,100,A,10,120,25,F,N,0,IF,INR\n"
    ",13/04/2020,12.35,100,A,10,120,25,F,N,0,IF,INR\n"
)


def client(store):
    app = FastAPI()

    @app.exception_handler(api.AvkError)
    async def avk_error(_: Request, error: api.AvkError):
        return JSONResponse({"detail": f"{type(error).__name__}: {error}"}, status_code=422)

    @app.exception_handler(ComposeError)
    async def compose_error(_: Request, error: ComposeError):
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(KeyError)
    async def missing(_: Request, error: KeyError):
        return JSONResponse({"detail": str(error).strip("'\"")}, status_code=404)

    app.include_router(router(store))
    return TestClient(app)


def ok(response):
    assert response.is_success, response.text
    return response.json()


@pytest.mark.parametrize("name", [r"..\evil.csv", r"C:\outside\evil.csv", "/outside/evil.csv"])
def test_upload_names_and_content_type(tmp_path, name):
    store = Store(tmp_path / "home")
    http = client(store)
    url = BASE + "/sessions"
    assert http.post(url, params={"name": name}, content=EXTRACT).status_code == 415
    session = ok(http.post(url, params={"name": name}, content=EXTRACT, headers=RAW))
    assert session["name"] == "evil.csv"
    assert list(tmp_path.rglob("evil.csv")) == [
        store.home / "imports" / session["id"] / "source" / "evil.csv"
    ]
    assert http.get(url + "/..%5Cevil").status_code == 404


def test_partial_upload_is_removed(tmp_path, monkeypatch):
    store = Store(tmp_path / "home")
    http = client(store)
    monkeypatch.setattr(importer, "MAX_UPLOAD", 5)
    response = http.post(
        BASE + "/sessions",
        params={"name": "large.csv"},
        content=iter([b"abc", b"def"]),
        headers=RAW,
    )
    assert response.status_code == 413
    assert not list((store.home / "imports").iterdir())


def test_header_choice_is_returned_with_the_refusal(tmp_path):
    http = client(Store(tmp_path / "home"))
    session = ok(
        http.post(
            BASE + "/sessions",
            params={"name": "legacy.csv"},
            content="Term extract\n" + EXTRACT,
            headers=RAW,
        )
    )
    url = BASE + "/sessions/" + session["id"] + "/propose"
    response = http.post(url, json={"product": "TERM", "options": {}})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert (detail["field"], detail["choices"]) == ("header_row", [2])
    assert "file row 2" in detail["message"]
    assert (
        ok(
            http.post(
                url,
                json={"product": "TERM", "options": {"header_row": 2}},
            )
        )["source"]["rows"]
        == 3
    )


def test_import_and_reuse(tmp_path, monkeypatch):
    store = Store(tmp_path / "home")
    http = client(store)
    demo = api.generate_demo(tmp_path / "basis", "TERM", 3, 209)
    data = json.loads(demo.read_text(encoding="utf-8"))
    data["Valuation_Date"] = CHECK["valuation_date"]
    demo = demo.with_name("basis.json")
    write_json(demo, data)
    workspace = store.add_workspace("Basis", demo.parent)
    products = ok(http.get(BASE + "/products"))
    assert "TERM" in {item["product"] for item in products["products"]}
    original = tmp_path / "legacy.csv"
    original.write_text(EXTRACT, encoding="utf-8")
    session = ok(
        http.post(
            BASE + "/sessions",
            params={"name": original.name},
            content=original.read_bytes(),
            headers=RAW,
        )
    )
    url = BASE + "/sessions/" + session["id"]
    proposal = ok(http.post(url + "/propose", json={"product": "TERM", "options": {}}))
    assert proposal["source"]["rows"] == 3
    assert proposal["questions"]
    settings = {
        "Policy Start Date": {"date_formats": ["%d/%m/%Y"]},
        "Policy Term (Years)": {"unit": "months"},
        "Premium Payment Term": {"unit": "years"},
        "Age at Policy Start": {"unit": "completed"},
        "Sum Assured": {"scale": "lakh"},
        "Premium Amount": {"scale": "1", "unit": "annual"},
        "Premium Frequency": {"codes": {"A": 1}},
        "Smoking Status": {"codes": {"N": "NS"}},
        "Policy Status": {"codes": {"IF": 1}},
    }
    answers = [
        {"field": field, "changes": {**settings.get(field, {}), "confirmed": True}}
        for field, mapping in proposal["mapping"]["fields"].items()
        if mapping["source"]
    ]
    broken = [*answers, {"field": "Sum Assured", "changes": {"scale": "dozen"}}]
    assert http.post(url + "/answers", json={"answers": broken}).status_code == 422
    assert ok(http.get(url))["mapping"] == proposal["mapping"]  # one bad answer applies none
    proposal = ok(http.post(url + "/answers", json={"answers": answers}))
    assert proposal["questions"] == []
    samples = proposal["source"]["samples"]
    assert samples["POL_NO"] == ["PRI…", "PRI…"] and samples["SUM_INS"] == ["12.35"]
    confirmed = ok(http.post(url + "/confirm", json={"by": "Reviewer", "name": "Legacy term"}))
    assert confirmed["mapping"]["version"] == 1
    http = client(Store(store.home))
    assert ok(http.get(url)) == confirmed
    preview_response = http.post(url + "/preview", json=CHECK)
    assert "PRIVATE-001" not in preview_response.text
    preview = ok(preview_response)["preview"]
    assert preview["rows"] == {"source": 3, "blank": 0, "excluded": 0, "rejected": 1, "written": 2}
    assert preview["controls"][0]["ties"]
    rejected = http.get(url + "/rejected")
    assert rejected.is_success and "missing" in rejected.text.lower()
    assert http.post(url + "/write", json=CHECK).status_code == 422
    mismatch = {**CHECK, "controls": [{"name": "rows", "expected": 4}]}
    assert not ok(http.post(url + "/preview", json=mismatch))["preview"]["controls"][0]["ties"]
    assert (
        http.post(url + "/write", json={**mismatch, "accept_rejected": "Blank footer"}).status_code
        == 422
    )
    ok(http.post(url + "/preview", json=CHECK))
    written = ok(http.post(url + "/write", json={**CHECK, "accept_rejected": "Blank footer"}))
    book = Path(written["written"]["policy_file"])
    assert book.is_file()
    basis = {"workspace": workspace.id, "file": demo.name, "product": "TERM"}
    assert any(
        item["origin"] == "demonstration"
        for item in ok(http.get(BASE + "/basis", params=basis))["items"]
    )
    use = {"workspace": workspace.id, "run_file": demo.name}
    assert http.post(url + "/use", json=use).status_code == 422
    use["allow_demo_basis"] = True
    with monkeypatch.context() as patch:

        def full(*args, **kwargs):
            raise api.InputError("The disk is full.")

        patch.setattr(Store, "add_workspace", full)
        assert http.post(url + "/use", json=use).status_code == 422
    bases = ok(http.get(BASE + "/bases", params={"product": "TERM"}))["bases"]
    assert use["run_file"] in {item["file"] for item in bases}
    assert ok(http.get(BASE + "/bases", params={"product": "WHOLE_LIFE"}))["bases"] == []
    linked = ok(http.post(url + "/use", json=use))  # the failed attempt left nothing behind
    assert ok(http.post(url + "/use", json=use)) == linked
    write_json(demo.with_name("other.json"), data)
    other = http.post(url + "/use", json={**use, "run_file": "other.json"})
    assert other.status_code == 422 and "already has a run that uses basis.json" in other.text
    assert store.workspace(linked["workspace"]).origin == "import"
    run_dir = tmp_path / "composed"
    compose(store, Setup(workspace=linked["workspace"], run_file=linked["run_file"]), run_dir)
    assert "TERM" in api.check(run_dir / "run.json").config.products_to_run
    assert http.delete(url).is_success
    assert http.get(url).status_code == 404
    assert book.is_file()
    assert not (store.home / "imports" / session["id"]).exists()

    reuse = ok(http.post(BASE + "/sessions/from-path", json={"path": str(original)}))
    url = BASE + "/sessions/" + reuse["id"]
    listing = ok(http.get(BASE + "/mappings", params={"product": "TERM"}))
    assert len(listing["mappings"]) == 1
    reused = ok(http.post(url + "/propose", json={"product": "TERM", "options": {}}))
    assert reused["questions"] == [] and reused["reused"] == listing["mappings"][0]["id"]
    ok(http.post(url + "/confirm", json={"by": "Next reviewer", "name": "Legacy term"}))
    next_month = {**CHECK, "valuation_date": "2021-02-01"}
    ok(http.post(url + "/preview", json=next_month))
    next_book = ok(
        http.post(url + "/write", json={**next_month, "accept_rejected": "Blank footer"})
    )
    # The next list goes on from the book before it, and can take over its assumptions.
    assert reused["follows"] == linked["workspace"]
    use = {**linked, "allow_demo_basis": True}
    late = http.post(url + "/use", json=use)
    assert late.status_code == 422 and "valuation date" in late.text
    following = ok(http.post(url + "/use", json={**use, "allow_other_date": True}))
    after = store.workspace(following["workspace"])
    assert after.follows == linked["workspace"]
    values = json.loads((after.path() / following["run_file"]).read_text(encoding="utf-8"))
    assert values["Valuation_Date"] == next_month["valuation_date"]
    assert http.delete(url).is_success
    assert original.read_text(encoding="utf-8") == EXTRACT
    assert Path(next_book["written"]["policy_file"]).is_file()

    # An import that was given up saves its matching under the new name, but no book.
    given_up = ok(http.post(BASE + "/sessions/from-path", json={"path": str(original)}))
    url = BASE + "/sessions/" + given_up["id"]
    ok(http.post(url + "/propose", json={"product": "TERM", "options": {}}))
    ok(http.post(url + "/confirm", json={"by": "Next reviewer", "name": "March"}))
    assert http.delete(url).is_success
    again = ok(http.post(BASE + "/sessions/from-path", json={"path": str(original)}))
    url = BASE + "/sessions/" + again["id"]
    again = ok(http.post(url + "/propose", json={"product": "TERM", "options": {}}))
    assert again["follows"] == following["workspace"]


def test_a_new_column_replaces_the_fixed_value_of_last_month(tmp_path):
    http = client(Store(tmp_path / "home"))
    lines = [line.split(",") for line in EXTRACT.splitlines()[:3]]
    earlier = "\n".join(",".join(line[:9] + line[10:]) for line in lines)  # without SMK

    def propose(name, text):
        session = ok(
            http.post(BASE + "/sessions", params={"name": name}, content=text, headers=RAW)
        )
        url = BASE + "/sessions/" + session["id"]
        return url, ok(http.post(url + "/propose", json={"product": "TERM", "options": {}}))

    url, first = propose("january.csv", earlier)
    settings = {
        "Policy Start Date": {"date_formats": ["%d/%m/%Y"]},
        "Policy Term (Years)": {"unit": "months"},
        "Premium Payment Term": {"unit": "years"},
        "Age at Policy Start": {"unit": "completed"},
        "Sum Assured": {"scale": "1"},
        "Premium Amount": {"scale": "1", "unit": "annual"},
        "Premium Frequency": {"codes": {"A": 1}},
        "Smoking Status": {"constant": "S"},
        "Policy Status": {"codes": {"IF": 1}},
    }
    asked = {question["field"] for question in first["questions"]} | settings.keys()
    answers = [
        {"field": field, "changes": {**settings.get(field, {}), "confirmed": True}}
        for field in sorted(asked)
    ]
    assert ok(http.post(url + "/answers", json={"answers": answers}))["questions"] == []
    ok(http.post(url + "/confirm", json={"by": "Reviewer", "name": "Monthly list"}))
    _, same = propose("february.csv", earlier)
    assert same["reused"] and same["mapping"]["fields"]["Smoking Status"]["constant"] == "S"
    assert same["questions"] == []
    _, more = propose("march.csv", EXTRACT)
    assert more["reused"]
    field = more["mapping"]["fields"]["Smoking Status"]
    assert (field["source"], field["constant"]) == ("SMK", None)
    assert "Smoking Status" in {question["field"] for question in more["questions"]}
