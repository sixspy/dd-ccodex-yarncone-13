"""F13 · 甲写法失败测 — 染缸服务不得为第二批插入正式占用行。

口径（甲）：甲缸同一时刻只留一批占用。占用的权威来源是 ``vat_registry`` 的
单条占用行；抢锁失败的请求既不新增正式占用行，也不把第二批挂成 ``dyeing``。

复现（夹具）：VAT-A1 由 YC-2604-07（深海苔）占住。放空该缸后让两张工卡
（第二批 YC-2604-01 与 07）同时抢同一只缸；当前无锁实现会让两条都成功，缸上
落到两批（两批都占上）。本测断言染缸服务层只留一批正式占用。
"""
from __future__ import annotations

import pytest

from backend.db import session
from tests._f13_support import (
    concurrent_starts,
    fresh_yarncone,
    login_client,
    lot_lookup,
    release_vat,
    seed_fixture,
    status_codes,
)

VAT = "VAT-A1"


def _active_lots_on(vat_code: str) -> list[str]:
    """纱批侧仍以 ``dyeing`` 挂在 vat_code 上的批号（占用条）。"""
    with session() as conn:
        rows = conn.execute(
            "SELECT lot_code FROM yarn_lots "
            "WHERE vat_code=? AND status='dyeing' ORDER BY lot_code",
            (vat_code,),
        ).fetchall()
    return [r["lot_code"] for r in rows]


def _status_of(lot_id: int) -> str:
    with session() as conn:
        row = conn.execute("SELECT status FROM yarn_lots WHERE id=?", (lot_id,)).fetchone()
    return row["status"] if row else ""


def _occupant_code(vat_code: str) -> str | None:
    with session() as conn:
        row = conn.execute(
            "SELECT l.lot_code FROM vat_registry v "
            "LEFT JOIN yarn_lots l ON l.id = v.occupied_lot_id WHERE v.vat_code=?",
            (vat_code,),
        ).fetchone()
    return row["lot_code"] if row else None


def test_service_inserts_formal_occupancy_for_second_batch():
    with fresh_yarncone():
        client = login_client()
        lot01, lot07 = seed_fixture(client)
        release_vat(client, VAT, lot07["id"])

        lots = lot_lookup(client)
        ids = [lots["YC-2604-01"]["id"], lots["YC-2604-07"]["id"]]
        codes = status_codes(concurrent_starts(VAT, ids))

        active = _active_lots_on(VAT)
        assert len(active) == 1, (
            "染缸服务给第二批也插入了正式占用：甲缸 "
            f"VAT-A1 同时挂着 {active}（应只留一批），抢缸返回 {codes}"
        )
        occupant = _occupant_code(VAT)
        assert occupant == active[0], (
            f"正式占用行与占用条不一致：occupant={occupant!r} active={active!r}"
        )
        # 抢锁失败的那一批不得被推进为 dyeing。
        for lot in (lots["YC-2604-01"], lots["YC-2604-07"]):
            if lot["lot_code"] not in active:
                assert _status_of(lot["id"]) != "dyeing", (
                    f"抢锁失败的 {lot['lot_code']} 仍被推进为 dyeing（占用条未撤）"
                )
