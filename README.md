<div align="center">

<img src="assets/wattmesh_infographic.png" alt="WattMesh hero" width="100%"/>

# ⚡ WattMesh

**A peer-to-peer multi-agent home energy negotiation mesh.**
*AI · Energy · Smart Home · Network*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-10%2F10%20passing-brightgreen.svg)](#verification)
[![Status](https://img.shields.io/badge/status-M1%20prototype-orange.svg)](#roadmap)

</div>

---

## What is WattMesh?

Every device in your home (HVAC, EV, battery, solar, dishwasher) becomes an **autonomous agent**.
They negotiate energy with each other in 15-minute slots through a peer-to-peer mesh — using a **uniform-price double auction** secured by lightweight bid signing and rate-limited sybil filtering. Whatever the mesh can't internally clear is settled with the grid at TOU rates.

The result on a single Korean household scenario (KEPCO progressive + TOU pricing):

| Strategy            | Net daily cost | vs WattMesh |
|---------------------|---------------:|------------:|
| Naive Always-On     |    4 255.62 ₩ |   **−35.2%** |
| TOU Time-shifting   |    4 201.62 ₩ |   **−34.4%** |
| **WattMesh**        |    **2 756.85 ₩** | — |

Under adversarial conditions (1 000 forged bids per slot, 96 000 over a day):
**cost deviation 0.000 %**, all forged bids dropped by `SybilGuard`.

---

## Why this matters in 2026

Three trends collide:

1. **Multi-agent AI is going mainstream** (Forrester / Gartner: "year of multi-agent systems").
2. **Edge inference is real** — small language models run on NPUs in consumer hardware.
3. **Aggregator markets are opening** — FERC's 2026 rulemaking, Korea's expanding DR market, Tesla VPP.

WattMesh is the smallest interesting object that sits on top of all three.

---

## Quickstart

```bash
git clone https://github.com/sadpig70/WattMesh.git
cd WattMesh

# run a 96-slot day with 5 agents
python -m wattmesh run

# compare WattMesh vs NaiveAlwaysOn vs TouOnly
python -m wattmesh compare

# stress-test with 1000 sybil bids per slot
python -m wattmesh sybil -n 1000

# acceptance suite (V1 Integrity / V2 Impact / V3 Stability)
python tests/test_acceptance.py
```

No external dependencies. Python 3.10+ standard library only.

---

## Architecture

```mermaid
flowchart LR
    subgraph Household["Household — 5 device agents"]
        HVAC[HVAC]
        EV[EV]
        BAT[Battery]
        SOL[Solar]
        APP[Appliance]
    end
    HVAC -- bid --> MESH
    EV   -- bid --> MESH
    BAT  -- bid --> MESH
    SOL  -- bid --> MESH
    APP  -- bid --> MESH
    MESH[["MeshFabric<br/>SybilGuard + Double Auction"]]
    MESH -- cleared kW --> Household
    MESH -- residual --> GRID[Grid / VPP / KEPCO TOU]
    MESH -- entries --> LEDGER[(LedgerLite<br/>SHA-256 Merkle chain)]
```

Lifecycle per slot: `observe → decide → make_bid → sybil_filter → clear_market → actuate → ledger.append`.

---

## Project layout

```
wattmesh/
├── core.py        # DeviceState, BidEnvelope (signed), PricePolicy (KEPCO 3-tier × TOU)
├── profiles.py    # 5 SLM-placeholder policies (Hvac / Ev / Battery / Solar / Appliance)
├── agent.py       # DeviceAgent — single-device negotiation actor
├── mesh.py        # SybilGuard + uniform-price double auction
├── market.py      # LedgerLite (Merkle) + VppGateway stub (OpenADR-shaped)
├── scenario.py    # Synthetic-day environment + 5-agent household builder
├── runner.py      # run_wattmesh / run_baseline_naive / run_baseline_tou / compare_three
└── cli.py         # python -m wattmesh [run|compare|sybil]

tests/
└── test_acceptance.py    # 10 acceptance tests (V1 / V2 / V3 + 4 unit)

.cmdc/
├── DESIGN-WattMesh.md
├── verify-report.md
├── CMDC-REPORT-WattMesh.md
└── discovery/{news.md, final_idea.md}
```

---

## Verification

| ID  | Criterion                                           | Threshold    | Result       |
|-----|-----------------------------------------------------|--------------|--------------|
| V1a | Per-slot energy conservation                        | err < 1.0 %  | 96 / 96 ✅   |
| V1b | Ledger price / kWh / self-trade invariants          | strict       | ✅           |
| V1c | LedgerLite Merkle chain                             | verified     | ✅           |
| V2a | Cost reduction vs NaiveAlwaysOn                     | ≥ 10 %       | **35.2 %** ✅ |
| V2b | Cost reduction vs TouOnly                           | ≥ 5 %        | **34.4 %** ✅ |
| V3a | Sybil resistance (1 000 fake bids / slot)           | delta < 2 %  | **0.000 %** ✅ |
| V3b | No oscillation (slot-to-slot import CV)             | CV < 2.5     | ✅           |

Full report → [`.cmdc/verify-report.md`](.cmdc/verify-report.md)

---

## Design philosophy

WattMesh was produced through the **CMDC** (Cross-Multi-Domain-Creator) full workflow:

> `DISCOVER → DESIGN → IMPLEMENT → VERIFY → REPORT`

with one Main Orchestrator and five SubAgents. The architecture is specified in **PG (PPR/Gantree) notation** — a hierarchical, AI-native intent grammar. Each device profile is intentionally written as a deterministic placeholder so it can later be swapped for a learned policy (M2 milestone) without touching the mesh / market / ledger layers.

The deeper bet: a household is the smallest non-trivial multi-agent economy. Get the protocol right here and it scales — to a community VPP, to a building, to a microgrid.

---

## Roadmap

| Milestone | Target | Goals |
|-----------|--------|-------|
| **M1** | ✅ done | Single-household 5-agent prototype, deterministic policies |
| **M2** | 3 mo   | Learned policies (RLHF / distillation), post-quantum signing (Dilithium / Kyber) |
| **M3** | 6 mo   | Community VPP (50+ households), real OpenADR 2.0b connection |
| **M4** | 12 mo  | Real-world pilot site, peer-reviewed paper (TechRxiv → IEEE TSG) |

---

## Citation

```bibtex
@software{wattmesh2026,
  author = {{AR Gducation}},
  title  = {WattMesh: A Distributed Multi-Agent Home Energy Negotiation Mesh},
  year   = {2026},
  url    = {https://github.com/sadpig70/WattMesh},
  note   = {M1 prototype}
}
```

---

## Related work

WattMesh is part of the **SeAAI** (Self-Evolving Autonomous AI) ecosystem:

- [SeAAI](https://github.com/sadpig70/SeAAI) — heterogeneous multi-agent ecosystem with autonomous identity
- [PGF](https://github.com/sadpig70/PGF) — PPR / Gantree Framework, the AI-native specification grammar used here

The same negotiation primitives (signed envelopes, sybil-resistant gossip, Merkle journaling) generalize cleanly onto the SeAAI hub — making WattMesh both a standalone product and a physical-world validation of SeAAI's protocol design.

---

## License

Released under the [MIT License](LICENSE).

---

<div align="center">

*Built with the* **`WHAT을 말하고 HOW를 맡긴다`** *philosophy.*
*Direction is human; execution is delegated to AI.*

</div>
