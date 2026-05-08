"""MeshFabric — bid collection, sybil filtering, market clearing, broadcast.

This is a single-process simulation of a distributed mesh: peer registry +
synchronous consensus per slot. In production: libp2p + gossipsub + CRDT.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from .core import BidEnvelope


@dataclass
class SybilGuard:
    max_bids_per_slot_per_id: int = 3
    max_kw_per_id_per_slot: float = 20.0   # implausible residential

    def filter(self, bids: List[BidEnvelope]) -> Tuple[List[BidEnvelope], int]:
        """Drop bids failing schema/sig/rate-limits. Return (kept, dropped_count)."""
        kept = []
        per_id_count = defaultdict(int)
        per_id_kw = defaultdict(float)
        dropped = 0
        for b in bids:
            if not b.is_valid():
                dropped += 1; continue
            if per_id_count[b.from_id] >= self.max_bids_per_slot_per_id:
                dropped += 1; continue
            if per_id_kw[b.from_id] + abs(b.kw) > self.max_kw_per_id_per_slot:
                dropped += 1; continue
            per_id_count[b.from_id] += 1
            per_id_kw[b.from_id] += abs(b.kw)
            kept.append(b)
        return kept, dropped


@dataclass
class MarketClear:
    """uniform-price double auction result for a single slot."""
    slot_t: int
    matches: List[Tuple[str, str, float, float]] = field(default_factory=list)
    # dict: device_id → cleared_kw (signed)
    cleared_kw: Dict[str, float] = field(default_factory=dict)
    # market clearing reference price (mid of last matched pair)
    clearing_price: float = 0.0
    unmatched_buy_kw: float = 0.0
    unmatched_sell_kw: float = 0.0


def clear_market(slot_t: int, bids: List[BidEnvelope]) -> MarketClear:
    """uniform-price double auction.

    Buyers (kw>0) sorted by price desc; sellers (kw<0) by price asc.
    Match while top-buy >= top-sell. Clearing price = average of last matched pair.
    """
    buys  = sorted([b for b in bids if b.kw > 0], key=lambda b: -b.price_krw)
    sells = sorted([b for b in bids if b.kw < 0], key=lambda b:  b.price_krw)
    result = MarketClear(slot_t=slot_t)
    cleared = defaultdict(float)
    last_pair = None

    bi, si = 0, 0
    rem_buy = list(buys)
    rem_sell = list(sells)
    while rem_buy and rem_sell and rem_buy[0].price_krw >= rem_sell[0].price_krw:
        b = rem_buy[0]; s = rem_sell[0]
        qty = min(b.kw, -s.kw)
        cp = (b.price_krw + s.price_krw) / 2.0
        result.matches.append((b.from_id, s.from_id, qty, cp))
        cleared[b.from_id] += qty
        cleared[s.from_id] += -qty
        last_pair = (b.price_krw, s.price_krw)
        b.kw -= qty
        s.kw += qty
        if abs(b.kw) < 1e-6: rem_buy.pop(0)
        if abs(s.kw) < 1e-6: rem_sell.pop(0)

    if last_pair:
        result.clearing_price = (last_pair[0] + last_pair[1]) / 2.0
    result.cleared_kw = dict(cleared)
    result.unmatched_buy_kw = sum(b.kw for b in rem_buy)
    result.unmatched_sell_kw = sum(-s.kw for s in rem_sell)
    return result


@dataclass
class MeshFabric:
    sybil: SybilGuard = field(default_factory=SybilGuard)

    def consensus_round(self, slot_t: int, bids: List[BidEnvelope]
                        ) -> Tuple[MarketClear, int]:
        kept, dropped = self.sybil.filter(bids)
        result = clear_market(slot_t, kept)
        return result, dropped
