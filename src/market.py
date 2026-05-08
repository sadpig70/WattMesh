"""External market adapters + local settlement ledger."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Tuple
import hashlib
import json


@dataclass
class LedgerEntry:
    slot_t: int
    from_id: str
    to_id: str
    kwh: float
    price_krw: float
    prev_hash: str = ""
    entry_hash: str = ""

    def compute_hash(self) -> str:
        payload = json.dumps({
            "slot_t": self.slot_t,
            "from_id": self.from_id,
            "to_id": self.to_id,
            "kwh": round(self.kwh, 6),
            "price_krw": round(self.price_krw, 4),
            "prev_hash": self.prev_hash,
        }, sort_keys=True).encode()
        return hashlib.sha256(payload).hexdigest()[:16]


@dataclass
class LedgerLite:
    entries: List[LedgerEntry] = field(default_factory=list)

    @property
    def head_hash(self) -> str:
        return self.entries[-1].entry_hash if self.entries else "GENESIS"

    def append(self, slot_t: int, matches: List[Tuple[str, str, float, float]]) -> None:
        for from_id, to_id, kw, cp in matches:
            kwh = kw * 0.25  # 15-min slot
            e = LedgerEntry(
                slot_t=slot_t,
                from_id=to_id,    # seller
                to_id=from_id,    # buyer
                kwh=kwh,
                price_krw=cp,
                prev_hash=self.head_hash,
            )
            e.entry_hash = e.compute_hash()
            self.entries.append(e)

    def verify(self) -> bool:
        prev = "GENESIS"
        for e in self.entries:
            if e.prev_hash != prev:
                return False
            if e.entry_hash != e.compute_hash():
                return False
            prev = e.entry_hash
        return True

    def total_throughput_kwh(self) -> float:
        return sum(e.kwh for e in self.entries)


@dataclass
class VppGateway:
    """Stub VPP/DR gateway — would speak OpenADR 2.0b in production."""
    forecast: list = field(default_factory=list)
    dispatched: list = field(default_factory=list)

    def submit_forecast(self, slot_t: int, agg_kw: float) -> None:
        self.forecast.append((slot_t, agg_kw))

    def receive_dispatch(self, slot_t: int, requested_kw: float) -> None:
        self.dispatched.append((slot_t, requested_kw))
