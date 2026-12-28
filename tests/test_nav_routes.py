"""Route hints are scoped, unambiguous, bounded, and optional."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

import pytest

from freefall.brain import nav_routes
from freefall.brain.nav_routes import RouteStore

TASK = "查看 2026 年剩余调休"
APP = "app.sample.employee"
LABELS = ["员工服务", "首页", "审批中心"]
CHOICE = LABELS[0]
STEPS = [(LABELS, CHOICE)]


def test_route_survives_reopen_and_uses_only_the_current_labels(tmp_path):
    db = tmp_path / "private" / "routes.sqlite"
    with RouteStore(db) as store:
        assert store.save(TASK, APP, STEPS + [(["考勤管理"], "考勤管理")]) == 2
    with RouteStore(db) as store:
        assert store.lookup(TASK, APP, ["审批中心", "首页", " 员工服务 "]) == " 员工服务 "
        assert store.lookup(TASK, APP, ["考勤管理"]) == "考勤管理"
    contents = db.read_bytes()
    for text in (TASK, APP, *LABELS, "考勤管理"):
        assert text.encode() not in contents
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("SELECT * FROM nav_routes").fetchall()
    assert len(rows) == 2
    for source, target, count, timestamp in rows:
        assert len(source) == len(target) == 32 and count == 1 and timestamp > 0


@pytest.mark.parametrize(
    "task, app, labels",
    [
        (TASK.replace("2026", "2025"), APP, LABELS),
        (TASK, APP + ".other", LABELS),
        (TASK, APP, LABELS + ["考勤管理"]),
        (TASK, APP, LABELS[:-1]),
        (TASK, APP, [CHOICE, "审批中心", CHOICE]),
        (TASK, APP, [CHOICE, "Home", "审批中心"]),
        (TASK, APP, []),
    ],
)
def test_different_task_app_or_visible_context_never_matches(tmp_path, task, app, labels):
    with RouteStore(tmp_path / "db") as store:
        assert store.save(TASK, APP, STEPS) == 1
        assert store.lookup(task, app, labels) is None


def test_skip_unknown_targets_ambiguous_labels_and_missing_identity(tmp_path):
    with RouteStore(tmp_path / "db") as store:
        assert store.save("", APP, STEPS) == 0
        assert store.save(TASK, "  ", STEPS) == 0
        bad = [([], "x"), (["x", " x "], "x"), (["x", " "], "x"), (LABELS, "missing")]
        assert store.save(TASK, APP, bad) == 0
        assert all(store.lookup(TASK, APP, labels) is None for labels, _ in bad)
        assert store.save(TASK, APP, [(["x", "x", "y"], "y")]) == 1
        assert store.lookup(TASK, APP, ["y", "x", "x"]) == "y"
        assert store.lookup(TASK, APP, ["y", "x"]) is None


def test_confirmation_counter_counts_successful_tasks_not_repeated_clicks(tmp_path):
    db = tmp_path / "db"
    with RouteStore(db) as store:
        assert store.save(TASK, APP, STEPS * 5) == 1
        assert store.save(TASK, APP, [(LABELS[::-1], CHOICE)]) == 1
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT confirmations FROM nav_routes").fetchall() == [(2,)]


def test_conflicts_within_or_between_tasks_disable_hints_until_expiry(tmp_path, monkeypatch):
    now = 1000
    monkeypatch.setattr(nav_routes, "time", SimpleNamespace(time=lambda: now))
    other = [(LABELS[::-1], "首页")]
    with RouteStore(tmp_path / "db") as store:
        assert store.save(TASK, APP, STEPS + other + STEPS) == 0
        assert store.lookup(TASK, APP, LABELS) is None
        now += nav_routes.MAX_AGE_S
        assert store.save(TASK, APP, STEPS) == 1
        assert store.lookup(TASK, APP, LABELS) == CHOICE
        assert store.save(TASK, APP, other) == 0
        assert store.lookup(TASK, APP, LABELS) is None
        assert store.save(TASK, APP, STEPS) == 0
        now += nav_routes.MAX_AGE_S
        assert store.save(TASK, APP, other) == 1
        now += nav_routes.MAX_AGE_S
        assert store.lookup(TASK, APP, LABELS) is None


def test_capacity_keeps_recently_confirmed_sources_even_on_a_coarse_clock(tmp_path, monkeypatch):
    monkeypatch.setattr(nav_routes, "time", SimpleNamespace(time=lambda: 123456))
    monkeypatch.setattr(nav_routes, "MAX_ROUTES", 2)
    with RouteStore(tmp_path / "db") as store:
        for task in ["one", "two", "one", "three"]:
            assert store.save(task, APP, STEPS) == 1
        assert store.lookup("one", APP, LABELS) == CHOICE
        assert store.lookup("two", APP, LABELS) is None
        assert store.lookup("three", APP, LABELS) == CHOICE


def test_disabled_closed_and_corrupt_stores_are_inert(tmp_path):
    bad = tmp_path / "corrupt"
    bad.write_bytes(b"not a sqlite database")
    for path in [None, tmp_path, bad, bad / "db"]:
        with RouteStore(path) as store:
            assert store.lookup(TASK, APP, LABELS) is None
            assert store.save(TASK, APP, STEPS) == 0
    assert bad.read_bytes() == b"not a sqlite database"
    store = RouteStore(tmp_path / "valid")
    store.close()
    store.close()
    assert store.lookup(TASK, APP, LABELS) is None
    assert store.save(TASK, APP, STEPS) == 0


def test_busy_database_cannot_abort_a_task_or_lose_prior_hints(tmp_path):
    db = tmp_path / "db"
    with RouteStore(db) as store, closing(sqlite3.connect(db)) as blocker:
        assert store.save(TASK, APP, STEPS) == 1
        blocker.execute("BEGIN EXCLUSIVE")
        try:
            assert store.lookup(TASK, APP, LABELS) is None
            assert store.save("another", APP, STEPS) == 0
        finally:
            blocker.rollback()
        assert store.lookup(TASK, APP, LABELS) == CHOICE
        assert store.lookup("another", APP, LABELS) is None


def test_can_use_worker_threads_for_sync_io(tmp_path):
    with RouteStore(tmp_path / "db") as store, ThreadPoolExecutor(max_workers=2) as workers:
        assert workers.submit(store.save, TASK, APP, STEPS).result() == 1
        assert workers.submit(store.lookup, TASK, APP, LABELS).result() == CHOICE
