"""Two-phase tick driver (Section 4 of the game spec).

Drives entity behaviors each tick: Phase 1 computes intents against
start-of-tick state, Phase 2 applies them.  Belt behavior (Step 5)
is the first implemented behavior.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .entity_type import EntityType
from .cargo import CARGO_HUES

if TYPE_CHECKING:
    from .entity_board import EntityBoard
    from .entity import Entity


# ── Intent dataclasses ────────────────────────────────────────────

@dataclass
class PullCargoIntent:
    """Belt/splitter/bridge wants to pull cargo from source into itself."""
    source_id: int    # entity to pull cargo from
    target_id: int    # the pulling entity (belt itself)


@dataclass
class PushCargoIntent:
    """Belt/splitter/bridge wants to push its cargo to target."""
    source_id: int    # the pushing entity (belt itself)
    target_id: int    # entity to push cargo to


# ── Offset rotation (matches Transform._ROT row-vector convention) ──

_ROT_OFFSETS = [
    lambda x, y: (x, y),       # orientation 0: identity
    lambda x, y: (-y, x),      # orientation 1: 90 CCW
    lambda x, y: (-x, -y),     # orientation 2: 180
    lambda x, y: (y, -x),      # orientation 3: 270 CCW
]


def _world_offset(offset, orientation, world_x, world_y):
    """Rotate a local offset by orientation and translate to world coords."""
    rx, ry = _ROT_OFFSETS[orientation](offset[0], offset[1])
    return (world_x + rx, world_y + ry)


# ── Push-acceptor rule ────────────────────────────────────────────

_PUSH_ACCEPTORS = frozenset({
    EntityType.BELT,
    EntityType.SPLITTER,
    EntityType.BRIDGE,
    # EntityType.ASSEMBLER — deferred to Step 9
})


def _can_accept_push(target) -> bool:
    """Can this entity accept a cargo push?"""
    return target.entity_type in _PUSH_ACCEPTORS and target.cargo is None


# ── Cargo visual sync helper ─────────────────────────────────────

def _sync_cargo_visual(entity, mino_board):
    """Update mino_data cargo_hue for all minos in entity."""
    if entity.cargo is not None:
        hue = CARGO_HUES[entity.cargo]
        cargo_hue = hue if hue is not None else 1.0  # 1.0 = white sentinel for electron
    else:
        cargo_hue = -1.0  # no cargo sentinel
    for mino in entity.minos:
        mino_board._mino_data[mino._id, 1] = cargo_hue
    mino_board._mino_data_dirty = True


# ── Belt behavior ─────────────────────────────────────────────────

def _compute_belt_intent(entity, entity_board):
    """Compute a belt's intent: pull when empty, push when full."""
    extras = entity.extras
    if extras is None:
        return None

    # Get world origin and orientation from the first mino
    mino = entity.minos[0]
    wx, wy = mino.transform.x, mino.transform.y
    orientation = mino.transform.orientation

    if entity.cargo is None:
        # Try to pull from input
        ix, iy = _world_offset(extras.input_offset, orientation, wx, wy)
        source = entity_board.entity_at(ix, iy)
        if source is not None and source.cargo is not None:
            return PullCargoIntent(source_id=source.id, target_id=entity.id)
    else:
        # Try to push to output
        ox, oy = _world_offset(extras.output_offset, orientation, wx, wy)
        target = entity_board.entity_at(ox, oy)
        if target is not None and _can_accept_push(target):
            return PushCargoIntent(source_id=entity.id, target_id=target.id)

    return None


# ── Splitter behavior ────────────────────────────────────────────

def _compute_splitter_intent(entity, entity_board):
    """Compute a splitter's intent: pull when empty, round-robin push when full.

    Does NOT fall through to the next output if the selected output is
    blocked — round-robin discipline per spec Section 5.2.
    """
    extras = entity.extras
    if extras is None:
        return None

    mino = entity.minos[0]
    wx, wy = mino.transform.x, mino.transform.y
    orientation = mino.transform.orientation

    if entity.cargo is None:
        # Pull from input (same as belt)
        ix, iy = _world_offset(extras.input_offset, orientation, wx, wy)
        source = entity_board.entity_at(ix, iy)
        if source is not None and source.cargo is not None:
            return PullCargoIntent(source_id=source.id, target_id=entity.id)
    else:
        # Round-robin output selection
        output_index = entity.update_count % len(extras.output_offsets)
        offset = extras.output_offsets[output_index]
        ox, oy = _world_offset(offset, orientation, wx, wy)
        target = entity_board.entity_at(ox, oy)
        if target is not None and _can_accept_push(target):
            return PushCargoIntent(source_id=entity.id, target_id=target.id)

    return None


# ── Bridge behavior ──────────────────────────────────────────────

def _compute_bridge_intent(entity, entity_board):
    """Compute a bridge's intent: identical to belt (pull/push).

    The "teleport" is emergent: the bridge has one cargo slot and its I/O
    offsets span the gap between its two mino components.
    """
    extras = entity.extras
    if extras is None:
        return None

    mino = entity.minos[0]
    wx, wy = mino.transform.x, mino.transform.y
    orientation = mino.transform.orientation

    if entity.cargo is None:
        ix, iy = _world_offset(extras.input_offset, orientation, wx, wy)
        source = entity_board.entity_at(ix, iy)
        if source is not None and source.cargo is not None:
            return PullCargoIntent(source_id=source.id, target_id=entity.id)
    else:
        ox, oy = _world_offset(extras.output_offset, orientation, wx, wy)
        target = entity_board.entity_at(ox, oy)
        if target is not None and _can_accept_push(target):
            return PushCargoIntent(source_id=entity.id, target_id=target.id)

    return None


# ── Conflict resolution ──────────────────────────────────────────

def _resolve_conflicts(intents, entity_board):
    """Group intents by contested resource and resolve conflicts.

    Pull intents contest the source entity (multiple entities pulling
    from the same source).  Push intents contest the target entity
    (multiple entities pushing to the same target).

    For each conflict group with N > 1 bidders, bidders are sorted by
    entity ID (determinism) and the winner is picked via
    contested_entity.update_count % N.

    Returns a list of (entity, intent) tuples — winning intents only.
    """
    from collections import defaultdict

    pull_groups = defaultdict(list)   # source_id -> [(entity, intent), ...]
    push_groups = defaultdict(list)   # target_id -> [(entity, intent), ...]

    for entity, intent in intents:
        if isinstance(intent, PullCargoIntent):
            pull_groups[intent.source_id].append((entity, intent))
        elif isinstance(intent, PushCargoIntent):
            push_groups[intent.target_id].append((entity, intent))

    resolved = []

    for source_id, bidders in pull_groups.items():
        if len(bidders) == 1:
            resolved.append(bidders[0])
        else:
            bidders.sort(key=lambda pair: pair[0].id)
            source = entity_board._entities.get(source_id)
            if source is not None:
                winner_idx = source.update_count % len(bidders)
                resolved.append(bidders[winner_idx])

    for target_id, bidders in push_groups.items():
        if len(bidders) == 1:
            resolved.append(bidders[0])
        else:
            bidders.sort(key=lambda pair: pair[0].id)
            target = entity_board._entities.get(target_id)
            if target is not None:
                winner_idx = target.update_count % len(bidders)
                resolved.append(bidders[winner_idx])

    return resolved


# ── Tick driver ───────────────────────────────────────────────────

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
        # TODO: Step 8 — pylon power gating

        # Step 6: Compute intent
        intent = _compute_intent(entity, entity_board)
        if intent is not None:
            intents.append((entity, intent))

    # ── Phase 2: Apply (with conflict resolution) ────────────────
    resolved = _resolve_conflicts(intents, entity_board)
    for entity, intent in resolved:
        _apply_intent(intent, entity, entity_board)

    # Post-apply: increment update_count for all entities that fired
    for entity in fired:
        entity.update_count += 1

    # Increment global tick counter
    entity_board.tick_count += 1

    return len(fired)


def _compute_intent(entity, entity_board):
    """Dispatch to the entity type's behavior to compute an intent."""
    if entity.entity_type == EntityType.BELT:
        return _compute_belt_intent(entity, entity_board)
    if entity.entity_type == EntityType.SPLITTER:
        return _compute_splitter_intent(entity, entity_board)
    if entity.entity_type == EntityType.BRIDGE:
        return _compute_bridge_intent(entity, entity_board)
    return None


def _apply_intent(intent, entity, entity_board):
    """Apply a single resolved intent."""
    if isinstance(intent, (PullCargoIntent, PushCargoIntent)):
        source = entity_board._entities.get(intent.source_id)
        target = entity_board._entities.get(intent.target_id)
        if source is None or target is None:
            return
        # Guard: source must still have cargo, target must still be empty
        if source.cargo is not None and target.cargo is None:
            target.cargo = source.cargo
            source.cargo = None
            # Sync visuals for both entities
            mb = entity_board.mino_board
            _sync_cargo_visual(source, mb)
            _sync_cargo_visual(target, mb)
