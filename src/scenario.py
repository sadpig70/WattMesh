"""Scenarios — household specs and synthetic day inputs."""
from __future__ import annotations
import math
from .core import DeviceState, Kind, SLOTS_PER_DAY, PricePolicy
from .agent import DeviceAgent
from .profiles import (
    HvacProfile, EvProfile, BatteryProfile, SolarProfile, ApplianceProfile
)


def build_household_5agents(seed: int = 0):
    """Standard test household — solar + battery + EV + HVAC + 1 appliance."""
    agents = [
        DeviceAgent(
            state=DeviceState(
                device_id="solar-1", kind=Kind.SOLAR, max_kw=4.0, min_kw=-4.0,
            ),
            policy=SolarProfile(p_rated_kw=4.0),
        ),
        DeviceAgent(
            state=DeviceState(
                device_id="battery-1", kind=Kind.BATTERY, soc=0.5,
                max_kw=5.0, min_kw=-5.0,
            ),
            policy=BatteryProfile(),
        ),
        DeviceAgent(
            state=DeviceState(
                device_id="ev-1", kind=Kind.EV, soc=0.30,
                max_kw=7.0, deadline_slot=28,  # ready by 07:00
            ),
            policy=EvProfile(target_soc=0.85),
        ),
        DeviceAgent(
            state=DeviceState(
                device_id="hvac-1", kind=Kind.HVAC, aux=18.0,  # cold start
                max_kw=2.5,
            ),
            policy=HvacProfile(target_temp=22.0, deadband=1.5),
        ),
        DeviceAgent(
            state=DeviceState(
                device_id="dishwasher-1", kind=Kind.APPLIANCE, max_kw=1.8,
            ),
            policy=ApplianceProfile(deadline_slot=88),
        ),
    ]
    return agents


def synthetic_day(price_policy: PricePolicy, outdoor_min=4.0, outdoor_max=14.0):
    """Generate a 96-slot day environment.

    outdoor_temp_curve: sinusoidal, min ~ 5am, max ~ 3pm
    solar_curve: bell, peak at noon
    """
    outdoor = []
    solar = []
    for t in range(SLOTS_PER_DAY):
        h = (t * 15) / 60.0
        # outdoor temp: min at 5am (h=5), max at 3pm (h=15)
        # use cosine cycle 24h
        amp = (outdoor_max - outdoor_min) / 2.0
        mid = (outdoor_max + outdoor_min) / 2.0
        outdoor.append(mid - amp * math.cos(2 * math.pi * (h - 5.0) / 24.0))
        # solar
        if 6.0 <= h <= 18.5:
            solar.append(4.0 * math.exp(-((h - 12.5) ** 2) / (2 * 3.0 ** 2)))
        else:
            solar.append(0.0)
    return {
        "outdoor_temp_curve": outdoor,
        "solar_curve": solar,
    }


def household_2agents_minimal():
    """Tiny scenario for unit testing."""
    return [
        DeviceAgent(
            state=DeviceState(
                device_id="solar-mini", kind=Kind.SOLAR, max_kw=2.0, min_kw=-2.0,
            ),
            policy=SolarProfile(p_rated_kw=2.0),
        ),
        DeviceAgent(
            state=DeviceState(
                device_id="hvac-mini", kind=Kind.HVAC, aux=20.0, max_kw=1.5,
            ),
            policy=HvacProfile(target_temp=22.0),
        ),
    ]
