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

    Tier 0: (0.25, 1.0)
    Tier 1: (0.75, 1.5)
    Tier 2: (1.0,  2.0)
    Tier 3+: (1.0, 1.0 + 0.5 * tier)
    """
    speed = min(1.0, 0.25 + 0.5 * tier)
    productivity = 1.0 + 0.5 * tier
    return (speed, productivity)
