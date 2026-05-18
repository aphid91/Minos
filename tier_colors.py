"""Tier-based color constants for recipe UI windows.

Tier 0-5 map to White, Green, Blue, Purple, Orange, Red.
Low-alpha RGBA tuples used as background tints for readability.
"""

# (R, G, B, A) background tint per tier
TIER_COLORS = [
    (1.0, 1.0, 1.0, 0.06),   # Tier 0: White (subtle)
    (0.2, 0.8, 0.2, 0.18),   # Tier 1: Green
    (0.3, 0.5, 1.0, 0.18),   # Tier 2: Blue
    (0.7, 0.3, 0.9, 0.18),   # Tier 3: Purple
    (1.0, 0.6, 0.1, 0.18),   # Tier 4: Orange
    (1.0, 0.2, 0.2, 0.18),   # Tier 5: Red
]


def tier_color(tier: int) -> tuple[float, float, float, float]:
    """Return RGBA tint for a recipe tier, clamped to valid range."""
    idx = max(0, min(tier, len(TIER_COLORS) - 1))
    return TIER_COLORS[idx]
