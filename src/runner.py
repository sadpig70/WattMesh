"""Simulation runner — orchestrates 96 slots/day with mesh consensus.

Also contains baseline strategies:
    - NaiveAlwaysOn: HVAC/appliances run whenever needed, no price awareness
    - TouOnly: shifts deferable loads to lowest-price hours, no agent negotiation
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional
import math

from .core import PricePolicy, BidEnvelope, Kind, DeviceState, SLOTS_PER_DAY
from .agent import DeviceAgent
from .mesh import MeshFabric
from .market import LedgerLite, VppGateway
from .scenario import build_household_5agents, synthetic_day


@dataclass
class SlotMetrics:
    slot_t: int
    total_consumption_kwh: float = 0.0
    total_generation_kwh: float = 0.0
    grid_import_kwh: float = 0.0
    grid_export_kwh: float = 0.0
    matched_kwh: float = 0.0
    clearing_price_krw: float = 0.0
    cost_krw: float = 0.0
    income_krw: float = 0.0
    dropped_bids: int = 0


@dataclass
class DayResult:
    label: str
    slots: List[SlotMetrics] = field(default_factory=list)
    ledger: Optional[LedgerLite] = None

    @property
    def net_cost_krw(self) -> float:
        return sum(s.cost_krw - s.income_krw for s in self.slots)

    @property
    def total_consumption_kwh(self) -> float:
        return sum(s.total_consumption_kwh for s in self.slots)

    @property
    def total_generation_kwh(self) -> float:
        return sum(s.total_generation_kwh for s in self.slots)

    @property
    def total_import_kwh(self) -> float:
        return sum(s.grid_import_kwh for s in self.slots)

    @property
    def total_export_kwh(self) -> float:
        return sum(s.grid_export_kwh for s in self.slots)

    @property
    def total_dropped_bids(self) -> int:
        return sum(s.dropped_bids for s in self.slots)


def run_wattmesh(
    agents: List[DeviceAgent],
    price_policy: PricePolicy,
    env: dict,
    inject_sybil: int = 0,
) -> DayResult:
    """Full mesh-negotiated day simulation."""
    mesh = MeshFabric()
    ledger = LedgerLite()
    result = DayResult(label="WattMesh", ledger=ledger)

    for t in range(SLOTS_PER_DAY):
        # build price curve from cumulative kWh of demand-side agents
        cum_kwh = sum(a.cum_kwh for a in agents if a.kind != Kind.SOLAR)
        price_curve = price_policy.forecast_curve(cum_kwh)
        price_now = price_curve[t]

        # collect bids
        bids: List[BidEnvelope] = []
        for a in agents:
            b = a.step(t, price_now, price_curve, env)
            if b is not None:
                bids.append(b)

        # inject sybil bids (for stress test)
        for i in range(inject_sybil):
            fake = BidEnvelope(
                bid_id=f"sybil-{t}-{i}",
                from_id=f"sybil-{i}",
                slot_t=t,
                kw=10.0 + i,
                price_krw=99999.0,
            )
            # half are unsigned (invalid), half over-rate-limit
            if i % 2 == 0:
                fake.signed()
            bids.append(fake)

        # capture bid intent BEFORE mesh.consensus_round (which mutates BidEnvelope.kw)
        agent_ids = {a.device_id for a in agents}
        per_agent_bid_kw = {b.from_id: b.kw for b in bids
                            if b.is_valid() and b.from_id in agent_ids}

        cleared, dropped = mesh.consensus_round(t, bids)

        # Compose final per-agent kW = cleared (from mesh) + residual (settled with grid).
        # Each non-sybil agent's bid describes their *desired* setpoint; whatever was not
        # matched in the mesh is settled with the grid at TOU prices (this is what real
        # households do — mesh clearing internally first, grid covers the rest).
        cleared_kw_map = cleared.cleared_kw
        grid_import_kwh = 0.0
        grid_export_kwh = 0.0
        for a in agents:
            mesh_kw = cleared_kw_map.get(a.device_id, 0.0)
            bid_kw = per_agent_bid_kw.get(a.device_id, 0.0)
            residual = bid_kw - mesh_kw            # what's left to settle with grid
            total_kw = bid_kw                       # what the agent actually does this slot
            a.actuate(t, total_kw)
            # residual > 0 → agent still wants to consume more → grid import
            # residual < 0 → agent still wants to export → grid export
            if residual > 0:
                grid_import_kwh += residual * 0.25
            elif residual < 0:
                grid_export_kwh += -residual * 0.25

        total_consumed_kwh = sum(max(0, a.state.power_kw) for a in agents) * 0.25
        total_generated_kwh = sum(-min(0, a.state.power_kw) for a in agents) * 0.25
        cost = grid_import_kwh * price_policy.import_price(t, cum_kwh)
        income = grid_export_kwh * price_policy.export_price(t, cum_kwh)

        ledger.append(t, cleared.matches)

        sm = SlotMetrics(
            slot_t=t,
            total_consumption_kwh=total_consumed_kwh,
            total_generation_kwh=total_generated_kwh,
            grid_import_kwh=grid_import_kwh,
            grid_export_kwh=grid_export_kwh,
            matched_kwh=sum(abs(kw) * 0.25 for _, _, kw, _ in cleared.matches),
            clearing_price_krw=cleared.clearing_price,
            cost_krw=cost,
            income_krw=income,
            dropped_bids=dropped,
        )
        result.slots.append(sm)
    return result


def run_baseline_naive(agents_factory, price_policy, env) -> DayResult:
    """NaiveAlwaysOn: every device runs at rated power when needed; no shifting."""
    agents = agents_factory()
    result = DayResult(label="NaiveAlwaysOn")
    for t in range(SLOTS_PER_DAY):
        cum_kwh = sum(a.cum_kwh for a in agents if a.kind != Kind.SOLAR)
        p_now = price_policy.import_price(t, cum_kwh)
        p_exp = price_policy.export_price(t, cum_kwh)

        # observe (for hvac thermal, solar gen)
        for a in agents:
            a.observe(t, env)

        cleared = {}
        for a in agents:
            if a.kind == Kind.SOLAR:
                cleared[a.device_id] = -a.policy.gen_kw(t)
            elif a.kind == Kind.HVAC:
                # always on at rated when below target
                if a.state.aux < 22.0:
                    cleared[a.device_id] = a.policy.p_rated_kw
                else:
                    cleared[a.device_id] = 0.0
            elif a.kind == Kind.EV:
                # charge full power until target
                if a.state.soc < a.policy.target_soc:
                    cleared[a.device_id] = a.policy.p_charge_kw
                else:
                    cleared[a.device_id] = 0.0
            elif a.kind == Kind.BATTERY:
                cleared[a.device_id] = 0.0   # no arbitrage
            elif a.kind == Kind.APPLIANCE:
                # run as soon as possible (slots 24..28)
                if 24 <= t < 24 + a.policy.cycle_slots:
                    cleared[a.device_id] = a.policy.cycle_kw
                else:
                    cleared[a.device_id] = 0.0

        for a in agents:
            a.actuate(t, cleared[a.device_id])

        net_kw = sum(a.state.power_kw for a in agents)
        if net_kw > 0:
            imp = net_kw * 0.25; exp_ = 0.0
        else:
            imp = 0.0; exp_ = -net_kw * 0.25

        result.slots.append(SlotMetrics(
            slot_t=t,
            total_consumption_kwh=sum(max(0,a.state.power_kw) for a in agents)*0.25,
            total_generation_kwh=sum(-min(0,a.state.power_kw) for a in agents)*0.25,
            grid_import_kwh=imp,
            grid_export_kwh=exp_,
            cost_krw=imp * p_now,
            income_krw=exp_ * p_exp,
        ))
    return result


def run_baseline_tou(agents_factory, price_policy, env) -> DayResult:
    """TouOnly: shifts deferable loads (EV, appliance) to cheapest hours; HVAC = always-on."""
    agents = agents_factory()
    result = DayResult(label="TouOnly")
    # precompute price curve by averaging across tier 1 (under 200 kWh)
    pc = [price_policy.import_price(t, 0.0) for t in range(SLOTS_PER_DAY)]
    # find cheapest cycle for appliance
    appl = next((a for a in agents if a.kind == Kind.APPLIANCE), None)
    cheap_appl_start = 0
    if appl:
        # cheapest contiguous cycle_slots window before deadline
        best = (float("inf"), 0)
        for s0 in range(0, appl.policy.deadline_slot - appl.policy.cycle_slots + 1):
            avg = sum(pc[s0:s0+appl.policy.cycle_slots]) / appl.policy.cycle_slots
            if avg < best[0]:
                best = (avg, s0)
        cheap_appl_start = best[1]

    # find cheapest charging window for EV
    ev = next((a for a in agents if a.kind == Kind.EV), None)
    ev_charge_slots = set()
    if ev:
        capacity = ev.policy.capacity_kwh
        target_kwh = (ev.policy.target_soc - ev.state.soc) * capacity
        slots_needed = math.ceil(target_kwh / (ev.policy.p_charge_kw * 0.25))
        deadline = ev.state.deadline_slot or SLOTS_PER_DAY-1
        # rank slots before deadline by price
        ranked = sorted(range(deadline), key=lambda s: pc[s])
        ev_charge_slots = set(ranked[:slots_needed])

    for t in range(SLOTS_PER_DAY):
        cum_kwh = sum(a.cum_kwh for a in agents if a.kind != Kind.SOLAR)
        p_now = price_policy.import_price(t, cum_kwh)
        p_exp = price_policy.export_price(t, cum_kwh)

        for a in agents:
            a.observe(t, env)

        cleared = {}
        for a in agents:
            if a.kind == Kind.SOLAR:
                cleared[a.device_id] = -a.policy.gen_kw(t)
            elif a.kind == Kind.HVAC:
                if a.state.aux < 22.0:
                    cleared[a.device_id] = a.policy.p_rated_kw
                else:
                    cleared[a.device_id] = 0.0
            elif a.kind == Kind.EV:
                cleared[a.device_id] = a.policy.p_charge_kw if t in ev_charge_slots else 0.0
            elif a.kind == Kind.BATTERY:
                cleared[a.device_id] = 0.0
            elif a.kind == Kind.APPLIANCE:
                if cheap_appl_start <= t < cheap_appl_start + a.policy.cycle_slots:
                    cleared[a.device_id] = a.policy.cycle_kw
                else:
                    cleared[a.device_id] = 0.0

        for a in agents:
            a.actuate(t, cleared[a.device_id])

        net_kw = sum(a.state.power_kw for a in agents)
        if net_kw > 0:
            imp = net_kw * 0.25; exp_ = 0.0
        else:
            imp = 0.0; exp_ = -net_kw * 0.25

        result.slots.append(SlotMetrics(
            slot_t=t,
            total_consumption_kwh=sum(max(0,a.state.power_kw) for a in agents)*0.25,
            total_generation_kwh=sum(-min(0,a.state.power_kw) for a in agents)*0.25,
            grid_import_kwh=imp,
            grid_export_kwh=exp_,
            cost_krw=imp * p_now,
            income_krw=exp_ * p_exp,
        ))
    return result


def compare_three(seed: int = 0):
    """Run WattMesh + 2 baselines on identical scenario and return all results."""
    pp = PricePolicy()
    env = synthetic_day(pp)
    results = {}
    # baseline naive
    results["NaiveAlwaysOn"] = run_baseline_naive(build_household_5agents, pp, env)
    # baseline TOU
    results["TouOnly"] = run_baseline_tou(build_household_5agents, pp, env)
    # wattmesh
    agents = build_household_5agents()
    results["WattMesh"] = run_wattmesh(agents, pp, env)
    return results
