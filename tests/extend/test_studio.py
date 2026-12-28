"""The Studio offers an enabled product at once, and no longer once it is disabled."""

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from avk.extend.packages import disable, enable, read_package
from avk.ui.studio.importer import catalog
from avk.ui.studio.server import create_app

pytestmark = pytest.mark.ui


def test_products_follow_the_enabled_packages_without_a_restart(package, tmp_path):
    with TestClient(create_app(tmp_path / "home")) as client:

        def codes():
            return {item["code"] for item in client.get("/api/catalog").json()["products"]}

        before = codes()
        assert "PLAIN_TERM" not in before
        enable(read_package(package))
        assert codes() == before | {"PLAIN_TERM"} == {info.code for info in catalog()}
        assert catalog() is catalog()
        [label] = [info.label for info in catalog() if info.code == "PLAIN_TERM"]
        assert label == read_package(package).name  # the name it was given, not its code
        disable(package)
        assert codes() == before
