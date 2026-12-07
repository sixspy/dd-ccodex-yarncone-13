"""F13 · 争用失败测 — 双请求无锁都返回占用成功。

并发驱动 race_yc_f13_vat_occupy.py：VAT-A1 放空后，两张工卡同时抢缸。当前无
锁实现会让两条请求都拿到 200（都算占上），随后甲缸像挂了两批。本测断言正确
行为：并发抢同一只缸时，恰好一条成功、另一条被闸门挡下，且缸上最终只留一批。
"""
from __future__ import annotations

from tests._f13_support import (
    concurrent_starts,
    dyeing_lots_on,
    fresh_yarncone,
    login_client,
    lot_lookup,
    release_vat,
    seed_fixture,
    status_codes,
)

VAT = "VAT-A1"


def test_dual_request_without_lock_both_succeed():
    with fresh_yarncone():
        client = login_client()
        lot01, lot07 = seed_fixture(client)
        # 夹具：VAT-A1 被 07 占用；放空后让两张工卡真正抢同一只缸。
        release_vat(client, VAT, lot07["id"])

        lots = lot_lookup(client)
        ids = [lots["YC-2604-01"]["id"], lots["YC-2604-07"]["id"]]
        results = concurrent_starts(VAT, ids)
        codes = status_codes(results)

        ok = [c for c in codes if c == 200]
        assert len(ok) == 1, (
            "双请求无锁抢缸：应恰好一条成功，实际 "
            f"status={codes}（200 条数={len(ok)}）"
        )
        rejected = [c for c in codes if c != 200]
        assert rejected and all(c in (400, 409) for c in rejected), (
            "抢锁失败的一条应以占用闸门拒绝（400/409），实际 "
            f"status={codes}"
        )

        # 甲缸最终只留一批。
        final = dyeing_lots_on(client, VAT)
        assert len(final) == 1, (
            "并发抢缸后甲缸同时留了多批：" f"dyeing on VAT-A1={final}"
        )
