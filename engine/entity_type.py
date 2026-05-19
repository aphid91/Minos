"""Entity type enumeration.

Seven entity types as specified in the game spec (Section 3.1).
"""

from enum import IntEnum


class EntityType(IntEnum):
    BELT = 0
    SPLITTER = 1
    BRIDGE = 2
    ASSEMBLER = 3
    DRILL = 4
    LAB = 5
    PYLON = 6


# Hue for each entity type's visual color, derived from the tier-0 starting species.
# Matches the species assignment order in create_starting_recipes().
ENTITY_TYPE_HUE: dict[int, float] = {
    EntityType.BELT:      0.50,   # I-species cyan
    EntityType.SPLITTER:  0.833,  # T-species purple
    EntityType.BRIDGE:    0.083,  # L-species orange
    EntityType.ASSEMBLER: 0.167,  # O-species yellow
    EntityType.DRILL:     0.667,  # J-species blue
    EntityType.LAB:       0.333,  # S-species green
    EntityType.PYLON:     0.0,    # Z-species red
}
