from .board import MinoBoard
from .cargo import CARGO_HUES
from .entity import Entity
from .entity_type import ENTITY_TYPE_HUE


class EntityBoard:
    """Entity-level wrapper around MinoBoard.

    Tracks which minos belong to which entities. The underlying MinoBoard
    still owns the grid, collision, adjacency graph, and GPU data.
    """

    def __init__(self, mino_board: MinoBoard):
        self.mino_board: MinoBoard = mino_board
        self._entities: dict[int, Entity] = {}
        self._mino_to_entity: dict[int, int] = {}
        self.tick_count: int = 0
        self.entity_type_colors: bool = True

    # ── Forwarding properties ─────────────────────────────────────

    @property
    def width(self) -> int:
        return self.mino_board.width

    @property
    def height(self) -> int:
        return self.mino_board.height

    # ── Public API ────────────────────────────────────────────────

    def add(self, entity: Entity) -> bool:
        """Place all minos in entity onto the mino_board.

        If any mino fails collision, rolls back all previously-added
        minos from this call and returns False.
        """
        added = []
        for mino in entity.minos:
            if self.mino_board.add(mino):
                added.append(mino)
            else:
                # Roll back
                for m in added:
                    self.mino_board.remove(m._id)
                return False

        # Commit entity tracking
        entity_id = entity.id
        self._entities[entity_id] = entity
        # Look up entity-type hue override (None for untyped entities)
        etype_hue = None
        if self.entity_type_colors and entity.entity_type is not None:
            etype_hue = ENTITY_TYPE_HUE.get(entity.entity_type)
        for mino in entity.minos:
            self._mino_to_entity[mino._id] = entity_id
            # MINO_STRUCT — write entity_id into GPU mirror
            self.mino_board._mino_data[mino._id, 2] = float(entity_id)
            # Override mino hue with entity-type color when available
            if etype_hue is not None:
                self.mino_board._mino_data[mino._id, 0] = etype_hue
        self.mino_board._mino_data_dirty = True

        # Sync cargo visuals if entity has cargo
        if entity.cargo is not None:
            self._sync_cargo_visual(entity)

        return True

    def remove(self, entity_id: int) -> Entity | None:
        """Remove an entity and all its minos from the board.

        Returns the Entity, or None if not found.
        """
        entity = self._entities.get(entity_id)
        if entity is None:
            return None

        for mino in entity.minos:
            self.mino_board.remove(mino._id)
            self._mino_to_entity.pop(mino._id, None)
        del self._entities[entity_id]
        return entity

    def entity_at(self, x: int, y: int) -> Entity | None:
        """Return the Entity that owns the cell at (x, y), or None."""
        mino = self.mino_board.get(x, y)
        if mino is None:
            return None
        entity_id = self._mino_to_entity.get(mino._id)
        if entity_id is None:
            return None
        return self._entities.get(entity_id)

    def entity_for_mino(self, mino_id: int) -> int | None:
        """Return the entity_id that owns this mino, or None."""
        return self._mino_to_entity.get(mino_id)

    def recolor_all(self) -> None:
        """Rewrite hue for every mino based on entity_type_colors flag.

        When entity_type_colors is True, all minos in typed entities get the
        entity-type hue.  When False, each mino reverts to its species hue.
        """
        for entity in self._entities.values():
            etype_hue = None
            if self.entity_type_colors and entity.entity_type is not None:
                etype_hue = ENTITY_TYPE_HUE.get(entity.entity_type)
            for mino in entity.minos:
                if etype_hue is not None:
                    self.mino_board._mino_data[mino._id, 0] = etype_hue
                else:
                    self.mino_board._mino_data[mino._id, 0] = mino.hue
        self.mino_board._mino_data_dirty = True

    def _sync_cargo_visual(self, entity: Entity) -> None:
        """Update mino_data cargo_hue for all minos in entity."""
        if entity.cargo is not None:
            hue = CARGO_HUES[entity.cargo]
            cargo_hue = hue if hue is not None else 1.0  # 1.0 = electron (white)
        else:
            cargo_hue = -1.0
        for mino in entity.minos:
            self.mino_board._mino_data[mino._id, 1] = cargo_hue
        self.mino_board._mino_data_dirty = True

    def __repr__(self) -> str:
        return (f"EntityBoard({self.width}x{self.height}, "
                f"{len(self._entities)} entities)")
