"""Fixture what-if GeoCase dal documento GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md (righe 76, 80) e casi di regola."""

import ast
import unittest
from decimal import Decimal as D
from pathlib import Path

from app.whatif import (
    Cash,
    FxShock,
    Position,
    PriceShock,
    Rate,
    Snapshot,
    WhatIfError,
    run_scenario,
)

APP = Path(__file__).resolve().parents[1] / "app" / "whatif.py"


class WhatIfFixtureTests(unittest.TestCase):
    def snapshot_a(self, fresh=True):
        return Snapshot(
            valuation_currency="USD",
            cash=(Cash("c-usd", D(1000), "USD"), Cash("c-eur", D(100), "EUR")),
            positions=(Position("p1", D(10), D(50), "EUR"),),
            rates=(Rate("EUR", "USD", D("1.10"), fresh),),
        )

    def test_fixture_a_price_and_fx_simultaneous(self):
        r = run_scenario(
            self.snapshot_a(),
            price_shocks=(PriceShock("p1", "percent", D(10)),),
            fx_shocks=(FxShock("EUR", D(5)),),
        )
        self.assertEqual(r.n_before, D(1660))
        self.assertEqual(r.n_after.quantize(D("0.01")), D("1750.75"))
        self.assertEqual(r.delta.quantize(D("0.01")), D("90.75"))
        self.assertEqual(r.state, "complete")

    def test_fixture_b_short_long_inverse_rate(self):
        snap = Snapshot(
            valuation_currency="USD",
            cash=(Cash("c-usd", D(1000), "USD"),),
            positions=(
                Position("short", D(-2), D(50), "EUR"),
                Position("long", D(4), D(25), "EUR"),
            ),
            rates=(Rate("USD", "EUR", D("0.8")),),
        )
        r = run_scenario(
            snap,
            price_shocks=(PriceShock("short", "absolute", D(60)),),
            fx_shocks=(FxShock("EUR", D(10)),),
        )
        self.assertEqual(r.n_before, D(1000))
        self.assertEqual(r.n_after.quantize(D("0.01")), D("972.50"))
        self.assertEqual(r.delta.quantize(D("0.01")), D("-27.50"))
        self.assertEqual(r.delta_pct.quantize(D("0.01")), D("-2.75"))

    def test_stale_rate_excludes_eur_rows_both_sides(self):
        snap = Snapshot(
            valuation_currency="USD",
            cash=(Cash("c-usd", D(1000), "USD"),),
            positions=(
                Position("short", D(-2), D(50), "EUR"),
                Position("long", D(4), D(25), "EUR"),
            ),
            rates=(Rate("USD", "EUR", D("0.8"), fresh=False),),
        )
        r = run_scenario(snap, fx_shocks=(FxShock("EUR", D(10)),))
        self.assertEqual(r.state, "partial")
        self.assertEqual(set(r.excluded), {"short", "long"})
        self.assertEqual(r.n_before, D(1000))
        self.assertEqual(r.n_after, D(1000))

    def test_fx_shock_applied_once_on_unshocked_row(self):
        snap = Snapshot(
            valuation_currency="USD",
            cash=(),
            positions=(Position("long", D(4), D(25), "EUR"),),
            rates=(Rate("EUR", "USD", D("1.25")),),
        )
        r = run_scenario(snap, fx_shocks=(FxShock("EUR", D(10)),))
        self.assertEqual(r.n_before, D(125))
        self.assertEqual(r.n_after.quantize(D("0.01")), D("137.50"))


class WhatIfRuleTests(unittest.TestCase):
    def test_duplicate_price_shock_rejected(self):
        with self.assertRaises(WhatIfError):
            run_scenario(
                Snapshot("USD", (), (Position("p", D(1), D(1), "USD"),), ()),
                price_shocks=(PriceShock("p", "percent", D(1)), PriceShock("p", "percent", D(2))),
            )

    def test_duplicate_fx_shock_rejected(self):
        with self.assertRaises(WhatIfError):
            run_scenario(
                Snapshot("USD", (Cash("c", D(1), "EUR"),), (), (Rate("EUR", "USD", D("1.1")),)),
                fx_shocks=(FxShock("EUR", D(1)), FxShock("EUR", D(2))),
            )

    def test_zero_denominator_gives_no_percentage(self):
        r = run_scenario(
            Snapshot("USD", (Cash("c", D(0), "USD"),), (), ()),
            price_shocks=(),
        )
        self.assertIsNone(r.delta_pct)

    def test_scenario_does_not_mutate_snapshot(self):
        snap = Snapshot(
            "USD",
            (Cash("c", D(10), "USD"),),
            (Position("p", D(2), D(3), "USD"),),
            (),
        )
        before = repr(snap)
        run_scenario(snap, price_shocks=(PriceShock("p", "percent", D(10)),))
        self.assertEqual(repr(snap), before)

    def test_module_has_no_io_or_database_imports(self):
        tree = ast.parse(APP.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        forbidden = {"psycopg", "sqlite3", "os", "socket", "requests"}
        self.assertFalse(imported & forbidden, imported & forbidden)


if __name__ == "__main__":
    unittest.main()
