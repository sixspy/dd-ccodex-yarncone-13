"""Shared harness for the VAT-A1 dual-request occupancy tests (yarncone-13).

Each test gets a private on-disk DB seeded from fixtures/seed.json so that the
concurrency cases never leak state into the rest of the suite.  The harness
also exposes the two helpers the three named test files rely on:

  * ``login_client``      – a logged-in ``TestClient``
  * ``lot_lookup``        – lot_code -> row from ``/api/cones``
  * ``free_vat_and_race`` – release VAT-A1 then fire two simultaneous grabs
"""
from __future__ import annotations

import contextlib
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterable

from fastapi.testclient import TestClient

LOGIN = {"username": "yarn01", "password": "yarn01"}


@contextlib.contextmanager
def fresh_yarncone():
    """Point YARNCONE_DB at a throw-away DB, seed it, restore env on exit."""
    prev = os.environ.get("YARNCONE_DB")
    fd, name = tempfile.mkstemp(suffix="-yarncone.db")
    os.close(fd)
    os.environ["YARNCONE_DB"] = name

    from backend.db import init_db
    from backend.seed_loader import load_seed

    init_db()
    load_seed()
    try:
        yield Path(name)
    finally:
        # Drop stale in-memory login sessions between isolated DBs.
        from backend.auth import _sessions

        _sessions.clear()
        if prev is None:
            os.environ.pop("YARNCONE_DB", None)
        else:
            os.environ["YARNCONE_DB"] = prev
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)


def login_client() -> TestClient:
    from backend.main import app

    client = TestClient(app)
    resp = client.post("/api/auth/login", json=LOGIN)
    assert resp.status_code == 200, resp.text
    return client


def lot_lookup(client: TestClient) -> dict[str, dict[str, Any]]:
    items = client.get("/api/cones").json()["items"]
    return {lot["lot_code"]: lot for lot in items}


def vat_lookup(client: TestClient) -> dict[str, dict[str, Any]]:
    items = client.get("/api/vats").json()["items"]
    return {vat["vat_code"]: vat for vat in items}


def seed_fixture(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """Assert the task fixture: VAT-A1 is occupied by YC-2604-07 (深海苔)."""
    lots = lot_lookup(client)
    vats = vat_lookup(client)
    lot07 = lots["YC-2604-07"]
    lot01 = lots["YC-2604-01"]
    vat_a1 = vats["VAT-A1"]
    assert vat_a1["occupied_lot_id"] == lot07["id"], (
        "夹具要求 VAT-A1 已被 YC-2604-07（深海苔）占用，实际 "
        f"occupied_lot_id={vat_a1['occupied_lot_id']}"
    )
    return lot01, lot07


def release_vat(client: TestClient, vat_code: str, lot_id: int) -> None:
    """Free the vat so both work cards genuinely race for the same slot."""
    resp = client.post(f"/api/vats/{vat_code}/close", json={"lot_id": lot_id})
    assert resp.status_code == 200, resp.text


def concurrent_starts(
    vat_code: str,
    lot_ids: Iterable[int],
    *,
    barrier_timeout: float = 10.0,
    park_seconds: float = 0.6,
) -> list[Any]:
    """Fire one ``/start`` per lot on its own client/thread, released together.

    To make the interleaving deterministic (而不是靠线程调度的碰运气)，先在本
    连接上 ``BEGIN IMMEDIATE`` 占住写锁：两条请求都能完成 SELECT（读到空缸），
    但卡在 UPDATE 之前；待它们都抵达写锁，再释放，让它们按未加锁的直觉双双落库。
    生产实现加上真正闸门后，其中一条会在获得锁时看到已被占用并拒绝。
    """
    lot_ids = list(lot_ids)
    barrier = threading.Barrier(len(lot_ids), timeout=barrier_timeout)
    results: dict[int, Any] = {}

    # 1) 在独立连接上先拿写锁，使后续写事务只能排队。
    import sqlite3

    locker = sqlite3.connect(os.environ["YARNCONE_DB"], timeout=barrier_timeout + 5)
    locker.isolation_level = None
    locker.execute("BEGIN IMMEDIATE")

    def worker(index: int, lot_id: int) -> None:
        client = login_client()
        try:
            barrier.wait()
            results[index] = client.post(
                f"/api/vats/{vat_code}/start", json={"lot_id": lot_id}
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced by the caller
            results[index] = exc

    threads = [
        threading.Thread(target=worker, args=(i, lot_id), daemon=True)
        for i, lot_id in enumerate(lot_ids)
    ]
    for t in threads:
        t.start()
    # 2) 给两条请求足够时间完成读、卡在写锁上，再放行。
    import time

    time.sleep(park_seconds)
    locker.execute("COMMIT")
    locker.close()
    for t in threads:
        t.join(barrier_timeout + 5)

    assert len(results) == len(lot_ids), f"race did not complete: {results!r}"
    return [results[i] for i in range(len(lot_ids))]


def status_codes(results: Iterable[Any]) -> list[int]:
    out: list[int] = []
    for r in results:
        assert not isinstance(r, Exception), f"request crashed: {r!r}"
        out.append(r.status_code)
    return out


def dyeing_lots_on(client: TestClient, vat_code: str) -> list[str]:
    """Lot codes the ledger currently treats as actively in ``vat_code``."""
    items = client.get("/api/cones").json()["items"]
    return sorted(
        lot["lot_code"]
        for lot in items
        if lot.get("vat_code") == vat_code and lot.get("status") == "dyeing"
    )
