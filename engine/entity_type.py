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
