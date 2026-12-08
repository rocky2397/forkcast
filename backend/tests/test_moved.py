"""D81: moving to a new host without anyone losing their kitchen."""

import re

import pytest
from fastapi.testclient import TestClient

from app import demo, main, moved
from test_demo import H, _visit, demo_app, saved_app  # noqa: F401  (fixtures)

NEW = "https://www.forkcast.si"


@pytest.fixture
def old_host(db, monkeypatch):
    monkeypatch.setenv("FORKCAST_MOVED_TO", NEW + "/")
    return TestClient(main.app)


@pytest.fixture
def new_host(monkeypatch):
    monkeypatch.setenv("FORKCAST_MOVED_HERE", "1")


def test_nothing_changes_until_it_has_moved(demo_app):  # noqa: F811
    assert moved.target() is None
    assert demo_app.get("/api/session").json()["moved_here"] is False  # no "Coming from the old app?"
    kitchen, _ = _visit(demo_app)
    assert demo_app.post("/api/demo/move", json={"kitchen": kitchen}).status_code == 404


@pytest.mark.parametrize("bad", ["", "http://forkcast.si", "javascript:alert(1)", 'https://x"><script>', "forkcast.si"])
def test_only_a_plain_https_address_counts(monkeypatch, bad):
    monkeypatch.setenv("FORKCAST_MOVED_TO", bad)
    assert moved.target() is None


@pytest.mark.parametrize("path", ["/", "/stats", "/anything"])
def test_every_page_of_the_old_host_says_where_it_went(old_host, path):
    r = old_host.get(path)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert f'var to = "{NEW}"' in r.text and "__" not in r.text
    assert "forkcast.demo.kitchen" in r.text  # the key frontend/src/api.ts keeps the id under


def test_the_old_host_changes_nothing_any_more(old_host):
    assert old_host.get("/api/inventory").status_code == 410
    assert old_host.post("/api/inventory", json={"items": ["onion"]}).status_code == 410
    assert old_host.get("/health").status_code == 200  # the host still sees it running


def test_the_old_apps_saved_copy_is_cleared(old_host):
    r = old_host.get("/sw.js")
    assert r.headers["content-type"].startswith("text/javascript")
    assert "unregister" in r.text and "caches.delete" in r.text


def test_the_page_accepts_the_ids_the_server_hands_out(demo_app):  # noqa: F811
    kitchen, _ = _visit(demo_app)
    pattern = moved.page(NEW).split("if (!/", 1)[1].split("/.test(id", 1)[0]
    assert re.fullmatch(pattern, kitchen)


def test_a_kitchen_that_is_here_can_be_taken_over(demo_app, new_host):  # noqa: F811
    assert demo_app.get("/api/session").json()["moved_here"] is True
    kitchen, _ = _visit(demo_app)
    demo_app.post("/api/inventory", json={"items": ["saffron"]}, headers={H: kitchen})
    r = demo_app.post("/api/demo/move", json={"kitchen": kitchen})
    assert r.status_code == 200
    assert H not in r.headers  # asking doesn't hand out another kitchen
    assert "saffron" in _visit(demo_app, kitchen)[1]


def test_so_can_one_that_was_only_saved(saved_app, new_host):  # noqa: F811
    client, _ = saved_app
    kitchen, _ = _visit(client)
    client.post("/api/inventory", json={"items": ["saffron"]}, headers={H: kitchen})
    demo.save_pending()
    (demo.kitchens_dir() / f"{kitchen}.db").unlink()
    assert client.post("/api/demo/move", json={"kitchen": kitchen}).status_code == 200


@pytest.mark.parametrize("bad", ["A" * 22, "", "../template", "x" * 22 + "\n", "x" * 41])
def test_a_wrong_code_is_refused(demo_app, new_host, bad):  # noqa: F811
    assert demo_app.post("/api/demo/move", json={"kitchen": bad}).status_code in (404, 422)
    r = demo_app.post("/api/demo/move", json={"kitchen": "A" * 22}, headers={"X-Forkcast-Lang": "de"})
    assert r.json()["detail"] == "Zu diesem Code gibt es keine Küche."


def test_a_deleted_kitchen_cannot_be_taken_over(saved_app, new_host):  # noqa: F811
    client, _ = saved_app
    kitchen, _ = _visit(client)
    client.delete("/api/demo/kitchen", headers={H: kitchen})
    assert client.post("/api/demo/move", json={"kitchen": kitchen}).status_code == 404


def test_only_the_demo_has_kitchens_to_take_over(db, new_host):
    assert TestClient(main.app).post("/api/demo/move", json={"kitchen": "A" * 22}).status_code == 404
