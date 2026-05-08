"""core domain — DeviceState, BidEnvelope, SlotClock, PricePolicy.

15-minute slot grid. 96 slots/day. KEPCO-style residential progressive + TOU.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional
import json
import hashlib
import math


SLOT_MIN = 15  # minutes per slot
SLOTS_PER_DAY = 24 * 60 // SLOT_MIN  # 96


class Kind(str, Enum):
    HVAC = "hvac"
    EV = "ev"
    BATTERY = "battery"
    SOLAR = "solar"
    APPLIANCE = "appliance"


@dataclass
class DeviceState:
    """measurable + intrinsic device state."""
    device_id: str
    kind: Kind
    # power: positive = consumes, negative = generates (kW)
    power_kw: float = 0.0
    # storage state-of-charge (0..1) for ev/battery, else 0
    soc: float = 0.0
    # for hvac: room temp (°C); for solar: gen forecast (kW); else unused
    aux: float = 0.0
    # constraints
    max_kw: float = 5.0
    min_kw: float = 0.0
    # deadline slot (for ev/appliance): must finish by this slot
    deadline_slot: Optional[int] = None

    def to_json(self) -> str:
        d = asdict(self)
        d["kind"] = self.kind.value
        return json.dumps(d, sort_keys=True)


@dataclass
class BidEnvelope:
    """negotiation message — single bid for a single slot."""
    bid_id: str
    from_id: str
    slot_t: int
    # kw > 0  → buyer (wants to consume that much in slot_t)
    # kw < 0  → seller (will export that much)
    kw: float
    # bid price in KRW per kWh
    price_krw: float
    # mock signature; sign_verify uses content hash
    sign: str = ""

    def content_hash(self) -> str:
        payload = f"{self.bid_id}|{self.from_id}|{self.slot_t}|{self.kw:.4f}|{self.price_krw:.2f}"
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    def signed(self) -> "BidEnvelope":
        self.sign = self.content_hash()
        return self

    def is_valid(self) -> bool:
        # schema/range checks
        if not isinstance(self.slot_t, int) or self.slot_t < 0:
            return False
        if not math.isfinite(self.kw) or not math.isfinite(self.price_krw):
            return False
        if abs(self.kw) > 100.0:  # implausible for residential
            return False
        if self.price_krw < 0 or self.price_krw > 5000:
            return False
        if self.sign != self.content_hash():
            return False
        return True


@dataclass
class SlotClock:
    """15-minute slot grid; slot 0 = 00:00, slot 95 = 23:45."""
    current: int = 0

    def advance(self) -> int:
        self.current = (self.current + 1) % SLOTS_PER_DAY
        return self.current

    @staticmethod
    def hour_of(slot_t: int) -> float:
        return (slot_t * SLOT_MIN) / 60.0


@dataclass
class PricePolicy:
    """KEPCO-style residential pricing (simplified).

    Tiers (monthly cumulative kWh thresholds applied here as daily proxy):
      tier 1: ≤ 200 kWh → 100 KRW/kWh
      tier 2: 201..400  → 200 KRW/kWh
      tier 3: > 400     → 300 KRW/kWh

    TOU multiplier (residential pilot DR):
      00..06 (slots 0..23)  → 0.7  (off-peak)
      06..09 (slots 24..35) → 1.0  (mid)
      09..18 (slots 36..71) → 1.2  (mid-peak)
      18..22 (slots 72..87) → 1.6  (peak)
      22..24 (slots 88..95) → 0.8  (late off-peak)

    Export tariff: 70% of import price (net metering proxy).
    """
    tier_thresholds_kwh: tuple = (200.0, 400.0)
    tier_rates_krw: tuple = (100.0, 200.0, 300.0)
    tou_multipliers: tuple = (
        (0,  24, 0.7),
        (24, 36, 1.0),
        (36, 72, 1.2),
        (72, 88, 1.6),
        (88, 96, 0.8),
    )
    export_factor: float = 0.7

    def import_price(self, slot_t: int, cum_kwh: float) -> float:
        # progressive tier
        if cum_kwh <= self.tier_thresholds_kwh[0]:
            base = self.tier_rates_krw[0]
        elif cum_kwh <= self.tier_thresholds_kwh[1]:
            base = self.tier_rates_krw[1]
        else:
            base = self.tier_rates_krw[2]
        mult = 1.0
        for s0, s1, m in self.tou_multipliers:
            if s0 <= slot_t < s1:
                mult = m
                break
        return base * mult

    def export_price(self, slot_t: int, cum_kwh: float) -> float:
        return self.import_price(slot_t, cum_kwh) * self.export_factor

    def forecast_curve(self, cum_kwh: float) -> list:
        return [self.import_price(t, cum_kwh) for t in range(SLOTS_PER_DAY)]
