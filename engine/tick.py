"""Two-phase tick driver (Section 4 of the game spec).

Step 4 scaffolding: speed accumulation, update_counter mechanics,
update_count incrementing.  No behaviors -- compute_intent returns None.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .entity_board import EntityBoard
    from .entity import Entity


def tick(entity_board: EntityBoard) -> int:
    """Execute one tick: two-phase update over all entities.

    Returns the number of entities that fired (update_counter reached 1.0).
    Increments entity_board.tick_count by 1.
    """
    # Collect entities sorted by ascending entity ID for determinism.
    entities = sorted(entity_board._entities.values(), key=lambda e: e.id)

    # ── Phase 1: Intent ──────────────────────────────────────────
    fired: list[Entity] = []
    intents = []  # list[tuple[Entity, intent]]

    for entity in entities:
        # Step 1: Increment update_counter by speed
        entity.update_counter += entity.speed

        # Step 2: If update_counter < 1.0, skip
        if entity.update_counter < 1.0:
            continue

        # Step 3: Consume one update: subtract 1.0, clamp to [0.0, 1.0)
        entity.update_counter -= 1.0
        if entity.update_counter >= 1.0:
            entity.update_counter = 0.0  # discard excess

        # Entity has fired
        fired.append(entity)

        # Step 4: If defunct, skip intent computation
        if entity.defunct:
            continue

        # Step 5: Pylon power check (assembler/drill/lab need pylon overlap)
        # Step 4 scaffolding: no pylon check yet (no behaviors exist).

        # Step 6: Compute intent (Step 4: always None)
        intent = _compute_intent(entity, entity_board)
        if intent is not None:
            intents.append((entity, intent))

    # ── Phase 2: Apply ───────────────────────────────────────────
    # Step 4 scaffolding: no intents to apply.  Future steps will sort
    # intents by type priority, resolve conflicts, then apply each.
    for entity, intent in intents:
        _apply_intent(intent, entity, entity_board)

    # Post-apply: increment update_count for all entities that fired
    for entity in fired:
        entity.update_count += 1

    # Increment global tick counter
    entity_board.tick_count += 1

    return len(fired)


def _compute_intent(entity, entity_board):
    """Dispatch to the entity type's behavior to compute an intent.

    Step 4 scaffolding: always returns None (no behaviors implemented).
    Future steps will switch on entity.entity_type and call the
    appropriate behavior module.
    """
    return None


def _apply_intent(intent, entity, entity_board):
    """Apply a single resolved intent.

    Step 4 scaffolding: unreachable (no intents produced).
    Future steps will switch on intent type.
    """
    pass
