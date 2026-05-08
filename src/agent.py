"""DeviceAgent — single device negotiation actor.

Lifecycle each slot:
    observe → decide_policy → make_bid → publish → await_clear → actuate
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, Tuple
import uuid

from .core import DeviceState, BidEnvelope, Kind, PricePolicy, SLOTS_PER_DAY
from .profiles import profile_for


@dataclass
class DeviceAgent:
    state: DeviceState
    policy: object = None        # profile; if None, derived from kind
    cum_kwh: float = 0.0          # cumulative consumption today (for tier pricing)

    def __post_init__(self):
        if self.policy is None:
            self.policy = profile_for(self.state.kind)

    @property
    def device_id(self) -> str:
        return self.state.device_id

    @property
    def kind(self) -> Kind:
        return self.state.kind

    def observe(self, slot_t: int, env: dict) -> None:
        """Pull external sensor values from environment dict."""
        # solar gen forecast pre-computed in env
        if self.kind == Kind.SOLAR and "solar_curve" in env:
            self.state.aux = env["solar_curve"][slot_t]
        if self.kind == Kind.HVAC and "outdoor_temp_curve" in env:
            # naive thermal model: room temp drifts toward outdoor when off
            outdoor = env["outdoor_temp_curve"][slot_t]
            if self.state.power_kw < 0.1:
                self.state.aux += (outdoor - self.state.aux) * 0.05

    def decide(self, slot_t: int, price_now: float, price_curve: list) -> Tuple[float, float]:
        """Return (target_kw, bid_price_krw) for slot_t."""
        return self.policy.decide(self.state, slot_t, price_now, price_curve)

    def make_bid(self, slot_t: int, target_kw: float, price: float) -> Optional[BidEnvelope]:
        # zero-action → no bid
        if abs(target_kw) < 0.01:
            return None
        bid = BidEnvelope(
            bid_id=uuid.uuid4().hex[:10],
            from_id=self.device_id,
            slot_t=slot_t,
            kw=target_kw,
            price_krw=price,
        ).signed()
        return bid

    def actuate(self, slot_t: int, cleared_kw: float) -> None:
        """Apply cleared kW to physical/virtual state. cleared_kw is signed."""
        self.state.power_kw = cleared_kw
        # 1 slot = 0.25h. Energy delta:
        kwh = cleared_kw * 0.25
        if cleared_kw > 0:   # consuming
            self.cum_kwh += kwh
        # update soc for storage
        if self.kind in (Kind.BATTERY, Kind.EV):
            cap = getattr(self.policy, "capacity_kwh", 1.0)
            self.state.soc = max(0.0, min(1.0, self.state.soc + kwh / cap))
        # update hvac thermal (very rough): heating raises temp
        if self.kind == Kind.HVAC and cleared_kw > 0.1:
            # 2.5kW heating raises 1°C per 4 slots (= 1h) at scale
            self.state.aux += (cleared_kw / 2.5) * 0.25
        # appliance: state.aux counts completed cycle slots
        if self.kind == Kind.APPLIANCE and cleared_kw > 0.1:
            self.state.aux += 1.0

    def step(self, slot_t: int, price_now: float, price_curve: list, env: dict):
        self.observe(slot_t, env)
        target_kw, bid_price = self.decide(slot_t, price_now, price_curve)
        return self.make_bid(slot_t, target_kw, bid_price)
