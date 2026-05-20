"""Stats schedule for tiered recipes.

Given an EntityType and tier, returns the (speed, productivity) pair
that the minted recipe should receive.

Per spec section 6.7:
  speed = min(1.0, 0.25 + 0.5 * tier)
  productivity = 1.0 + 0.5 * tier
"""

from __future__ import annotations

from .entity_type import EntityType


def stats_for_tier(entity_type: EntityType, tier: int) -> tuple[float, float]:
    """Return (speed, productivity) for a recipe at the given tier.
    """
    speed = min(1.0, .015625* (1.25**tier))
    productivity = .25 + 0.5 * tier
    return (speed, productivity)


# Global multipliers: (speed_mult, prod_mult), indexed by EntityType int value.
# BELT=0, SPLITTER=1, BRIDGE=2, ASSEMBLER=3, DRILL=4, LAB=5, PYLON=6
GLOBAL_STAT_MODS: list[tuple[float, float]] = [
    (10.0, 1.0),   # BELT      — 10x speed
    (10.0, 1.0),   # SPLITTER  — 10x speed
    (10.0, 1.0),   # BRIDGE    — 10x speed
    (1.0,  1.0),   # ASSEMBLER
    (1.0,  1.0),   # DRILL
    (1.0,  1.0),   # LAB
    (0.25, 1.0),   # PYLON     — 1/4 speed
]


# Global cost multipliers: (ore_mult, electron_mult, time_mult),
# indexed by EntityType int value.
# These modify the cost of building each entity type.
# BELT=0, SPLITTER=1, BRIDGE=2, ASSEMBLER=3, DRILL=4, LAB=5, PYLON=6
GLOBAL_COST_MODS: list[tuple[float, float, float]] = [
    (0.25, 0.25, 1.0),   # BELT      — cheap to build
    (1.0,  1.0,  1.0),   # SPLITTER
    (1.0,  1.0,  1.0),   # BRIDGE
    (1.0,  1.0,  1.0),   # ASSEMBLER
    (1.0,  1.0,  1.0),   # DRILL
    (1.5,  2.0,  1.5),   # LAB       — expensive to build
    (1.0,  1.0,  1.0),   # PYLON
]


# Tier cost multiplier: higher-tier recipes cost more to build.
# Applied to ore, electron, and time costs at mint time.
# tier 0 = 1.0 (starter recipes), tier 1 = 1.5, tier 2 = 2.25, etc.
TIER_COST_BASE = 1.5


def tier_cost_mult(tier: int) -> float:
    """Return the cost multiplier for a given tier: TIER_COST_BASE ^ tier."""
    return TIER_COST_BASE ** tier
