from .mino import Mino, IdProvider

MAX_ENTITIES = 12000

# Separate ID namespace for entities — parallel to mino id_provider.
entity_id_provider = IdProvider()


class Entity:
    """A group of one or more Minos treated as a single unit.

    Each entity has tick-related fields (Step 4): speed, update_counter,
    update_count, productivity, defunct, and entity_type.  Entities created
    without a recipe (tests, legacy) default to speed=0.0 so they never
    fire during tick simulation.
    """

    __slots__ = ('_id', 'minos', 'recipe_id',
                 'entity_type', 'speed', 'productivity',
                 'update_counter', 'update_count', 'defunct',
                 'cargo', 'extras')

    def __init__(self, minos: list[Mino], recipe_id: int | None = None,
                 entity_type=None, speed: float = 0.0,
                 productivity: float = 1.0, defunct: bool = False,
                 cargo=None, extras=None):
        self._id: int = entity_id_provider.next_id()
        self.minos: list[Mino] = minos
        self.recipe_id: int | None = recipe_id
        # Tick-related fields (Step 4)
        self.entity_type = entity_type          # EntityType | None
        self.speed: float = speed
        self.productivity: float = productivity
        self.update_counter: float = 0.0
        self.update_count: int = 0
        self.defunct: bool = defunct
        # Cargo + extras (Step 5)
        self.cargo = cargo                      # CargoType | None
        self.extras = extras                    # BeltExtras | None (type-specific)

    @property
    def id(self) -> int:
        return self._id

    def release(self) -> None:
        """Return this entity's ID to the pool. Does NOT release mino IDs."""
        entity_id_provider.release(self._id)

    def __repr__(self) -> str:
        return (f"Entity(id={self._id}, minos={len(self.minos)}, "
                f"recipe_id={self.recipe_id}, type={self.entity_type}, "
                f"speed={self.speed})")
