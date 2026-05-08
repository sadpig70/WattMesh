"""DeviceProfile — kind-specific decision policies.

These are deterministic policies that act as SLM placeholders: in production,
each profile would be a small language model or learned policy. The interface
is `decide(state, slot_t, price_now, price_curve)` returning `(target_kw, bid_price_krw)`.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
from .core import DeviceState, Kind, SLOTS_PER_DAY


def _slot_to_hour(t: int) -> float:
    return (t * 15) / 60.0


@dataclass
class HvacProfile:
    target_temp: float = 22.0
    deadband: float = 1.5     # acceptable comfort range
    p_rated_kw: float = 2.5
    # how strongly to prefer comfort vs price (KRW/°C of deviation per slot)
    comfort_weight: float = 50.0

    def decide(self, state: DeviceState, slot_t, price_now, price_curve):
        dev = state.aux - self.target_temp
        # outside deadband (cold) → must heat at rated power
        if dev < -self.deadband:
            bid_price = price_now + self.comfort_weight * abs(dev)
            return self.p_rated_kw, bid_price
        # outside deadband (hot) → off (no cooling modeled)
        if dev > self.deadband:
            return 0.0, price_now * 0.3
        # inside deadband: pre-heat only if a future expensive period is coming AND we're cheap now
        # Look 8 slots ahead; if avg-future > current * 1.3 AND we're below target (dev<0), pre-heat at half power
        future = price_curve[slot_t+1:slot_t+9]
        if dev < -0.5 and future and (sum(future)/len(future)) > price_now * 1.3:
            return self.p_rated_kw * 0.5, price_now * 1.05
        # otherwise: idle
        return 0.0, price_now * 0.5


@dataclass
class EvProfile:
    capacity_kwh: float = 60.0
    target_soc: float = 0.8
    p_charge_kw: float = 7.0

    def decide(self, state: DeviceState, slot_t, price_now, price_curve):
        # if reached target, no more bidding
        if state.soc >= self.target_soc - 1e-3:
            return 0.0, price_now * 0.5
        # past deadline → must charge at any price
        deadline = state.deadline_slot or SLOTS_PER_DAY-1
        if slot_t >= deadline:
            return self.p_charge_kw, price_now * 2.0
        soc_gap = max(0.0, self.target_soc - state.soc)
        kwh_needed = soc_gap * self.capacity_kwh
        slots_left = deadline - slot_t
        slots_left = max(1, slots_left)
        # required slots at full power
        required_slots = math.ceil(kwh_needed / (self.p_charge_kw * 0.25))
        slack = slots_left - required_slots
        if slack <= 0:
            return self.p_charge_kw, price_now * 2.0
        future = sorted(price_curve[slot_t:slot_t + slots_left])
        idx = max(0, min(required_slots - 1, len(future) - 1))
        threshold = future[idx]
        if price_now <= threshold:
            return self.p_charge_kw, threshold
        return 0.0, threshold * 0.9


@dataclass
class BatteryProfile:
    capacity_kwh: float = 13.5  # Tesla Powerwall ~ size
    p_max_kw: float = 5.0
    soc_min: float = 0.1
    soc_max: float = 0.95
    spread_threshold_krw: float = 25.0  # arbitrage min spread

    def decide(self, state: DeviceState, slot_t, price_now, price_curve):
        # arbitrage: charge at cheap, discharge at expensive
        future_window = price_curve[slot_t:slot_t + 16]   # next 4 hours
        if not future_window:
            return 0.0, price_now
        p_min = min(future_window)
        p_max = max(future_window)
        spread = p_max - p_min
        # discharge if at upper quartile and SoC > min
        upper = p_min + 0.75 * spread
        lower = p_min + 0.25 * spread
        if price_now >= upper and state.soc > self.soc_min and spread >= self.spread_threshold_krw:
            return -self.p_max_kw, price_now * 0.95   # sell slightly under
        if price_now <= lower and state.soc < self.soc_max and spread >= self.spread_threshold_krw:
            return self.p_max_kw, price_now * 1.05    # buy slightly over
        return 0.0, price_now


@dataclass
class SolarProfile:
    p_rated_kw: float = 4.0
    # ideal generation curve (slots 28..72 ≈ 7am..6pm bell)
    def gen_kw(self, slot_t: int) -> float:
        h = _slot_to_hour(slot_t)
        if h < 6.0 or h > 18.5:
            return 0.0
        # bell centered at 12:30 with σ=3h
        return self.p_rated_kw * math.exp(-((h - 12.5) ** 2) / (2 * 3.0 ** 2))

    def decide(self, state: DeviceState, slot_t, price_now, price_curve):
        gen = self.gen_kw(slot_t)
        if gen <= 0.01:
            return 0.0, price_now
        # always export at slight discount to ensure absorption
        return -gen, price_now * 0.65


@dataclass
class ApplianceProfile:
    cycle_kw: float = 1.8
    cycle_slots: int = 4   # 1 hour
    deadline_slot: int = 88  # by 22:00
    # state.aux is repurposed as cycle_done_slots counter
    # (incremented by DeviceAgent.actuate when cleared_kw > threshold)

    def decide(self, state: DeviceState, slot_t, price_now, price_curve):
        done = int(state.aux)
        remaining = self.cycle_slots - done
        # cycle complete → no more bidding
        if remaining <= 0:
            return 0.0, price_now * 0.5
        slots_left = self.deadline_slot - slot_t
        # past or at deadline boundary → must run now
        if slots_left <= remaining:
            return self.cycle_kw, price_now * 1.5
        # is current slot among cheapest `remaining` in window?
        window = price_curve[slot_t:self.deadline_slot]
        if not window:
            return 0.0, price_now
        idx = max(0, min(remaining - 1, len(window) - 1))
        threshold = sorted(window)[idx]
        if price_now <= threshold:
            return self.cycle_kw, threshold
        return 0.0, threshold * 0.9


def profile_for(kind: Kind):
    return {
        Kind.HVAC: HvacProfile,
        Kind.EV: EvProfile,
        Kind.BATTERY: BatteryProfile,
        Kind.SOLAR: SolarProfile,
        Kind.APPLIANCE: ApplianceProfile,
    }[kind]()
