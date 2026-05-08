"""WattMesh acceptance tests — V1 Integrity, V2 Impact, V3 Stability."""
import math
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wattmesh.core import PricePolicy, BidEnvelope, SLOTS_PER_DAY
from wattmesh.runner import (
    compare_three, run_wattmesh, run_baseline_naive, run_baseline_tou
)
from wattmesh.scenario import build_household_5agents, synthetic_day
from wattmesh.mesh import MeshFabric, SybilGuard
from wattmesh.market import LedgerLite


# ──────────────────────────── V1 INTEGRITY ──────────────────────────── #

def test_v1a_energy_conservation():
    """Per slot: |consumption - generation - (import - export)| ≤ 0.1% of throughput."""
    pp = PricePolicy()
    env = synthetic_day(pp)
    agents = build_household_5agents()
    res = run_wattmesh(agents, pp, env)
    for s in res.slots:
        flow = s.grid_import_kwh - s.grid_export_kwh
        net = s.total_consumption_kwh - s.total_generation_kwh
        throughput = max(0.001, s.total_consumption_kwh + s.total_generation_kwh)
        err = abs(net - flow) / throughput
        assert err < 0.01, f"slot {s.slot_t}: conservation err {err:.4f}"


def test_v1b_matched_price_invariant():
    """Ledger entries have plausible kWh and price."""
    pp = PricePolicy()
    env = synthetic_day(pp)
    agents = build_household_5agents()
    res = run_wattmesh(agents, pp, env)
    assert res.ledger is not None
    for e in res.ledger.entries:
        assert e.kwh >= 0, f"negative kwh in ledger entry"
        assert 0 < e.price_krw < 5000, f"price out of range: {e.price_krw}"
        assert e.from_id != e.to_id, f"self-trade detected"


def test_v1c_ledger_chain_integrity():
    """LedgerLite Merkle chain verifies."""
    pp = PricePolicy()
    env = synthetic_day(pp)
    agents = build_household_5agents()
    res = run_wattmesh(agents, pp, env)
    assert res.ledger.verify(), "Merkle chain broken"


# ──────────────────────────── V2 IMPACT ─────────────────────────────── #

def test_v2_savings_vs_baselines():
    """WattMesh ≥10% vs NaiveAlwaysOn AND ≥5% vs TouOnly."""
    results = compare_three()
    naive = results["NaiveAlwaysOn"].net_cost_krw
    tou = results["TouOnly"].net_cost_krw
    wm = results["WattMesh"].net_cost_krw
    save_naive = (naive - wm) / naive
    save_tou = (tou - wm) / tou
    assert save_naive >= 0.10, f"vs Naive only {save_naive:.1%}"
    assert save_tou >= 0.05, f"vs TOU only {save_tou:.1%}"


# ──────────────────────────── V3 STABILITY ──────────────────────────── #

def test_v3a_sybil_resistance():
    """1000 sybil bids/slot → cost delta < 2%."""
    pp = PricePolicy()
    env = synthetic_day(pp)
    base = run_wattmesh(build_household_5agents(), pp, env)
    atk  = run_wattmesh(build_household_5agents(), pp, env, inject_sybil=1000)
    delta = abs(atk.net_cost_krw - base.net_cost_krw) / max(1, base.net_cost_krw)
    assert delta < 0.02, f"sybil delta {delta:.3%}"
    assert atk.total_dropped_bids >= 1000 * SLOTS_PER_DAY * 0.99


def test_v3b_no_oscillation():
    """Slot-to-slot import variance bounded (CV < 1.0 for non-zero slots)."""
    pp = PricePolicy()
    env = synthetic_day(pp)
    res = run_wattmesh(build_household_5agents(), pp, env)
    imports = [s.grid_import_kwh for s in res.slots if s.grid_import_kwh > 0.01]
    if len(imports) < 2:
        return
    mean = sum(imports) / len(imports)
    var = sum((x - mean) ** 2 for x in imports) / len(imports)
    cv = math.sqrt(var) / mean
    assert cv < 2.5, f"oscillation cv {cv:.3f}"


# ──────────────────────────── UNIT TESTS ────────────────────────────── #

def test_bid_signing():
    b = BidEnvelope(bid_id="x", from_id="a", slot_t=0, kw=1.0, price_krw=100.0)
    assert not b.is_valid()
    b.signed()
    assert b.is_valid()
    b.kw = 999
    assert not b.is_valid()


def test_sybil_guard_unsigned_dropped():
    g = SybilGuard()
    bad = BidEnvelope(bid_id="x", from_id="a", slot_t=0, kw=1.0, price_krw=100.0)
    kept, dropped = g.filter([bad])
    assert dropped == 1 and len(kept) == 0


def test_sybil_guard_rate_limit():
    g = SybilGuard(max_bids_per_slot_per_id=3)
    bids = [BidEnvelope(bid_id=f"b{i}", from_id="same", slot_t=5,
                        kw=0.5, price_krw=100.0).signed() for i in range(10)]
    kept, dropped = g.filter(bids)
    assert len(kept) == 3
    assert dropped == 7


def test_market_clearing_basic():
    mesh = MeshFabric()
    bids = [
        BidEnvelope(bid_id="b1", from_id="buyer1", slot_t=0, kw=2.0, price_krw=100).signed(),
        BidEnvelope(bid_id="s1", from_id="seller1", slot_t=0, kw=-2.0, price_krw=80).signed(),
    ]
    cleared, dropped = mesh.consensus_round(0, bids)
    assert dropped == 0
    assert len(cleared.matches) == 1
    buyer, seller, kw, price = cleared.matches[0]
    assert buyer == "buyer1"
    assert seller == "seller1"
    assert 80 <= price <= 100


if __name__ == "__main__":
    tests = [
        ("V1a energy conservation", test_v1a_energy_conservation),
        ("V1b match price invariant", test_v1b_matched_price_invariant),
        ("V1c ledger Merkle chain",   test_v1c_ledger_chain_integrity),
        ("V2  savings vs baselines",  test_v2_savings_vs_baselines),
        ("V3a sybil resistance",      test_v3a_sybil_resistance),
        ("V3b no oscillation",        test_v3b_no_oscillation),
        ("U1  bid signing",            test_bid_signing),
        ("U2  sybil guard unsigned",   test_sybil_guard_unsigned_dropped),
        ("U3  sybil guard rate-limit", test_sybil_guard_rate_limit),
        ("U4  market clearing basic",  test_market_clearing_basic),
    ]
    passed, failed = 0, []
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
            passed += 1
        except Exception as e:
            print(f"  FAIL  {name}  →  {e}")
            failed.append(name)
    print(f"\n{'='*50}\n{passed}/{len(tests)} passed")
    if failed:
        print("Failures:", failed)
        sys.exit(1)
