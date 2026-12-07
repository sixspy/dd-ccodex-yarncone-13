"""Race driver for yarncone-13: two concurrent requests grab VAT-A1.

Run directly for a quick report (prints the fixture, the race result and the
occupancy surfaces).  ``tests/yc_f13_lock_race.py`` imports the same
``run_race`` helper so the test and the manual driver share one code path.
"""
from __future__ import annotations

import json
import sys

from tests._f13_support import (
    concurrent_starts,
    dyeing_lots_on,
    fresh_yarncone,
    login_client,
    release_vat,
    seed_fixture,
    status_codes,
    vat_lookup,
)

VAT = "VAT-A1"


def run_race(lot_codes: tuple[str, str] = ("YC-2604-01", "YC-2604-07")) -> dict:
    """Race two fresh work cards for VAT-A1 and return the observed surfaces."""
    with fresh_yarncone():
        client = login_client()
        lot01, lot07 = seed_fixture(client)

        # Fixture: VAT-A1 holds 深海苔.  Release it so the two cards truly
        # contend for the free slot instead of hitting "already occupied".
        release_vat(client, VAT, lot07["id"])

        lots = {lot["lot_code"]: lot for lot in client.get("/api/cones").json()["items"]}
        ids = [lots[code]["id"] for code in lot_codes]
        results = concurrent_starts(VAT, ids)
        codes = status_codes(results)

        vat_row = vat_lookup(client)[VAT]
        vat_occupied = vat_row.get("occupied_lot")
        vat_occupied_code = vat_occupied["lot_code"] if vat_occupied else None
        board_row = next(
            r for r in client.get("/api/shift-board").json()["vats"] if r["vat_code"] == VAT
        )
        return {
            "status_codes": codes,
            "labels": [lot_codes[i] for i, c in enumerate(codes) if c == 200],
            "dyeing_on_vat": dyeing_lots_on(client, VAT),
            "vat_page_occupied_code": vat_occupied_code,
            "board_occupied_code": board_row.get("lot_code"),
            "board_occupied": board_row.get("occupied"),
        }


def main() -> int:
    report = run_race()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
