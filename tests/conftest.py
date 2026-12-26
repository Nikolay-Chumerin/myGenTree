import pytest

from mygentree import model, tree_ops
from mygentree.storage import Storage


@pytest.fixture(autouse=True)
def credentials_dir(tmp_path, monkeypatch):
    """Saved access tokens go to a temporary directory, never the real ~/.config."""
    path = tmp_path / "credentials"
    monkeypatch.setenv("CREDENTIALS_DIR", str(path))
    return path


@pytest.fixture
def storage(tmp_path):
    return Storage(tmp_path / "data")


def make_tree():
    tree = model.empty_tree()
    gp = model.new_person(given_names="Grand", surname="Parent")
    p = model.new_person(given_names="Par", surname="Ent", events=[model.new_event("BIRT", "ABT 1950")])
    c = model.new_person(given_names="Chi", surname="Ld", events=[model.new_event("BIRT", "12 MAR 1980")])
    for x in (gp, p, c):
        tree["people"][x["id"]] = x
    f1 = tree_ops.find_or_create_family(tree, [gp["id"]])
    tree_ops.add_child(tree, f1["id"], p["id"])
    f2 = tree_ops.find_or_create_family(tree, [p["id"]])
    tree_ops.add_child(tree, f2["id"], c["id"], "adopted")
    return tree, gp, p, c


def build_tree_for_test():
    return make_tree()[0]
