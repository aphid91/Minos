from .mino import Mino, IdProvider

MAX_ENTITIES = 12000

# Separate ID namespace for entities — parallel to mino id_provider.
entity_id_provider = IdProvider()


class Entity:
    """A group of one or more Minos treated as a single unit.

    For Step 1, every entity has exactly one mino. Multi-mino entities
    arrive in later steps.
    """

    __slots__ = ('_id', 'minos', 'recipe_id')

    def __init__(self, minos: list[Mino], recipe_id: int | None = None):
        self._id: int = entity_id_provider.next_id()
        self.minos: list[Mino] = minos
        self.recipe_id: int | None = recipe_id

    @property
    def id(self) -> int:
        return self._id

    def release(self) -> None:
        """Return this entity's ID to the pool. Does NOT release mino IDs."""
        entity_id_provider.release(self._id)

    def __repr__(self) -> str:
        return f"Entity(id={self._id}, minos={len(self.minos)}, recipe_id={self.recipe_id})"
