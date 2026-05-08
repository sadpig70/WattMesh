"""WattMesh CLI — `python -m wattmesh [run|compare|sybil]`."""
import argparse
import json
from .runner import compare_three, run_wattmesh
from .scenario import build_household_5agents, synthetic_day
from .core import PricePolicy


def cmd_run(args):
    pp = PricePolicy()
    env = synthetic_day(pp)
    agents = build_household_5agents()
    res = run_wattmesh(agents, pp, env, inject_sybil=args.sybil)
    print(f"=== WattMesh single-day simulation ===")
    print(f"net_cost_krw          = {res.net_cost_krw:>10.2f} KRW")
    print(f"total_consumption_kwh = {res.total_consumption_kwh:>10.3f} kWh")
    print(f"total_generation_kwh  = {res.total_generation_kwh:>10.3f} kWh")
    print(f"total_import_kwh      = {res.total_import_kwh:>10.3f} kWh")
    print(f"total_export_kwh      = {res.total_export_kwh:>10.3f} kWh")
    print(f"ledger_entries        = {len(res.ledger.entries):>10d}")
    print(f"ledger_chain_valid    = {str(res.ledger.verify()):>10s}")
    print(f"sybil_bids_dropped    = {res.total_dropped_bids:>10d}")


def cmd_compare(args):
    results = compare_three()
    print(f"{'strategy':<16} {'net_cost(KRW)':>14} {'import_kwh':>12} {'export_kwh':>12}")
    print("-" * 60)
    for label in ["NaiveAlwaysOn", "TouOnly", "WattMesh"]:
        r = results[label]
        print(f"{label:<16} {r.net_cost_krw:>14.2f} {r.total_import_kwh:>12.3f} {r.total_export_kwh:>12.3f}")
    naive = results["NaiveAlwaysOn"].net_cost_krw
    tou   = results["TouOnly"].net_cost_krw
    wmesh = results["WattMesh"].net_cost_krw
    print()
    print(f"WattMesh vs NaiveAlwaysOn: {(naive-wmesh)/naive*100:+.1f}% cost saved")
    print(f"WattMesh vs TouOnly      : {(tou-wmesh)/tou*100:+.1f}% cost saved")


def cmd_sybil(args):
    pp = PricePolicy()
    env = synthetic_day(pp)
    # baseline (no sybil)
    agents = build_household_5agents()
    base = run_wattmesh(agents, pp, env, inject_sybil=0)
    # under attack
    agents2 = build_household_5agents()
    atk = run_wattmesh(agents2, pp, env, inject_sybil=args.n)
    base_cost = base.net_cost_krw
    atk_cost = atk.net_cost_krw
    delta_pct = abs(atk_cost - base_cost) / abs(base_cost) * 100 if base_cost else 0.0
    print(f"=== SybilTest ({args.n} fake bids/slot) ===")
    print(f"baseline   net_cost = {base_cost:>10.2f} KRW")
    print(f"under_atk  net_cost = {atk_cost:>10.2f} KRW")
    print(f"delta_pct           = {delta_pct:>10.3f} %")
    print(f"dropped_bids_total  = {atk.total_dropped_bids}")


def main():
    p = argparse.ArgumentParser(prog="wattmesh")
    sub = p.add_subparsers(dest="cmd")

    pr_run = sub.add_parser("run", help="run wattmesh single-day sim")
    pr_run.add_argument("--sybil", type=int, default=0,
                        help="fake bids per slot")

    sub.add_parser("compare", help="compare wattmesh vs baselines")

    pr_syb = sub.add_parser("sybil", help="sybil stress test")
    pr_syb.add_argument("-n", type=int, default=20,
                        help="fake bids per slot")

    args = p.parse_args()
    if args.cmd == "run":
        cmd_run(args)
    elif args.cmd == "compare":
        cmd_compare(args)
    elif args.cmd == "sybil":
        cmd_sybil(args)
    else:
        p.print_help()


if __name__ == "__main__":
    main()
