from dataclasses import dataclass, field

import numpy as np

from .mino import Mino, IdProvider

MAX_ENTITIES = 12000

# Separate ID namespace for entities — parallel to mino id_provider.
entity_id_provider = IdProvider()


@dataclass
class AssemblerState:
    """Mutable runtime state for an assembler entity.

    target_recipe_id: which recipe this assembler is producing (None = unassigned).
    remaining_cost: CargoType(int) -> units still needed before completion.
    cost_template: the full cost dict to reset from after each completion.
    work_remaining: ticks of work left before current craft completes (0 = ready).
    work_duration: total work ticks per craft (pre-computed from recipe time_cost
                   and GLOBAL_COST_MODS at assignment time).
    """
    target_recipe_id: int | None = None
    remaining_cost: dict[int, int] = field(default_factory=dict)
    cost_template: dict[int, int] = field(default_factory=dict)
    work_remaining: int = 0
    work_duration: int = 0


@dataclass
class LabState:
    """Mutable runtime state for a lab entity.

    target_recipe_id: which recipe this lab is researching (None = unassigned).
    work_remaining: ticks of work remaining before research is awarded (0 = ready).
    """
    target_recipe_id: int | None = None
    work_remaining: int = 0


class Entity:
    """A group of one or more Minos treated as a single unit.

    Each entity has tick-related fields (Step 4): speed, update_counter,
    update_count, productivity, defunct, and entity_type.  Entities created
    without a recipe (tests, legacy) default to speed=0.0 so they never
    fire during tick simulation.
    """

    __slots__ = ('_id', 'minos', 'recipe_id',
                 'entity_type', 'speed', 'productivity',
                 'update_counter', 'activation_count', 'defunct',
                 'cargo', 'extras', 'state', 'tier', 'local_tick_count')

    def __init__(self, minos: list[Mino], recipe_id: int | None = None,
                 entity_type=None, speed: float = 0.0,
                 productivity: float = 1.0, defunct: bool = False,
                 cargo=None, extras=None, state=None, tier: int = 0):
        self._id: int = entity_id_provider.next_id()
        self.minos: list[Mino] = minos
        self.recipe_id: int | None = recipe_id
        # Tick-related fields (Step 4)
        self.entity_type = entity_type          # EntityType | None
        self.speed: float = speed
        self.productivity: float = productivity
        self.update_counter: float = 0.0
        self.activation_count: int = 0
        self.defunct: bool = defunct
        # Cargo + extras (Step 5)
        self.cargo = cargo                      # CargoType | None
        self.extras = extras                    # BeltExtras | None (type-specific)
        # Mutable runtime state (Step 9+)
        self.state = state                      # AssemblerState | LabState | None
        # Tier (from recipe at placement time)
        self.tier: int = tier
        # Monotonic fired-tick counter (increments every tick the entity fires,
        # regardless of whether an action was taken). Used for half-speed gating.
        self.local_tick_count: int = 0

    @property
    def id(self) -> int:
        return self._id

    def release(self) -> None:
        """Return this entity's ID to the pool. Does NOT release mino IDs."""
        entity_id_provider.release(self._id)

    def centroid(self) -> tuple[float, float]:
        """Average of all world cells + 0.5 to center within cells."""
        all_cells = [mino.world_cells() for mino in self.minos]
        if not all_cells:
            return (0.0, 0.0)
        stacked = np.vstack(all_cells)
        mean = stacked.mean(axis=0)
        return (float(mean[0]) + 0.5, float(mean[1]) + 0.5)

    def __repr__(self) -> str:
        return (f"Entity(id={self._id}, minos={len(self.minos)}, "
                f"recipe_id={self.recipe_id}, type={self.entity_type}, "
                f"speed={self.speed})")
