"""F13 · 乙写法失败测 — 染缸页占用牌不得同时挂出两批纱。

口径：一张占用牌只挂一批。本测按选定的甲口径**复现失败**：
甲缸的权威占用是 ``vat_registry`` 的单条占用行，抢锁失败的请求不得插入正式
占用，也不得留下影子占用条。因此染缸页（/api/vats）与班次看板
（/api/shift-board）的该缸占用牌必须恰好只挂一批——既不多挂，也不漏挂。

复现（夹具）：VAT-A1 由 YC-2604-07（深海苔）占住；放空后让两张工卡
（YC-2604-01 青瓷色 与 07）并发抢缸。当前无锁实现让两批都占上——占用栏只
记一条，牌面因此与实际占缸批次对不上（假绿）。本测以「实际占住缸的批数」为
ground truth，断言牌面与实际一致且只剩一批。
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
    """实际占住该缸的批号（纱批侧 dyeing 挂缸，即乙的「占用条」）。"""
    with session() as conn:
        rows = conn.execute(
            "SELECT lot_code FROM yarn_lots "
            "WHERE vat_code=? AND status='dyeing' ORDER BY lot_code",
            (vat_code,),
        ).fetchall()
    return [r["lot_code"] for r in rows]


def _occupied_codes(vat_row: dict) -> list[str]:
    """占用牌上所有被展示为占住该缸的批号（正式 + 影子/额外条）。"""
    codes: list[str] = []
    primary = vat_row.get("occupied_lot")
    if primary:
        codes.append(primary["lot_code"])
    for key in ("shadow_lots", "shadow_occupancies", "occupancies"):
        for item in vat_row.get(key) or []:
            code = item.get("lot_code") if isinstance(item, dict) else item
            if code and code not in codes:
                codes.append(code)
    return codes


def test_deck_plate_shows_only_one_batch():
    with fresh_yarncone():
        client = login_client()
        lot01, lot07 = seed_fixture(client)
        release_vat(client, VAT, lot07["id"])

        lots = lot_lookup(client)
        ids = [lots["YC-2604-01"]["id"], lots["YC-2604-07"]["id"]]
        status_codes(concurrent_starts(VAT, ids))

        actual = _active_lots_on(VAT)
        vat_row = next(
            v for v in client.get("/api/vats").json()["items"] if v["vat_code"] == VAT
        )
        board_row = next(
            r for r in client.get("/api/shift-board").json()["vats"] if r["vat_code"] == VAT
        )

        deck_codes = _occupied_codes(vat_row)
        board_codes = [c for c in [board_row.get("lot_code")] if c]
        # 牌面必须逐条对应实际占用：既不同挂两批，也不漏挂占用条。
        assert deck_codes == actual, (
            "染缸页占用牌与实际占缸批次不一致（同挂两批或漏挂占用条）："
            f"牌面={deck_codes} 实际={actual}"
        )
        assert board_codes == actual, (
            "班次看板缸占用表与实际占缸批次不一致："
            f"board={board_codes} 实际={actual}"
        )
        # 单批口径：任何一面都只能出现一批。
        assert len(deck_codes) == 1 and len(board_codes) == 1, (
            f"占用牌同时挂出多批：deck={deck_codes} board={board_codes}"
        )
